FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY research/dataset/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY research/dataset/build_dataset.py ./build_dataset.py
COPY config/research-grid.json ./config/research-grid.json

ENTRYPOINT ["python", "/app/build_dataset.py"]
