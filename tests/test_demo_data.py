from database.db import connect, initialize_database
from src.demo_data import generate_demo_records, save_demo_records


def test_demo_data_is_deterministic_and_includes_labeled_scenarios(tmp_path):
    first = generate_demo_records(days=40, seed=11)
    second = generate_demo_records(days=40, seed=11)
    assert first.equals(second)
    labels = set(first["scenario_label"])
    assert "sudden_spike" in labels
    assert "new_service_insufficient_history" in labels
    assert "low_utilization_review" in labels
    assert first.loc[first["resource_id"] == "function-new-01"].shape[0] == 5
    assert (first["cost"] < 0).any()


def test_demo_scenarios_are_controllable_and_validated():
    only_spike = generate_demo_records(days=30, seed=11, scenarios={"sudden_spike"})
    assert set(only_spike["resource_id"]) == {
        "vm-prod-01", "db-prod-01", "storage-01", "transfer-01"
    }
    assert (only_spike["scenario_label"] == "sudden_spike").sum() == 1
    try:
        generate_demo_records(days=30, scenarios={"unknown"})
        assert False, "Unknown scenarios should be rejected."
    except ValueError as exc:
        assert "Unknown demo scenario" in str(exc)


def test_demo_persistence_is_idempotent_and_ground_truth_is_separate(tmp_path):
    path = tmp_path / "demo.db"
    initialize_database(path)
    data = generate_demo_records(days=30, seed=1)
    first = save_demo_records(path, data)
    second = save_demo_records(path, data)
    assert first == len(data)
    assert second == 0
    with connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM generated_labels").fetchone()[0] == first
