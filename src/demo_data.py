from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from database.db import record_hash, transaction

DEFAULT_SCENARIOS = {
    "sudden_spike",
    "gradual_increase",
    "weekend_usage",
    "storage_growth",
    "missing_metrics",
    "credit",
    "new_service_insufficient_history",
    "low_utilization_review",
}


def generate_demo_records(
    days: int = 120, seed: int = 42, scenarios: set[str] | None = None
) -> pd.DataFrame:
    if days < 30:
        raise ValueError("Demo history must be at least 30 days.")
    enabled_scenarios = DEFAULT_SCENARIOS if scenarios is None else scenarios
    unknown_scenarios = enabled_scenarios - DEFAULT_SCENARIOS
    if unknown_scenarios:
        raise ValueError(f"Unknown demo scenario(s): {', '.join(sorted(unknown_scenarios))}.")
    rng = np.random.default_rng(seed)
    today = pd.Timestamp.now(tz="UTC").normalize()
    dates = pd.date_range(end=today, periods=days, freq="D")
    resources = [
        ("vm-prod-01", "Compute", "Virtual machine", 22.0, 21.0),
        ("db-prod-01", "Database", "Managed database", 32.0, 48.0),
        ("storage-01", "Storage", "Object storage", 8.5, 8.0),
        ("transfer-01", "Data Transfer", "Network", 5.0, 0.0),
        ("vm-idle-01", "Compute", "Virtual machine", 14.0, 5.0),
        ("function-new-01", "Other", "Serverless function", 3.2, 17.0),
    ]
    output: list[dict[str, object]] = []
    for date_index, date in enumerate(dates):
        for resource_id, service, kind, base, utilization in resources:
            if resource_id == "vm-idle-01" and "low_utilization_review" not in enabled_scenarios:
                continue
            if resource_id == "function-new-01" and "new_service_insufficient_history" not in enabled_scenarios:
                continue
            if resource_id == "function-new-01" and date_index < days - 5:
                continue
            cost = max(0.1, base + rng.normal(0, base * 0.06))
            label = "normal"
            if resource_id == "vm-prod-01" and "sudden_spike" in enabled_scenarios and date_index == days - 12:
                cost *= 4
                label = "sudden_spike"
            if resource_id == "db-prod-01" and "gradual_increase" in enabled_scenarios:
                cost *= 1 + 0.0018 * date_index
                label = "gradual_increase"
            if resource_id == "transfer-01" and "weekend_usage" in enabled_scenarios and date.day_of_week >= 5:
                cost *= 2
                label = "weekend_usage"
            if resource_id == "storage-01" and "storage_growth" in enabled_scenarios:
                cost *= 1 + 0.003 * date_index
                label = "storage_growth"
            if resource_id == "vm-idle-01" and "low_utilization_review" in enabled_scenarios:
                label = "low_utilization_review"
            if resource_id == "function-new-01" and "new_service_insufficient_history" in enabled_scenarios:
                label = "new_service_insufficient_history"
            if resource_id == "vm-prod-01" and "credit" in enabled_scenarios and date_index == days - 30:
                cost = -min(cost * 0.7, 10)
                label = "credit"
            cpu = max(0.0, min(100.0, utilization + rng.normal(0, 2.5)))
            memory = max(0.0, min(100.0, utilization + 12 + rng.normal(0, 3)))
            if (
                ("missing_metrics" in enabled_scenarios and resource_id == "storage-01")
                or ("missing_metrics" in enabled_scenarios and resource_id == "db-prod-01" and date_index % 19 == 0)
            ):
                cpu = np.nan
                memory = np.nan
            output.append({
                "timestamp": date.isoformat(),
                "provider": "DemoCloud",
                "account_identifier": "demo-account",
                "service": service,
                "resource_id": resource_id,
                "resource_type": kind,
                "region": "us-east-1",
                "cost": round(float(cost), 2),
                "currency": "USD",
                "usage_quantity": round(float(max(0.1, 20 + rng.normal(0, 3))), 2),
                "usage_unit": "hours",
                "cpu_utilization": None if pd.isna(cpu) else round(float(cpu), 1),
                "memory_utilization": None if pd.isna(memory) else round(float(memory), 1),
                "source": "demo",
                "scenario_label": label,
                "is_anomaly": int(label == "sudden_spike" or label == "weekend_usage"),
            })
    return pd.DataFrame(output)


def save_demo_records(database_path: str | Path, records: pd.DataFrame) -> int:
    if records.empty:
        raise ValueError("Cannot save an empty demo dataset.")
    inserted = 0
    with transaction(database_path) as connection:
        digest = record_hash({
            "source": "demo", "seeded_records": records.to_dict("records")
        })
        duplicate = connection.execute(
            "SELECT id FROM import_batches WHERE content_digest = ?", (digest,)
        ).fetchone()
        if duplicate:
            return 0
        batch_id = connection.execute(
            "INSERT INTO import_batches(content_digest, filename, source_type, record_count) VALUES (?, ?, 'demo', ?)",
            (digest, "generated demo data", len(records)),
        ).lastrowid
        for row in records.to_dict(orient="records"):
            account_id = connection.execute(
                """INSERT INTO cloud_accounts(provider, account_identifier, currency) VALUES (?, ?, ?)
                   ON CONFLICT(provider, account_identifier, currency) DO UPDATE SET provider=excluded.provider
                   RETURNING id""",
                (row["provider"], row["account_identifier"], row["currency"]),
            ).fetchone()["id"]
            resource_id = connection.execute(
                """INSERT INTO resources(account_id, external_id, service, resource_type, region)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(account_id, external_id) DO UPDATE SET service=excluded.service
                   RETURNING id""",
                (account_id, row["resource_id"], row["service"], row["resource_type"], row["region"]),
            ).fetchone()["id"]
            key = record_hash({
                field: row[field] for field in (
                    "timestamp", "resource_id", "service", "region", "cost", "currency",
                    "usage_quantity", "usage_unit", "cpu_utilization", "memory_utilization",
                    "scenario_label", "is_anomaly",
                )
            })
            billing_id = connection.execute(
                """INSERT OR IGNORE INTO billing_records
                   (account_id, resource_id, import_batch_id, occurred_at, service, region, cost, currency,
                    usage_quantity, usage_unit, source, source_record_hash)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'demo', ?)""",
                (account_id, resource_id, batch_id, row["timestamp"], row["service"], row["region"],
                 row["cost"], row["currency"], row["usage_quantity"], row["usage_unit"], key),
            )
            if not billing_id.rowcount:
                continue
            billing_record_id = int(billing_id.lastrowid)
            connection.execute(
                "INSERT INTO usage_metrics(billing_record_id, cpu_utilization, memory_utilization) VALUES (?, ?, ?)",
                (billing_record_id, row["cpu_utilization"], row["memory_utilization"]),
            )
            connection.execute(
                "INSERT INTO generated_labels(billing_record_id, scenario_label, is_anomaly) VALUES (?, ?, ?)",
                (billing_record_id, row["scenario_label"], row["is_anomaly"]),
            )
            inserted += 1
        connection.execute("UPDATE import_batches SET record_count=? WHERE id=?", (inserted, batch_id))
    return inserted
