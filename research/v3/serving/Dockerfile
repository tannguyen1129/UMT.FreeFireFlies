# V3 forecaster runtime. Build context: repository root with the frozen V2 model
# directories placed under experiments/ (they are not in Git). Runs with --network none.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/*
COPY research/v3/serving/requirements.txt research/v3/serving/requirements-comparators.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && pip install --no-cache-dir -r /tmp/requirements-comparators.txt --extra-index-url https://download.pytorch.org/whl/cpu \
 && rm /tmp/requirements*.txt
WORKDIR /app/research/v3
COPY research/v3/pipeline/__init__.py research/v3/pipeline/events.py research/v3/pipeline/features.py pipeline/
COPY research/v3/adaptive/selector.py adaptive/
COPY research/v3/adaptive/results/bundle.json research/v3/adaptive/results/candidate.json research/v3/adaptive/results/weights.json research/v3/adaptive/results/m3_h2.txt research/v3/adaptive/results/m3_h3.txt adaptive/results/
COPY research/ml/prospective_forecast.py research/ml/run_static_stgnn.py research/ml/run_dynamic_stgnn.py research/ml/run_persistence.py /app/research/ml/
COPY experiments/safe-selector-v1 /app/experiments/safe-selector-v1
COPY experiments/m5.3-rolling-h1-f7-residual-dynamic-stgnn /app/experiments/m5.3-rolling-h1-f7-residual-dynamic-stgnn
COPY experiments/m5.3-rolling-h2-f7-residual-dynamic-stgnn /app/experiments/m5.3-rolling-h2-f7-residual-dynamic-stgnn
COPY experiments/m5.3-rolling-h3-f7-residual-dynamic-stgnn /app/experiments/m5.3-rolling-h3-f7-residual-dynamic-stgnn
COPY research/v3/serving/forecaster.py research/v3/serving/comparators.py research/v3/serving/targets.py research/v3/serving/evaluator.py research/v3/serving/test_serving.py research/v3/serving/test_comparators.py research/v3/serving/golden.json.gz research/v3/serving/research-grid.json serving/
ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1
USER 1000:1000
ENTRYPOINT ["python", "-B", "serving/forecaster.py"]
