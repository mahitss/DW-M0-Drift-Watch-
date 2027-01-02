# DriftWatch | From a forecast to an incident

**Can we tell when a demand forecast deserves less trust?** DriftWatch
monitors hourly bike rentals. It distinguishes changes in inputs from
measured forecast errors and estimates the risk of failure in the next
window. A second path accepts paired CSVs without assuming a bike schema.

## 90-second guided demo

Launch Streamlit from the [README](../README.md#try-the-guided-demo) and
open [Guided demo](http://127.0.0.1:8501/?demo=1). Ask the audience,
“If rental demand rises every afternoon, how do we tell a normal peak from a lasting change?”

| Time | Show | Explain |
|---|---|---|
| 0–20 s | **Baseline** · Hover on the hourly chart, then switch between Demand and Wind. | The chart groups observations by hour. The detector compares all 240 observations with a 1,200-row reference. |
| 20–40 s | **Shift** · Keep the default 1.5σ. Open the detector details. | Demand rises gradually. Temperature moves less. KS tests and adjusted p-values identify shifted features. Isolation Forest separately scores unusual rows. |
| 40–65 s | **Investigate** · Compare the ranking with the alert reasons. Move the slider to zero, then back to 1.5σ. | Repeated signals raise a warning. Removing the intervention changes the decision. A distribution shift alone cannot establish that prediction accuracy fell. |
| 65–90 s | **Recovery** · Review the history and download the window 3 PDF. | The next batch clears the signals. The PDF preserves the earlier investigation. Its data and timestamps are illustrative. |

Every change replays all four windows in order with seed 46 and the configured
alert policy. Visiting steps out of order cannot accumulate extra confirmations.
The tour uses a temporary Isolation Forest on synthetic data. It never runs
serving Models A or B, contacts the monitoring API, writes history or sends
webhooks. **Exit demo** returns to the regular dashboard, which requires the API.

## Architecture in one minute

```mermaid
flowchart LR
    A[Hourly history] --> B[Frozen Model A]
    B --> C[Window metrics]
    D[Live predictions and optional labels] --> C
    A --> E[Drift, anomaly and quality checks]
    F[Reference and current CSV] --> N[Schema-independent checks]
    N --> H
    S[Shadow results] -.-> J
    E --> C
    C --> G[Model B on eligible labeled windows]
    G --> H[Alert policy]
    E --> H
    C --> H
    H --> I[(Runs, alerts and deliveries)]
    I --> J[FastAPI and Streamlit]
    I --> K[Webhook dispatcher]
    J -->|Metrics| L[Prometheus]
    L --> M[Grafana]
```

| Engineering decision | Evidence and trade-off |
| --- | --- |
| Preserve time order | [Model A](MODEL_A_REPORT.md) uses histogram gradient boosting with 1, 24 and 168 hour lags. The chronological split is 70/15/15. Rolling predictions assume earlier demand labels are available. |
| Separate shift from failure | The [drift engine](DRIFT_ENGINE_REPORT.md) uses KS for numeric features and chi-square for categorical features. Benjamini–Hochberg controls the false discovery rate across tested features. PSI describes shift magnitude. Isolation Forest flags unusual rows. Missing data and insufficient samples are explicit outcomes. |
| Predict the next window | [Model B](MODEL_B_REPORT.md) uses calibrated logistic regression on eligible labeled windows of 200 observed rows. Its target requires next-window MAE above 1.25 times baseline and more than 10 rentals/hour above baseline. Controlled episodes limit generalization. **EXPERIMENTAL**. |
| Keep the write and alert together | FastAPI commits the run, evidence, decision and eligible webhook row together. SQLite is the local default. The [PostgreSQL 16 test](../tests/test_pg_concurrency.py) exercised two workers, 18 HTTP 200 responses, 12 writes and 12 distinct alerts. This is a smoke check, not a throughput guarantee. |
| Keep retries bounded | WARNING and CRITICAL notifications use the same database claim for manual and background retries. A 60-second lease covers a five-second send. Failures become due after 30 and 60 seconds. Receivers deduplicate by run ID. |

## Inside one replay

```mermaid
sequenceDiagram
    actor O as Operator
    participant UI as Streamlit
    participant API as FastAPI
    participant M as Monitor
    participant DB as SQLite or PostgreSQL
    O->>UI: Pick a scenario and window
    UI->>API: POST /monitor/run
    API->>API: Check scope and rate limit
    API->>M: Evaluate through the selected window
    M-->>API: Metrics, decision and feature evidence
    API->>DB: Commit run, alert and optional delivery together
    API-->>UI: Return the saved run
    UI->>API: Refresh run history
    O->>UI: Inspect Data Drift for that run ID
    UI->>API: GET /drift/features/{run_id}
    API-->>UI: Per-feature tests and effect sizes
```

## Three-minute local walkthrough

Start the [two local processes](../README.md#try-it-locally). Use a disposable
database for rehearsal. The CSV comparison works without model artifacts.
Run this Python snippet in an empty directory to create two synthetic files.

```python
from pathlib import Path

for name, offset in [("reference", 0), ("current", 500)]:
    with Path(f"{name}.csv").open("x", encoding="utf-8") as out:
        out.write("latency_ms\n")
        out.writelines(f"{i + offset}\n" for i in range(205))
```

| Time | Action | What to show |
| --- | --- | --- |
| 0:00–0:45 | In **Data Drift** expand **Compare Custom Reference vs. Current CSV**, upload the files in order and choose **Compare CSVs**. | Both columns exceed the 200-value minimum. The comparison flags a shift. |
| 0:45–1:20 | Select **Wasserstein** and inspect the feature table. | The distribution moved 500 ms. The files contain no labels to measure prediction error. |
| 1:20–2:00 | In **Overview**, match the latest run ID to **Run history** and export JSON. Open **Alerts** for the reasons. | The report contains aggregate evidence. A custom pair has no Model B estimate. |
| 2:00–3:00 | With local bike artifacts installed, choose **concept**, window 5, include observed counts and select **Run monitoring**. Open **Failure Risk**, then **Performance & Model A**. | Contrast observed MAE with next-window risk. Point out the experimental label and separate shadow comparison. |

For a longer timeline, run `python scripts/demo_replay.py --scenario all`
and choose **Refresh history**. Each point comes from the selected window
of its own scenario. Missing measurements appear as gaps. An unmodified
held-out window can still differ from the historical training reference.

## Optional operations walkthrough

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
production-scale load and recovery evidence, public TLS renewal, and the
[security findings](SECURITY.md). See [verification evidence](RELEASE_REPORT.md).
