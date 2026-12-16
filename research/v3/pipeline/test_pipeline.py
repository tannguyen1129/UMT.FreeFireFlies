"""Synthetic contract tests only. No experimental outcomes generated."""

import ast
import json
import sqlite3
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from .archive import HERE, audit_cutoff, describe, verify
from .collect import COLUMNS, capture
from .events import AQ, FIELDS, WEATHER, append, connect, sha, stamp
from .export import export
from .features import HOUR, Missing, asof, build

O = datetime(2020, 1, 1, tzinfo=UTC)
SEC = timedelta(seconds=1)
GRID = {"points": [{"id": "g", "lat": 10, "lon": 106}]}
SOURCES = {"aq_source": "openweathermap", "weather_source": "open-meteo"}


class Contract(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.db"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)

    def add(self, slot=O, weather=False, **kw):
        t = min(O, slot)
        args = {
            "grid_id": "g",
            "source": "open-meteo" if weather else "openweathermap",
            "data_vintage": "weather_forecast" if weather else "F",
            "source_valid_at": slot,
            "source_issued_at": t if weather else None,
            "fetched_at": t,
            "ingested_at": t,
            "units": WEATHER if weather else AQ,
            "measurements": dict.fromkeys(WEATHER if weather else AQ, 1.0),
            "raw_payload_hash": sha(b"test"),
        }
        return append(self.db, **(args | kw))

    def read(self, weather=False, slot=O):
        return asof(
            self.db,
            "g",
            "open-meteo" if weather else "openweathermap",
            slot,
            O,
            weather,
        )

    def fill(self):
        for i in range(-23, 4):
            if i <= 0:
                self.add(O + i * HOUR)
            self.add(O + i * HOUR, True)
        self.db.commit()

    def test_retry_and_conflict(self):
        self.assertEqual(self.add(), self.add())
        with self.assertRaises(sqlite3.IntegrityError):
            self.add(measurements={"pm2_5": 2})
        for sql in ('UPDATE events SET grid_id="b"', "DELETE FROM events"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql)

    def test_vintages(self):
        self.add(data_vintage="R")
        with self.assertRaises(Missing):
            self.read()
        self.add(measurements={"pm2_5": 0})
        self.assertEqual(self.read()[0]["pm2_5"], 0)
        self.assertEqual(describe(self.db)["events"]["rows"], 2)

    def test_timestamp_order(self):
        for attrs in [
            {"fetched_at": O - SEC},
            {"ingested_at": O - SEC},
            {"source_issued_at": O + SEC},
            {"fetched_at": O.replace(tzinfo=None)},
        ]:
            with self.assertRaises(ValueError):
                self.add(**attrs)
        self.assertEqual(stamp(O), stamp("2020-01-01T07:00:00+07:00"))

    def test_invalid(self):
        for value in (None, True, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                self.add(measurements={"pm2_5": value})
        with self.assertRaises(ValueError):
            self.add(units={"pm2_5": "mg/m³"})
        with self.assertRaises(ValueError):
            self.add(weather=True, measurements={"temperature": 2})

    def test_freshness(self):
        self.add(O - timedelta(minutes=45) - SEC)
        with self.assertRaises(Missing):
            self.read()
        self.add(O - timedelta(minutes=45))
        self.read()
        self.add(O + HOUR, True, source_issued_at=O - 25 * HOUR)
        with self.assertRaises(Missing):
            self.read(True, O + HOUR)

    def test_unavailable(self):
        self.add(ingested_at=O + SEC)
        self.add(O - SEC, ingested_at=None)
        self.add(O - 2 * SEC, quality_flags=["bad"])
        with self.assertRaises(Missing):
            self.read()
        with self.assertRaises(ValueError):
            self.read(slot=O + SEC)

    def test_forecast(self):
        for attrs in [
            {"source_issued_at": None},
            {"ingested_at": O + SEC},
            {
                "source_issued_at": O + SEC,
                "fetched_at": O + SEC,
                "ingested_at": O + SEC,
            },
        ]:
            self.add(O + HOUR, True, **attrs)
            with self.assertRaises(Missing):
                self.read(True, O + HOUR)
        key = self.add(O + HOUR, True, source_issued_at=O - SEC)
        self.assertEqual(self.read(True, O + HOUR)[1]["id"], key)

    def test_schema(self):
        tree = ast.parse((HERE.parent / "ml/run_static_stgnn.py").read_text())
        constants = {
            x.targets[0].id: ast.literal_eval(x.value)
            for x in tree.body
            if isinstance(x, ast.Assign)
            and isinstance(x.targets[0], ast.Name)
            and x.targets[0].id in ("WEATHER_FEATURES", "TEMPORAL_FEATURES")
        }
        self.assertEqual(
            FIELDS,
            [
                "pm2_5",
                *constants["WEATHER_FEATURES"],
                *constants["TEMPORAL_FEATURES"],
                "latitude",
                "longitude",
            ],
        )
        for options in [
            {"schema": FIELDS[::-1]},
            {"cutoff": O + SEC},
            {"horizons": (1, 1)},
        ]:
            with self.assertRaises(ValueError):
                build(self.db, GRID, O, **SOURCES, **options)

    def test_missing_and_replay(self):
        out = self.path.with_suffix(".json")
        with self.assertRaises(Missing):
            export(self.path, GRID, O, out)
        self.assertFalse(out.exists())
        self.fill()
        a = build(self.db, GRID, O, **SOURCES)
        self.assertEqual(len(a["history"]), 24)
        self.assertEqual(len(a["provenance"]), 27)
        self.add(O, ingested_at=O + SEC, fetched_at=O + SEC, measurements={"pm2_5": 99})
        self.db.commit()
        export(self.path, GRID, O, out)
        self.assertEqual(a, json.loads(out.read_text())["features"])
        with self.assertRaises(FileExistsError):
            export(self.path, GRID, O, out)

    def test_manifest(self):
        self.add()
        m = describe(self.db)
        verify(self.db, m)
        self.add(O - HOUR)
        with self.assertRaises(ValueError):
            verify(self.db, m)
        with self.assertRaises(ValueError):
            verify(self.db, describe(self.db) | {"fields": []})

    def test_raw(self):
        raw = json.dumps(
            {"list": [{"dt": int(O.timestamp()), "components": {"pm2_5": 10}}]}
        ).encode()
        opts = {"grid_id": "g", "kind": "F", "fetched_at": O}
        ids = capture(self.db, raw, **opts)
        self.assertEqual(ids, capture(self.db, raw, **opts))
        self.assertEqual(
            self.db.execute("select body from payloads").fetchone()[0], raw
        )
        with self.assertRaises(Missing):
            self.read()

    def test_weather_batch(self):
        body = {
            "timezone": "GMT",
            "utc_offset_seconds": 0,
            "hourly_units": dict(zip(COLUMNS, WEATHER.values())),
            "hourly": {k: [1, 2] for k in COLUMNS},
        }
        body["hourly"]["time"] = ["2020-01-01T00:00", "2020-01-01T01:00"]
        opts = {"grid_id": "g", "kind": "weather_forecast", "fetched_at": O}
        body["hourly"]["rain"][1] = -1
        with self.assertRaises(ValueError):
            capture(self.db, json.dumps(body).encode(), **opts)
        self.assertEqual(describe(self.db)["events"]["rows"], 0)
        body["hourly"]["rain"][1] = 1
        capture(self.db, json.dumps(body).encode(), **opts)
        self.assertEqual(describe(self.db)["eligible"], 0)

    def test_audit(self):
        self.assertEqual(
            audit_cutoff(),
            {
                "after_origin": 275,
                "origins": 150,
                "exact_positions": 118,
                "exact_keys": 5,
                "exact_late": 3,
            },
        )

    def test_cutoff_positions(self):
        # Use fixture values only to isolate the effect of measured ingestion delays.
        import csv

        from .events import utc

        with (HERE / "late.csv").open() as stream:
            for record in csv.DictReader(stream):
                valid = utc(record["valid"])
                origin = utc(record["origin"])
                grid = record["grid"]
                self.add(
                    valid,
                    grid_id=grid,
                    fetched_at=valid,
                    ingested_at=record["snapshot_ingested"],
                )
                with self.assertRaises(Missing):
                    asof(self.db, grid, "openweathermap", origin, origin)

    def test_revisions_do_not_replace_current(self):
        def raw(n):
            return json.dumps(
                {"list": [{"dt": int(O.timestamp()), "components": {"pm2_5": n}}]}
            ).encode()

        capture(self.db, raw(3), kind="F", grid_id="g", fetched_at=O)
        capture(self.db, raw(4), kind="R", grid_id="g", fetched_at=O + SEC)
        capture(self.db, raw(5), kind="R", grid_id="g", fetched_at=O + 2 * SEC)
        self.assertEqual(describe(self.db)["events"]["rows"], 3)
        self.assertEqual(
            asof(self.db, "g", "openweathermap", O, datetime.now(UTC))[0]["pm2_5"], 3
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("delete from payloads")

    def test_exact_hours_without_retrieval(self):
        import csv

        with (HERE / "exact.csv").open() as stream:
            for r in csv.DictReader(stream):
                self.add(
                    datetime.fromisoformat(r["slot_valid"]),
                    grid_id=r["grid"],
                    ingested_at=r["ingested_snapshot"],
                    fetched_at=None,
                )
                with self.assertRaises(Missing):
                    asof(
                        self.db,
                        r["grid"],
                        "openweathermap",
                        r["slot_valid"],
                        r["origin"],
                    )
        self.assertEqual(describe(self.db)["events"]["rows"], 5)

    def test_complete_capture_to_export(self):
        # Fixture clocks represent receipt of batches one hour before each slot.
        from unittest.mock import patch

        from . import collect

        with patch.object(collect, "datetime", wraps=datetime) as clock:
            for offset in range(-23, 4):
                slot = O + offset * HOUR
                issued = min(slot - HOUR, O - SEC)
                clock.now.return_value = issued
                body = {
                    "timezone": "UTC",
                    "utc_offset_seconds": 0,
                    "hourly_units": dict(zip(COLUMNS, WEATHER.values(), strict=True)),
                    "hourly": {"time": [slot.isoformat()], **{k: [2] for k in COLUMNS}},
                }
                capture(
                    self.db,
                    json.dumps(body).encode(),
                    grid_id="g",
                    kind="weather_forecast",
                    fetched_at=issued,
                    source_issued_at=issued,
                )
                if offset <= 0:
                    valid = slot - SEC
                    clock.now.return_value = slot
                    raw = json.dumps(
                        {
                            "list": [
                                {
                                    "dt": int(valid.timestamp()),
                                    "components": {"pm2_5": 3},
                                }
                            ]
                        }
                    ).encode()
                    capture(self.db, raw, grid_id="g", kind="F", fetched_at=valid)
        result = build(self.db, GRID, O, **SOURCES)
        self.assertEqual(result["history"][-1][0][:8], [3] + [2] * 7)
        self.assertEqual(result["future_weather"]["3"], [[2] * 7])
        self.assertEqual(describe(self.db)["eligible"], 51)

    def test_shadow_coverage(self):
        from .coverage import coverage

        self.fill()
        result = coverage(self.db, GRID, O, O + 2 * HOUR)
        self.assertEqual(result["all_grid_ready"], 1)
        self.assertEqual(result["complete_by_source"], {"aq": 1, "weather": 1})
        self.assertEqual(result["grid_origins"], 2)
        with self.assertRaises(ValueError):
            coverage(self.db, GRID, O, O)

    def test_collector_cycles(self):
        from .cycles import summarize

        def cycle(t, n=25):
            return "log " + json.dumps(
                {
                    "event": "collection_completed",
                    "timestamp": stamp(t),
                    "source": "air_quality",
                    "successful_grid_points": n,
                    "failed_grid_points": 25 - n,
                }
            )

        rows = [cycle(O - HOUR / 4), cycle(O)]
        status = summarize(rows, O)["observations"]
        self.assertTrue(status["air_quality"]["recent_two_complete"])
        self.assertFalse(status["weather"]["recent_two_complete"])
        for lines, now in [
            (rows, O + HOUR),
            (rows[:1] * 2, O),
            (rows + [cycle(O + HOUR / 4, 24)], O + HOUR / 4),
        ]:
            self.assertFalse(
                summarize(lines, now)["observations"]["air_quality"][
                    "recent_two_complete"
                ]
            )

    def test_weather_probe_eligibility(self):
        from .weather_probe import record

        body = {
            "timezone": "UTC",
            "utc_offset_seconds": 0,
            "latitude": 10,
            "longitude": 106,
            "hourly_units": dict(zip(COLUMNS, WEATHER.values(), strict=True)),
            "hourly": {
                "time": [O.isoformat(), (O + HOUR).isoformat()],
                **{k: [1, 2] for k in COLUMNS},
            },
        }
        result = record(self.db, json.dumps([body]).encode(), GRID["points"], O)
        self.assertEqual(result["future_rows"], 1)
        self.assertEqual(
            result, record(self.db, json.dumps([body]).encode(), GRID["points"], O)
        )
        self.assertEqual(describe(self.db)["events"]["rows"], 1)
        self.assertEqual(describe(self.db)["eligible"], 0)
        body["latitude"] = 0
        with self.assertRaises(ValueError):
            record(self.db, json.dumps([body]).encode(), GRID["points"], O)

    def test_vm2_evidence(self):
        from .cycles import health_report

        health = {
            "checkedAt": stamp(O),
            "status": "ok",
            "grids": 25,
            "weatherInterval": 10,
            "aqInterval": 10,
            "aqMissing": 0,
            "weatherMissing": 0,
            "aqStale": 0,
            "weatherStale": 0,
        }
        rows = [
            json.dumps(
                {
                    "event": "collection_completed",
                    "timestamp": stamp(O - i * HOUR / 6),
                    "source": source,
                    "successful_grid_points": 25,
                    "failed_grid_points": 0,
                }
            )
            for source in ("weather", "air_quality")
            for i in (1, 0)
        ]
        lines = [json.dumps(health), "{}", *rows]
        self.assertTrue(health_report(iter(lines))["observation_check_passed"])
        self.assertFalse(health_report(iter(lines[:-1]))["observation_check_passed"])

    def test_vm2_pg_fractional_timestamps(self):
        for text in ["2026-12-16T17:20:27.07101+00:00", "2026-12-16T17:20:27.071010Z"]:
            self.assertEqual(stamp(text), "2026-12-16T17:20:27.071010+00:00")

    def test_icon_metadata(self):
        from .shadow import run_times

        meta = {
            "last_run_initialisation_time": int(O.timestamp()),
            "last_run_availability_time": int((O + 4 * HOUR).timestamp()),
        }
        self.assertEqual(run_times(meta, O + 5 * HOUR), (O, O + 4 * HOUR))
        for now in [O + 3 * HOUR, O + 25 * HOUR]:
            with self.assertRaises(ValueError):
                run_times(meta, now)
        with self.assertRaises(ValueError):
            run_times(
                meta | {"last_run_availability_time": int((O - SEC).timestamp())},
                O + HOUR,
            )

    def test_icon_capture(self):
        from io import BytesIO
        from unittest.mock import patch

        from .shadow import weather

        meta = {
            "last_run_initialisation_time": int(O.timestamp()),
            "last_run_availability_time": int((O + 4 * HOUR).timestamp()),
        }
        body = {
            "latitude": 10,
            "longitude": 106,
            "timezone": "GMT",
            "utc_offset_seconds": 0,
            "hourly_units": dict(zip(COLUMNS, WEATHER.values(), strict=True)),
            "hourly": {
                "time": [(O + i * HOUR).isoformat() for i in range(32)],
                **{k: [1] * 32 for k in COLUMNS},
            },
        }
        responses = [BytesIO(json.dumps(v).encode()) for v in (meta, [body], meta)]
        with (
            patch("pipeline.shadow.clock", return_value=O + 5 * HOUR),
            patch("pipeline.shadow.urlopen", side_effect=responses) as http,
        ):
            self.assertEqual(weather(self.db, GRID["points"])["rows"], 24)
            self.assertIn("already_archived", weather(self.db, GRID["points"]))
            self.assertEqual(http.call_count, 3)
        with self.assertRaises(Missing):
            asof(self.db, "g", "open-meteo", O + 6 * HOUR, O + 5 * HOUR - SEC, True)
        _, r = asof(self.db, "g", "open-meteo", O + 6 * HOUR, O + 5 * HOUR, True)
        self.assertEqual(r["source_issued_at"], stamp(O + 4 * HOUR))

    def test_air_collector_snapshot(self):
        from unittest.mock import patch

        from .shadow import air

        item = {
            "grid_id": "g",
            "valid": stamp(O),
            "db_ingested": stamp(O + SEC),
            "value": 3,
            "payload": {"list": [{"dt": O.timestamp(), "components": {"pm2_5": 3}}]},
        }
        with (
            patch("pipeline.shadow.clock", return_value=O + 2 * SEC),
            patch(
                "pipeline.shadow.subprocess.check_output",
                return_value=json.dumps([item]).encode(),
            ),
        ):
            self.assertEqual(air(self.db, GRID["points"])["rows"], 1)
        with self.assertRaises(Missing):
            self.read()
        with (
            patch("pipeline.shadow.clock", return_value=O + 2 * SEC),
            patch(
                "pipeline.shadow.subprocess.check_output",
                return_value=json.dumps([item | {"value": 5}]).encode(),
            ),
            self.assertRaises(ValueError),
        ):
            air(self.db, GRID["points"])

    def test_first_complete_shadow_replays(self):
        from io import BytesIO
        from unittest.mock import patch

        from .shadow import air, status, weather
        from .verify_shadow import check

        grid = {"points": [{"id": str(i), "lat": 10, "lon": 106} for i in range(25)]}
        for delta in (-30, -24, -18, -12, -6):
            init = O + delta * HOUR
            issued = init + 4 * HOUR
            meta = {
                "last_run_initialisation_time": int(init.timestamp()),
                "last_run_availability_time": int(issued.timestamp()),
            }
            body = {
                "latitude": 10,
                "longitude": 106,
                "timezone": "GMT",
                "utc_offset_seconds": 0,
                "hourly_units": dict(zip(COLUMNS, WEATHER.values(), strict=True)),
                "hourly": {
                    "time": [(init + i * HOUR).isoformat() for i in range(32)],
                    **{k: [1] * 32 for k in COLUMNS},
                },
            }
            responses = [BytesIO(json.dumps(v).encode()) for v in (meta, [body] * 25)]
            with (
                patch("pipeline.shadow.clock", return_value=init + 5 * HOUR),
                patch("pipeline.shadow.urlopen", side_effect=responses),
            ):
                weather(self.db, grid["points"])
        for delta in range(-23, 1):
            t = O + delta * HOUR - 3 * SEC
            rows = [
                {
                    "grid_id": p["id"],
                    "valid": stamp(t),
                    "db_ingested": stamp(t + SEC),
                    "value": 3,
                    "payload": {
                        "list": [{"dt": t.timestamp(), "components": {"pm2_5": 3}}]
                    },
                }
                for p in grid["points"]
            ]
            with (
                patch("pipeline.shadow.clock", return_value=t + 2 * SEC),
                patch(
                    "pipeline.shadow.subprocess.check_output",
                    return_value=json.dumps(rows).encode(),
                ),
            ):
                aq = air(self.db, grid["points"])
        log = {
            "started": stamp(O),
            "errors": [],
            "coverage": status(self.db, grid, O),
            "aq": aq,
        }
        self.db.execute(
            "CREATE TABLE checkpoints(started TEXT PRIMARY KEY,report TEXT NOT NULL)"
        )
        self.db.execute(
            "INSERT INTO checkpoints VALUES(?,?)", (stamp(O), json.dumps(log))
        )
        self.db.commit()
        with patch("builtins.print"):
            check(self.path, grid)
        self.assertTrue(self.path.with_name("first-complete.sqlite").exists())
        self.assertTrue(
            json.loads(self.path.with_name("readiness.json").read_text())[
                "window_verified"
            ]
        )
