#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
out=$(mktemp -d)
echo "Replay directory $out"
python run.py F "$out" &
pid=$!
python run.py R "$out"
wait "$pid"
python evaluate.py "$out"
for file in results/*.parquet; do cmp "$file" "$out/${file##*/}"; done
cmp results/ablation_results.csv "$out/ablation_results.csv"
python -m unittest test_benchmark
