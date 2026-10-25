import numpy as np
import pandas as pd

from src.ml.anomaly_detection import (
    evaluate_predictions, isolation_forest_anomalies, statistical_anomalies,
)


def fixture_frame():
    rng = np.random.default_rng(7)
    costs = list(10 + rng.normal(0, 0.4, 35))
    costs[-1] = 50
    return pd.DataFrame({
        "occurred_at": pd.date_range("2025-01-01", periods=len(costs), tz="UTC"),
        "resource_id": "vm1", "service": "Compute", "cost": costs,
        "usage_quantity": 1.0, "cpu_utilization": 20.0, "memory_utilization": 40.0,
    })


def test_statistical_detection_uses_prior_values_and_finds_spike():
    result = statistical_anomalies(fixture_frame(), window=14, sensitivity=3)
    assert result.iloc[-1]["is_anomaly"]
    assert result.iloc[-1]["expected_cost"] < result.iloc[-1]["cost"]
    assert result.iloc[0]["expected_cost"] != result.iloc[0]["expected_cost"]


def test_isolation_forest_is_deterministic_and_supports_insufficient_history():
    frame = fixture_frame()
    first = isolation_forest_anomalies(frame, seed=2, min_history=15)
    second = isolation_forest_anomalies(frame, seed=2, min_history=15)
    assert first["is_anomaly"].tolist() == second["is_anomaly"].tolist()
    assert first.iloc[-1]["is_anomaly"]
    short = isolation_forest_anomalies(frame.head(10), min_history=15)
    assert not short["is_anomaly"].any()


def test_evaluation_reports_metrics_only_for_two_ground_truth_classes():
    result = evaluate_predictions(pd.Series([False, True, True]), pd.Series([False, True, False]))
    assert result["precision"] == 0.5
    assert "confusion_matrix" in result
    assert "message" in evaluate_predictions(pd.Series([False]), pd.Series([True]))
