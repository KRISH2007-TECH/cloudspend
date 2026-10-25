import sqlite3

import pytest

import pandas as pd

from database.db import (
    billing_frame, connect, initialize_database, persist_anomalies, reset_demo_data, save_budget,
    update_anomaly_review_status,
)


def test_initialization_and_foreign_keys(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    with connect(path) as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 2
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO billing_records(account_id, occurred_at, service, cost, currency, source, source_record_hash) "
                "VALUES (999, '2025-01-01', 'Compute', 1, 'USD', 'import', 'bad-fk')"
            )


def test_demo_reset_requires_confirmation_and_preserves_import_batches(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    with pytest.raises(ValueError, match="explicit confirmation"):
        reset_demo_data(path)
    with connect(path) as connection:
        imported_batch = connection.execute(
            "INSERT INTO import_batches(content_digest, filename, source_type, record_count) "
            "VALUES ('import-hash', 'billing.csv', 'import', 1)"
        ).lastrowid
        imported_account = connection.execute(
            "INSERT INTO cloud_accounts(provider, account_identifier, currency) VALUES ('P','A','USD')"
        ).lastrowid
        connection.execute(
            """INSERT INTO billing_records
               (account_id, import_batch_id, occurred_at, service, cost, currency, source, source_record_hash)
               VALUES (?, ?, '2025-01-01', 'Compute', 5, 'USD', 'import', 'import-row')""",
            (imported_account, imported_batch),
        )
        demo_batch = connection.execute(
            "INSERT INTO import_batches(content_digest, filename, source_type, record_count) "
            "VALUES ('demo-hash', 'demo', 'demo', 1)"
        ).lastrowid
        demo_account = connection.execute(
            "INSERT INTO cloud_accounts(provider, account_identifier, currency) VALUES ('D','demo','USD')"
        ).lastrowid
        connection.execute(
            """INSERT INTO billing_records
               (account_id, import_batch_id, occurred_at, service, cost, currency, source, source_record_hash)
               VALUES (?, ?, '2025-01-01', 'Compute', 2, 'USD', 'demo', 'demo-row')""",
            (demo_account, demo_batch),
        )
    assert reset_demo_data(path, confirm=True) == 1
    with connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM billing_records").fetchone()[0] == 1
        assert connection.execute("SELECT source FROM billing_records").fetchone()[0] == "import"
        assert connection.execute("SELECT COUNT(*) FROM import_batches WHERE source_type='import'").fetchone()[0] == 1


def test_budget_validation(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    with connect(path) as connection:
        account_id = connection.execute(
            "INSERT INTO cloud_accounts(provider, account_identifier, currency) VALUES ('X', 'a', 'USD')"
        ).lastrowid
    with pytest.raises(ValueError):
        save_budget(path, account_id, 0, "USD")
    save_budget(path, account_id, 200, "USD")
    with connect(path) as connection:
        assert connection.execute("SELECT amount FROM budgets").fetchone()[0] == 200


def test_anomaly_events_are_persisted_and_updated_idempotently(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    with connect(path) as connection:
        account = connection.execute(
            "INSERT INTO cloud_accounts(provider, account_identifier, currency) VALUES ('P','A','USD')"
        ).lastrowid
        resource = connection.execute(
            "INSERT INTO resources(account_id, external_id, service) VALUES (?, 'vm1', 'Compute')", (account,)
        ).lastrowid
        connection.execute(
            """INSERT INTO billing_records
               (account_id, resource_id, occurred_at, service, cost, currency, source, source_record_hash)
               VALUES (?, ?, '2025-01-01', 'Compute', 10, 'USD', 'import', 'hash1')""",
            (account, resource),
        )
    anomaly = pd.DataFrame([{
        "id": 1, "resource_id": "vm1", "occurred_at": "2025-01-01",
        "cost": 10, "expected_cost": 2, "method": "statistical", "anomaly_score": 4,
        "severity": "high", "evidence": "test", "is_anomaly": True,
    }])
    assert persist_anomalies(path, anomaly) == 1
    assert persist_anomalies(path, anomaly) == 1
    with connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM anomaly_events").fetchone()[0] == 1
    update_anomaly_review_status(path, 1, "accepted")
    with connect(path) as connection:
        assert connection.execute("SELECT review_status FROM anomaly_events").fetchone()[0] == "accepted"
