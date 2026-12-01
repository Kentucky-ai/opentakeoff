-- Explicit private preferences and deliberately submitted company snapshots.
CREATE TABLE learning_preferences (
    id uuid PRIMARY KEY,
    org_id text NOT NULL,
    user_id text NOT NULL,
    trade text NOT NULL,
    region text NOT NULL,
    value double precision NOT NULL CHECK (value >= 0 AND value <= 100),
    revision integer NOT NULL DEFAULT 1,
    source_kind text NOT NULL CHECK (source_kind IN ('explicit','pattern')),
    request_id uuid NOT NULL,
    request_hash text NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    UNIQUE(org_id,user_id,trade,region),
    UNIQUE(org_id,user_id,request_id),
    FOREIGN KEY(org_id,user_id) REFERENCES learning_settings(org_id,user_id) ON DELETE CASCADE
);
CREATE TABLE learning_preference_versions (
    preference_id uuid NOT NULL REFERENCES learning_preferences(id) ON DELETE CASCADE,
    revision integer NOT NULL,
    value double precision NOT NULL,
    source_kind text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY(preference_id,revision)
);
CREATE INDEX learning_preferences_expiry ON learning_preferences(org_id,expires_at);
CREATE TABLE learning_company_standards (
    id uuid PRIMARY KEY,
    org_id text NOT NULL REFERENCES learning_policy(org_id),
    kind text NOT NULL CHECK(kind IN ('preference','workflow')),
    trade text NOT NULL,
    region text NOT NULL,
    name text NOT NULL,
    revision integer NOT NULL DEFAULT 1,
    current_version integer NOT NULL DEFAULT 1,
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE UNIQUE INDEX learning_company_preference_scope ON learning_company_standards(org_id,trade,region) WHERE kind='preference';
CREATE INDEX learning_company_standards_expiry ON learning_company_standards(org_id,expires_at);
CREATE TABLE learning_standard_versions (
    standard_id uuid NOT NULL REFERENCES learning_company_standards(id) ON DELETE CASCADE,
    version integer NOT NULL,
    content jsonb NOT NULL CHECK(jsonb_typeof(content)='object'),
    approved_by text NOT NULL,
    approved_at timestamptz NOT NULL,
    PRIMARY KEY(standard_id,version)
);
CREATE TABLE learning_standard_pins (
    standard_id uuid NOT NULL REFERENCES learning_company_standards(id) ON DELETE CASCADE,
    revision integer NOT NULL,
    version integer NOT NULL,
    enabled boolean NOT NULL,
    changed_by text NOT NULL,
    changed_at timestamptz NOT NULL,
    PRIMARY KEY(standard_id,revision)
);
CREATE TABLE learning_publication_requests (
    id uuid PRIMARY KEY,
    org_id text NOT NULL,
    user_id text NOT NULL,
    source_kind text NOT NULL CHECK(source_kind IN ('preference','workflow')),
    source_id uuid NOT NULL,
    source_revision integer NOT NULL,
    content jsonb NOT NULL CHECK(jsonb_typeof(content)='object'),
    name text NOT NULL,
    trade text NOT NULL,
    region text NOT NULL,
    request_id uuid NOT NULL,
    request_hash text NOT NULL,
    revision integer NOT NULL DEFAULT 1,
    state text NOT NULL DEFAULT 'PENDING' CHECK(state IN ('PENDING','APPROVED','REJECTED')),
    decision_request_id uuid,
    decision_hash text,
    result jsonb,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    UNIQUE(org_id,user_id,request_id),
    FOREIGN KEY(org_id,user_id) REFERENCES learning_settings(org_id,user_id) ON DELETE CASCADE
);
CREATE INDEX learning_publication_expiry ON learning_publication_requests(org_id,expires_at);
ALTER TABLE learning_workflows DROP CONSTRAINT learning_workflows_source_kind_check;
ALTER TABLE learning_workflows ADD CONSTRAINT learning_workflows_source_kind_check CHECK(source_kind IN ('pattern','teach','company'));
ALTER TABLE learning_workflows ADD COLUMN company_standard_id uuid;
ALTER TABLE learning_workflows ADD COLUMN company_revision integer;
ALTER TABLE learning_workflows ADD COLUMN company_version integer;
