# Database design

SQLite enforces foreign keys on every application connection. Schema creation is idempotent and records schema versions 1 and 2; initialization applies additive tables and indexes for existing local databases. Data imports, demo generation, recommendation updates, and persisted forecast/savings operations use SQLite transactions where multiple writes are involved.

| Table | Purpose |
|---|---|
| `cloud_accounts` | Provider/account/currency identity |
| `resources` | Account-scoped resource identifiers and descriptive metadata |
| `billing_records` | Actual normalized charges/credits, source, timestamps, and source metadata |
| `usage_metrics` | Optional CPU/memory metrics, one row per billing record |
| `budgets` | User-entered monthly account/currency threshold |
| `import_batches` | Source file digest, source type, filename, and record count |
| `generated_labels` | Synthetic-only scenario ground truth, separate from feature records |
| `anomaly_events` | Persistable alert observations and review state |
| `forecast_runs` | Forecast output, selected model, horizon, and evaluation metrics |
| `recommendations` | Evidence and user-review status |
| `recommendation_feedback` | Historical status changes and notes |
| `application_settings` | Local app values and saved simulator scenarios |
| `savings_scenarios` | Named hypothetical cost comparisons, kept as separate history records |

Date, service, resource, account/date, anomaly date, and recommendation status indexes support common queries. Billing rows have a unique source-record digest; imports are parameterized and exact-file digests prevent duplicate batch imports.

## SQL examples

Service spending by currency is intentionally scoped:

```sql
SELECT currency, service, SUM(cost) AS actual_cost
FROM billing_records
WHERE occurred_at >= ? AND occurred_at < ?
GROUP BY currency, service
ORDER BY currency, actual_cost DESC;
```

Join charges with resource utilization:

```sql
SELECT r.external_id, b.service, b.occurred_at, b.cost,
       u.cpu_utilization, u.memory_utilization
FROM billing_records AS b
JOIN resources AS r ON r.id = b.resource_id
LEFT JOIN usage_metrics AS u ON u.billing_record_id = b.id
WHERE b.account_id = ? AND b.currency = ?;
```

Indexes can be inspected with `EXPLAIN QUERY PLAN SELECT ...`. Multi-row ingestion runs inside `BEGIN`/`COMMIT`; any validation or insertion exception triggers `ROLLBACK`. Demo reset is explicitly confirmed and targets demo batches only. Deleting billing records cascades their optional metrics and labels; deleting a resource preserves billing history by setting its resource reference to null.
