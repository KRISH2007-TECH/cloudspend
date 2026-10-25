from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

from config import DATABASE_PATH, DEFAULT_DAYS, MAX_UPLOAD_BYTES
from database.db import (
    billing_frame, connect, initialize_database, list_currencies, persist_forecast,
    persist_anomalies, reset_demo_data, save_budget, update_anomaly_review_status,
)
from src.analytics import (
    cost_trends, daily_costs, month_over_month_change, spending_by, summarize_costs, top_cost_drivers,
)
from src.demo_data import DEFAULT_SCENARIOS, generate_demo_records, save_demo_records
from src.ingestion.csv_loader import import_records, load_csv, validate_records
from src.ml.anomaly_detection import isolation_forest_anomalies, statistical_anomalies
from src.ml.forecasting import forecast_daily_costs
from src.recommendations import (
    investigate_resources, persist_recommendations, update_recommendation_status,
)
from src.savings import calculate_savings

logger = logging.getLogger(__name__)


def _records(currency: str | None = None) -> pd.DataFrame:
    return billing_frame(DATABASE_PATH, currency)


def _apply_filters(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    services = sorted(frame["service"].dropna().unique().tolist())
    selected = st.sidebar.multiselect("Services", services, default=services)
    providers = sorted(frame["provider"].dropna().unique().tolist())
    provider_selection = st.sidebar.multiselect("Providers", providers, default=providers)
    accounts = sorted(frame["account_identifier"].dropna().unique().tolist())
    account_selection = st.sidebar.multiselect("Accounts", accounts, default=accounts)
    output = frame[
        frame["service"].isin(selected)
        & frame["provider"].isin(provider_selection)
        & frame["account_identifier"].isin(account_selection)
    ]
    dates = pd.to_datetime(output["occurred_at"], utc=True).dt.date
    if not dates.empty:
        bounds = st.sidebar.date_input("Billing date range", (dates.min(), dates.max()))
        if isinstance(bounds, tuple) and len(bounds) == 2:
            start, end = bounds
            output = output[pd.to_datetime(output["occurred_at"], utc=True).dt.date.between(start, end)]
    return output


def _overview(frame: pd.DataFrame, currency: str, title: str = "CloudSpend") -> None:
    st.title(title)
    st.caption("Local cloud-cost intelligence · actuals and model estimates are clearly separated.")
    if frame.empty:
        st.info("No billing records yet. Import a CSV or generate demo history from the sidebar.")
        return
    summary = summarize_costs(frame)
    left, mid, right, month = st.columns(4)
    left.metric(f"Actual spend ({currency})", f"{summary['total_cost']:,.2f}")
    mid.metric("Daily average", f"{summary['daily_average']:,.2f}")
    right.metric("Billing records", f"{summary['records']:,}")
    comparison = month_over_month_change(frame)
    month.metric(
        "Month-to-date change",
        f"{comparison['current']:,.2f} {currency}",
        delta=(f"{comparison['percent_change']:+.1f}% vs prior month"
               if comparison["percent_change"] is not None else "No prior-month baseline"),
    )
    with connect(DATABASE_PATH) as connection:
        account_ids = frame["account_id"].dropna().unique().tolist()
        if len(account_ids) == 1:
            budget = connection.execute(
                "SELECT amount FROM budgets WHERE account_id=? AND currency=? AND period='monthly'",
                (int(account_ids[0]), currency),
            ).fetchone()
        else:
            budget = None
    if budget:
        from src.analytics import budget_status
        month_start = pd.Timestamp.now(tz="UTC").normalize().replace(day=1)
        month_cost = float(frame[pd.to_datetime(frame["occurred_at"], utc=True) >= month_start]["cost"].sum())
        status = budget_status(month_cost, float(budget["amount"]))
        st.metric("Current month actual vs budget", f"{month_cost:,.2f} / {status['budget']:,.2f} {currency}")
        if status["exceeded"]:
            st.error("Actual month-to-date spending is above budget.")
        elif status["likely_to_exceed"]:
            st.warning("Month-to-date spending has reached 80% of budget.")
    chart = daily_costs(frame)
    st.plotly_chart(px.line(chart, x="date", y="cost", title="Daily actual spend"), use_container_width=True)
    st.subheader("Largest service cost drivers")
    drivers = top_cost_drivers(frame)
    st.plotly_chart(px.bar(drivers, x="service", y="cost"), use_container_width=True)
    st.caption("Anomaly alerts identify unusual observations, not proof of waste, fraud, or operational fault.")
    if "cpu_utilization" in frame:
        coverage = frame["cpu_utilization"].notna().mean() * 100
        memory_coverage = frame["memory_utilization"].notna().mean() * 100
        st.caption(
            f"Metric coverage: CPU {coverage:.1f}% · memory {memory_coverage:.1f}% of records."
        )


def _import_page() -> None:
    st.title("Import billing CSV")
    upload = st.file_uploader("Choose a CSV file (maximum 10 MB)", type=["csv"])
    if upload is None:
        st.caption("Files are processed locally and source rows are retained as metadata in SQLite.")
        return
    if Path(upload.name).suffix.lower() != ".csv":
        st.error("Please upload a file with a .csv extension.")
        return
    try:
        content = upload.getvalue()
        source, digest = load_csv(content, max_bytes=MAX_UPLOAD_BYTES)
    except ValueError as exc:
        st.error(str(exc))
        return
    st.write("Preview", source.head(10))
    st.caption(f"{len(source):,} rows · source columns: {', '.join(source.columns.astype(str))}")
    mapping: dict[str, str | None] = {}
    targets = [
        ("timestamp", True), ("service", True), ("cost", True), ("provider", False),
        ("account_identifier", False), ("resource_id", False), ("resource_type", False),
        ("region", False), ("currency", False), ("usage_quantity", False), ("usage_unit", False),
        ("cpu_utilization", False), ("memory_utilization", False),
    ]
    columns = ["(not provided)"] + source.columns.astype(str).tolist()
    for target, required in targets:
        value = st.selectbox(
            f"{target}{' *' if required else ''}",
            columns,
            index=(columns.index(target) if target in columns else 0),
            key=f"mapping_{target}",
        )
        mapping[target] = None if value == "(not provided)" else value
    result = validate_records(source, mapping)
    for warning in result.warnings:
        st.warning(warning)
    for error in result.errors:
        st.error(error)
    if not result.errors:
        st.success(f"{len(result.records):,} normalized record(s) ready; review before importing.")
        st.dataframe(result.records.head(10), use_container_width=True)
        if st.button("Import validated records"):
            try:
                count = import_records(DATABASE_PATH, result.records, filename=upload.name, content_digest=digest)
                st.success(f"Imported {count:,} record(s).")
            except ValueError as exc:
                st.error(str(exc))
            except Exception:
                logger.exception("CSV import failed.")
                st.error("Import failed and was rolled back. See the local application log.")


def _anomalies(frame: pd.DataFrame) -> None:
    st.title("Anomaly detection")
    if frame.empty:
        st.info("No records available for anomaly detection.")
        return
    method = st.selectbox("Method", ["Rolling statistical baseline", "Isolation Forest"])
    if method == "Rolling statistical baseline":
        sensitivity = st.slider("Sensitivity (standard deviations)", 1.5, 5.0, 3.0, 0.5)
        result = statistical_anomalies(frame, sensitivity=sensitivity)
    else:
        contamination = st.slider("Expected anomaly fraction (model setting)", 0.01, 0.20, 0.05, 0.01)
        result = isolation_forest_anomalies(frame, contamination=contamination)
    anomalies = result[result["is_anomaly"]]
    st.caption("Isolation Forest scores are decision scores, not calibrated probabilities. Historical scoring uses prior data only.")
    if anomalies.empty:
        st.info("No anomalies were flagged with the selected settings.")
    else:
        st.dataframe(
            anomalies[["occurred_at", "service", "resource_id", "cost", "expected_cost", "anomaly_score", "severity", "evidence"]],
            use_container_width=True,
        )
        if st.button("Save flagged anomaly events"):
            count = persist_anomalies(DATABASE_PATH, anomalies)
            st.success(f"Saved or updated {count} anomaly event(s).")
    with connect(DATABASE_PATH) as connection:
        labeled = pd.read_sql_query(
            """SELECT b.id, g.is_anomaly AS truth, b.occurred_at, b.service, b.resource_id, b.cost,
                      a.provider, a.account_identifier, u.cpu_utilization, u.memory_utilization, b.usage_quantity
               FROM generated_labels g JOIN billing_records b ON b.id=g.billing_record_id
               JOIN cloud_accounts a ON a.id=b.account_id LEFT JOIN usage_metrics u ON u.billing_record_id=b.id
               WHERE b.currency=? ORDER BY b.occurred_at""",
            connection, params=(str(frame["currency"].iloc[0]),), parse_dates=["occurred_at"],
        )
        matching_ids = set(frame["id"].tolist())
        labeled = labeled[labeled["id"].isin(matching_ids)].copy()
        if not labeled.empty:
            from src.ml.anomaly_detection import evaluate_predictions
            truth_by_id = labeled[["id", "truth"]]
            st.subheader("Demo-label evaluation")
            for detector_name, detector in (
                ("Rolling statistical baseline", statistical_anomalies),
                ("Isolation Forest", isolation_forest_anomalies),
            ):
                predictions = detector(frame)
                comparison = predictions[["id", "is_anomaly"]].merge(truth_by_id, on="id", how="inner")
                st.write(detector_name)
                st.json(evaluate_predictions(comparison["is_anomaly"], comparison["truth"]))


def _forecast(frame: pd.DataFrame, currency: str) -> None:
    st.title("Cost forecasting")
    horizon = st.slider("Forecast horizon (days)", 7, 60, 30)
    result = forecast_daily_costs(frame, horizon)
    if not result["available"]:
        st.info(str(result["message"]))
        return
    st.metric(f"Forecasted spend over next {horizon} days ({currency})", f"{result['projected_total']:,.2f}")
    if result["projected_month_end_total"] is not None:
        st.metric(
            f"Projected month-end total ({currency})",
            f"{result['projected_month_end_total']:,.2f}",
            help="Month-to-date actuals plus forecasted remaining days for the month of the latest observation.",
        )
    st.caption(f"Selected model: {result['model']} · MAE {result['mae']:.2f} · RMSE {result['rmse']:.2f}. "
               f"Recent-average baseline MAE: {result['baseline_mae']:.2f}. Interval shows residual-based uncertainty.")
    history = daily_costs(frame)
    forecast = result["forecast"]
    chart_data = pd.concat([
        history.rename(columns={"date": "day"}).assign(kind="Actual"),
        forecast.rename(columns={"date": "day"}).assign(kind="Forecast"),
    ], ignore_index=True)
    fig = px.line(chart_data, x="day", y="cost", color="kind", title="Actual and forecast daily cost")
    fig.add_scatter(x=forecast["date"], y=forecast["upper"], line={"width": 0}, showlegend=False)
    fig.add_scatter(x=forecast["date"], y=forecast["lower"], fill="tonexty", line={"width": 0},
                    fillcolor="rgba(99,110,250,0.15)", name="Residual interval")
    st.plotly_chart(fig, use_container_width=True)
    if st.button("Save forecast run"):
        account_id = int(frame["account_id"].iloc[0]) if frame["account_id"].nunique() == 1 else None
        forecast_rows = [
            {"date": row.date.isoformat(), "cost": float(row.cost),
             "lower": float(row.lower), "upper": float(row.upper)}
            for row in forecast.itertuples()
        ]
        run_id = persist_forecast(
            DATABASE_PATH, account_id=account_id, currency=currency, model_name=str(result["model"]),
            horizon_days=horizon, projected_total=float(result["projected_total"]),
            forecast=forecast_rows, mae=float(result["mae"]), rmse=float(result["rmse"]),
        )
        st.success(f"Saved forecast run #{run_id}.")


def _recommendations(frame: pd.DataFrame) -> None:
    st.title("Recommendations")
    suggestions = investigate_resources(frame)
    if not suggestions:
        st.info("No evidence-backed resource investigation suggestions are available yet.")
    else:
        st.dataframe(pd.DataFrame(suggestions), use_container_width=True)
        if st.button("Save recommendations"):
            count = persist_recommendations(DATABASE_PATH, suggestions)
            st.success(f"Saved {count} recommendation(s).")
    with connect(DATABASE_PATH) as connection:
        saved = pd.read_sql_query(
            """SELECT r.id, rs.external_id AS resource_id, r.category, r.evidence, r.next_step,
                      r.estimated_monthly_impact, r.confidence, r.status, r.created_at
               FROM recommendations r LEFT JOIN resources rs ON rs.id=r.resource_id
               ORDER BY r.created_at DESC""", connection,
        )
    if not saved.empty:
        st.subheader("Saved recommendations")
        st.dataframe(saved, use_container_width=True)
        selected_id = st.selectbox("Recommendation ID", saved["id"].tolist())
        new_status = st.selectbox("Update status", ["accepted", "rejected", "resolved", "needs review"])
        note = st.text_input("Feedback note (optional)")
        if st.button("Save status and feedback"):
            update_recommendation_status(DATABASE_PATH, int(selected_id), new_status, note)
            st.success("Status and feedback saved.")


def _simulator(frame: pd.DataFrame, currency: str) -> None:
    st.title("Savings simulator")
    if frame.empty:
        st.info("Add billing data before creating a scenario.")
        return
    resource_options = (
        frame[["account_id", "resource_id", "provider", "account_identifier"]]
        .dropna(subset=["resource_id"]).drop_duplicates()
    )
    if resource_options.empty:
        st.info("Imported data does not identify individual resources.")
        return
    options = [
        (int(row.account_id), str(row.resource_id))
        for row in resource_options.itertuples()
    ]
    resource_labels = {
        (int(row.account_id), str(row.resource_id)):
            f"{row.provider} / {row.account_identifier} / {row.resource_id}"
        for row in resource_options.itertuples()
    }
    selection = st.selectbox(
        "Resource", options, format_func=resource_labels.get,
    )
    account_id, resource_id = selection
    records = frame[
        (frame["account_id"] == account_id) & (frame["resource_id"].astype(str) == resource_id)
    ]
    baseline = float(records["cost"].tail(30).sum())
    st.caption(f"Baseline uses the resource's most recent 30 available billing records ({currency}): {baseline:.2f}.")
    proposed = st.number_input("Hypothetical proposed monthly cost", min_value=0.0, value=max(0.0, baseline))
    scenario_name = st.text_input("Scenario name", value="What-if scenario")
    result = calculate_savings(baseline, proposed)
    st.metric("Estimated monthly difference", f"{result['estimated_monthly_savings']:,.2f} {currency}")
    st.metric("Estimated annual difference", f"{result['estimated_annual_savings']:,.2f} {currency}")
    st.warning("Hypothetical estimate only; not a guaranteed saving and no cloud resource is changed.")
    if st.button("Record this scenario"):
        resource_db_id = None
        with connect(DATABASE_PATH) as connection:
            row = connection.execute(
                "SELECT id FROM resources WHERE account_id=? AND external_id=?",
                (account_id, resource_id),
            ).fetchone()
            if row:
                resource_db_id = int(row["id"])
            connection.execute(
                """INSERT INTO savings_scenarios
                   (resource_id, scenario_name, currency, baseline_monthly_cost, proposed_monthly_cost,
                    estimated_monthly_savings, estimated_annual_savings)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (resource_db_id, scenario_name.strip() or "What-if scenario", currency, baseline, proposed,
                 result["estimated_monthly_savings"], result["estimated_annual_savings"]),
            )
        st.success("Scenario saved locally; saved scenarios are available under History and settings.")


def _history() -> None:
    st.title("History and application settings")
    with connect(DATABASE_PATH) as connection:
        for title, query in [
            ("Import batches", "SELECT filename, source_type, record_count, imported_at FROM import_batches ORDER BY imported_at DESC"),
            ("Forecast runs", "SELECT model_name, currency, horizon_days, projected_total, mae, rmse, created_at FROM forecast_runs ORDER BY created_at DESC"),
            ("Recommendation feedback", "SELECT recommendation_id, status, note, created_at FROM recommendation_feedback ORDER BY created_at DESC"),
            ("Savings scenarios", "SELECT scenario_name, currency, baseline_monthly_cost, proposed_monthly_cost, estimated_monthly_savings, estimated_annual_savings, created_at FROM savings_scenarios ORDER BY created_at DESC"),
            ("Anomaly events", "SELECT id, observed_at, method, observed_cost, expected_cost, score, severity, review_status, detected_at FROM anomaly_events ORDER BY detected_at DESC"),
        ]:
            st.subheader(title)
            data = pd.read_sql_query(query, connection)
            st.dataframe(data, use_container_width=True)
            if title == "Anomaly events" and not data.empty:
                selected_event = st.selectbox("Anomaly event ID", data["id"].tolist())
                review_status = st.selectbox(
                    "Anomaly review status", ["needs review", "open", "accepted", "rejected", "resolved"]
                )
                if st.button("Save anomaly review status"):
                    update_anomaly_review_status(DATABASE_PATH, int(selected_event), review_status)
                    st.success("Anomaly review status saved.")
    st.subheader("Demo data")
    days = st.number_input("Demo history days", min_value=30, max_value=730, value=DEFAULT_DAYS)
    selected_scenarios = st.multiselect(
        "Synthetic scenarios", sorted(DEFAULT_SCENARIOS), default=sorted(DEFAULT_SCENARIOS)
    )
    if st.button("Generate demo data"):
        count = save_demo_records(
            DATABASE_PATH, generate_demo_records(int(days), scenarios=set(selected_scenarios))
        )
        st.success(f"Generated {count} demo records." if count else "Matching demo data already exists.")
    st.subheader("Monthly budget")
    with connect(DATABASE_PATH) as connection:
        accounts = pd.read_sql_query(
            "SELECT id, provider, account_identifier, currency FROM cloud_accounts ORDER BY provider, account_identifier",
            connection,
        )
    if not accounts.empty:
        account_choice = st.selectbox(
            "Account", accounts["id"].tolist(),
            format_func=lambda item: (
                f"{accounts.loc[accounts['id'] == item, 'provider'].iloc[0]} / "
                f"{accounts.loc[accounts['id'] == item, 'account_identifier'].iloc[0]} "
                f"({accounts.loc[accounts['id'] == item, 'currency'].iloc[0]})"
            ),
        )
        monthly_budget = st.number_input("Monthly budget amount", min_value=0.01, value=1000.0)
        if st.button("Save monthly budget"):
            chosen = accounts[accounts["id"] == account_choice].iloc[0]
            save_budget(DATABASE_PATH, int(account_choice), float(monthly_budget), str(chosen["currency"]))
            st.success("Monthly budget saved.")
    with st.expander("Reset demo data (imported data is preserved)"):
        confirmed = st.checkbox("I confirm deletion of generated demo billing records.")
        if st.button("Reset demo records", disabled=not confirmed):
            try:
                removed = reset_demo_data(DATABASE_PATH, confirm=confirmed)
                st.success(f"Removed {removed} demo record(s); imported records were not touched.")
            except ValueError as exc:
                st.error(str(exc))


def main() -> None:
    st.set_page_config(page_title="CloudSpend", page_icon="☁", layout="wide")
    initialize_database(DATABASE_PATH)
    currencies = list_currencies(DATABASE_PATH)
    st.sidebar.title("CloudSpend")
    currency = st.sidebar.selectbox("Currency", currencies, index=0) if currencies else "USD"
    frame = _apply_filters(_records(currency))
    page = st.sidebar.radio("Navigate", [
        "Overview", "Cost explorer", "Anomaly detection", "Forecasting", "Resource utilization",
        "Recommendations", "Savings simulator", "Import data", "History and settings",
    ])
    if page in ("Overview", "Cost explorer"):
        _overview(frame, currency, title=page)
        if page == "Cost explorer" and not frame.empty:
            st.subheader("Billing records")
            st.dataframe(frame, use_container_width=True)
            interval = st.selectbox("Cost trend interval", ["daily", "weekly", "monthly"])
            trend = cost_trends(frame, interval)
            st.plotly_chart(px.line(trend, x="date", y="cost", title=f"{interval.title()} cost trend"),
                            use_container_width=True)
            dimension = st.selectbox(
                "Group spending by", ["provider", "service", "region", "resource_id"]
            )
            grouped = spending_by(frame, dimension)
            st.plotly_chart(px.bar(grouped, x=dimension, y="cost", title=f"Spend by {dimension}"),
                            use_container_width=True)
    elif page == "Anomaly detection":
        _anomalies(frame)
    elif page == "Forecasting":
        _forecast(frame, currency)
    elif page == "Resource utilization":
        st.title("Resource utilization")
        if frame.empty or not frame[["cpu_utilization", "memory_utilization"]].notna().any().any():
            st.info("No utilization metrics are available in the selected data.")
        else:
            metrics = frame.groupby(["resource_id", "service"], dropna=False)[
                ["cpu_utilization", "memory_utilization"]
            ].mean().reset_index()
            st.dataframe(metrics, use_container_width=True)
            st.plotly_chart(px.bar(metrics, x="resource_id", y=["cpu_utilization", "memory_utilization"],
                                   barmode="group"), use_container_width=True)
    elif page == "Recommendations":
        _recommendations(frame)
    elif page == "Savings simulator":
        _simulator(frame, currency)
    elif page == "Import data":
        _import_page()
    else:
        _history()


if __name__ == "__main__":
    main()
