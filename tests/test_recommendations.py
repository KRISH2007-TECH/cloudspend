import pandas as pd
import pytest

from database.db import connect, initialize_database
from src.recommendations import (
    investigate_resources, persist_recommendations, update_recommendation_status,
)
from src.savings import calculate_savings


def test_low_cpu_suggests_investigation_not_definite_waste():
    frame = pd.DataFrame({
        "occurred_at": pd.date_range("2025-01-01", periods=10, tz="UTC"),
        "resource_id": "vm1", "service": "Compute", "cost": 12.0,
        "cpu_utilization": 4.0, "memory_utilization": 70.0, "usage_quantity": 24.0,
    })
    suggestions = investigate_resources(frame)
    assert len(suggestions) == 1
    assert "does not establish waste" in suggestions[0]["evidence"]
    assert suggestions[0]["estimated_monthly_impact"] is None


def test_savings_calculation_does_not_make_negative_values_positive():
    assert calculate_savings(100, 75)["estimated_annual_savings"] == 300
    assert calculate_savings(100, 125)["estimated_monthly_savings"] == -25
    with pytest.raises(ValueError):
        calculate_savings(-1, 2)


def test_recommendation_and_feedback_persist(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    with connect(path) as connection:
        account = connection.execute(
            "INSERT INTO cloud_accounts(provider, account_identifier, currency) VALUES ('P','A','USD')"
        ).lastrowid
        connection.execute(
            "INSERT INTO resources(account_id, external_id, service) VALUES (?, 'vm1','Compute')", (account,)
        )
    suggestion = {
        "resource_id": "vm1", "category": "review", "evidence": "observed", "next_step": "investigate",
        "estimated_monthly_impact": None, "confidence": "limited evidence", "status": "open",
    }
    assert persist_recommendations(path, [suggestion]) == 1
    update_recommendation_status(path, 1, "accepted", "reviewed")
    with connect(path) as connection:
        assert connection.execute("SELECT status FROM recommendations").fetchone()[0] == "accepted"
        assert connection.execute("SELECT note FROM recommendation_feedback").fetchone()[0] == "reviewed"
