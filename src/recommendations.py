from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from database.db import transaction


def investigate_resources(frame: pd.DataFrame) -> list[dict[str, object]]:
    if frame.empty:
        return []
    data = frame.copy()
    data["occurred_at"] = pd.to_datetime(data["occurred_at"], utc=True)
    if "account_id" not in data:
        data["account_id"] = None
    suggestions: list[dict[str, object]] = []
    for (account_id, resource_id), group in data.groupby(
        ["account_id", "resource_id"], dropna=False
    ):
        if pd.isna(resource_id):
            continue
        if len(group) < 7:
            continue
        average_cost = float(group["cost"].mean())
        cpu = group["cpu_utilization"].dropna() if "cpu_utilization" in group else pd.Series(dtype=float)
        memory = group["memory_utilization"].dropna() if "memory_utilization" in group else pd.Series(dtype=float)
        service = str(group["service"].mode().iloc[0])
        base = {
            "account_id": None if pd.isna(account_id) else int(account_id),
            "resource_id": str(resource_id),
            "service": service,
            "status": "open",
            "estimated_monthly_impact": None,
            "confidence": "limited evidence",
        }
        if len(cpu) >= 7 and float(cpu.mean()) < 10 and average_cost > 5:
            suggestions.append({
                **base,
                "category": "consistently low CPU utilization",
                "evidence": f"Mean observed CPU is {cpu.mean():.1f}% across {len(cpu)} metric-bearing records; "
                            f"mean daily cost is {average_cost:.2f}. Low CPU alone does not establish waste.",
                "next_step": "Review workload pattern, memory, availability requirements, and rightsizing options.",
                "confidence": "moderate evidence",
            })
        elif len(group) >= 14:
            series = group.sort_values("occurred_at")["cost"]
            recent = float(series.tail(7).mean())
            earlier = float(series.iloc[:-7].tail(14).mean())
            usage_available = "usage_quantity" in group and group["usage_quantity"].notna().sum() >= 14
            if earlier > 0 and recent > earlier * 1.5 and not usage_available:
                suggestions.append({
                    **base,
                    "category": "cost increased without usage context",
                    "evidence": f"Recent 7-record mean ({recent:.2f}) exceeds prior 14-record mean "
                                f"({earlier:.2f}); comparable usage metrics are unavailable.",
                    "next_step": "Check billing line items and workload changes before considering optimization.",
                    "confidence": "limited evidence",
                })
    return suggestions


def persist_recommendations(database_path: str | Path, suggestions: list[dict[str, object]]) -> int:
    saved = 0
    with transaction(database_path) as connection:
        for suggestion in suggestions:
            if suggestion.get("account_id") is not None:
                resource = connection.execute(
                    "SELECT id FROM resources WHERE account_id=? AND external_id=?",
                    (suggestion["account_id"], suggestion["resource_id"]),
                ).fetchone()
            else:
                resource = connection.execute(
                    "SELECT id FROM resources WHERE external_id = ? ORDER BY id DESC LIMIT 1",
                    (suggestion["resource_id"],),
                ).fetchone()
            connection.execute(
                """INSERT INTO recommendations
                   (resource_id, category, evidence, next_step, estimated_monthly_impact, confidence, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (resource["id"] if resource else None, suggestion["category"],
                 str(suggestion["evidence"]), str(suggestion["next_step"]),
                 suggestion.get("estimated_monthly_impact"), suggestion["confidence"],
                 suggestion.get("status", "open")),
            )
            saved += 1
    return saved


def update_recommendation_status(
    database_path: str | Path, recommendation_id: int, status: str, note: str = ""
) -> None:
    allowed = {"open", "accepted", "rejected", "resolved", "needs review"}
    if status not in allowed:
        raise ValueError(f"Status must be one of: {', '.join(sorted(allowed))}.")
    with transaction(database_path) as connection:
        cursor = connection.execute(
            "UPDATE recommendations SET status = ? WHERE id = ?", (status, recommendation_id)
        )
        if not cursor.rowcount:
            raise ValueError(f"Recommendation {recommendation_id} does not exist.")
        connection.execute(
            "INSERT INTO recommendation_feedback(recommendation_id, status, note) VALUES (?, ?, ?)",
            (recommendation_id, status, note),
        )
