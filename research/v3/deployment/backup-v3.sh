#!/usr/bin/env bash
# Off-host backup of the V3 shadow store to Cloudflare R2.
# Reuses the remote and age recipients of green-aqi-backup (/etc/green-aqi/backup.env).
# Reads the V3 directory only; never writes to it. Uploads only age-encrypted copies.
set -Eeuo pipefail
umask 077

source_dir="${GREEN_AQI_V3_DIR:-/home/ubuntu/green-aqi-v3}"
forecast_dir="${GREEN_AQI_V3_FORECAST_DIR:-/home/ubuntu/green-aqi-v3-forecasts}"
remote="${GREEN_AQI_RCLONE_REMOTE:?GREEN_AQI_RCLONE_REMOTE is not set}"
remote_dir="${GREEN_AQI_V3_REMOTE_DIR:-green-aqi-backup/v3-shadow}"
recipients="${GREEN_AQI_BACKUP_AGE_RECIPIENTS:?refusing to upload without age recipients}"

step=startup
trap 'echo "V3 BACKUP FAILED at step: $step (line $LINENO)" >&2' ERR

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
name="green_aqi_v3_$(date -u +%Y-%m-%d_%H%M%S)"
mkdir -- "$work/$name"

step=snapshot
python3 -I -B - "$source_dir" "$work/$name" "$forecast_dir" <<'PY'
import pathlib, shutil, sqlite3, sys

src, dst, fdir = map(pathlib.Path, sys.argv[1:])
if not (src / "shadow.sqlite").is_file():
    sys.exit("shadow.sqlite missing")
for name in ("shadow.sqlite", "first-complete.sqlite"):
    path = src / name
    if not path.is_file():
        continue
    source = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=60)
    target = sqlite3.connect(dst / name)
    source.backup(target)  # consistent online copy, waits for the 10-minute writer
    source.close()
    result = target.execute("PRAGMA integrity_check").fetchone()[0]
    events = target.execute("SELECT count(*) FROM events").fetchone()[0]
    target.close()
    if result != "ok":
        sys.exit(f"{name}: integrity_check {result}")
    print(f"{name}: integrity ok, {events} events")
if (src / "readiness.json").is_file():
    shutil.copy2(src / "readiness.json", dst)
for code in ("phase2a", "phase2b"):
    if (src / code).is_dir():
        shutil.copytree(src / code, dst / code,
                        ignore=shutil.ignore_patterns("__pycache__"))
# Forecast stores (append-only) and evaluation outputs: the prospective evidence.
if fdir.is_dir():
    out = dst / "forecasts"
    out.mkdir()
    for path in sorted(fdir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(fdir)
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".sqlite":
            source = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=60)
            target = sqlite3.connect(out / rel)
            source.backup(target)
            source.close()
            result = target.execute("PRAGMA integrity_check").fetchone()[0]
            tables = {r[0] for r in target.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            issues = target.execute("SELECT count(*) FROM issues").fetchone()[0] if "issues" in tables else None
            target.close()
            if result != "ok":
                sys.exit(f"forecasts/{rel}: integrity_check {result}")
            print(f"forecasts/{rel}: integrity ok, {issues} issues")
        elif path.suffix in (".json", ".jsonl", ".env"):
            shutil.copy2(path, out / rel)
PY

step=archive
(cd "$work/$name" && find . -type f ! -name SHA256SUMS -print0 | sort -z \
    | xargs -0 sha256sum > SHA256SUMS)
tar -C "$work" -czf "$work/$name.tar.gz" "$name"
gzip -t "$work/$name.tar.gz"

step=encrypt
args=()
for r in $recipients; do args+=(-r "$r"); done
age "${args[@]}" -o "$work/$name.tar.gz.age" "$work/$name.tar.gz"
(cd "$work" && sha256sum "$name.tar.gz.age" > "$name.tar.gz.age.sha256")

step=upload
for f in "$name.tar.gz.age" "$name.tar.gz.age.sha256"; do
    rclone copyto "$work/$f" "$remote:$remote_dir/$f" \
        --checksum --retries 5 --low-level-retries 10 --retries-sleep 30s
done

step=verify-remote
expected="$(cut -d' ' -f1 "$work/$name.tar.gz.age.sha256")"
actual="$(rclone cat "$remote:$remote_dir/$name.tar.gz.age" | sha256sum | cut -d' ' -f1)"
if [ "$expected" != "$actual" ]; then
    echo "remote hash mismatch: $expected != $actual" >&2
    false
fi
echo "Uploaded $remote:$remote_dir/$name.tar.gz.age sha256=$expected bytes=$(stat -c%s "$work/$name.tar.gz.age")"
