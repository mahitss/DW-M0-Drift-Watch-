# Model A | Colab Tesla T4 shadow evaluation

**Decision — keep the frozen v1.3.1 HistGradientBoostingRegressor in service.**
LightGBM won on validation. Its test MAE fell by 0.1974 rentals per hour
(−0.64% relative to the frozen baseline). This single holdout offers limited
evidence for adding a LightGBM runtime dependency, packaging it and maintaining
another serving pipeline. Revisit promotion after independent time windows
and serving latency and compatibility checks.

## Results

The [Colab notebook](../notebooks/driftwatch_colab_gpu.ipynb) ran on an NVIDIA
Tesla T4. The chronological train, validation and test blocks contained
12,165, 2,606 and 2,608 rows. Rolling prediction assumes observed prior
demand is available. Only the validation winner received a new test score.
The frozen row uses the previously recorded test result.

| Model | Validation MAE | Test MAE | Test R² |
| --- | ---: | ---: | ---: |
| LightGBM | 33.3347 | 30.5489 | 0.9481 |
| Frozen HistGradientBoostingRegressor | 34.6374 | 30.7463 | 0.9459 |
| Colab HistGradientBoosting | 35.0501 | — | — |
| XGBoost CUDA | 35.3723 | — | — |
| PyTorch MLP CUDA | 43.3293 | — | — |

The Colab baseline rerun differs from the frozen validation score. The
cause was not isolated. The improvement above uses the frozen comparator.
The T4 identifies the runtime and does not establish GPU use by every estimator.

## Integration evidence

The 204,551-byte archive at `artifacts/driftwatch_colab_gpu.zip` matched the
runtime SHA-256 `555638d72fcd573c5effe6f84ab9e71517c7c62088580ef2b8c5aa49496be660`.
The loader verified the manifest hashes and report schema. Checksums establish
integrity, not publisher identity. Keep the archive private and use trusted exports.

The authenticated `GET /models/colab-comparison` returned HTTP 200,
`VERIFIED`, `device=cuda`, `shadow_only=true` and the TreeExplainer
comparison against median replacement. Streamlit AppTest checked both
charts under **Performance & Model A** with five validation and two test
entries each. This is an offline comparison. The dashboard never loads
the candidate pipeline for inference. Model B remains **EXPERIMENTAL**.
