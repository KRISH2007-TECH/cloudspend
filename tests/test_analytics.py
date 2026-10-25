import pandas as pd
import pytest

from src.analytics import (
    budget_status, cost_trends, daily_costs, month_over_month_change, summarize_costs,
)


def test_cost_summary_and_daily_aggregation():
    frame = pd.DataFrame({
        "occurred_at": pd.to_datetime(["2025-01-01", "2025-01-01", "2025-01-02"], utc=True),
        "cost": [3.0, 2.0, 5.0],
    })
    assert summarize_costs(frame)["total_cost"] == 10
    assert summarize_costs(frame)["daily_average"] == 5
    assert daily_costs(frame)["cost"].tolist() == [5, 5]


def test_budget_threshold_and_validation():
    assert budget_status(80, 100)["likely_to_exceed"] is True
    assert budget_status(101, 100)["exceeded"] is True
    with pytest.raises(ValueError):
        budget_status(1, 0)


def test_weekly_monthly_trends_and_month_over_month_comparison():
    dates = pd.date_range("2025-01-01", periods=40, tz="UTC")
    frame = pd.DataFrame({"occurred_at": dates, "cost": 1.0})
    assert len(cost_trends(frame, "weekly")) == 6
    assert len(cost_trends(frame, "monthly")) == 2
    change = month_over_month_change(frame)
    assert change["current"] == 9
    assert change["previous"] == 9
    assert change["percent_change"] == 0
    assert cost_trends(frame, "daily")["cost"].sum() == 40
