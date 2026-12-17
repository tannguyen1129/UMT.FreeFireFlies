#!/usr/bin/env bash
# End-to-end dry run on VM2, outside the official window. Run as ubuntu.
# Usage: dryrun-e2e.sh FIRST_ORIGIN END_EXCLUSIVE   (e.g. 2026-12-17T17:00:00Z 2026-12-18T17:00:00Z)
# 1) re-issue every committed origin and require byte-identical output (restart + point in time)
# 2) freeze targets  3) run the official evaluator. Writes only new files in the store directory.
set -euo pipefail
first="$1"
end="$2"
dir=/home/ubuntu/green-aqi-v3-forecasts
. "$dir/forecaster.env"
run() {
    docker run --rm --network none --read-only --tmpfs /tmp --user 1000:1000 \
        -v /home/ubuntu/green-aqi-v3:/shadow:ro -v "$dir:/store" \
        --entrypoint python "$FORECASTER_IMAGE" -B "$@"
}
tag="$(date -u +%Y%m%dT%H%M%S)"
last="$(date -u -d "$end - 1 hour" +%Y-%m-%dT%H:%M:%SZ)"
run serving/forecaster.py verify --shadow /shadow/shadow.sqlite --store "/store/$FORECAST_STORE" \
    --grid serving/research-grid.json --v2-models /app/experiments --first "$first" --last "$last" > "$dir/e2e-verify-$tag.jsonl" || true
conflicts="$(grep -c CONFLICT "$dir/e2e-verify-$tag.jsonl" || true)"
run serving/targets.py --shadow /shadow/shadow.sqlite --grid serving/research-grid.json \
    --first "$first" --end "$end" --out "/store/e2e-targets-$tag.json"
artifact="$(run -c 'import sys; sys.path.insert(0, "serving"); import forecaster as f; print(f.artifact_set("adaptive/results")[0])')"
run serving/evaluator.py --store "/store/$FORECAST_STORE" --targets "/store/e2e-targets-$tag.json" \
    --grid serving/research-grid.json --artifact-hash "$artifact" --first "$first" --end "$end" \
    --pit-conflicts "$conflicts" --out "/store/e2e-eval-$tag.json"
echo "verify: $(grep -c verified_identical "$dir/e2e-verify-$tag.jsonl" || true) identical, $conflicts conflicts"
echo "report: $dir/e2e-eval-$tag.json"
