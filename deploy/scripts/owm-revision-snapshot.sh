#!/bin/sh
# Hourly OWM history snapshot for the revision study (research/ml/owm_revision_snapshot.py).
# Installed as /etc/cron.d/green-aqi-owm-revisions; output in /opt/green-aqi/research-data/owm-revisions.
set -eu
cd /opt/green-aqi/src/UMT.FreeFireFlies
OWM_API_KEY=$(grep -E '^OWM_API_KEY=' deploy/.env | cut -d= -f2- | tr -d '"')
export OWM_API_KEY
exec docker run --rm -e OWM_API_KEY --entrypoint python \
  -v "$PWD/research/ml:/app:ro" \
  -v "$PWD/config/research-grid.json:/grid.json:ro" \
  -v /opt/green-aqi/research-data/owm-revisions:/out \
  -w /app green-aqi-research-prospective-forecast:latest \
  /app/owm_revision_snapshot.py --output-dir /out
