#!/usr/bin/env bash
set -eu
cd /opt/green-aqi/src/UMT.FreeFireFlies
docker run --rm --network none --read-only --tmpfs /tmp:size=64m --memory=1300m --cpus=1 -e OMP_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 -v "$PWD/datasets:/datasets:ro" -v "$PWD/experiments:/experiments:ro" -v "$PWD/research/ml:/ml:ro" -w /ml --entrypoint python green-aqi-research-prospective-forecast:latest -B -m unittest test_evaluate_selector_v2_holdout.ReproducesFrozenModelTest
