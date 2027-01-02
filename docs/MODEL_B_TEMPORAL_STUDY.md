# DW-M040 | Gradual shifts and early warning

**EXPERIMENTAL · offline only.** Run
`python -m src.risk.temporal_study` with the [study prerequisites](MODEL_B_SHADOW_STUDY.md).
The command prints scores without exporting a model or updating the dashboard.

## What the old benchmark measured

The unchanged control fails in window 3 (zero-based, after warm-up).
Every original gradual replay fails in that same window and nowhere else.
Five of the eight interventions start after that failure window begins.
The original 0/8 recall is valid for next-window prediction, but provides
no positive examples of a failure unique to a gradual intervention.

## Chronology and safeguards

- Reuse the checksum-verified hourly data, frozen forecaster, exact timestamp
  lags, 200-row windows and original failure policy. Model A assumes previous
  hourly outcomes are available. Validation [0,200) sets MAE 32.973849.
- For both new arms, pool separate validation replays [200,1000) and
  [1000,1800) for fitting (452 pairs). Standardize on fit rows only and
  use raw logistic regression with C=0.3. On [1800,2600) select maximum
  recall with FAR at most 25%, preferring lower FAR then higher cutoff.
  Lock before replaying test [0,2600). Each episode reserves its own
  200-row lag history. No feature, scaler fit or label bridges episodes.
- Current uses the five DW-M038 error summaries. Temporal adds signed bias,
  last versus first 50-row MAE, weather gap and trend, plus first differences
  and trailing means over up to three completed windows for MAE, bias and gap.
  At cold start changes are zero. Training sees only one or two available
  windows per predictor, limiting transfer to longer histories.
- Seed 38 reproduces 57 test episodes with 627 pairs and 164 failures.
  Rows overlap within pairs and repeat across scenarios. These are
  chronological stress tests on a previously seen evaluation period.
  Additional seeds vary interventions only. Prospective evidence is absent.

## Next-window failure prediction

| Arm | Cutoff | Caught | Recall | False positives | FAR | Brier |
|---|---:|---:|---:|---:|---:|---:|
| Frozen B (DW-M038) | 0.50 | 58 | 35.37% | 53 | 11.45% | 0.193446 |
| Prior shadow (DW-M038) | 0.433855 | 96 | 58.54% | 50 | 10.80% | 0.116418 |
| Current, pooled fit | 0.398297 | 81 | 49.39% | 23 | 4.97% | 0.119323 |
| Temporal, pooled fit | 0.588761 | 35 | 21.34% | 0 | 0% | 0.147610 |

The first two rows come from the linked study. Pooling changes the fit,
so compare the last two to isolate the temporal feature set under the
same selection procedure. Both new models miss all eight gradual failures
and raise zero false positives among the 80 negative gradual pairs.
Reject the temporal classifier for promotion.

## Separate hourly drift warning

Compare the mean apparent-minus-recorded temperature gap over the last
24 observations with the preceding 176. Flag a rise above the training
99th percentile (0.04040434). This one-sided signal is specific to the
simulated cooling, which leaves apparent temperature unchanged. Score
only after 200 observations. Intervention masks grade the warning after
scoring and never enter a predictor. Count a hit only while the shift is
active. Durations use actual timestamps.

The warning found 6/8 shifts. Among detections the median delay was
112.5 hours. Three warnings preceded the shared failure by 205 hours,
three arrived after it and two shifts were missed. No flags occurred
on the 2,201 scored control observations. Repeated hourly flags are
correlated and should not be treated as separate incidents.

On 32 further weather ramps (seed 40) the fixed rule detected 19, with
median delay 278 hours and six flagged observations among 40,879 scored
outside the intervention. Only one additional failing window appeared
relative to control. The warning preceded it by 58 hours. One example
cannot establish a general failure prediction rate.

## Gradual demand stress test

After inspecting the original replay, use the same locked classifiers on
32 persistent growth ramps (seed 41). Start after 200–799 observations
and increase counts linearly by 50–125% over 800–1,599 observations,
rounding to integers. Rebuild Model A lags independently for each ramp.
Count the first failing window absent from the unchanged control in each
episode. A classifier must fire at the preceding window close.

Across 352 pairs with 270 failures, the current model caught 207 and
raised five false positives. Temporal caught 115 with no false positives.
Only 11/32 and 5/32 respectively anticipated the first new failure,
each with median lead one hour. Overall recall includes many repeats
during established degradation.

### Exploratory hourly watch

Lock a separate rule after seed 41 and evaluate on fresh draws (seed 42).
For 12 consecutive observations require trailing 50-row MAE to exceed
both the prior 50-row MAE and baseline plus half the policy margin.
Count the first signal after ramp onset within the immediately preceding
200-row window. A negative target incurs one false warning if any signal
fires in its preceding window. The hourly rule has more opportunities
to warn than a classifier sampled only at the window boundary.

| Seed 42 | First new failures caught | Median lead among hits | False windows |
|---|---:|---:|---:|
| Current | 18/32 | 1 h | 6/83 |
| Temporal | 10/32 | 1 h | 0/83 |
| Hourly watch | 22/32 | 194 h | 83/83 |

Reject the hourly error watch. Its apparent lead comes with a 100%
window false-alarm rate. Keep the weather signal exploratory and retain
the DW-M038 shadow comparator. No threshold was retuned on these
results. Before another comparison, collect longer development sequences
with multiple independent calendar periods and reserve new chronological
outcomes for the final test.
