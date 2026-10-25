from __future__ import annotations

import pandas as pd


def summarize_costs(frame: pd.DataFrame) -> dict[str, float | int]:
    if frame.empty:
        return {"total_cost": 0.0, "daily_average": 0.0, "records": 0}
    dates = pd.to_datetime(frame["occurred_at"], utc=True)
    days = max(int((dates.max().normalize() - dates.min().normalize()).days) + 1, 1)
    total = float(frame["cost"].sum())
    return {"total_cost": total, "daily_average": total / days, "records": len(frame)}


def daily_costs(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=["date", "cost"])
    data = frame.copy()
    data["date"] = pd.to_datetime(data["occurred_at"], utc=True).dt.floor("D")
    return data.groupby("date", as_index=False)["cost"].sum().sort_values("date")


def cost_trends(frame: pd.DataFrame, interval: str = "daily") -> pd.DataFrame:
    if interval not in {"daily", "weekly", "monthly"}:
        raise ValueError("Interval must be daily, weekly, or monthly.")
    if frame.empty:
        return pd.DataFrame(columns=["date", "cost"])
    data = frame.copy()
    dates = pd.to_datetime(data["occurred_at"], utc=True).dt.tz_localize(None)
    if interval == "daily":
        data["date"] = dates.dt.floor("D")
    elif interval == "weekly":
        data["date"] = dates.dt.to_period("W-SUN").dt.start_time
    else:
        data["date"] = dates.dt.to_period("M").dt.start_time
    return data.groupby("date", as_index=False)["cost"].sum().sort_values("date")


def top_cost_drivers(frame: pd.DataFrame, limit: int = 10) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=["service", "cost"])
    return frame.groupby("service", as_index=False)["cost"].sum().sort_values(
        "cost", ascending=False
    ).head(limit)


def spending_by(frame: pd.DataFrame, dimension: str, limit: int = 15) -> pd.DataFrame:
    if dimension not in {"provider", "service", "region", "resource_id"}:
        raise ValueError("Unsupported spending dimension.")
    if frame.empty:
        return pd.DataFrame(columns=[dimension, "cost"])
    return (
        frame.groupby(dimension, dropna=False, as_index=False)["cost"]
        .sum().sort_values("cost", ascending=False).head(limit)
    )


def month_over_month_change(frame: pd.DataFrame) -> dict[str, float | None]:
    if frame.empty:
        return {"current": 0.0, "previous": 0.0, "percent_change": None}
    data = frame.copy()
    data["day"] = pd.to_datetime(data["occurred_at"], utc=True).dt.floor("D")
    as_of = data["day"].max()
    current_start = as_of.replace(day=1)
    current = float(data.loc[data["day"].between(current_start, as_of), "cost"].sum())
    previous_start = current_start - pd.offsets.MonthBegin(1)
    compared_days = min(as_of.day, previous_start.days_in_month)
    previous_end = previous_start + pd.Timedelta(days=compared_days - 1)
    previous = float(data.loc[data["day"].between(previous_start, previous_end), "cost"].sum())
    change = (current - previous) / previous * 100 if previous else None
    return {"current": current, "previous": previous, "percent_change": change}


def budget_status(actual_cost: float, budget: float) -> dict[str, float | bool]:
    if actual_cost < 0 or budget <= 0:
        raise ValueError("Actual cost must be non-negative and budget must be positive.")
    utilization = actual_cost / budget
    return {
        "actual": float(actual_cost),
        "budget": float(budget),
        "utilization": utilization,
        "likely_to_exceed": utilization >= 0.8,
        "exceeded": actual_cost > budget,
    }
