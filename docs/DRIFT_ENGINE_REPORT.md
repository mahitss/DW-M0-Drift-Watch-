# DW-M003 | Drift and anomaly controls

Neither the identical copy nor the randomized halves raised a distribution alarm.
Only humidity was flagged in each humidity-only scenario. All four numerical
distances increased with the perturbation. The missing-data control shows why
quality monitoring must accompany distribution tests. The observed humidity
values passed even though 1,000 readings were absent.

## Reproduction

Run `python -m src.drift.experiments` from the repository root after DW-M001.2
ingestion. Only the first 12,165 rows through 2012-05-27 01:00 are read. The
script checks the boundary, raw quality and equality of the reference before
and after the experiments. Seed 42 controls both the shuffle and forest.

```text
Train rows=12165 missing=0 duplicates=0 range_errors=0
Forest reference flags=0.010029
Identical: NO_DRIFT tested=7 flags=-
Random halves: NO_DRIFT tested=7 flags=-
Sudden: DRIFT tested=7 flags=temp,hum,weathersit
  hum KS=0.718783 PSI=8.310664 JS=0.510858 W1=0.313596 q=0
Humidity x0.95: DRIFT tested=7 flags=hum
  hum KS=0.085820 PSI=0.047528 JS=0.008263 W1=0.031360 q=1.415e-38
Humidity x0.8: DRIFT tested=7 flags=hum
  hum KS=0.288450 PSI=2.658375 JS=0.132432 W1=0.125438 q=0
Humidity x0.6: DRIFT tested=7 flags=hum
  hum KS=0.571887 PSI=6.671038 JS=0.366991 W1=0.250877 q=0
Missing: NO_DRIFT tested=7 flags=-
  missing humidity rate=0.082203
Small batch: INSUFFICIENT_EVIDENCE tested=0 flags=-
Outliers: detected=100/100 batch_rate=0.018249 range_errors={'hum': 100, 'temp': 100, 'atemp': 100, 'windspeed': 100}
```

Random halves use disjoint shuffled groups of 6,082 and 6,083 training rows.
Other scenarios compare against all Train rows. Sudden change halves temperature
and humidity and assigns unseen weather code 5. Single-variable controls multiply
only humidity. Missing sets the first 1,000 humidity entries to null. Small batch
uses 199 rows. Outliers replace the first 100 weather vectors with (3, 3, -2, 4)
in temperature, apparent temperature, humidity and wind order.

## Decisions and magnitudes

- Test temp, atemp, hum and windspeed with two-sided KS. Report sample standard
  deviations and Wasserstein distances in input units. For season, weathersit
  and workingday use Pearson chi-square over the category union. A single shared
  level yields p=1. Expected counts below five are flagged for review. Numerical
  summaries and distances without a categorical interpretation are null.
- Remove missing values separately per feature. Both samples need at least 200
  observed values. Ineligible columns have no decision. A partly tested family
  with no rejection reports PARTIAL. No eligible tests gives INSUFFICIENT_EVIDENCE.
- Sort eligible primary p-values together, multiply by family size divided by
  rank, take reverse cumulative minima, cap at one and restore column order.
  Reject at adjusted q <= 0.05. A printed zero reflects numerical underflow.
- PSI uses reference deciles with repeated cuts collapsed and infinite tails.
  Interior cut values enter the right bin. A cut at the maximum gets an additional
  edge one representable step above it to isolate ties. Clip probabilities at
  1e-6 and renormalize before summing (current - reference) times the log ratio.
- JS uses pooled deciles for symmetry, averaging both KL divergences to the
  midpoint in bits. Categorical PSI and JS use shared category labels. JS below
  0.01, from 0.01 to below 0.1, and at least 0.1 denotes low, moderate and high
  severity for rejections. These descriptive bands are heuristic.
- Raw quality rules count missing rates, duplicate rows, invalid normalized
  weather values, hours outside integer 0–23 and weather codes outside 1–4.
  Isolation Forest fits only the four complete Train weather inputs. Scores
  negate decision_function so positive values flag anomalies. Contamination
  0.01 sets a training cutoff. The reference rate is an in-sample check.
- River was unavailable. ResidualMonitor runs a two-sided KS comparison at
  each completed pair of adjacent 200-error blocks, advancing one block per
  decision. It needs observed labels and has no sequential error guarantee.

## Limits

Paired synthetic copies, discrete measurements, time dependence and sparse
categories limit p-value calibration. BH targets within-batch FDR under suitable
dependence assumptions. It gives no across-window guarantee. The two-window
confirmation setting is reserved for alerting. These controls do not estimate
production false-positive rates. Extreme injected values are easy cases.
Distribution shifts alone establish neither concept drift nor model degradation.
No validation or test observations were used to set thresholds.
