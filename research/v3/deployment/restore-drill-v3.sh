#!/usr/bin/env bash
# Restore drill for the newest V3 backup on R2. Run as root on VM2.
# Writes only to a temporary directory; never touches the live V3 store.
set -Eeuo pipefail
umask 077
set -a; . /etc/green-aqi/backup.env; set +a
remote="$GREEN_AQI_RCLONE_REMOTE:${GREEN_AQI_V3_REMOTE_DIR:-green-aqi-backup/v3-shadow}"
key="${GREEN_AQI_AGE_KEY:-/root/green-aqi-backup-age.key}"
latest="$(rclone lsf "$remote" --include '*.tar.gz.age' | sort | tail -1)"
test -n "$latest"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
rclone copyto "$remote/$latest" "$work/$latest"
rclone copyto "$remote/$latest.sha256" "$work/$latest.sha256"
(cd "$work" && sha256sum -c "$latest.sha256")
age -d -i "$key" "$work/$latest" | tar -C "$work" -xz
dir="$work/${latest%.tar.gz.age}"
(cd "$dir" && sha256sum --quiet -c SHA256SUMS)
python3 -I -B - "$dir" <<'PY'
import pathlib, sqlite3, sys
d = pathlib.Path(sys.argv[1])
for f in sorted(d.glob("*.sqlite")):
    c = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
    ok = c.execute("PRAGMA integrity_check").fetchone()[0]
    n = c.execute("SELECT count(*) FROM events").fetchone()[0]
    r = c.execute("SELECT count(*) FROM runs").fetchone()[0]
    print(f"{f.name}: integrity={ok} events={n} icon_runs={r}")
    assert ok == "ok"
for f in sorted(d.glob("forecasts/**/*.sqlite")):
    c = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
    ok = c.execute("PRAGMA integrity_check").fetchone()[0]
    n = c.execute("SELECT count(*) FROM issues").fetchone()[0]
    print(f"{f.relative_to(d)}: integrity={ok} issues={n}")
    assert ok == "ok"
PY
echo "Restore drill passed: $latest"
