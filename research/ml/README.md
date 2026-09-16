# M4.1 — Persistence Baseline

Run the +1 hour PM2.5 persistence baseline:

```bash
GIT_COMMIT=$(git rev-parse HEAD)
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm ml-baseline \
  --dataset-dir /datasets/green-aqi-v1 \
  --output-root /experiments \
  --experiment-id m4.1-persistence-green-aqi-v1-h1 \
  --git-commit "$GIT_COMMIT"
```

Target timestamps are split globally and chronologically into 70% train, 15%
validation and 15% test. There is no shuffle and no scaler. A prediction is scored
only when PM2.5 at both `t` and `t+1h` is observed. The experiment directory is
immutable and contains config, metrics, model description, predictions, timings and
checksums.

## M4.2 — XGBoost

```bash
GIT_COMMIT=$(git rev-parse HEAD)
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm ml-xgboost \
  --dataset-dir /datasets/green-aqi-v1 \
  --output-root /experiments \
  --experiment-id m4.2-xgboost-green-aqi-v1-h1 \
  --git-commit "$GIT_COMMIT"
```

Features include current and lagged PM2.5, current weather, temporal encoding,
coordinates and one-hot grid identity. All features are from prediction time `t` or
earlier. Early stopping uses validation only; the test split remains untouched until
final evaluation.

## M4.3 — LSTM

```bash
GIT_COMMIT=$(git rev-parse HEAD)
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm ml-lstm \
  --dataset-dir /datasets/green-aqi-v1 \
  --output-root /experiments \
  --experiment-id m4.3-lstm-green-aqi-v1-h1 \
  --git-commit "$GIT_COMMIT"
```

The global LSTM uses 24-hour sequences from all grid points. Feature and target
scalers are fit on train only. Sequences containing missing PM2.5 are excluded; no
interpolation is applied. Validation controls early stopping and test is evaluated
once after model selection.

## M4.4 — Static ST-GNN

```bash
GIT_COMMIT=$(git rev-parse HEAD)
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm ml-static-stgnn \
  --dataset-dir /datasets/green-aqi-v1 \
  --output-root /experiments \
  --experiment-id m4.4-static-stgnn-green-aqi-v1-h1 \
  --git-commit "$GIT_COMMIT"
```

The graph uses a fixed, symmetric geographic 4-nearest-neighbor adjacency with
self-loops and symmetric degree normalization. Two graph-convolution layers encode
each hourly graph; a GRU processes 24 hours and predicts all 25 nodes jointly.

## M5 — Dynamic ST-GNN

```bash
GIT_COMMIT=$(git rev-parse HEAD)
docker compose -f deploy/compose.research.yml --env-file deploy/.env \
  --profile tools run --rm ml-dynamic-stgnn \
  --dataset-dir /datasets/green-aqi-v1 \
  --output-root /experiments \
  --experiment-id m5-dynamic-stgnn-green-aqi-v1-h1 \
  --git-commit "$GIT_COMMIT"
```

At every input hour, each directed KNN edge is reweighted using source-node wind
speed and alignment between wind transport direction and the geographic bearing to
the target node. The graph is row-normalized after adding self-loops. The output
includes a controlled static-vs-dynamic graph ablation. Road/urban ablation remains
explicitly unavailable until those features are added to a versioned dataset.

### M5.1 — Residual Dynamic ST-GNN

Add `--target-mode residual` and use a new experiment ID. The network learns
`PM2.5(t+1)-PM2.5(t)` and reconstructs the forecast by adding the current observed
PM2.5. The output includes matched Persistence metrics, pollution-band metrics and
per-grid win/loss counts.
