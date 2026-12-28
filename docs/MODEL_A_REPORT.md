# Model A | Rolling hourly bike demand

**HistGradientBoosting + lags** achieved the lowest validation MAE. The same train-only fit
was evaluated once on test. WAPE is total absolute error divided by total
absolute demand (fraction). MAE and RMSE are rentals per hour.

## Validation

Model | MAE | RMSE | R2 | WAPE
--- | ---: | ---: | ---: | ---:
Ridge (no lags) | 138.42878440746844 | 175.433640056569 | 0.3823950406544633 | 0.49270986656832294
RandomForest (no lags) | 50.426350953898144 | 78.25040127151134 | 0.8771265161373453 | 0.17948261813012154
HistGradientBoosting (no lags) | 49.31799334286315 | 71.60203287335577 | 0.8971188687884193 | 0.17553763852937906
Mean (no lags) | 194.07566887756886 | 253.9265139010259 | -0.2939012316275136 | 0.690773940738773
Ridge + lags | 54.96899678186147 | 79.99879695186566 | 0.8715743012194802 | 0.19565126708086827
RandomForest + lags | 38.91518712780781 | 62.18814609571319 | 0.9223931161032736 | 0.1385109082572356
HistGradientBoosting + lags | 34.63737148888039 | 53.61778989073414 | 0.9423096939986991 | 0.12328486996121411
Seasonal 24h + lags | 82.12931696085955 | 137.48128596572874 | 0.620709297502015 | 0.29232305242253803
Seasonal 168h + lags | 57.650805832693784 | 98.0302238544245 | 0.807156495941766 | 0.20519663573561187

## Test

Model | MAE | RMSE | R2 | WAPE
--- | ---: | ---: | ---: | ---:
HistGradientBoosting + lags | 30.746298982242518 | 50.03710551345717 | 0.9459000857063866 | 0.13040126804411709

## Protocol

Run `python -m src.models.train_model_a` with scikit-learn 1.8.0,
pandas 2.2.3, NumPy 2.3.3 and seed 42.
Source SHA-256: e03de4ee4ef4dc376ac6e04bf829673c6269e8eba5c60fa121640fa2f829504f.
Chronological rows from [DW-M001.2](DATASET_REPORT.md): 12165 train,
2606 validation, 2608 test. No random holdout or refit.

Calendar and weather inputs: yr, season, holiday, workingday, weathersit, temp, atemp, hum, windspeed, is_weekend, hr_sin, hr_cos, mnth_sin, mnth_cos.
Lagged regressors add exact counts 1, 24 and 168 calendar hours earlier.
Each seasonal baseline uses only its named offset. The mean ignores inputs.
Missing offsets stay NaN until median imputation fitted on training rows.
Ridge also uses train-only standardization. Forest uses 100 trees and minimum
leaf size 2. Histogram boosting disables early stopping. Optional boosters
were omitted. No instant, casual, registered or current cnt enters X.

## Interpretation and limits

These are rolling nowcasts using observed same-hour weather and assuming
earlier counts arrive before prediction, including within validation and test.
Weather unavailable at decision time or delayed labels could increase error.
Fixed-origin multi-hour forecasting requires a separate evaluation.
The single chronological holdout cannot establish performance in other years.
The saved pipeline expects engineered columns in the metrics JSON order.
