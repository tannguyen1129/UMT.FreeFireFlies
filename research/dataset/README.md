# Deterministic Dataset Builder

Build `green-aqi-v1` from exact hourly observations in PostgreSQL:

```bash
GIT_COMMIT=$(git rev-parse HEAD)
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm dataset-builder \
  --dataset-id green-aqi-v1 \
  --grid-version hcmc-grid-v1 \
  --start-time 2026-08-17T00:00:00Z \
  --end-time 2026-09-16T00:00:00Z \
  --aq-source openweathermap \
  --weather-source open-meteo \
  --git-commit "$GIT_COMMIT"
```

The end bound is exclusive. Output ordering, schemas, Parquet settings and JSON
serialization are fixed. If the dataset directory exists, the builder compares all
five files and succeeds only when they are byte-identical; it refuses to mutate an
existing snapshot.

The generation timestamp is the latest `ingested_at` among selected source rows,
not wall-clock time. This makes metadata reproducible for an unchanged source
snapshot. Missing AQ/weather rows remain null and receive `is_missing=true`; no
interpolation is performed.
