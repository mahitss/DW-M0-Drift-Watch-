# DW-M007.2 | Operating points and detector transfer

**Model B remains EXPERIMENTAL.** The results below are controlled replays,
not evidence from independent production failures. The saved Model B, API
decision threshold and alerts remain unchanged.

## Reproduction

From the repository root in the locked Python 3.12 environment, with the
DW-M001.2 hourly CSV and DW-M002 Model A pipeline and metrics available:

```powershell
python -m src.risk.model_b --tune
python -m src.data.second_dataset
pytest -v
```

The tuning flag runs in memory. Omitting it runs the earlier DW-M004 workflow
and writes local serving artifacts. The research path verifies the CSV against
Model A metadata. Model A stays frozen. Both research commands use seed 42.

## Design and temporal boundaries

The chronological 12,165 / 2,606 / 2,608 split and 200-row windows are unchanged.
Training rows provide the input and prediction reference and fit the anomaly
forest. Baseline MAE 32.97384874 is measured on validation [0,200).
Failure requires next-window MAE to exceed both 1.25 times baseline and
baseline plus 10 rentals/hour. Predictors stop at the current window.
The first 200 rows of every trajectory supply unmodified warm-up history.
A trajectory's final window has no next-window target. No pairs cross episodes.

| Role | Zero-based rows within partition | Episodes | Pairs | Positive pairs | Episodes with ≥1 failure |
| --- | --- | ---: | ---: | ---: | ---: |
| Fit | Validation [200,1600) | 21 | 105 | 18 | 8 |
| Sigmoid fit | Validation [1600,2600) | 12 | 36 | 20 | 12 |
| Cutoff search | Validation [1600,2600) | 21 | 63 | 33 | 21 |
| Evaluation | Test [0,2600) | 21 | 231 | 49 | 21 |

Each stage gets a separate SeedSequence child. Each intervention independently
draws intensity from [0.25,1), start from the first 65% of post-warm-up rows,
and duration from 20% through 65% of those rows, truncated at block end.
Five draws per family plus one unmodified control are used for fit, cutoff
and evaluation. Sigmoid calibration uses three per family without the control.
Within the active interval, progress goes from zero toward one.

- Sudden change uses constant intensity. Gradual change multiplies intensity by
  progress. Both multiply humidity by 1 − 0.8 times the resulting weight and
  temperature by 1 − 0.6 times the weight.
- Concept change adds rounded 300 times intensity to peak-hour counts
  (07–09 and 16–18 inclusive). Recovery applies both weather and count changes
  with intensity multiplied by one minus progress.
- Model A rolling predictions use contemporaneous weather and exact historical
  count lags, recomputed from each changed episode. Actuals must arrive on time.

These are independent **perturbation draws**, not independent calendar histories.
Sigmoid and cutoff episodes share the same four calibration windows. The
unmodified control itself contains a failure there. Evaluation has only 12
underlying post-warm-up windows, previously examined in earlier milestones.
Adjacent pairs share a window. The pair counts overstate independent sample
size and do not justify ordinary independent-sample confidence intervals.

## Calibration-only selection

Fit-only median imputation precedes each classifier. Logistic Regression also
uses standardized inputs. Random Forest uses 150 trees and minimum leaf size
3. Histogram boosting uses minimum leaf size 5 and disables early stopping.
Each frozen classifier receives a sigmoid fit. For each model separately,
search unique calibrated probabilities and 1.0. Classify at score ≥ cutoff.
Maximize recall among thresholds with FAR ≤ 0.25, breaking ties by lower FAR,
then higher threshold. All three cutoffs are fixed before held-out replays.
FAR is FP / (FP + TN). PR-AUC uses trapezoidal integration.

| Model | Selected cutoff | Calibration recall | Calibration FAR |
| --- | ---: | ---: | ---: |
| Logistic regression | 0.5707616149687356 | 11/33 | 3/30 |
| Random forest | 0.5752755898448573 | 12/33 | 4/30 |
| Histogram boosting | 0.5396824146790612 | 27/33 | 7/30 |

## Held-out results

Both cutoffs use identical predictions on the same expanded evaluation set.
The default rows are a paired baseline, not the earlier 55-pair DW-M004 scores.
PR-AUC, ROC-AUC and Brier use continuous probabilities and therefore do not
change with the cutoff. Full-precision output follows the table.

| Model | Cutoff | Precision | Recall | F1 | PR-AUC | ROC-AUC | Brier | FAR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| LogisticRegression default | 0.500000 | 0.272727 | 0.367347 | 0.313043 | 0.496821 | 0.757176 | 0.176041 | 0.263736 |
| LogisticRegression selected | 0.570762 | 0.274194 | 0.346939 | 0.306306 | 0.496821 | 0.757176 | 0.176041 | 0.247253 |
| RandomForest default | 0.500000 | 0.212121 | 1.000000 | 0.350000 | 0.582982 | 0.691467 | 0.265427 | 1.000000 |
| RandomForest selected | 0.575276 | 0.385965 | 0.448980 | 0.415094 | 0.582982 | 0.691467 | 0.265427 | 0.192308 |
| HistGradientBoosting default | 0.500000 | 0.300000 | 0.428571 | 0.352941 | 0.453326 | 0.583595 | 0.241844 | 0.269231 |
| HistGradientBoosting selected | 0.539682 | 0.300000 | 0.428571 | 0.352941 | 0.453326 | 0.583595 | 0.241844 | 0.269231 |

**The recall objective was not achieved.** Logistic regression moved from
18 to 17 detections out of 49 failures and from 48 to 45 false positives out
of 182 negatives. Random forest previously flagged every pair at 0.50.
It retained 22 detections and reduced false positives from 182 to 35, improving
F1 at the cost of recall. Histogram boosting made identical decisions at both
cutoffs (21 detections, 49 false positives). Its calibration FAR of 23.33%
became 26.92% on held-out data. The constraint is a calibration criterion,
not a guarantee. No cutoff or model was promoted based on these results.

```text
baseline_mae=32.97384874 size=200 alpha=0.25 delta=10.0
EXPERIMENTAL | recall subject to calibration FAR <= 0.25
fit: pairs=105 failures=18 episodes=21 episodes_with_failure=8
sigmoid: pairs=36 failures=20 episodes=12 episodes_with_failure=12
cutoff: pairs=63 failures=33 episodes=21 episodes_with_failure=21
LogisticRegression threshold=0.5707616149687356 calibration_recall=0.3333333333333333 calibration_FAR=0.1
RandomForest threshold=0.5752755898448573 calibration_recall=0.36363636363636365 calibration_FAR=0.13333333333333333
HistGradientBoosting threshold=0.5396824146790612 calibration_recall=0.8181818181818182 calibration_FAR=0.23333333333333334
held_out: pairs=231 failures=49 episodes=21 episodes_with_failure=21
LogisticRegression default 0.5 {"precision": 0.2727272727272727, "recall": 0.3673469387755102, "f1": 0.3130434782608696, "pr_auc": 0.4968212351511981, "roc_auc": 0.7571764969724154, "brier": 0.17604136242303806, "false_alarm_rate": 0.26373626373626374}
LogisticRegression selected 0.5707616149687356 {"precision": 0.27419354838709675, "recall": 0.3469387755102041, "f1": 0.3063063063063063, "pr_auc": 0.4968212351511981, "roc_auc": 0.7571764969724154, "brier": 0.17604136242303806, "false_alarm_rate": 0.24725274725274726}
RandomForest default 0.5 {"precision": 0.21212121212121213, "recall": 1.0, "f1": 0.35, "pr_auc": 0.5829821270885168, "roc_auc": 0.6914666965687374, "brier": 0.26542734377779015, "false_alarm_rate": 1.0}
RandomForest selected 0.5752755898448573 {"precision": 0.38596491228070173, "recall": 0.4489795918367347, "f1": 0.41509433962264153, "pr_auc": 0.5829821270885168, "roc_auc": 0.6914666965687374, "brier": 0.26542734377779015, "false_alarm_rate": 0.19230769230769232}
HistGradientBoosting default 0.5 {"precision": 0.3, "recall": 0.42857142857142855, "f1": 0.35294117647058826, "pr_auc": 0.4533261131769728, "roc_auc": 0.5835949764521193, "brier": 0.2418444538557182, "false_alarm_rate": 0.2692307692307692}
HistGradientBoosting selected 0.5396824146790612 {"precision": 0.3, "recall": 0.42857142857142855, "f1": 0.35294117647058826, "pr_auc": 0.4533261131769728, "roc_auc": 0.5835949764521193, "brier": 0.2418444538557182, "false_alarm_rate": 0.2692307692307692}
```

## Second dataset

The scikit-learn digits data
are available locally via load_digits. Each of 1,797 real 8×8 images becomes
four mean intensities over non-overlapping 4×4 quadrants divided by 16.
Digit labels are excluded. The random halves are disjoint by row index.
Fit Isolation Forest only on the 898 reference rows using contamination 0.01.
Each control starts with a fresh copy of the 899-row comparison set.

Add 0.35 to the upper-left density alone or to all but the lower-right density,
clipping to one. For missingness blank the first 90 upper-left observations.
Drift tests drop missing values per feature. Only complete rows receive anomaly
scores. The small sample takes the first 199 comparison rows. The 200-row
minimum gates distribution tests, not individual forest scores.

```text
random_half {"reference": 898, "rows": 899, "status": "NO_DRIFT", "tested": 4, "flags": [], "missing_upper_left": 0.0, "duplicates": 0, "scored": 899, "anomalies": 3, "anomaly_rate": 0.0033370411568409346}
single {"reference": 898, "rows": 899, "status": "DRIFT", "tested": 4, "flags": ["upper_left"], "missing_upper_left": 0.0, "duplicates": 0, "scored": 899, "anomalies": 154, "anomaly_rate": 0.17130144605116795}
multi {"reference": 898, "rows": 899, "status": "DRIFT", "tested": 4, "flags": ["upper_left", "upper_right", "lower_left"], "missing_upper_left": 0.0, "duplicates": 0, "scored": 899, "anomalies": 899, "anomaly_rate": 1.0}
missing {"reference": 898, "rows": 899, "status": "NO_DRIFT", "tested": 4, "flags": [], "missing_upper_left": 0.10011123470522804, "duplicates": 0, "scored": 809, "anomalies": 3, "anomaly_rate": 0.003708281829419036}
small {"reference": 898, "rows": 199, "status": "INSUFFICIENT_EVIDENCE", "tested": 0, "flags": [], "missing_upper_left": 0.0, "duplicates": 0, "scored": 199, "anomalies": 0, "anomaly_rate": 0.0}
```

The random split raised no drift flags. Each shift flagged exactly the manipulated
features. The strong three-feature change placed every row beyond the forest's
threshold. This is an extreme intervention, not a general sensitivity estimate.
Missingness reached 90/899 although the observed marginal tests raised no flag.
The generic quality checks report missingness and duplicates. Existing bike
range rules do not apply to these columns, so the adapter checks [0,1] itself.
The drift detector contains no bike schema literals, checked by a source test.
Both detector modules ran unchanged.

This establishes portability of the statistical and anomaly interfaces on a
second real dataset. It does not establish cross-dataset transfer of either
prediction model, incident generalization, or the accuracy of live alerts.
