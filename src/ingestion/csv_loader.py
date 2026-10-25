from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from database.db import record_hash, transaction

logger = logging.getLogger(__name__)
REQUIRED_FIELDS = {"timestamp", "service", "cost"}
OPTIONAL_DEFAULTS: dict[str, Any] = {
    "provider": "Unknown",
    "account_identifier": "default",
    "resource_id": None,
    "resource_type": None,
    "region": None,
    "currency": "USD",
    "usage_quantity": None,
    "usage_unit": None,
    "cpu_utilization": None,
    "memory_utilization": None,
}


@dataclass
class ValidationResult:
    records: pd.DataFrame
    errors: list[str]
    warnings: list[str]

    @property
    def valid(self) -> bool:
        return not self.errors and not self.records.empty


def load_csv(content: bytes, *, max_bytes: int = 10 * 1024 * 1024) -> tuple[pd.DataFrame, str]:
    if len(content) > max_bytes:
        raise ValueError(f"CSV exceeds the {max_bytes // (1024 * 1024)} MB upload limit.")
    if not content:
        raise ValueError("The uploaded CSV is empty.")
    digest = hashlib.sha256(content).hexdigest()
    try:
        frame = pd.read_csv(pd.io.common.BytesIO(content))
    except (UnicodeDecodeError, pd.errors.ParserError, ValueError) as exc:
        raise ValueError(f"Unable to parse CSV: {exc}") from exc
    if frame.empty:
        raise ValueError("The CSV contains no data rows.")
    return frame, digest


def validate_records(frame: pd.DataFrame, mapping: dict[str, str | None]) -> ValidationResult:
    errors: list[str] = []
    warnings: list[str] = []
    missing_mapping = REQUIRED_FIELDS - {key for key, value in mapping.items() if value}
    if missing_mapping:
        return ValidationResult(pd.DataFrame(), [f"Map required columns: {', '.join(sorted(missing_mapping))}."], [])
    absent = [column for column in mapping.values() if column and column not in frame.columns]
    if absent:
        return ValidationResult(pd.DataFrame(), [f"Mapped source columns not found: {', '.join(absent)}."], [])

    normalized = pd.DataFrame(index=frame.index)
    for target, default in OPTIONAL_DEFAULTS.items():
        source = mapping.get(target)
        normalized[target] = frame[source] if source else default
    for required in REQUIRED_FIELDS:
        source = mapping.get(required)
        normalized[required] = frame[source]

    normalized["timestamp"] = pd.to_datetime(normalized["timestamp"], errors="coerce", utc=True)
    bad_dates = int(normalized["timestamp"].isna().sum())
    if bad_dates:
        errors.append(f"{bad_dates} row(s) have missing or invalid timestamps.")
    normalized["cost"] = pd.to_numeric(normalized["cost"], errors="coerce")
    bad_costs = int((normalized["cost"].isna() | ~normalized["cost"].map(
        lambda value: math.isfinite(value) if pd.notna(value) else False
    )).sum())
    if bad_costs:
        errors.append(f"{bad_costs} row(s) have missing or non-numeric costs.")
    for field in ("usage_quantity", "cpu_utilization", "memory_utilization"):
        normalized[field] = pd.to_numeric(normalized[field], errors="coerce")
    for field in ("cpu_utilization", "memory_utilization"):
        invalid = normalized[field].notna() & ~normalized[field].between(0, 100)
        if invalid.any():
            errors.append(f"{int(invalid.sum())} row(s) have {field} outside 0-100.")
    if normalized["service"].isna().any() or normalized["service"].astype(str).str.strip().eq("").any():
        errors.append("Service is required for every row.")
    if normalized["currency"].isna().any() or normalized["currency"].astype(str).str.strip().eq("").any():
        errors.append("Currency is required for every row.")

    normalized["timestamp"] = normalized["timestamp"].map(
        lambda value: value.isoformat() if not pd.isna(value) else None
    )
    normalized["service"] = normalized["service"].fillna("").astype(str).str.strip()
    for field in ("provider", "account_identifier", "currency"):
        normalized[field] = normalized[field].fillna(str(OPTIONAL_DEFAULTS[field])).astype(str).str.strip()
    for field in ("resource_id", "resource_type", "region", "usage_unit"):
        normalized[field] = normalized[field].where(normalized[field].notna(), None)
    normalized["original_record"] = frame.apply(
        lambda row: json.dumps(row.to_dict(), default=str, sort_keys=True), axis=1
    )
    valid_rows = (
        normalized["timestamp"].notna()
        & normalized["cost"].notna()
        & normalized["service"].str.strip().ne("")
        & normalized["currency"].str.strip().ne("")
    )
    for field in ("cpu_utilization", "memory_utilization"):
        valid_rows &= normalized[field].isna() | normalized[field].between(0, 100)
    normalized = normalized.loc[valid_rows]
    duplicate_count = int(normalized.duplicated(
        subset=[
            "timestamp", "provider", "account_identifier", "service", "resource_id",
            "cost", "currency", "usage_quantity", "usage_unit", "cpu_utilization",
            "memory_utilization",
        ], keep="first"
    ).sum())
    if duplicate_count:
        warnings.append(f"{duplicate_count} duplicate row(s) appear within this file and will be skipped.")
        normalized = normalized.drop_duplicates(
            subset=[
                "timestamp", "provider", "account_identifier", "service", "resource_id",
                "cost", "currency", "usage_quantity", "usage_unit", "cpu_utilization",
                "memory_utilization",
            ], keep="first"
        )
    return ValidationResult(normalized.reset_index(drop=True), errors, warnings)


def import_records(
    database_path: str | Path,
    records: pd.DataFrame,
    *,
    filename: str,
    content_digest: str,
) -> int:
    if records.empty:
        raise ValueError("There are no validated records to import.")
    inserted = 0
    try:
        with transaction(database_path) as connection:
            existing = connection.execute(
                "SELECT id FROM import_batches WHERE content_digest = ?", (content_digest,)
            ).fetchone()
            if existing:
                raise ValueError("This exact file has already been imported.")
            batch = connection.execute(
                "INSERT INTO import_batches(content_digest, filename, source_type) VALUES (?, ?, 'import')",
                (content_digest, Path(filename).name),
            )
            batch_id = int(batch.lastrowid)
            for row in records.to_dict(orient="records"):
                account = connection.execute(
                    """INSERT INTO cloud_accounts(provider, account_identifier, currency)
                       VALUES (?, ?, ?) ON CONFLICT(provider, account_identifier, currency)
                       DO UPDATE SET provider = excluded.provider RETURNING id""",
                    (row["provider"], row["account_identifier"], row["currency"]),
                ).fetchone()
                account_id = int(account["id"])
                resource_id = None
                if row.get("resource_id"):
                    resource = connection.execute(
                        """INSERT INTO resources(account_id, external_id, service, resource_type, region)
                           VALUES (?, ?, ?, ?, ?) ON CONFLICT(account_id, external_id)
                           DO UPDATE SET service=excluded.service,
                             resource_type=COALESCE(excluded.resource_type, resources.resource_type),
                             region=COALESCE(excluded.region, resources.region)
                           RETURNING id""",
                        (account_id, str(row["resource_id"]), row["service"], row.get("resource_type"), row.get("region")),
                    ).fetchone()
                    resource_id = int(resource["id"])
                source_record = {
                    key: row.get(key) for key in
                    ("timestamp", "provider", "account_identifier", "service", "resource_id",
                     "resource_type", "region", "cost", "currency", "usage_quantity", "usage_unit",
                     "cpu_utilization", "memory_utilization")
                }
                hashed = record_hash(source_record)
                inserted_record = connection.execute(
                    """INSERT OR IGNORE INTO billing_records
                       (account_id, resource_id, import_batch_id, occurred_at, service, region,
                        cost, currency, usage_quantity, usage_unit, source, source_record_hash, original_record)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'import', ?, ?)""",
                    (account_id, resource_id, batch_id, row["timestamp"], row["service"], row.get("region"),
                     float(row["cost"]), row["currency"], row.get("usage_quantity"), row.get("usage_unit"),
                     hashed, row.get("original_record")),
                )
                if inserted_record.rowcount == 0:
                    continue
                billing_id = int(inserted_record.lastrowid)
                if row.get("cpu_utilization") is not None or row.get("memory_utilization") is not None:
                    connection.execute(
                        "INSERT INTO usage_metrics(billing_record_id, cpu_utilization, memory_utilization) VALUES (?, ?, ?)",
                        (billing_id, row.get("cpu_utilization"), row.get("memory_utilization")),
                    )
                inserted += 1
            if not inserted:
                raise ValueError("All rows are already present; nothing was imported.")
            connection.execute("UPDATE import_batches SET record_count = ? WHERE id = ?", (inserted, batch_id))
    except Exception:
        logger.exception("Billing CSV import failed.")
        raise
    return inserted
