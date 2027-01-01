# DW-M038 | Next-window risk from recent forecast errors

**EXPERIMENTAL · offline only.** Run `python -m src.risk.shadow_study`
from the repository root with the locked dependencies, original UCI CSV,
Model A metrics and both trusted serving artifacts present. The entry point
prints the development scores and locked choice before the test replay.
It never saves a model or changes the API threshold.

## Design

Can a short history of forecast errors distinguish persistent degradation
from a transient spike? The candidate uses only the current 200 observations
with labels. It measures MAE, absolute mean signed error, their counterparts
over the last 50 observations and the 90th percentile of absolute error.
These inputs require timely outcomes. The candidate cannot score unlabeled
batches. The frozen comparator uses its original 14 monitoring inputs.

Model A remains fixed. Recompute exact timestamp lags within each episode
after intervening on demand. Past outcomes are available when making the
next hourly forecast. Failure means the **next** window's MAE exceeds
both 1.25 times baseline and baseline plus 10. Baseline MAE is
32.97384873531471 on validation rows [0, 200), with training history.
The training partition supplies reference data and the anomaly forest.

The 12,165 / 2,606 / 2,608 chronological split is unchanged. Offsets below
are zero-based, with the right endpoint excluded. Each episode starts with
200 untouched warm-up rows and discards the last window as a predictor.
No target crosses a boundary. The last six validation and eight test rows
are unused. Unlike the [earlier study](GENERALIZATION_REPORT.md), the
sigmoid fit and cutoff search do not share any calendar rows.

Seed 38 spawns separate streams per stage. Each stage includes one unchanged
control and equal numbers of draws for seven intervention families.
Gradual and sudden weather shifts, peak-hour concept shifts and recovery
reuse the earlier generator. New demand interventions multiply counts
by 1 plus or minus a draw from [0.2, 0.9), or by 1 plus that draw times
independent hourly uniform noise in [-1, 1). Counts round to integers.
These three families start in the first half after warm-up and last
200 rows through the full post-warm-up length, truncated at the boundary.

## Selection rule

Fit standardized logistic regression and a 200-tree random forest on the
first development block. Fit separate logistic sigmoids to their positive
probabilities on the next block. Compare raw and sigmoid outputs on the
third block. For each, maximize recall subject to FAR ≤ 25%, breaking
ties by lower FAR then higher cutoff. Rank the four choices by recall,
then lower Brier score, then lower FAR. Hold the chosen model, probability
mapping and threshold fixed throughout evaluation. FAR is FP / (FP + TN).
The constraint applies to selection only.

Evaluate the frozen Model B at its existing 0.50 threshold and the candidate
on identical interventions. Check the next-window labels agree episode by
episode. The raw candidate at 0.50 separates the operating-point effect
from the probability mapping. PR area uses trapezoidal integration.
ECE5 is the sample-weighted absolute gap between observed and predicted
frequencies in five equal-width bins, including probability 1 in the last.
Lower ECE, Brier and log loss are preferable. Brier also reflects discrimination.

| Development role | Validation rows | Episodes | Pairs | Failures |
| --- | --- | ---: | ---: | ---: |
| Fit | [200, 1000) | 113 | 226 | 88 |
| Sigmoid | [1000, 1800) | 113 | 226 | 99 |
| Selection | [1800, 2600) | 113 | 226 | 162 |

| Selection candidate | Cutoff | TP / 162 | FP / 64 | Brier | ECE5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Logistic, raw | 0.433855 | 85 | 8 | 0.201511 | 0.199863 |
| Logistic, sigmoid | 0.350213 | 85 | 8 | 0.244362 | 0.290591 |
| Forest, raw | 0.374332 | 78 | 1 | 0.240710 | 0.264266 |
| Forest, sigmoid | 0.426997 | 78 | 1 | 0.227198 | 0.245138 |

The locked choice was raw logistic regression at **0.43385478299811225**.
The extra sigmoid worsened its selection Brier score with identical
classification counts. Logistic regression missed 77 selection failures.
The sharp increase in prevalence between blocks limits calibration transfer.

## Held-out replay results

Test rows [0, 2600) produced 57 episodes, 627 pairs and 164 failures.
Both models used the same next-window labels. All thresholds were fixed
before scoring this period. No serving artifact was replaced.

| Metric | Frozen at 0.50 | Candidate at 0.50 | Candidate at locked cutoff |
| --- | ---: | ---: | ---: |
| True positives | 58 | 79 | 96 |
| False positives | 53 | 20 | 50 |
| Recall | 35.37% | 48.17% | 58.54% |
| Precision | 52.25% | 79.80% | 65.75% |
| F1 | 0.4218 | 0.6008 | 0.6194 |
| False-alarm rate | 11.45% | 4.32% | 10.80% |
| PR-AUC | 0.5736 | 0.7862 | 0.7862 |
| ROC-AUC | 0.7827 | 0.9109 | 0.9109 |
| Brier | 0.193446 | 0.116418 | 0.116418 |
| Log loss | 0.660582 | 0.382864 | 0.382864 |
| ECE5 | 0.173430 | 0.071977 | 0.071977 |
| Mean probability | 21.58% | 32.14% | 32.14% |

At 0.50, replacing the predictor gained 21 detections. Lowering its cutoff
added another 17 at the cost of 30 extra false positives. Overall the
locked candidate caught 38 more failures and gave three fewer false alarms
than frozen Model B. The probability metrics improved with the predictor.
Threshold changes cannot improve calibration. The candidate still overpredicts
on average relative to the 26.16% observed failure rate.

| Family | Failures | Frozen TP | Locked TP | Frozen FP | Locked FP |
| --- | ---: | ---: | ---: | ---: | ---: |
| Normal | 1 | 0 | 0 | 1 | 1 |
| Gradual | 8 | 0 | 0 | 8 | 8 |
| Sudden | 10 | 2 | 1 | 8 | 8 |
| Concept | 37 | 11 | 26 | 7 | 5 |
| Recovery | 22 | 7 | 9 | 5 | 7 |
| Surge | 48 | 32 | 38 | 10 | 6 |
| Contraction | 5 | 1 | 1 | 7 | 4 |
| Volatility | 33 | 5 | 21 | 7 | 11 |

Concept and volatility account for 31 of the 38 additional detections.
Neither model caught a gradual failure. The candidate also lost a sudden
detection. Keep the candidate in research and prioritize new chronological
evidence for weather-driven shifts before reconsidering deployment.

## Limits of the evidence

Each development stage contains only two distinct calendar target windows.
Interventions reuse the same underlying rows and adjacent pairs overlap.
There are 16 draws per family in each development stage and eight at
evaluation. These are conditional stress tests. Treating each pair as an
independent production outcome would overstate precision. The historical
test block was also used in earlier milestones, and the frozen Model A
was previously selected on validation. These are time-separated Model B
results conditional on that fixed forecaster. Independent prospective
labels are required before changing deployed probabilities or alerts.
