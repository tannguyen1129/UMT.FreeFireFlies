#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
tmp=$(mktemp -d)
echo "Replay in $tmp"
python experiment.py "$tmp"
python bundle.py "$tmp"
for path in results/*; do
    cmp "$path" "$tmp/${path##*/}"
done
echo 'Replay matched every stored file.'
