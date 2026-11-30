"""Definición del esquema SQLite para La Información Pública."""

from __future__ import annotations

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    portal_url TEXT NOT NULL,
    muniportales_slug TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL DEFAULT 'muniportales',
    provider_key TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    provider_id TEXT NOT NULL DEFAULT 'muniportales',
    numeral TEXT NOT NULL,
    doc_category TEXT NOT NULL DEFAULT '',
    year INTEGER NOT NULL,
    month INTEGER,
    title_web TEXT NOT NULL,
    source_url TEXT NOT NULL,
    published_at TEXT,
    captured_at TEXT NOT NULL,
    file_size_bytes INTEGER,
    sha256 TEXT,
    local_path TEXT,
    http_status INTEGER,
    period_inside_pdf TEXT,
    updated_inside_pdf TEXT,
    extraction_method TEXT,
    parse_status TEXT NOT NULL DEFAULT 'pending',
    row_count INTEGER NOT NULL DEFAULT 0,
    notes TEXT,
    UNIQUE(entity_id, source_url)
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    normalized_name TEXT NOT NULL,
    raw_name_latest TEXT NOT NULL,
    first_seen_period TEXT,
    last_seen_period TEXT,
    UNIQUE(entity_id, normalized_name)
);

CREATE TABLE IF NOT EXISTS org_units (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    normalized_name TEXT NOT NULL,
    raw_name_latest TEXT NOT NULL,
    UNIQUE(entity_id, normalized_name)
);

CREATE TABLE IF NOT EXISTS directory_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    row_number INTEGER NOT NULL,
    year INTEGER NOT NULL,
    month INTEGER,
    period TEXT,
    person_id INTEGER NOT NULL REFERENCES people(id),
    org_unit_id INTEGER NOT NULL REFERENCES org_units(id),
    raw_name TEXT NOT NULL,
    raw_role TEXT NOT NULL,
    normalized_role TEXT NOT NULL,
    raw_org_unit TEXT NOT NULL,
    office_address TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    extension TEXT NOT NULL DEFAULT '',
    mobile TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    UNIQUE(document_id, page_number, row_number)
);

CREATE TABLE IF NOT EXISTS remuneration_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    entry_index INTEGER NOT NULL,
    page_number INTEGER NOT NULL,
    row_number INTEGER NOT NULL,
    year INTEGER NOT NULL,
    month INTEGER,
    period TEXT,
    record_type TEXT NOT NULL,
    person_id INTEGER NOT NULL REFERENCES people(id),
    org_unit_id INTEGER NOT NULL REFERENCES org_units(id),
    renglon TEXT NOT NULL DEFAULT 'SIN RENGLON',
    raw_name TEXT NOT NULL,
    raw_role TEXT NOT NULL,
    normalized_role TEXT NOT NULL,
    raw_org_unit TEXT NOT NULL,
    sessions_count INTEGER NOT NULL DEFAULT 0,
    dietas_gtq REAL NOT NULL DEFAULT 0.0,
    base_salary_gtq REAL NOT NULL DEFAULT 0.0,
    bonuses_gtq REAL NOT NULL DEFAULT 0.0,
    representation_gtq REAL NOT NULL DEFAULT 0.0,
    total_income_gtq REAL NOT NULL DEFAULT 0.0,
    total_deductions_gtq REAL NOT NULL DEFAULT 0.0,
    net_pay_gtq REAL NOT NULL DEFAULT 0.0,
    viaticos_gtq REAL NOT NULL DEFAULT 0.0,
    raw_total_income TEXT NOT NULL DEFAULT '',
    UNIQUE(document_id, entry_index)
);

CREATE TABLE IF NOT EXISTS budget_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    entry_index INTEGER NOT NULL,
    page_number INTEGER NOT NULL,
    year INTEGER NOT NULL,
    flow_type TEXT NOT NULL,
    account_code TEXT NOT NULL DEFAULT '',
    program_code TEXT NOT NULL DEFAULT '',
    program_name TEXT NOT NULL DEFAULT '',
    subprogram_code TEXT NOT NULL DEFAULT '',
    project_code TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    activity_code TEXT NOT NULL DEFAULT '',
    activity_name TEXT NOT NULL DEFAULT '',
    work_code TEXT NOT NULL DEFAULT '',
    work_name TEXT NOT NULL DEFAULT '',
    renglon TEXT NOT NULL DEFAULT '',
    expense_group TEXT NOT NULL DEFAULT '',
    spending_class TEXT NOT NULL DEFAULT '',
    funding_source TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL,
    anteproyecto_gtq REAL NOT NULL DEFAULT 0.0,
    asignado_gtq REAL NOT NULL DEFAULT 0.0,
    UNIQUE(document_id, entry_index)
);

CREATE TABLE IF NOT EXISTS budget_execution_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    entry_index INTEGER NOT NULL,
    page_number INTEGER NOT NULL,
    year INTEGER NOT NULL,
    month INTEGER,
    period TEXT,
    flow_type TEXT NOT NULL,
    account_code TEXT NOT NULL DEFAULT '',
    program_code TEXT NOT NULL DEFAULT '',
    program_name TEXT NOT NULL DEFAULT '',
    subprogram_code TEXT NOT NULL DEFAULT '',
    project_code TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',
    activity_code TEXT NOT NULL DEFAULT '',
    activity_name TEXT NOT NULL DEFAULT '',
    work_code TEXT NOT NULL DEFAULT '',
    work_name TEXT NOT NULL DEFAULT '',
    renglon TEXT NOT NULL DEFAULT '',
    expense_group TEXT NOT NULL DEFAULT '',
    spending_class TEXT NOT NULL DEFAULT '',
    funding_source TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL,
    asignado_gtq REAL NOT NULL DEFAULT 0.0,
    modificado_gtq REAL NOT NULL DEFAULT 0.0,
    vigente_gtq REAL NOT NULL DEFAULT 0.0,
    compromiso_gtq REAL NOT NULL DEFAULT 0.0,
    devengado_gtq REAL NOT NULL DEFAULT 0.0,
    pagado_gtq REAL NOT NULL DEFAULT 0.0,
    saldo_disponible_gtq REAL NOT NULL DEFAULT 0.0,
    UNIQUE(document_id, entry_index)
);

CREATE TABLE IF NOT EXISTS budget_modification_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    entry_index INTEGER NOT NULL,
    page_number INTEGER NOT NULL,
    year INTEGER NOT NULL,
    month INTEGER,
    period TEXT,
    modification_type TEXT NOT NULL,
    expediente_no TEXT NOT NULL DEFAULT '',
    approval_date TEXT NOT NULL DEFAULT '',
    backing_document TEXT NOT NULL DEFAULT '',
    program_code TEXT NOT NULL DEFAULT '',
    subprogram_code TEXT NOT NULL DEFAULT '',
    project_code TEXT NOT NULL DEFAULT '',
    activity_code TEXT NOT NULL DEFAULT '',
    work_code TEXT NOT NULL DEFAULT '',
    renglon TEXT NOT NULL DEFAULT '',
    funding_source TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    debit_gtq REAL NOT NULL DEFAULT 0.0,
    credit_gtq REAL NOT NULL DEFAULT 0.0,
    UNIQUE(document_id, entry_index)
);

CREATE TABLE IF NOT EXISTS audit_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    entry_id INTEGER,
    numeral TEXT NOT NULL,
    period TEXT,
    page_number INTEGER,
    row_number INTEGER,
    person_id INTEGER REFERENCES people(id),
    finding_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    summary TEXT NOT NULL,
    expected_value TEXT NOT NULL DEFAULT '',
    reported_value TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    verification_score REAL
);

CREATE TABLE IF NOT EXISTS ocr_usage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL REFERENCES entities(id),
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    model TEXT NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    candidates_tokens INTEGER NOT NULL DEFAULT 0,
    thoughts_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ocr_usage_entity_model
    ON ocr_usage_log(entity_id, model);

CREATE INDEX IF NOT EXISTS idx_documents_entity_numeral_year
    ON documents(entity_id, numeral, year);

CREATE INDEX IF NOT EXISTS idx_directory_entity_period
    ON directory_entries(entity_id, period);

CREATE INDEX IF NOT EXISTS idx_directory_person
    ON directory_entries(person_id);

CREATE INDEX IF NOT EXISTS idx_directory_org_unit
    ON directory_entries(org_unit_id);

CREATE INDEX IF NOT EXISTS idx_remun_entity_period
    ON remuneration_entries(entity_id, period);

CREATE INDEX IF NOT EXISTS idx_remun_person
    ON remuneration_entries(person_id);

CREATE INDEX IF NOT EXISTS idx_remun_renglon
    ON remuneration_entries(entity_id, renglon);

CREATE INDEX IF NOT EXISTS idx_remun_org_unit
    ON remuneration_entries(org_unit_id);

CREATE INDEX IF NOT EXISTS idx_budget_entity_year_flow
    ON budget_entries(entity_id, year, flow_type);

CREATE INDEX IF NOT EXISTS idx_budget_exec_entity_period_flow
    ON budget_execution_entries(entity_id, period, flow_type);

CREATE INDEX IF NOT EXISTS idx_budget_exec_entity_year_flow
    ON budget_execution_entries(entity_id, year, flow_type);

CREATE INDEX IF NOT EXISTS idx_budget_exec_class
    ON budget_execution_entries(entity_id, year, spending_class);

CREATE INDEX IF NOT EXISTS idx_budget_mod_entity_period
    ON budget_modification_entries(entity_id, period);

CREATE INDEX IF NOT EXISTS idx_findings_entity_numeral_period
    ON audit_findings(entity_id, numeral, period);

CREATE INDEX IF NOT EXISTS idx_findings_document
    ON audit_findings(document_id);

CREATE INDEX IF NOT EXISTS idx_findings_type
    ON audit_findings(entity_id, finding_type);

CREATE INDEX IF NOT EXISTS idx_findings_entry
    ON audit_findings(entry_id);
"""
