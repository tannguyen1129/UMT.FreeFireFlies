#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
python inventory.py
python temporal.py
python origins.py
python audit.py
python -m unittest test_audit
(cd ../ml && python -m unittest test_evaluate_selector_v2_prospective test_evaluate_selector_v2_holdout)
