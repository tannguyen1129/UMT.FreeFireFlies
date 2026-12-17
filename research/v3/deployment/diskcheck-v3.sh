#!/usr/bin/env bash
# Fail (and trigger the existing green-aqi-unit-failure@ webhook) before the shadow's own 5 GiB stop.
set -euo pipefail
max_pct="${GREEN_AQI_DISK_MAX_PCT:-90}"
min_free="${GREEN_AQI_DISK_MIN_FREE_GIB:-8}"
read -r used avail < <(df -B1 --output=pcent,avail / | tail -1 | tr -d '%')
free_gib=$(( avail / 1024 / 1024 / 1024 ))
sizes="$( { du -sb /home/ubuntu/green-aqi-v3/shadow.sqlite /home/ubuntu/green-aqi-v3-forecasts 2>/dev/null || true; } | awk '{printf "%s=%s ", $2, $1}')"
echo "disk used=${used}% free=${free_gib}GiB ${sizes}"
if [ "$used" -ge "$max_pct" ] || [ "$free_gib" -lt "$min_free" ]; then
    echo "DISK ALERT: used ${used}% (limit ${max_pct}%), free ${free_gib} GiB (minimum ${min_free})" >&2
    exit 1
fi
