# DriftWatch | From a forecast to an incident

**Can we tell when a demand forecast deserves less trust?** DriftWatch
monitors hourly bike rentals. It distinguishes changes in inputs from
measured forecast errors and estimates the risk of failure in the next
window. A second path accepts paired CSVs without assuming a bike schema.

## Architecture in one minute

```mermaid
flowchart LR
    A[Hourly history] --> B[Frozen Model A]
    B --> C[Window metrics]
    D[Observed demand] --> C
    A --> E[Drift, anomaly and quality checks]
    F[Reference and current CSV] --> E
    E --> C
    C --> G[Model B on eligible labeled windows]
    G --> H[Alert policy]
    E --> H
    C --> H
    H --> I[(Runs, alerts and deliveries)]
    I --> J[FastAPI and Streamlit]
    I --> K[Webhook dispatcher]
    J --> L[Prometheus]
    L --> M[Grafana]
```

| Engineering decision | Evidence and trade-off |
| --- | --- |
| Preserve time order | [Model A](MODEL_A_REPORT.md) uses histogram gradient boosting with 1, 24 and 168 hour lags. The chronological split is 70/15/15. Rolling predictions assume earlier demand labels are available. |
| Separate shift from failure | The [drift engine](DRIFT_ENGINE_REPORT.md) uses KS for numeric features and chi-square for categorical features. Benjamini–Hochberg controls the false discovery rate across tested features. PSI describes shift magnitude. Isolation Forest flags unusual rows. Missing data and insufficient samples are explicit outcomes. |
| Predict the next window | [Model B](MODEL_B_REPORT.md) uses calibrated logistic regression on eligible labeled windows of 200 observed rows. Its target requires next-window MAE above 1.25 times baseline and more than 10 rentals/hour above baseline. Controlled episodes limit generalization. **EXPERIMENTAL**. |
| Keep the write and alert together | FastAPI commits the run, evidence, decision and eligible webhook row together. SQLite is the local default. The [PostgreSQL 16 test](../tests/test_pg_concurrency.py) exercised two workers, 18 HTTP 200 responses, 12 writes and 12 distinct alerts. This is a smoke check, not a throughput guarantee. |
| Keep retries bounded | WARNING and CRITICAL notifications use the same database claim for manual and background retries. A 60-second lease covers a five-second send. Failures become due after 30 and 60 seconds. Receivers deduplicate by run ID. |

## Three-minute interview walkthrough

Start the [observability profile](../README.md#optional-prometheus-and-grafana)
ahead of the demo. Use a disposable instance with separate read, ingest
and admin keys. The read key can inspect results and scrape metrics, the
ingest key can submit runs, and the admin key can resolve alerts and inspect
or retry deliveries. Do not show keys during a screen share.

1. **Show a controlled input change.** In Streamlit at
   [port 8501](http://127.0.0.1:8501), use the admin key for the interactive
   demo or submit the following request with the narrower ingest key.
   The two CSVs contain 205 rows each and stay in memory.

   ```python
   import os
   import httpx

   def sample(start):
       rows = "".join(f"{start+i}\n" for i in range(205))
       return ("sample.csv", "latency\n" + rows, "text/csv")

   response = httpx.post(
       "http://127.0.0.1:8000/monitor/compare",
       headers={"X-API-Key": os.environ["DRIFTWATCH_INGEST_API_KEY"]},
       files={"reference_file": sample(0), "current_file": sample(500)},
       timeout=60,
   )
   run = response.raise_for_status().json()
   print(run["id"], run["status"], run["metrics"]["max_psi"], run["model_b_status"])
   ```

2. **Explain the evidence.** Refresh Streamlit. Show the latency shift,
   inspect the incident report and explain why custom data has no bike
   failure-risk score. Without outcome labels, the shift alone cannot
   establish degraded forecast accuracy.
3. **Follow the same event into operations.** Check the
   [scrape target](http://127.0.0.1:9090/targets) and open
   [DriftWatch in Grafana](http://127.0.0.1:3000/d/driftwatch).
   Compare request rate, cumulative runs, unresolved decisions, latest
   maximum PSI and delivery attempts. One scrape can lag behind the API.
   An unresolved record need not be a critical incident. Zero sends is
   expected when the webhook is disabled.
4. **Defend the serving decision.** With the verified Colab ZIP installed,
   open **Performance & Model A**. The [Tesla T4 study](MODEL_A_GPU_SHADOW_REPORT.md)
   compared four candidates on validation. Only the winner received a new
   test score. LightGBM reduced test MAE by 0.64%. A single small gain
   does not justify adding a new serving dependency yet.

| Model | Validation MAE | Test MAE | Test R² |
| --- | ---: | ---: | ---: |
| LightGBM, shadow only | 33.3347 | 30.5489 | 0.9481 |
| Frozen HistGradientBoostingRegressor | 34.6374 | 30.7463 | 0.9459 |
| Colab histogram baseline | 35.0501 | — | — |
| XGBoost CUDA | 35.3723 | — | — |
| PyTorch MLP CUDA | 43.3293 | — | — |

**What remains open?** Independent production failures for Model B,
sustained load and recovery testing, managed identity and TLS, and the
[security findings](SECURITY.md). See [verification evidence](RELEASE_REPORT.md).
