# Traffic extension for the main Green-AQI paper

This directory adds a secondary traffic-aware study to the main paper. It does
not modify the locked M5.3 evaluation protocol or existing immutable datasets.

## Build static road context

The builder queries OpenStreetMap through Overpass, clips road geometry to
250 m, 500 m and 1 km circular buffers around all 25 grid points, and writes a
read-only preflight artifact under the ignored `experiments/` directory.

```bash
python3 research/traffic/build_road_context.py
```

The output is:

```text
experiments/traffic-preflight/road-context.json
```

The builder does not impute missing lane counts. `knownLaneKm*` is calculated
only from explicit OSM `lanes` tags, while `laneTagCoverage*` records how much
road length had that tag. OSM attribution and ODbL obligations must be retained
for derived road-context data.

## Dynamic traffic source gate

TomTom, HERE, Google, or another provider must not be connected directly to the
training dataset. First record:

1. coverage for all 25 grid points;
2. hourly completeness and distinct spatial series;
3. stable road-segment identifiers;
4. API cost for the intended collection period;
5. explicit rights to retain observations and use them for model training.

Google route traffic is not assumed to pass the retention gate. Provider raw
payloads are never published. Only versioned derived features may enter a paper
dataset when the provider agreement permits it.

Vehicle composition remains optional. It may be included only when obtained
from authorized camera counts, official traffic counts, or another documented
measured source. Congestion must never be presented as observed vehicle type.

The pre-registered feature and evaluation policy is stored in
`traffic-extension-protocol.json`.

## T2 live collector

The Nest research collector stores TomTom Flow Segment Data in
`traffic_observations`. T2 runs every 30 minutes and has a mandatory
`TRAFFIC_PREFLIGHT_END_AT` quota fuse. Unsupported provider points are listed in
`TRAFFIC_EXCLUDED_GRID_POINTS`; they must not be silently snapped.

Run the quality report at any time with:

```bash
docker compose --env-file deploy/.env -f deploy/compose.research.yml exec -T postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  < deploy/postgres/reports/t2-traffic-quality-report.sql
```
