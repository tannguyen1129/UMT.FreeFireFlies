#!/usr/bin/env python3
"""Create immutable, blinded safe-selector forecasts for future origins."""

from __future__ import annotations

import json
import hashlib
import math
import os
import argparse
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


# v1 window (2026-10-17 .. 2026-11-16) is closed; artifacts live in /forecasts/origins.
# v2 confirmation window, protocols/safe-selector-v2-prospective.json.
FUTURE_START = datetime(2026, 11, 17, tzinfo=timezone.utc)
FUTURE_END = datetime(2026, 12, 15, tzinfo=timezone.utc)
SELECTOR_ID = "safe-selector-v2-inverted"
HIGH_ORIGIN_PM25 = 35.0
SEQUENCE_HOURS = 24
FORBIDDEN_OUTCOME_FIELDS = {"y_true", "absolute_error", "squared_error", "mae", "rmse", "r2"}
MAX_AQ_AGE = timedelta(minutes=45)
DEGRADED_DEADLINE = timedelta(minutes=45)
WEATHER_FIELDS = (
    "temperature", "humidity", "pressure", "wind_speed", "wind_direction", "clouds", "rain"
)
OPEN_METEO_FIELDS = (
    "temperature_2m", "relative_humidity_2m", "surface_pressure",
    "wind_speed_10m", "wind_direction_10m", "cloud_cover", "rain",
)


class RetryableForecastError(RuntimeError):
    pass


def emit(event: str, *, level: str = "info", **fields: Any) -> None:
    print(json.dumps({"event": event, "level": level, "entry_point": "scheduler", **fields}, sort_keys=True), flush=True)


def retry_call(operation: Any, *, attempts: int, sleeper: Any = time.sleep) -> Any:
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception:
            if attempt == attempts:
                raise
            sleeper(2 ** (attempt - 1))


def should_finalize_degraded(origin: datetime, now: datetime) -> bool:
    return now >= origin + DEGRADED_DEADLINE


def prospective_origin(now: datetime) -> datetime | None:
    now = now.astimezone(timezone.utc)
    origin = now.replace(minute=0, second=0, microsecond=0)
    return origin if FUTURE_START <= origin < FUTURE_END else None


def select_v2(horizon: int, persistence: float, dynamic: float) -> tuple[float, str, str]:
    """Same rule as evaluate_selector_v2_holdout.v2_select (validated on the 2023-2025 hold-out)."""
    if horizon == 1:
        return persistence, "persistence", "persistence_h1"
    if persistence >= HIGH_ORIGIN_PM25:
        return dynamic, "residual-dynamic-stgnn", "dynamic_high_origin_pm25"
    return persistence, "persistence", "persistence_below_threshold"


EXPLANATIONS_V2_VI = {
    "persistence_h1": "Dự báo 1 giờ luôn dùng giá trị hiện tại (persistence).",
    "dynamic_high_origin_pm25": "PM2.5 hiện tại >= 35 µg/m³: dùng mô hình ST-GNN động.",
    "persistence_below_threshold": "PM2.5 hiện tại < 35 µg/m³: dùng giá trị hiện tại (persistence).",
}


def hourly_slots(origin: datetime) -> list[datetime]:
    return [origin - timedelta(hours=offset) for offset in reversed(range(SEQUENCE_HOURS))]


def latest_causal(
    rows: list[dict[str, Any]], slot: datetime, max_age: timedelta
) -> dict[str, Any] | None:
    eligible = [row for row in rows if slot - max_age <= row["observed_at"] <= slot]
    return max(eligible, key=lambda row: row["observed_at"], default=None)


def validate_blinded_record(record: dict[str, Any]) -> None:
    def fields(value: Any) -> set[str]:
        if isinstance(value, dict):
            return set(value) | set().union(*(fields(item) for item in value.values()))
        if isinstance(value, list):
            return set().union(*(fields(item) for item in value))
        return set()

    if fields(record) & FORBIDDEN_OUTCOME_FIELDS:
        raise ValueError("prospective artifact must not contain outcome or error fields")


def immutable_write(path: Path, value: dict[str, Any]) -> None:
    validate_blinded_record(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(value, output, sort_keys=True, separators=(",", ":"))
        output.write("\n")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def fetch_aq(connection: Any, nodes: list[str], slots: list[datetime]) -> dict[str, list[dict[str, Any]]]:
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute(
            """
            SELECT point.code, observation.source_observed_at, observation.pm2_5
            FROM air_quality_observations observation
            JOIN aq_grid_points point ON point.id = observation.grid_point_id
            WHERE observation.source = 'openweathermap'
              AND point.code = ANY(%s)
              AND observation.source_observed_at >= %s
              AND observation.source_observed_at <= %s
            ORDER BY point.code, observation.source_observed_at
            """,
            (nodes, slots[0] - MAX_AQ_AGE, slots[-1]),
        )
        result: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for code, observed_at, pm25 in cursor.fetchall():
            result[code].append(
                {"observed_at": observed_at.astimezone(timezone.utc), "pm2_5": float(pm25)}
            )
        return result


def fetch_open_meteo(point: dict[str, Any], slots: list[datetime]) -> dict[datetime, dict[str, float]]:
    query = urllib.parse.urlencode(
        {
            "latitude": point["lat"],
            "longitude": point["lon"],
            "hourly": ",".join(OPEN_METEO_FIELDS),
            "past_days": 2,
            "forecast_days": 1,
            "wind_speed_unit": "ms",
            "timezone": "UTC",
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{query}"
    def request() -> dict[str, Any]:
        with urllib.request.urlopen(url, timeout=20) as response:
            return json.load(response)

    payload = retry_call(request, attempts=3)
    hourly = payload["hourly"]
    wanted = set(slots)
    result: dict[datetime, dict[str, float]] = {}
    for index, value in enumerate(hourly["time"]):
        timestamp = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
        if timestamp not in wanted:
            continue
        values = [hourly[name][index] for name in OPEN_METEO_FIELDS]
        if any(item is None for item in values):
            continue
        result[timestamp] = dict(zip(WEATHER_FIELDS, map(float, values), strict=True))
    return result


def build_inputs(
    origin: datetime,
    grid: dict[str, Any],
    aq_rows: dict[str, list[dict[str, Any]]],
    weather_rows: dict[str, dict[datetime, dict[str, float]]],
) -> tuple[list[str], list[list[list[float]]], list[dict[str, str]]]:
    from run_static_stgnn import row_features

    slots = hourly_slots(origin)
    points = sorted(grid["points"], key=lambda point: point["id"])
    nodes = [point["id"] for point in points]
    features: list[list[list[float]]] = []
    provenance: list[dict[str, str]] = []
    for slot in slots:
        graph: list[list[float]] = []
        for point in points:
            node = point["id"]
            aq = latest_causal(aq_rows.get(node, []), slot, MAX_AQ_AGE)
            weather = weather_rows.get(node, {}).get(slot)
            if aq is None or weather is None:
                raise RuntimeError(f"incomplete causal input for {node} at {slot.isoformat()}")
            temporal = {
                "hour_sin": math.sin(2 * math.pi * slot.hour / 24),
                "hour_cos": math.cos(2 * math.pi * slot.hour / 24),
                "day_sin": math.sin(2 * math.pi * slot.weekday() / 7),
                "day_cos": math.cos(2 * math.pi * slot.weekday() / 7),
                "latitude": point["lat"],
                "longitude": point["lon"],
            }
            graph.append(row_features({"pm2_5": aq["pm2_5"], **temporal}, weather))
            provenance.append(
                {
                    "grid_point_code": node,
                    "slot": slot.isoformat(),
                    "aq_source_observed_at": aq["observed_at"].isoformat(),
                    "weather_source_observed_at": slot.isoformat(),
                }
            )
        features.append(graph)
    return nodes, features, provenance


def verify_model_artifacts(model_root: Path, manifest: dict[str, Any]) -> None:
    for item in manifest["models"].values():
        directory = model_root / item["experiment_id"]
        for filename, expected in item["checksums_sha256"].items():
            if sha256(directory / filename) != expected:
                raise RuntimeError(f"model artifact checksum mismatch: {directory.name}/{filename}")


def infer_dynamic(
    model_dir: Path,
    nodes: list[str],
    grid: dict[str, Any],
    features: list[list[list[float]]],
) -> list[float]:
    import numpy as np
    import torch
    from run_dynamic_stgnn import DynamicSTGNN, base_edge_mask, dynamic_adjacency
    from run_static_stgnn import build_adjacency

    scaler = load_json(model_dir / "scaler.json")
    coordinates = {point["id"]: (point["lat"], point["lon"]) for point in grid["points"]}
    _, edges = build_adjacency(nodes, coordinates)
    adjacency = dynamic_adjacency(features, nodes, coordinates, base_edge_mask(nodes, edges))
    values = np.asarray([features], dtype=np.float32)
    values = (values - np.asarray(scaler["feature_mean"])) / np.asarray(scaler["feature_std"])
    model = DynamicSTGNN(values.shape[-1])
    model.load_state_dict(torch.load(model_dir / "model.pt", map_location="cpu", weights_only=True))
    model.eval()
    with torch.no_grad():
        scaled = model(
            torch.from_numpy(values.astype(np.float32)),
            torch.from_numpy(np.asarray([adjacency], dtype=np.float32)),
        ).numpy()[0]
    deltas = scaled * float(scaler["target_std"]) + float(scaler["target_mean"])
    current = np.asarray(features[-1], dtype=np.float64)[:, 0]
    return [max(0.0, float(value)) for value in current + deltas]


def create_record(
    origin: datetime,
    grid: dict[str, Any],
    aq_rows: dict[str, list[dict[str, Any]]],
    weather_rows: dict[str, dict[datetime, dict[str, float]]],
    model_root: Path,
    model_manifest: dict[str, Any],
    selector_manifest: dict[str, Any],
) -> dict[str, Any]:
    nodes, features, provenance = build_inputs(origin, grid, aq_rows, weather_rows)
    persistence = [float(row[0]) for row in features[-1]]
    predictions: list[dict[str, Any]] = []
    for horizon in (1, 2, 3):
        item = model_manifest["models"][str(horizon)]
        dynamic = infer_dynamic(model_root / item["experiment_id"], nodes, grid, features)
        for index, node in enumerate(nodes):
            value, model, reason = select_v2(horizon, persistence[index], dynamic[index])
            predictions.append(
                {
                    "grid_point_code": node,
                    "horizon_hours": horizon,
                    "forecast_origin": origin.isoformat(),
                    "target_timestamp": (origin + timedelta(hours=horizon)).isoformat(),
                    "persistence_prediction": persistence[index],
                    "dynamic_prediction": dynamic[index],
                    "hybrid_prediction": value,
                    "selected_model": model,
                    "primary_reason": reason,
                    "secondary_flags": [],
                    "explanation_vi": EXPLANATIONS_V2_VI[reason],
                }
            )
    return {
        "schema_version": "safe-selector-prospective-forecast-v1",
        "selector_id": SELECTOR_ID,
        "forecast_origin": origin.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "blinded": True,
        "model_manifest_sha256": model_manifest["manifest_sha256"],
        "selector_manifest_sha256": model_manifest["selector_manifest_sha256"],
        "input_policy": "latest AQ at or before each hourly slot, maximum age 45 minutes; Open-Meteo hourly weather",
        "input_provenance": provenance,
        "predictions": predictions,
    }


def create_degraded_record(
    origin: datetime,
    grid: dict[str, Any],
    aq_rows: dict[str, list[dict[str, Any]]],
    reason: str,
) -> dict[str, Any]:
    from safe_selector import select_forecast

    predictions: list[dict[str, Any]] = []
    provenance: list[dict[str, str]] = []
    for point in sorted(grid["points"], key=lambda value: value["id"]):
        node = point["id"]
        aq = latest_causal(aq_rows.get(node, []), origin, MAX_AQ_AGE)
        current = None if aq is None else aq["pm2_5"]
        if aq is not None:
            provenance.append(
                {
                    "grid_point_code": node,
                    "slot": origin.isoformat(),
                    "aq_source_observed_at": aq["observed_at"].isoformat(),
                }
            )
        for horizon in (1, 2, 3):
            decision = select_forecast(
                horizon_hours=horizon,
                origin_timestamp=origin,
                origin_observed_at=origin if aq is not None else None,
                origin_pm25=current,
                persistence_prediction=current,
                dynamic_prediction=None,
                dynamic_available=False,
                selector_manifest_valid=True,
                correction_q95=0.0,
                provenance={"grid_point_code": node, "degraded_reason": reason},
            )
            predictions.append(
                {
                    "grid_point_code": node,
                    "horizon_hours": horizon,
                    "forecast_origin": origin.isoformat(),
                    "target_timestamp": (origin + timedelta(hours=horizon)).isoformat(),
                    "persistence_prediction": current,
                    "dynamic_prediction": None,
                    "hybrid_prediction": decision["prediction"],
                    "selected_model": decision["selected_model"],
                    "primary_reason": decision["primary_reason"],
                    "secondary_flags": decision["secondary_flags"],
                    "explanation_vi": decision["explanation_vi"],
                }
            )
    return {
        "schema_version": "safe-selector-prospective-forecast-v1",
        "forecast_origin": origin.isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "blinded": True,
        "selector_id": SELECTOR_ID,
        "run_status": "degraded",
        "degraded_reason": reason,
        "input_provenance": provenance,
        "predictions": predictions,
    }


def database_connection() -> Any:
    import psycopg

    required = ("DB_HOST", "DB_USER", "DB_PASS", "DB_NAME")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"missing database environment: {', '.join(missing)}")
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASS"],
        dbname=os.environ["DB_NAME"],
    )


def forecast_path(output_dir: Path, origin: datetime) -> Path:
    return output_dir / f"{origin.strftime('%Y%m%dT%H0000Z')}.json"


def atomic_health(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def run_origin(
    origin: datetime,
    output_dir: Path,
    grid_path: Path,
    model_root: Path,
    model_manifest_path: Path,
    selector_manifest_path: Path,
    now: datetime | None = None,
) -> Path:
    destination = forecast_path(output_dir, origin)
    if destination.exists():
        return destination
    grid = load_json(grid_path)
    if grid.get("version") != "hcmc-grid-v1" or len(grid.get("points", [])) != 25:
        raise RuntimeError("prospective runner requires hcmc-grid-v1 with 25 points")
    model_manifest = load_json(model_manifest_path)
    model_manifest["manifest_sha256"] = sha256(model_manifest_path)
    selector_manifest = load_json(selector_manifest_path)
    if sha256(selector_manifest_path) != model_manifest["selector_manifest_sha256"]:
        raise RuntimeError("selector manifest checksum mismatch")
    verify_model_artifacts(model_root, model_manifest)
    slots = hourly_slots(origin)
    nodes = sorted(point["id"] for point in grid["points"])
    with database_connection() as connection:
        aq_rows = fetch_aq(connection, nodes, slots)
    try:
        weather_rows = {
            point["id"]: fetch_open_meteo(point, slots)
            for point in sorted(grid["points"], key=lambda value: value["id"])
        }
        record = create_record(
            origin, grid, aq_rows, weather_rows, model_root, model_manifest, selector_manifest
        )
        record["run_status"] = "ok"
    except (OSError, RuntimeError, KeyError, ValueError) as error:
        if not should_finalize_degraded(origin, now or datetime.now(timezone.utc)):
            raise RetryableForecastError(str(error)) from error
        record = create_degraded_record(origin, grid, aq_rows, str(error))
    immutable_write(destination, record)
    return destination


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("/forecasts/origins-v2"))
    parser.add_argument("--grid-path", type=Path, default=Path("/app/config/research-grid.json"))
    parser.add_argument("--model-root", type=Path, default=Path("/experiments"))
    parser.add_argument(
        "--model-manifest", type=Path, default=Path("/experiments/safe-selector-v1/model-manifest.json")
    )
    parser.add_argument(
        "--selector-manifest", type=Path, default=Path("/experiments/safe-selector-v1/selector-manifest.json")
    )
    parser.add_argument("--once", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    health_path = args.output_dir.parent / "health.json"
    attempts_by_origin: dict[str, int] = defaultdict(int)
    while True:
        now = datetime.now(timezone.utc)
        origin = prospective_origin(now)
        if origin is not None:
            run_id = origin.isoformat()
            path = forecast_path(args.output_dir, origin)
            if path.exists():
                run_status = load_json(path).get("run_status", "ok")
                atomic_health(
                    health_path,
                    {"status": run_status, "checked_at": now.isoformat(), "latest_origin": run_id, "artifact": path.name, "attempts": attempts_by_origin[run_id]},
                )
            else:
                attempts_by_origin[run_id] += 1
                try:
                    path = run_origin(
                        origin,
                        args.output_dir,
                        args.grid_path,
                        args.model_root,
                        args.model_manifest,
                        args.selector_manifest,
                        now=now,
                    )
                    run_status = load_json(path).get("run_status", "ok")
                    atomic_health(
                        health_path,
                        {"status": run_status, "checked_at": now.isoformat(), "latest_origin": run_id, "artifact": path.name, "attempts": attempts_by_origin[run_id]},
                    )
                    emit(
                        "prospective_forecast_written",
                        level="warn" if run_status == "degraded" else "info",
                        run_id=run_id,
                        status=run_status,
                        artifact=path.name,
                        attempts=attempts_by_origin[run_id],
                    )
                except RetryableForecastError as error:
                    atomic_health(
                        health_path,
                        {"status": "retrying", "checked_at": now.isoformat(), "origin": run_id, "attempts": attempts_by_origin[run_id], "deadline": (origin + DEGRADED_DEADLINE).isoformat(), "error_type": type(error.__cause__).__name__},
                    )
                    emit(
                        "prospective_forecast_retrying",
                        level="warn",
                        run_id=run_id,
                        attempts=attempts_by_origin[run_id],
                        error_type=type(error.__cause__).__name__,
                    )
                    if args.once:
                        raise
                except Exception as error:
                    atomic_health(
                        health_path,
                        {"status": "error", "checked_at": now.isoformat(), "origin": run_id, "error_type": type(error).__name__},
                    )
                    emit("prospective_forecast_failed", level="error", run_id=run_id, error_type=type(error).__name__)
                    if args.once:
                        raise
        else:
            atomic_health(
                health_path,
                {"status": "waiting", "checked_at": now.isoformat(), "future_start": FUTURE_START.isoformat(), "future_end": FUTURE_END.isoformat()},
            )
        if args.once:
            return 0
        time.sleep(60)


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as error:
        print(json.dumps({"event": "prospective_forecast_process_failed", "level": "error", "entry_point": "scheduler", "error_type": type(error).__name__}), file=sys.stderr)
        raise
