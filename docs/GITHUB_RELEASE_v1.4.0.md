# DriftWatch v1.4.0 — Colab shadow comparisons

## Changes since v1.3.1

- Compare the frozen Model A with four Colab candidates in **Performance & Model A**.
  Review validation and test metrics alongside SHAP and median-replacement attributions.
- Supply a trusted Colab ZIP to the read-only `/models/colab-comparison` endpoint
  via the local artifacts directory. It checks report structure and SHA-256
  hashes and honors the configured API key.
- Reproduce training with the [Colab notebook](https://github.com/mahitss/DW-M0-Drift-Watch-/blob/8749b41a693632acd4a7e12f1b1c1d039ab39460/notebooks/driftwatch_colab_gpu.ipynb).
  The Tesla T4 run selected LightGBM on validation. Its test MAE was 30.5489
  versus 30.7463 for frozen Model A (−0.64%). LightGBM stays shadow-only.
- CI uses Node 24 actions. A separate PostgreSQL 16 smoke test exercises
  concurrent API workers, pagination and alert persistence.

Local checks passed 174/174 standard tests. The opt-in PostgreSQL 16.16
test passed separately with 18 successful concurrent requests across two
workers, 12 persisted runs and 12 unique alerts.

## Local quickstart

From a checkout with trusted local serving artifacts, optionally place
`driftwatch_colab_gpu.zip` under `artifacts/`. The ZIP is excluded from Git.

```sh
docker compose build api
docker compose up -d --wait
curl http://127.0.0.1:8000/health
```

Open [Streamlit](http://127.0.0.1:8501) and choose **Performance & Model A**.
Stop with `docker compose down`.

## Limits

Model B remains **EXPERIMENTAL**. The GPU comparison is offline and never
promotes a model. Shared API keys provide no RBAC. Terminate TLS externally
and restrict access to trusted networks.
