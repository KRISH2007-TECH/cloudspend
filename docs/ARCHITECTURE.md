# Architecture

CloudSpend is a single-process, local Streamlit application.

```mermaid
flowchart TD
    UI[Streamlit pages] --> Ingestion[CSV validation and normalization]
    UI --> Analytics[Cost analytics]
    UI --> ML[Anomaly detection and forecasting]
    UI --> Rec[Recommendations and savings]
    Generator[Deterministic demo generator] --> DB[(SQLite)]
    Ingestion --> DB
    Analytics --> DB
    ML --> DB
    Rec --> DB
```

`app.py` starts the UI. `src/ui.py` contains page orchestration. Core logic is separated into ingestion, analytics, ML, demo data, recommendations, and savings modules. `database/schema.sql` is the reproducible schema; `database/db.py` owns database connections, transactions, and shared persistence operations.

All records are queried by currency before display. Imported and synthetic records have explicit source labels. Ground-truth labels are persisted separately and excluded from the feature list. Demo scenario selection is configurable by the UI or generator CLI. No cloud SDK or remote API is involved.

## Local data flow

```mermaid
sequenceDiagram
    participant User
    participant UI
    participant Validator
    participant SQLite
    User->>UI: Select local CSV and map fields
    UI->>Validator: Validate and normalize preview
    Validator-->>UI: Rows, errors, warnings
    User->>UI: Confirm import
    UI->>SQLite: Parameterized multi-table transaction
    SQLite-->>UI: Insert count or rollback
```

SQLite lives at `data/cloudspend.db` by default. The database file and imported billing data are private local data; users should apply their normal device and backup protections.
