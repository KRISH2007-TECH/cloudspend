from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score
from sklearn.preprocessing import StandardScaler


def statistical_anomalies(
    frame: pd.DataFrame, *, window: int = 14, sensitivity: float = 3.0
) -> pd.DataFrame:
    if window < 3 or sensitivity <= 0:
        raise ValueError("Window must be at least 3 and sensitivity must be positive.")
    if frame.empty:
        return pd.DataFrame()
    data = frame.copy()
    data["occurred_at"] = pd.to_datetime(data["occurred_at"], utc=True)
    data = data.sort_values(["resource_id", "occurred_at"])
    grouped = data.groupby("resource_id", dropna=False)["cost"]
    data["expected_cost"] = grouped.transform(
        lambda values: values.shift(1).rolling(window, min_periods=max(3, window // 3)).mean()
    )
    data["reference_std"] = grouped.transform(
        lambda values: values.shift(1).rolling(window, min_periods=max(3, window // 3)).std()
    )
    data["anomaly_score"] = (data["cost"] - data["expected_cost"]) / data["reference_std"].replace(0, np.nan)
    data["is_anomaly"] = data["anomaly_score"].abs() >= sensitivity
    data["method"] = "rolling statistical baseline"
    data["severity"] = np.select(
        [data["anomaly_score"].abs() >= sensitivity * 2, data["anomaly_score"].abs() >= sensitivity],
        ["high", "medium"], default="low"
    )
    data["evidence"] = data.apply(
        lambda row: f"Observed {row['cost']:.2f}; prior rolling reference "
        f"{row['expected_cost']:.2f}" if pd.notna(row["expected_cost"]) else "Insufficient prior history",
        axis=1,
    )
    return data


def isolation_forest_anomalies(
    frame: pd.DataFrame, *, contamination: float = 0.05, seed: int = 42, min_history: int = 20
) -> pd.DataFrame:
    if not 0 < contamination <= 0.5:
        raise ValueError("Contamination must be between 0 and 0.5.")
    if frame.empty:
        return pd.DataFrame()
    data = frame.copy()
    data["occurred_at"] = pd.to_datetime(data["occurred_at"], utc=True)
    data = data.sort_values(["resource_id", "occurred_at"])
    features: list[str] = ["cost"]
    data["cost_change"] = data.groupby("resource_id", dropna=False)["cost"].pct_change().replace(
        [np.inf, -np.inf], np.nan
    )
    features.append("cost_change")
    for optional in ("usage_quantity", "cpu_utilization", "memory_utilization"):
        if optional in data.columns and data[optional].notna().any():
            features.append(optional)
    data["weekday"] = data["occurred_at"].dt.day_of_week
    features.append("weekday")
    data["is_anomaly"] = False
    data["anomaly_score"] = np.nan
    data["method"] = "isolation forest"
    data["severity"] = "low"
    data["expected_cost"] = np.nan
    data["evidence"] = "Requires sufficient preceding observations"

    for _, indices in data.groupby("resource_id", dropna=False).groups.items():
        positions = list(indices)
        if len(positions) <= min_history:
            continue
        initial_history = positions[:min_history]
        train = data.loc[initial_history, features].copy()
        medians = train.median(numeric_only=True).fillna(0)
        train = train.fillna(medians).fillna(0)
        scaler = StandardScaler()
        model = IsolationForest(
            contamination=contamination, random_state=seed, n_estimators=100
        )
        model.fit(scaler.fit_transform(train))
        for position in range(min_history, len(positions)):
            prior_idx = positions[:position]
            current_idx = positions[position]
            current = data.loc[[current_idx], features].fillna(medians).fillna(0)
            x_current = scaler.transform(current)
            score = float(model.decision_function(x_current)[0])
            is_anomaly = bool(model.predict(x_current)[0] == -1)
            data.at[current_idx, "anomaly_score"] = score
            data.at[current_idx, "is_anomaly"] = is_anomaly
            data.at[current_idx, "severity"] = "medium" if is_anomaly else "low"
            data.at[current_idx, "expected_cost"] = float(data.loc[prior_idx, "cost"].tail(14).mean())
            data.at[current_idx, "evidence"] = (
                f"Isolation Forest decision score {score:.4f} (not a probability); "
                f"trained on the first {min_history} prior observations only."
            )
    return data


def evaluate_predictions(predicted: pd.Series, truth: pd.Series) -> dict[str, object]:
    valid = truth.notna()
    y_true = truth[valid].astype(bool)
    y_pred = predicted[valid].astype(bool)
    if y_true.empty or y_true.nunique() < 2:
        return {"message": "Evaluation requires labeled examples from both classes."}
    return {
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "confusion_matrix": confusion_matrix(y_true, y_pred).tolist(),
    }
