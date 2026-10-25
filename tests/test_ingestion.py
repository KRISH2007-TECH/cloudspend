import pandas as pd
import pytest

from database.db import billing_frame, initialize_database
from src.ingestion.csv_loader import import_records, load_csv, validate_records


def mapping(columns):
    return {
        "timestamp": "date", "service": "service", "cost": "amount",
        "provider": "provider", "account_identifier": "account",
        "resource_id": "resource", "currency": "currency",
    }


def test_csv_validation_handles_bad_date_negative_refund_and_duplicates():
    frame = pd.DataFrame([
        {"date": "2025-01-01", "service": "Compute", "amount": "-4", "provider": "P",
         "account": "A", "resource": "vm1", "currency": "USD"},
        {"date": "2025-01-01", "service": "Compute", "amount": "-4", "provider": "P",
         "account": "A", "resource": "vm1", "currency": "USD"},
        {"date": "not-a-date", "service": "Compute", "amount": "1", "provider": "P",
         "account": "A", "resource": "vm1", "currency": "USD"},
    ])
    result = validate_records(frame, mapping(frame.columns))
    assert any("invalid timestamps" in error for error in result.errors)
    assert len(result.records) == 1
    assert result.records.iloc[0]["cost"] == -4
    assert result.warnings


def test_import_is_transactional_and_duplicate_file_is_rejected(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    frame = pd.DataFrame([
        {"date": "2025-01-01", "service": "Compute", "amount": 4, "provider": "P",
         "account": "A", "resource": "vm1", "currency": "USD"},
    ])
    normalized = validate_records(frame, mapping(frame.columns))
    assert normalized.valid
    assert import_records(path, normalized.records, filename="cost.csv", content_digest="digest1") == 1
    with pytest.raises(ValueError, match="already been imported"):
        import_records(path, normalized.records, filename="cost.csv", content_digest="digest1")
    assert len(billing_frame(path)) == 1


def test_import_preserves_currencies_without_mixing(tmp_path):
    path = tmp_path / "test.db"
    initialize_database(path)
    for currency, digest in [("USD", "usd"), ("EUR", "eur")]:
        frame = pd.DataFrame([
            {"date": "2025-01-01", "service": "Compute", "amount": 4, "provider": "P",
             "account": "A", "resource": "vm1", "currency": currency},
        ])
        result = validate_records(frame, mapping(frame.columns))
        import_records(path, result.records, filename="cost.csv", content_digest=digest)
    assert set(billing_frame(path)["currency"]) == {"USD", "EUR"}
    assert billing_frame(path, "USD")["cost"].sum() == 4


def test_csv_size_and_malformed_input():
    with pytest.raises(ValueError, match="upload limit"):
        load_csv(b"x" * 100, max_bytes=10)
    with pytest.raises(ValueError):
        load_csv(b"\xff\xfe")
