from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error

MIN_HISTORY_DAYS = 14


def forecast_daily_costs(frame: pd.DataFrame, horizon_days: int = 30) -> dict[str, object]:
    if horizon_days < 1:
        raise ValueError("Forecast horizon must be at least one day.")
    if frame.empty:
        return {"available": False, "message": "No billing history is available."}
    data = frame.copy()
    data["day"] = pd.to_datetime(data["occurred_at"], utc=True).dt.floor("D")
    series = data.groupby("day")["cost"].sum().sort_index()
    full_index = pd.date_range(series.index.min(), series.index.max(), freq="D", tz="UTC")
    series = series.reindex(full_index, fill_value=0.0)
    if len(series) < MIN_HISTORY_DAYS:
        return {"available": False, "message": f"At least {MIN_HISTORY_DAYS} days are required; found {len(series)}."}
    values = series.to_numpy(dtype=float)
    remaining_days = int(series.index[-1].days_in_month - series.index[-1].day)
    output_horizon = max(horizon_days, remaining_days)
    split = max(int(len(values) * 0.8), len(values) - 30)
    split = min(max(split, MIN_HISTORY_DAYS // 2), len(values) - 1)
    x = np.arange(len(values)).reshape(-1, 1)
    baseline_prediction = np.full(len(values) - split, values[:split][-7:].mean())
    baseline_mae = float(mean_absolute_error(values[split:], baseline_prediction))
    baseline_rmse = float(np.sqrt(mean_squared_error(values[split:], baseline_prediction)))
    model = LinearRegression().fit(x[:split], values[:split])
    model_prediction = np.maximum(model.predict(x[split:]), 0)
    model_mae = float(mean_absolute_error(values[split:], model_prediction))
    model_rmse = float(np.sqrt(mean_squared_error(values[split:], model_prediction)))
    if model_mae < baseline_mae:
        chosen = model
        name = "linear trend regression"
        mae, rmse = model_mae, model_rmse
        future_x = np.arange(len(values), len(values) + output_horizon).reshape(-1, 1)
        predicted = np.maximum(chosen.predict(future_x), 0)
        residuals = values[split:] - model_prediction
        radius = float(np.quantile(np.abs(residuals), 0.9)) if len(residuals) else 0.0
    else:
        name = "recent 7-day average baseline"
        mae, rmse = baseline_mae, baseline_rmse
        predicted = np.full(output_horizon, values[-7:].mean())
        residuals = values[split:] - baseline_prediction
        radius = float(np.quantile(np.abs(residuals), 0.9)) if len(residuals) else 0.0
    dates = pd.date_range(series.index[-1] + pd.Timedelta(days=1), periods=output_horizon, freq="D")
    full_forecast = pd.DataFrame({
        "date": dates,
        "cost": predicted,
        "lower": np.maximum(predicted - radius, 0),
        "upper": predicted + radius,
    })
    forecast = full_forecast.head(horizon_days)
    month_end_forecast_days = max(remaining_days, 0)
    month_start = series.index[-1].replace(day=1)
    month_to_date = float(series.loc[series.index >= month_start].sum())
    return {
        "available": True,
        "model": name,
        "forecast": forecast,
        "projected_total": float(predicted[:horizon_days].sum()),
        "mae": mae,
        "rmse": rmse,
        "baseline_mae": baseline_mae,
        "baseline_rmse": baseline_rmse,
        "history_days": len(series),
        "month_to_date_actual": month_to_date,
        "projected_month_end_total": month_to_date + float(predicted[:month_end_forecast_days].sum()),
    }
