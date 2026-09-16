FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY research/ml/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY research/ml/run_persistence.py ./run_persistence.py

ENTRYPOINT ["python", "/app/run_persistence.py"]
