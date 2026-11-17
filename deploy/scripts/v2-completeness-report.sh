#!/usr/bin/env bash
# Daily completeness check of the safe-selector v2 prospective window (counts only,
# never PM2.5 values; safe during the embargo). Saves the JSON report and emails the
# summary when something needs attention, plus a weekly summary on Mondays.
# Installed as green-aqi-v2-completeness.{service,timer}.

set -euo pipefail

repository_root="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
environment_file="${GREEN_AQI_ENV_FILE:-$repository_root/deploy/.env}"
output_directory="${GREEN_AQI_COMPLETENESS_DIR:-/opt/green-aqi/research-data/v2-completeness}"
window_end_epoch="$(date -u -d '2026-12-15T03:00:00Z' +%s)"

if [ "$(date -u +%s)" -ge "$window_end_epoch" ]; then
  echo "v2 window has ended; nothing to check."
  exit 0
fi

mkdir -p "$output_directory"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
summary="$(docker compose --env-file "$environment_file" -f "$repository_root/deploy/compose.research.yml" \
  run --rm --no-deps -T --entrypoint python \
  -v "$repository_root:/repo:ro" -v "$output_directory:/out" -e PYTHONDONTWRITEBYTECODE=1 \
  -v /opt/green-aqi/research-data/owm-revisions:/revisions:ro \
  -w /repo/research/ml prospective-forecast v2_completeness_report.py \
  --protocol /repo/research/ml/protocols/safe-selector-v2-prospective.json \
  --grid-path /repo/config/research-grid.json --repo-root /repo \
  --revision-dir /revisions --output-json "/out/${stamp}.json" 2>/dev/null)"
echo "$summary"

if grep -q '^ATTENTION' <<<"$summary"; then
  subject="[Green-AQI] v2 window: ATTENTION needed (completeness)"
elif [ "$(date -u +%u)" = "1" ] || [ "${FORCE_EMAIL:-0}" = "1" ]; then
  subject="[Green-AQI] v2 window: weekly completeness summary (OK)"
else
  exit 0
fi
GREEN_AQI_ENV_FILE="$environment_file" python3 -I "$repository_root/deploy/scripts/research_mail.py" "$subject" <<<"$summary"
