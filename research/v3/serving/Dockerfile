# V3 forecaster runtime. Build context: research/v3. Runs with --network none.
FROM python:3.12-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/*
COPY serving/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt
WORKDIR /app/research/v3
COPY pipeline/__init__.py pipeline/events.py pipeline/features.py pipeline/
COPY adaptive/selector.py adaptive/
COPY adaptive/results/bundle.json adaptive/results/candidate.json adaptive/results/weights.json adaptive/results/m3_h2.txt adaptive/results/m3_h3.txt adaptive/results/
COPY serving/forecaster.py serving/targets.py serving/evaluator.py serving/test_serving.py serving/golden.json.gz serving/research-grid.json serving/
ENV PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1
USER 1000:1000
ENTRYPOINT ["python", "-B", "serving/forecaster.py"]
