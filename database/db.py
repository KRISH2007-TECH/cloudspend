from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect(database_path: str | Path) -> sqlite3.Connection:
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(database_path: str | Path) -> None:
    with connect(database_path) as connection:
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        connection.executemany(
            "INSERT OR IGNORE INTO schema_version(version) VALUES (?)", [(1,), (2,)]
        )


@contextmanager
def transaction(database_path: str | Path) -> Iterator[sqlite3.Connection]:
    connection = connect(database_path)
    try:
        connection.execute("BEGIN")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def record_hash(record: dict[str, Any]) -> str:
    stable = json.dumps(record, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()


def billing_frame(database_path: str | Path, currency: str | None = None) -> pd.DataFrame:
    query = """
        SELECT b.id, b.occurred_at, a.provider, a.account_identifier, a.id AS account_id,
               b.service, r.external_id AS resource_id, r.resource_type, b.region,
               b.cost, b.currency, b.usage_quantity, b.usage_unit, b.source,
               u.cpu_utilization, u.memory_utilization
        FROM billing_records b
        JOIN cloud_accounts a ON a.id = b.account_id
        LEFT JOIN resources r ON r.id = b.resource_id
        LEFT JOIN usage_metrics u ON u.billing_record_id = b.id
    """
    parameters: tuple[Any, ...] = ()
    if currency:
        query += " WHERE b.currency = ?"
        parameters = (currency,)
    query += " ORDER BY b.occurred_at"
    with connect(database_path) as connection:
        return pd.read_sql_query(query, connection, params=parameters, parse_dates=["occurred_at"])


def list_currencies(database_path: str | Path) -> list[str]:
    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT DISTINCT currency FROM billing_records ORDER BY currency"
        ).fetchall()
    return [str(row["currency"]) for row in rows]


def reset_demo_data(database_path: str | Path, *, confirm: bool = False) -> int:
    if not confirm:
        raise ValueError("Demo data reset requires explicit confirmation.")
    with transaction(database_path) as connection:
        batch_ids = [
            row["id"] for row in connection.execute(
                "SELECT id FROM import_batches WHERE source_type = 'demo'"
            ).fetchall()
        ]
        deleted = 0
        if batch_ids:
            placeholders = ",".join("?" for _ in batch_ids)
            deleted = connection.execute(
                f"SELECT COUNT(*) FROM billing_records WHERE import_batch_id IN ({placeholders})",
                batch_ids,
            ).fetchone()[0]
            connection.execute(
                f"DELETE FROM billing_records WHERE import_batch_id IN ({placeholders})",
                batch_ids,
            )
            connection.execute(
                f"DELETE FROM import_batches WHERE id IN ({placeholders})", batch_ids
            )
        connection.execute(
            "DELETE FROM cloud_accounts WHERE NOT EXISTS "
            "(SELECT 1 FROM billing_records b WHERE b.account_id = cloud_accounts.id)"
        )
    return int(deleted)


def persist_forecast(
    database_path: str | Path,
    *,
    account_id: int | None,
    currency: str,
    model_name: str,
    horizon_days: int,
    projected_total: float,
    forecast: list[dict[str, Any]],
    mae: float | None = None,
    rmse: float | None = None,
) -> int:
    with transaction(database_path) as connection:
        cursor = connection.execute(
            """INSERT INTO forecast_runs
            (account_id, currency, model_name, horizon_days, projected_total, mae, rmse, forecast_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (account_id, currency, model_name, horizon_days, projected_total, mae, rmse,
             json.dumps(forecast, default=str)),
        )
        return int(cursor.lastrowid)


def persist_anomalies(database_path: str | Path, anomalies: pd.DataFrame) -> int:
    if anomalies.empty:
        return 0
    saved = 0
    with transaction(database_path) as connection:
        for row in anomalies.to_dict(orient="records"):
            if not row.get("is_anomaly"):
                continue
            cursor = connection.execute(
                """INSERT INTO anomaly_events
                   (billing_record_id, resource_id, observed_at, observed_cost, expected_cost,
                    method, score, severity, evidence, review_status)
                   SELECT b.id, b.resource_id, b.occurred_at, b.cost, ?, ?, ?, ?, ?, 'needs review'
                   FROM billing_records b WHERE b.id = ?
                   ON CONFLICT(billing_record_id, method) DO UPDATE SET
                       observed_cost=excluded.observed_cost,
                       expected_cost=excluded.expected_cost,
                       score=excluded.score,
                       severity=excluded.severity,
                       evidence=excluded.evidence""",
                (row.get("expected_cost"), row["method"], float(row["anomaly_score"]),
                 str(row["severity"]), str(row["evidence"]), int(row["id"])),
            )
            saved += int(cursor.rowcount > 0)
    return saved


def update_anomaly_review_status(
    database_path: str | Path, event_id: int, status: str
) -> None:
    allowed = {"open", "accepted", "rejected", "resolved", "needs review"}
    if status not in allowed:
        raise ValueError(f"Status must be one of: {', '.join(sorted(allowed))}.")
    with transaction(database_path) as connection:
        cursor = connection.execute(
            "UPDATE anomaly_events SET review_status=? WHERE id=?", (status, event_id)
        )
        if not cursor.rowcount:
            raise ValueError(f"Anomaly event {event_id} does not exist.")


def save_budget(
    database_path: str | Path, account_id: int, amount: float, currency: str
) -> None:
    if amount <= 0:
        raise ValueError("Budget must be greater than zero.")
    with transaction(database_path) as connection:
        connection.execute(
            """INSERT INTO budgets(account_id, amount, currency, period) VALUES (?, ?, ?, 'monthly')
               ON CONFLICT(account_id, period) DO UPDATE SET
               amount=excluded.amount, currency=excluded.currency""",
            (account_id, amount, currency),
        )
