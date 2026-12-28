# Model B | Experimental next-window failure risk

**Experimental only. Independent production failure logs are required before
deployment.** The preselected logistic model caught 7 of 17 failures and raised
4 false alarms among 38 negatives. The forest predicted failure for every pair
at the fixed 0.5 cutoff. Its higher PR area does not make that cutoff useful.
The combined alert policy also stayed elevated on unmodified data. Keep it in
simulation until it has been evaluated against independently adjudicated events.

## Reproduce

With the DW-M001.2 CSV and DW-M002 Model A artifact available, run
`python -m src.risk.model_b` from the repository root. This writes the local
calibrated logistic model and metrics JSON under artifacts. The fitted object
expects the 14 labeled columns in JSON order. Dashboard or API callers must
supply the same historical reference and availability assumptions.

## Time and label contract

Each window contains 200 observed rows, regardless of calendar gaps. At close t
the model predicts a failure in the next disjoint window. Baseline B is frozen
from the first 200 Model A validation observations with preceding Train history.
Failure requires both MAE(t+1) > 1.25 B and MAE(t+1) - B > 10 rentals/hour.
No target crosses an episode boundary. Final windows and unavailable next MAEs
have no target. Neither scenario identity nor future measures enter predictors.

The original Train partition supplies reference distributions, Model A reference
predictions and the four-weather-variable Isolation Forest. Row ranges below
are zero-based half-open slices within the original partitions.

| Stage | Source rows | Strength | Windows per episode after warm-up |
| --- | --- | ---: | ---: |
| Fit | Validation [200,1600) | 0.85 | 6 |
| Sigmoid calibration | Validation [1600,2600) | 1.00 | 4 |
| Held-out evaluation | Test [0,2600) | 0.95 | 12 |

Every stage and episode starts with 200 unmodified warm-up rows reserved for
Model A lag history. Six validation and eight test tail rows are unused.
Predictions use same-hour weather and exact prior counts from that episode,
including previously changed counts. A delayed observation must be withheld
until available. No cross-stage lag history is needed. Historical Test was
previously evaluated for Model A. It is held out from Model B fitting and
calibration, and is not an independent production sample.

## Scenario definitions

Each stage generates five separate trajectories. Let u be the zero-based window
number divided by the last window number and s the stage strength. For a weather
change of magnitude m, multiply humidity by 1 − 0.8m and temperature by 1 − 0.6m.
For a demand change, add round(300m) rentals during hours 7–9 and 16–18 inclusive.
Recompute Model A predictions with the altered inputs and causal lags.

| Trajectory | Intervention |
| --- | --- |
| Normal | Unchanged observations |
| Gradual | Weather with m = su |
| Sudden | Weather with m = s from u ≥ 0.4 |
| Concept | Demand with m = s from u ≥ 0.25, weather unchanged |
| Recovery | Both changes with m = s(1 − u) |

Episodes within a stage reuse the same underlying hours. The scenario families
recur across periods with different strengths. This measures transfer to later
episodes of known interventions. The 55 pairs are correlated and cannot support
claims about unseen failure types or real incident prevalence.

## Monitoring and calibration

The 12 unlabeled inputs are BH rejection count and share among tested features,
maximum and mean PSI, maximum KS, mean Wasserstein distance, prediction mean,
sample standard deviation and KS against reference predictions, anomaly rate on
complete weather rows, missing cell fraction across seven monitored inputs plus
hour, and total range violations. See [drift controls](DRIFT_ENGINE_REPORT.md).
Unlabeled mode consumes supplied predictions without cnt. The saved risk model
requires labeled mode, which adds current-window MAE and its change from the
previous window. First slopes and incomplete-window errors are unknown. Only
use this model when appropriate labels are available at decision time.

Fit-only median imputation precedes both classifiers. Logistic regression also
uses fit-only standardization. The forest has 150 trees and minimum leaf size 3.
Seed 42 controls fitting. A separate logistic sigmoid maps raw logistic margins
or forest positive probabilities to risk on later calibration episodes. The
interpretable logistic pipeline was designated for serialization before scoring.
Calibration has only 15 pairs, including 9 failures. A sigmoid fit is no guarantee
of reliable probabilities under the held-out class mix.

PR area uses trapezoidal integration. False-alarm rate is FP / (FP + TN).
Undefined single-class areas and unavailable conditional rates are null.
The single-window classifier metrics below are separate from the alert states.

## Execution output

```text
baseline_mae=32.97384874 size=200 alpha=0.25 delta=10.0
fit: pairs=25 failures=7 episodes=5 strength=0.85
calibration: pairs=15 failures=9 episodes=5 strength=1.0
held_out: pairs=55 failures=17 episodes=5 strength=0.95
LogisticRegression sigmoid=True {"precision": 0.6363636363636364, "recall": 0.4117647058823529, "f1": 0.5, "pr_auc": 0.6825585796538314, "roc_auc": 0.8003095975232198, "brier": 0.1932351573660256, "false_alarm_rate": 0.10526315789473684}
RandomForest sigmoid=True {"precision": 0.3090909090909091, "recall": 1.0, "f1": 0.4722222222222222, "pr_auc": 0.7444295591539783, "roc_auc": 0.7739938080495357, "brier": 0.2754970969092401, "false_alarm_rate": 1.0}
artifact LogisticRegression training-median replacement, first held-out row {"prediction_std": 0.238885763869833, "prediction_mean": 0.2088655723404852, "mean_wasserstein": -0.14812346124386433}
normal INFO WARNING WARNING CRITICAL WARNING WARNING WARNING WARNING WARNING WARNING WARNING WARNING
gradual INFO WARNING WARNING CRITICAL WARNING WARNING WARNING WARNING WARNING WARNING WARNING WARNING
sudden INFO WARNING WARNING CRITICAL WARNING WARNING WARNING WARNING WARNING WARNING WARNING WARNING
concept INFO WARNING WARNING CRITICAL CRITICAL CRITICAL CRITICAL CRITICAL CRITICAL CRITICAL CRITICAL CRITICAL
recovery CRITICAL CRITICAL CRITICAL CRITICAL CRITICAL CRITICAL WARNING WARNING WARNING WARNING WARNING WARNING
policy NORMAL INFO WARNING RECOVERY INSUFFICIENT_EVIDENCE
```

SHAP was unavailable. Local attribution replaces one input at a time with its
fit-set median. Each effect is the original calibrated probability minus the
perturbed probability. Positive values mean the observed input raised estimated
risk relative to that substitution. Effects are neither additive nor causal.

## Alert verification

A drift flag, risk ≥ 0.5, anomaly rate ≥ 5% or nonzero missingness first produces
INFO. Two consecutive occurrences of the same signal produce WARNING.
Current labeled degradation under the same two thresholds, any range violation
or missingness ≥ 10% produces immediate CRITICAL. Partial or insufficient drift
evidence interrupts streaks. Critical evidence overrides missing scores.
A clear window after an active alarm produces RECOVERY, then NORMAL.

The policy control exercises two drift windows, a clear window and inadequate
evidence. The recovery trajectory removes the injected change but still ends
in WARNING. Unmodified calendar or weather shifts can persist relative to Train.
The replay does not establish incident-level alert precision or safe thresholds.
No thresholds were retuned from these outcomes.
