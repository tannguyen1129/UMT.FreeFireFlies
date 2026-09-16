#!/usr/bin/env python3
"""Build deterministic OpenStreetMap road-context features for the research grid."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_ENDPOINT = "https://overpass-api.de/api/interpreter"
MAJOR_ROADS = {"motorway", "trunk", "primary", "secondary"}
RADII = (250, 500, 1000)
EARTH_RADIUS_M = 6_371_008.8


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grid", default="config/research-grid.json")
    parser.add_argument(
        "--output", default="experiments/traffic-preflight/road-context.json"
    )
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--radius", type=int, default=2000)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--retries", type=int, default=3)
    return parser.parse_args()


def overpass_query(points: list[dict[str, Any]], radius: int) -> str:
    clauses: list[str] = []
    for point in points:
        at = f"around:{radius},{point['lat']},{point['lon']}"
        clauses.append(f'way({at})["highway"];')
        clauses.append(f'node({at})["highway"="traffic_signals"];')
    return "[out:json][timeout:150];(" + "".join(clauses) + ");out body geom;"


def fetch_overpass(
    endpoint: str, query: str, timeout: int, retries: int
) -> dict[str, Any]:
    payload = urllib.parse.urlencode({"data": query}).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Green-AQI-Research/1.0 (road-context preflight)",
        },
    )
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except Exception as error:  # network and HTTP failures are retriable here
            last_error = error
            if attempt + 1 < retries:
                time.sleep(2**attempt)
    raise RuntimeError(f"Overpass request failed after {retries} attempts: {last_error}")


def local_xy(lat: float, lon: float, origin_lat: float, origin_lon: float) -> tuple[float, float]:
    lat0 = math.radians(origin_lat)
    x = math.radians(lon - origin_lon) * EARTH_RADIUS_M * math.cos(lat0)
    y = math.radians(lat - origin_lat) * EARTH_RADIUS_M
    return x, y


def clipped_segment_length(
    first: tuple[float, float], second: tuple[float, float], radius: float
) -> float:
    """Return the portion of a segment inside a circle centered at the origin."""
    x1, y1 = first
    x2, y2 = second
    dx, dy = x2 - x1, y2 - y1
    segment_length = math.hypot(dx, dy)
    if segment_length == 0:
        return 0.0
    a = dx * dx + dy * dy
    b = 2 * (x1 * dx + y1 * dy)
    c = x1 * x1 + y1 * y1 - radius * radius
    roots: list[float] = []
    discriminant = b * b - 4 * a * c
    if discriminant >= 0:
        root = math.sqrt(discriminant)
        roots.extend(((-b - root) / (2 * a), (-b + root) / (2 * a)))
    cuts = sorted({0.0, 1.0, *(max(0.0, min(1.0, value)) for value in roots)})
    inside = 0.0
    for start, end in zip(cuts, cuts[1:]):
        midpoint = (start + end) / 2
        mx, my = x1 + midpoint * dx, y1 + midpoint * dy
        if mx * mx + my * my <= radius * radius:
            inside += (end - start) * segment_length
    return inside


def point_segment_distance(
    point: tuple[float, float], first: tuple[float, float], second: tuple[float, float]
) -> float:
    px, py = point
    x1, y1 = first
    x2, y2 = second
    dx, dy = x2 - x1, y2 - y1
    denominator = dx * dx + dy * dy
    if denominator == 0:
        return math.hypot(px - x1, py - y1)
    factor = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / denominator))
    return math.hypot(px - (x1 + factor * dx), py - (y1 + factor * dy))


def numeric_lanes(value: Any) -> float | None:
    if value is None:
        return None
    try:
        numbers = [float(item.strip()) for item in str(value).split(";")]
        return max(numbers) if numbers else None
    except ValueError:
        return None


def feature_for_point(
    point: dict[str, Any],
    ways: list[dict[str, Any]],
    signals: list[dict[str, Any]],
    query_radius: int,
) -> dict[str, Any]:
    segments: list[dict[str, Any]] = []
    node_usage: Counter[int] = Counter()
    way_ids: set[int] = set()
    for way in ways:
        geometry = way.get("geometry") or []
        nodes = way.get("nodes") or []
        if len(geometry) < 2:
            continue
        local = [local_xy(item["lat"], item["lon"], point["lat"], point["lon"]) for item in geometry]
        lane_count = numeric_lanes((way.get("tags") or {}).get("lanes"))
        road_class = (way.get("tags") or {}).get("highway", "unknown")
        touched = False
        for index, (first, second) in enumerate(zip(local, local[1:])):
            length_query = clipped_segment_length(first, second, query_radius)
            if length_query <= 0:
                continue
            inside_one_km = clipped_segment_length(first, second, 1000) > 0
            touched = touched or inside_one_km
            segments.append(
                {
                    "first": first,
                    "second": second,
                    "roadClass": road_class,
                    "lanes": lane_count,
                }
            )
            if inside_one_km and index < len(nodes) - 1:
                node_usage[nodes[index]] += 1
                node_usage[nodes[index + 1]] += 1
        if touched:
            way_ids.add(way["id"])

    result: dict[str, Any] = {
        "gridPoint": point["id"],
        "latitude": point["lat"],
        "longitude": point["lon"],
        "roadWayCountWithin1km": len(way_ids),
        "trafficSignalCountWithin1km": sum(
            math.hypot(*local_xy(signal["lat"], signal["lon"], point["lat"], point["lon"]))
            <= 1000
            for signal in signals
        ),
        "intersectionNodeCountWithin1km": sum(value >= 3 for value in node_usage.values()),
    }

    nearest_road = math.inf
    nearest_major = math.inf
    for segment in segments:
        distance = point_segment_distance((0.0, 0.0), segment["first"], segment["second"])
        nearest_road = min(nearest_road, distance)
        if segment["roadClass"] in MAJOR_ROADS:
            nearest_major = min(nearest_major, distance)
    for radius in RADII:
        total = major = lane_metres = tagged_metres = orientation_sin = orientation_cos = 0.0
        classes: Counter[str] = Counter()
        for segment in segments:
            length = clipped_segment_length(segment["first"], segment["second"], radius)
            if length <= 0:
                continue
            total += length
            classes[segment["roadClass"]] += round(length)
            if segment["roadClass"] in MAJOR_ROADS:
                major += length
            if segment["lanes"] is not None:
                tagged_metres += length
                lane_metres += length * segment["lanes"]
            dx = segment["second"][0] - segment["first"][0]
            dy = segment["second"][1] - segment["first"][1]
            angle = math.atan2(dy, dx)
            orientation_sin += length * math.sin(2 * angle)
            orientation_cos += length * math.cos(2 * angle)
        suffix = f"{radius}m"
        area_km2 = math.pi * (radius / 1000) ** 2
        result[f"roadLengthKm{suffix}"] = round(total / 1000, 6)
        result[f"roadDensityKmPerKm2{suffix}"] = round(total / 1000 / area_km2, 6)
        result[f"majorRoadLengthKm{suffix}"] = round(major / 1000, 6)
        result[f"knownLaneKm{suffix}"] = round(lane_metres / 1000, 6)
        result[f"laneTagCoverage{suffix}"] = round(tagged_metres / total, 6) if total else 0.0
        result[f"orientationSin2{suffix}"] = round(orientation_sin / total, 6) if total else 0.0
        result[f"orientationCos2{suffix}"] = round(orientation_cos / total, 6) if total else 0.0
        result[f"roadClassLengthM{suffix}"] = dict(sorted(classes.items()))
    result["distanceToNearestRoadM"] = round(nearest_road, 3) if math.isfinite(nearest_road) else None
    result["distanceToMajorRoadM"] = round(nearest_major, 3) if math.isfinite(nearest_major) else None
    return result


def main() -> None:
    args = parse_args()
    if args.radius < max(RADII):
        raise SystemExit(f"--radius must be at least {max(RADII)}")
    grid_path = Path(args.grid)
    grid_bytes = grid_path.read_bytes()
    grid = json.loads(grid_bytes)
    points = sorted(grid["points"], key=lambda item: item["id"])
    if len(points) != 25 or len({point["id"] for point in points}) != 25:
        raise RuntimeError("traffic preflight requires exactly 25 unique grid points")
    query = overpass_query(points, args.radius)
    response = fetch_overpass(args.endpoint, query, args.timeout, args.retries)
    elements = response.get("elements") or []
    ways = [item for item in elements if item.get("type") == "way"]
    signals = [item for item in elements if item.get("type") == "node"]
    features = [feature_for_point(point, ways, signals, args.radius) for point in points]
    report = {
        "auditId": "traffic-road-context-preflight-v1",
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "mode": "read-only-no-database-writes",
        "source": {
            "name": "OpenStreetMap via Overpass API",
            "endpoint": args.endpoint,
            "license": "ODbL; attribution and share-alike obligations must be preserved",
        },
        "gridVersion": grid["version"],
        "gridSha256": hashlib.sha256(grid_bytes).hexdigest(),
        "radiiMetres": list(RADII),
        "queryRadiusMetres": args.radius,
        "method": {
            "lineClipping": "road geometry clipped to circular buffers in local equirectangular coordinates",
            "lanePolicy": "knownLaneKm only uses explicit OSM lanes tags; no lane count imputation",
            "intersectionProxy": "OSM nodes referenced by at least three road ways",
        },
        "quality": {
            "gridPointsExpected": 25,
            "gridPointsProduced": len(features),
            "gridPointsWithRoadsWithin1km": sum(item["roadLengthKm1000m"] > 0 for item in features),
            "gridPointsWithMajorRoadWithin1km": sum(item["majorRoadLengthKm1000m"] > 0 for item in features),
            "minimumLaneTagCoverage1km": min(item["laneTagCoverage1000m"] for item in features),
            "medianLaneTagCoverage1km": sorted(item["laneTagCoverage1000m"] for item in features)[12],
        },
        "features": features,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "quality": report["quality"]}, indent=2))


if __name__ == "__main__":
    main()
