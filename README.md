# CloudSpend

**A local-first cloud cost analysis and decision-support application.**

**Live demo:** [Open CloudSpend](https://cloudspread.streamlit.app/)

CloudSpend uses synthetic records or a user's mapped billing CSV to explore spending, flag unusual observations, forecast near-term costs, investigate resource utilization, and compare hypothetical savings scenarios. The application uses a local SQLite database and does not connect to, control, or modify cloud-provider resources.

> **Prototype notice:** Generated data and model output are for demonstration and decision support. An alert is not proof of waste, fraud, or an operational fault. Simulated savings are not guaranteed.

## 1. Problem statement

Cloud bills can be difficult to understand from raw line items. Changes in service spend can be hard to notice, and cost totals alone do not explain whether a resource is unusually expensive or underused. This project combines data analysis, basic machine learning, and relational persistence in an inspectable local application.

## 2. Why CloudSpend is useful

- Turn supported billing CSV columns into normalized records and inspect validation feedback before import.
- Explore historical cost by time period, service, provider, region, and resource, while keeping currencies separate.
- Compare an understandable rolling statistical detector with an Isolation Forest detector.
- Forecast costs using a recent-average baseline and linear trend regression, evaluated on chronological holdout data.
- Record investigation recommendations, review statuses, forecasts, and hypothetical savings scenarios.
- Demonstrate data engineering and modeling concepts without API keys, a cloud account, or a paid service.

## 3. Real-world example

Imagine a team's daily billing export shows that one compute resource's cost rose sharply compared with its own preceding history. A user can import those billing rows, filter to the relevant account and currency, review the statistical and Isolation Forest evidence, and check any available CPU or memory metrics. If utilization remains consistently low, CloudSpend can suggest that the owner investigate the workload and availability requirements. The owner can then record a hypothetical alternative monthly cost in the simulator.

This is an illustrative workflow, not a claim that CloudSpend connects to a provider, detects every real anomaly, or achieves a particular saving.

## 4. Main features

- Overview dashboard with database-derived actual spend, daily average, record count, month-to-date change, service cost drivers, metric coverage, and configured monthly budget threshold.
- Cost explorer with interactive service/provider/account/date filters; daily, weekly, and monthly trends; and spend groupings.
- CSV preview and field mapping; timestamp, cost, utilization, required-field, duplicate, file-size, and malformed-file checks; transactional SQLite import.
- Currency-specific views; currencies are not converted or silently added together.
- Deterministic synthetic generator with selectable spike, gradual increase, weekend usage, storage growth, missing-metric, credit, short-history, and low-utilization scenarios.
- Rolling statistical and Isolation Forest anomaly detection with supporting context and reviewable/persistable anomaly events.
- Daily cost forecasts with a chronological MAE/RMSE holdout comparison, a recent-average baseline, simple residual-based uncertainty range, and a month-end projection.
- Rule-based recommendations that describe why a resource merits investigation, without asserting that low CPU alone proves waste or inventing a savings amount.
- What-if monthly and annual cost comparisons, saved locally as named scenarios. The calculation can show negative savings when a proposed cost is higher.
- SQLite history for imports, generated labels, recommendations/feedback, anomaly reviews, forecasts, budgets, and scenarios.
- All data processing is local after installation. There are **no implemented cloud-provider integrations**.

## 5. System architecture

CloudSpend is a single-process Streamlit application. Its UI calls modular Python functions for ingestion, analytics, machine learning, recommendations, and SQLite operations.

```mermaid
flowchart LR
    Demo[Demo generator] --> SQLite[(Local SQLite)]
    CSV[User-selected CSV] --> Map[Mapping and validation]
    Map --> SQLite
    SQLite --> UI[Streamlit UI]
    UI --> Analytics[Cost analytics]
    UI --> Anomalies[Anomaly detection]
    UI --> Forecast[Forecasting]
    UI --> Decisions[Recommendations and what-if scenarios]
    Analytics --> SQLite
    Anomalies --> SQLite
    Forecast --> SQLite
    Decisions --> SQLite
```

## 6. Technology stack

| Area | Technology |
|---|---|
| Application | Python, Streamlit |
| Data processing | pandas, NumPy |
| Charts | Plotly |
| Anomaly detection and forecasting | scikit-learn |
| Relational persistence | SQLite via Python's standard `sqlite3` module |
| Automated tests | pytest |

## 7. Data analysis component

The analysis functions compute actual totals, daily averages, daily/weekly/monthly aggregations, month-to-date changes, and spending groups from queried records. The UI provides filters for date range, service, provider, account, and currency. Region, service, provider, and resource groupings are available through the explorer.

Imported cost values can include negative credits/refunds. A manually configured monthly budget is compared with actual month-to-date spend; the current dashboard warns at 80% of the threshold and indicates when it is exceeded. It does not claim a budget overrun forecast.

## 8. Machine learning component

### Anomaly detection

- **Statistical baseline:** for each resource, compare an observation with a rolling mean and standard deviation from prior observations. Sensitivity is configurable.
- **Isolation Forest:** use cost, cost change, weekday, and available usage/CPU/memory features. Train from the initial resource history and score subsequent points; a resource without the minimum history is not scored.
- Ground-truth scenario labels are stored separately in `generated_labels` and are not model inputs. When labeled demo examples include both classes, the UI reports precision, recall, F1, and a confusion matrix for the detectors.
- Isolation Forest decision scores are not calibrated probabilities.

### Forecasting

Costs are summed by UTC day and absent dates in the observed interval are filled with zero. At least 14 days are required. A chronological holdout is used to compare a recent seven-day-average baseline with linear regression using MAE and RMSE. The lower-holdout-MAE candidate is selected for the requested horizon. A simple 90th-percentile absolute holdout residual is shown as a range; it is not a calibrated prediction interval.

Further detail: [ML methodology](docs/ML_METHODOLOGY.md).

## 9. DBMS and relational database design

The default database is `data/cloudspend.db`. SQLite enforces foreign keys and stores linked cloud accounts, resources, billing rows, usage metrics, budgets, import batches, anomaly events, forecast runs, recommendations, feedback, settings, and savings scenarios. Generated labels live in a separate table so they can support demo evaluation without leaking into model features.

Imports use parameterized statements and transactions. A file digest prevents an exact file from being imported twice. Schema initialization is idempotent; this prototype does not yet provide a general-purpose migration framework for arbitrary future schema versions.

Further detail and example SQL: [database design](docs/DATABASE_DESIGN.md).

## 10. Data sources and CSV import

CloudSpend supports:

1. **Synthetic demonstration data**, produced locally by the included deterministic generator.
2. **User-provided CSV billing exports**, imported only after the user maps source columns.

The required normalized inputs are timestamp, service, and cost. Optional inputs include provider, account identifier, resource identifier/type, region, currency, quantity/unit, and CPU/memory utilization. The app does not download or upload billing exports. It does not include AWS, Azure, Google Cloud, or other provider SDK/API integrations.

An imported original row is retained as source metadata in SQLite for auditing. The uploaded CSV file is not copied to a separate persistent file. Treat the SQLite database as sensitive whenever it contains real billing information.

## 11. Project directory structure

```text
cloudspread/
├── app.py
├── config.py
├── requirements.txt
├── README.md
├── .gitignore
├── database/
│   ├── db.py
│   └── schema.sql
├── data/
│   ├── generated/       # Local generated files; ignored by Git
│   ├── imported/        # Local import artifacts; ignored by Git
│   └── samples/         # Optional safe examples; ignored by Git
├── src/
│   ├── analytics.py
│   ├── demo_data.py
│   ├── ingestion/csv_loader.py
│   ├── ml/
│   │   ├── anomaly_detection.py
│   │   └── forecasting.py
│   ├── recommendations.py
│   ├── savings.py
│   └── ui.py
├── scripts/
│   ├── generate_demo_data.py
│   └── run_tests.py
├── tests/
└── docs/
    ├── ARCHITECTURE.md
    ├── DATABASE_DESIGN.md
    ├── ML_METHODOLOGY.md
    └── TESTING.md
```

## 12. Installation and setup

Python 3.14.2 was used to verify the project. Python 3.11 or newer is intended; install dependencies from `requirements.txt` into a virtual environment.

## 13. Windows PowerShell commands

From the project directory:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If Python 3.14 is not installed, substitute another installed compatible version, such as `py -3.12`. No environment variables or `.env` file are required.

## 14. How to run the application

```powershell
streamlit run app.py
```

Streamlit prints the local URL in the terminal. The app initializes the SQLite schema automatically.

## 15. Generate or reset demo data

Generate the default 120-day synthetic history:

```powershell
python scripts\generate_demo_data.py --days 120 --seed 42
```

Select specific scenarios:

```powershell
python scripts\generate_demo_data.py --days 120 --seed 42 --scenarios sudden_spike weekend_usage credit
```

To explicitly replace existing demo records:

```powershell
python scripts\generate_demo_data.py --days 120 --seed 42 --reset-demo
```

The reset option deletes generated demo records only; it does not target imported rows. In the UI, demo generation and reset are available under **History and settings**; reset requires a confirmation checkbox. A repeated identical demo batch is not added again.

## 16. How to run tests

```powershell
python -m pytest -q
```

Or:

```powershell
python scripts\run_tests.py
```

Tests use temporary SQLite databases rather than the default user database.

## 17. Example workflow

1. Generate demo history and launch the app.
2. Review total actual spend, month-to-date change, and cost drivers.
3. Filter the explorer by service/account/date and choose a weekly or monthly view.
4. Run the rolling baseline and Isolation Forest; inspect their evidence and demo-only evaluation.
5. Forecast the next 7–60 days, inspect holdout metrics and uncertainty, and save the run.
6. Review and save recommendations; record feedback after investigation.
7. Compare a hypothetical monthly price in the savings simulator and save the scenario.
8. Set an account's monthly budget and review the actual threshold status.
9. Optionally map and import a CSV from a provider billing export.

## 18. Evaluation methodology

Anomaly metrics are calculated only when demo labels exist and both ground-truth classes are represented. They measure agreement against the synthetic label rules, not expected accuracy on real billing exports.

Forecast evaluation holds out later observations chronologically. MAE and RMSE are calculated for both the recent-average baseline and the linear regression candidate. The candidate with lower holdout MAE is selected. Metrics depend on the dataset and are displayed at runtime; this README does not claim benchmark scores or accuracy.

More detail: [testing notes](docs/TESTING.md) and [ML methodology](docs/ML_METHODOLOGY.md).

## 19. Limitations

- No direct cloud-provider integration, credentials, automatic resource changes, or cloud deployment is implemented.
- CSV schemas and provider-specific billing semantics differ; users must map columns and verify their data.
- Different currencies are filtered separately, not converted.
- Forecasting is a simple daily aggregate model; it does not explicitly model contracts, discounts, taxes, holidays, or provider-specific billing rules.
- Uncertainty ranges are residual-based and not calibrated guarantees.
- Recommendation rules are investigation prompts. Pricing and savings estimates are not inferred from provider catalogs.
- The savings simulator's baseline uses the resource's most recent up-to-30 billing records as a comparison input. Its results are hypothetical, not a guaranteed saving.
- Demo-label model evaluation does not establish real-world quality.
- Authentication, multi-user access, and a general schema migration framework are not included.

## 20. Security and privacy

- Billing-data processing and SQLite persistence are local; billing rows are not sent to external services.
- No cloud credentials, API tokens, or passwords are required.
- Uploaded files are constrained by extension and size, parsed as CSV, and never executed.
- SQL statements use parameters. CSV import writes are transactional.
- `.gitignore` excludes local environment files, virtual environments, SQLite databases, logs, generated/imported data, and Python caches. Do not commit real billing exports or a populated local database.
- Keep backups and access to `data/cloudspend.db` protected as sensitive billing information.

## 21. Zero-cost local usage

CloudSpend requires no paid APIs, AI service, cloud account, external database, GPU, Docker, or subscription. Python packages are open-source dependencies. Initial dependency installation may access package indexes; after dependencies are installed, application processing runs locally and does not require a network connection.

## 22. Future improvements

Potential next steps, not currently implemented:

- Provider-specific CSV presets and stronger schema profiles.
- Backtesting across multiple chronological windows and additional seasonality-aware baselines.
- Anomaly event deduplication and richer review workflows.
- Better forecast calibration and budget projection evaluation.
- Optional provider integrations with explicit read-only permissions and local credential handling.
- A formal versioned migration framework and configurable retention/export tools.

## 23. License information

No license has been selected or included. Until a license is added, the source is **not granted an open-source reuse license**; do not assume permission to redistribute or modify it. Add a license only after choosing terms appropriate for the project owner.

## 24. Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Database design](docs/DATABASE_DESIGN.md)
- [ML methodology](docs/ML_METHODOLOGY.md)
- [Testing](docs/TESTING.md)
