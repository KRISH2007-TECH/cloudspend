from __future__ import annotations


def calculate_savings(baseline_monthly_cost: float, proposed_monthly_cost: float) -> dict[str, float]:
    if baseline_monthly_cost < 0 or proposed_monthly_cost < 0:
        raise ValueError("Scenario costs must be zero or greater.")
    monthly = baseline_monthly_cost - proposed_monthly_cost
    return {
        "baseline_monthly_cost": float(baseline_monthly_cost),
        "proposed_monthly_cost": float(proposed_monthly_cost),
        "estimated_monthly_savings": float(monthly),
        "estimated_annual_savings": float(monthly * 12),
    }
