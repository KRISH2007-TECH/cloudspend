CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS cloud_accounts (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    account_identifier TEXT NOT NULL,
    currency TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(provider, account_identifier, currency)
);

CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY,
    content_digest TEXT NOT NULL UNIQUE,
    filename TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK(source_type IN ('import', 'demo')),
    record_count INTEGER NOT NULL DEFAULT 0,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS resources (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES cloud_accounts(id) ON DELETE CASCADE,
    external_id TEXT NOT NULL,
    service TEXT NOT NULL,
    resource_type TEXT,
    region TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(account_id, external_id)
);

CREATE TABLE IF NOT EXISTS billing_records (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES cloud_accounts(id),
    resource_id INTEGER REFERENCES resources(id) ON DELETE SET NULL,
    import_batch_id INTEGER REFERENCES import_batches(id) ON DELETE SET NULL,
    occurred_at TEXT NOT NULL,
    service TEXT NOT NULL,
    region TEXT,
    cost REAL NOT NULL,
    currency TEXT NOT NULL,
    usage_quantity REAL,
    usage_unit TEXT,
    source TEXT NOT NULL CHECK(source IN ('import', 'demo')),
    source_record_hash TEXT NOT NULL UNIQUE,
    original_record TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS usage_metrics (
    id INTEGER PRIMARY KEY,
    billing_record_id INTEGER NOT NULL UNIQUE REFERENCES billing_records(id) ON DELETE CASCADE,
    cpu_utilization REAL CHECK(cpu_utilization IS NULL OR (cpu_utilization >= 0 AND cpu_utilization <= 100)),
    memory_utilization REAL CHECK(memory_utilization IS NULL OR (memory_utilization >= 0 AND memory_utilization <= 100))
);

CREATE TABLE IF NOT EXISTS generated_labels (
    billing_record_id INTEGER PRIMARY KEY REFERENCES billing_records(id) ON DELETE CASCADE,
    scenario_label TEXT NOT NULL,
    is_anomaly INTEGER NOT NULL CHECK(is_anomaly IN (0, 1))
);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES cloud_accounts(id) ON DELETE CASCADE,
    amount REAL NOT NULL CHECK(amount > 0),
    currency TEXT NOT NULL,
    period TEXT NOT NULL DEFAULT 'monthly',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(account_id, period)
);

CREATE TABLE IF NOT EXISTS anomaly_events (
    id INTEGER PRIMARY KEY,
    billing_record_id INTEGER REFERENCES billing_records(id) ON DELETE SET NULL,
    resource_id INTEGER REFERENCES resources(id) ON DELETE SET NULL,
    observed_at TEXT NOT NULL,
    observed_cost REAL NOT NULL,
    expected_cost REAL,
    method TEXT NOT NULL,
    score REAL NOT NULL,
    severity TEXT NOT NULL,
    evidence TEXT NOT NULL,
    detected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    review_status TEXT NOT NULL DEFAULT 'needs review'
        CHECK(review_status IN ('open', 'accepted', 'rejected', 'resolved', 'needs review'))
);

CREATE TABLE IF NOT EXISTS forecast_runs (
    id INTEGER PRIMARY KEY,
    account_id INTEGER REFERENCES cloud_accounts(id) ON DELETE SET NULL,
    currency TEXT NOT NULL,
    model_name TEXT NOT NULL,
    horizon_days INTEGER NOT NULL,
    projected_total REAL NOT NULL,
    mae REAL,
    rmse REAL,
    forecast_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS recommendations (
    id INTEGER PRIMARY KEY,
    resource_id INTEGER REFERENCES resources(id) ON DELETE SET NULL,
    category TEXT NOT NULL,
    evidence TEXT NOT NULL,
    next_step TEXT NOT NULL,
    estimated_monthly_impact REAL,
    confidence TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
        CHECK(status IN ('open', 'accepted', 'rejected', 'resolved', 'needs review')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS recommendation_feedback (
    id INTEGER PRIMARY KEY,
    recommendation_id INTEGER NOT NULL REFERENCES recommendations(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS application_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS savings_scenarios (
    id INTEGER PRIMARY KEY,
    resource_id INTEGER REFERENCES resources(id) ON DELETE SET NULL,
    scenario_name TEXT NOT NULL,
    currency TEXT NOT NULL,
    baseline_monthly_cost REAL NOT NULL CHECK(baseline_monthly_cost >= 0),
    proposed_monthly_cost REAL NOT NULL CHECK(proposed_monthly_cost >= 0),
    estimated_monthly_savings REAL NOT NULL,
    estimated_annual_savings REAL NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_billing_date ON billing_records(occurred_at);
CREATE INDEX IF NOT EXISTS idx_billing_service ON billing_records(service);
CREATE INDEX IF NOT EXISTS idx_billing_resource ON billing_records(resource_id);
CREATE INDEX IF NOT EXISTS idx_billing_account_date ON billing_records(account_id, occurred_at);
CREATE INDEX IF NOT EXISTS idx_anomaly_date ON anomaly_events(observed_at);
CREATE INDEX IF NOT EXISTS idx_recommendations_status ON recommendations(status);
CREATE INDEX IF NOT EXISTS idx_savings_resource ON savings_scenarios(resource_id, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_anomaly_record_method
    ON anomaly_events(billing_record_id, method);
