# ML methodology

## Anomalies

The statistical detector compares each observation to a rolling mean and standard deviation of previous observations for the same resource. The current value is excluded by shifting the series before the rolling calculation. Its threshold is configurable.

The Isolation Forest uses cost, cost change, weekday, and available usage/CPU/memory features. For each resource, records are sorted by time; a model is trained on its initial `min_history` rows and only scores later observations. Imputation and scaling use that initial history; no later observation is used to score an earlier point. The random seed is configurable. The reported decision score is an uncalibrated model score, not a probability.

Synthetic scenario labels live in `generated_labels`, are never joined into model input, and can be used separately for precision, recall, F1, and confusion-matrix evaluation when both label classes are present. Synthetic evaluation cannot establish real-world performance.

## Forecasting

Costs are summed by UTC calendar day and missing dates are filled with zero. At least 14 days are required. Evaluation uses a chronological holdout: the model is fit on the earlier portion and evaluated on the later observations. A 7-day trailing-average baseline is compared with linear trend regression using MAE and RMSE; the lower-MAE model forecasts the requested horizon. A 90th-percentile absolute holdout residual provides a simple uncertainty band. This is not a calibrated probabilistic interval.

## Limits and interpretation

The initial prototype uses cost and optional utilization/usage data and does not encode provider-specific pricing, contractual discounts, or billing adjustments. Anomaly means unusual observation, not proof of fraud, waste, or failure. Resource suggestions are review prompts; no action is automated, no price is invented, and missing evidence is not represented as savings.
