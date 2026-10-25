import pandas as pd

from src.ml.forecasting import forecast_daily_costs


def test_forecast_returns_daily_output_and_chronological_metrics():
    dates = pd.date_range("2025-01-01", periods=80, tz="UTC")
    frame = pd.DataFrame({"occurred_at": dates, "cost": [10 + i * 0.1 for i in range(80)]})
    result = forecast_daily_costs(frame, horizon_days=7)
    assert result["available"]
    assert len(result["forecast"]) == 7
    assert result["mae"] >= 0 and result["rmse"] >= 0
    assert result["baseline_mae"] >= 0
    assert result["projected_month_end_total"] is not None


def test_forecast_rejects_insufficient_history_and_invalid_horizon():
    frame = pd.DataFrame({"occurred_at": pd.date_range("2025-01-01", periods=4, tz="UTC"), "cost": 1})
    assert not forecast_daily_costs(frame)["available"]
    try:
        forecast_daily_costs(frame, 0)
        assert False, "Expected invalid horizon to fail."
    except ValueError:
        pass
