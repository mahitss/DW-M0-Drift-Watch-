# DriftWatch | EOS v1.0

## Frozen problem statement

Determine when hourly bike rental predictions warrant investigation as conditions
change over time. The planned source is UCI Bike Sharing hour.csv. Predict cnt,
order by dteday and hr, and reserve consecutive 70%, 15% and 15% segments for
training, validation and testing without shuffling. Exclude instant, casual,
registered and the target from predictors. Use free CPU tooling.

## Five monitoring questions

These working questions define the intended investigation.

1. Are incoming records complete, correctly typed, unique and in time order?
2. Which input distributions have shifted relative to the reference period?
3. Has the distribution of predicted rental counts changed?
4. Once counts arrive, has prediction error increased overall or in particular hours?
5. Does a persistent change in demand under comparable inputs warrant model review?

## Evidence and limits

Data drift means a change in the input distribution P(X). Concept drift means
a change in P(cnt | X) and requires evidence about outcomes at comparable inputs.
Performance degradation means worse measured error against observed counts on a
comparable evaluation protocol. A shift in inputs or predictions alone cannot
establish either concept drift or degraded performance. Error can also rise
because difficult hours become more common.

Model B is experimental. The [replay protocol](MODEL_B_REPORT.md) evaluates
next-window risk. Any future comparison must use time-safe features and the same
held-out period. A difference between models cannot establish concept drift or
justify automatic promotion.

Acquisition, validation and chronological splitting are implemented. See the
[dataset report](DATASET_REPORT.md).
The [Model A report](MODEL_A_REPORT.md) covers the initial rolling nowcast.
The [drift report](DRIFT_ENGINE_REPORT.md) covers controlled Train-only checks.
