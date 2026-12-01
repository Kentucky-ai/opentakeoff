-- Opt-in learning is tenant-local, owner-private and separate from ordinary audit.
CREATE TABLE learning_policy (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    org_id text NOT NULL UNIQUE,
    enabled boolean NOT NULL DEFAULT false,
    revision integer NOT NULL DEFAULT 1,
    retention_days integer NOT NULL DEFAULT 30 CHECK (retention_days BETWEEN 7 AND 90),
    updated_by text NOT NULL,
    updated_at timestamptz NOT NULL
);
CREATE TABLE learning_settings (
    org_id text NOT NULL REFERENCES learning_policy(org_id),
    user_id text NOT NULL,
    state text NOT NULL CHECK (state IN ('DISABLED', 'ENABLED', 'PAUSED', 'REVOKED')),
    revision integer NOT NULL DEFAULT 1,
    consent_version text,
    consent_at timestamptz,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (org_id, user_id)
);
CREATE TABLE teaching_sessions (
    id uuid PRIMARY KEY,
    org_id text NOT NULL,
    user_id text NOT NULL,
    project_id text NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    state text NOT NULL CHECK (state IN ('RECORDING','PAUSED_AUTO','FINISHED_DRAFT','DISCARDED','EXPIRED')),
    started_at timestamptz NOT NULL,
    last_activity_at timestamptz NOT NULL,
    lease_expires_at timestamptz NOT NULL,
    deadline_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    action_count integer NOT NULL DEFAULT 0 CHECK (action_count BETWEEN 0 AND 100),
    stop_reason text,
    FOREIGN KEY (org_id, user_id) REFERENCES learning_settings(org_id, user_id) ON DELETE CASCADE
);
CREATE UNIQUE INDEX teaching_one_active ON teaching_sessions(org_id,user_id) WHERE state='RECORDING';
CREATE INDEX teaching_expiration ON teaching_sessions(expires_at);
CREATE TABLE learning_events (
    id uuid PRIMARY KEY,
    org_id text NOT NULL,
    user_id text NOT NULL,
    project_id text NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    project_seq bigint NOT NULL,
    event_type text NOT NULL,
    action_version integer NOT NULL DEFAULT 1,
    parameters jsonb NOT NULL CHECK (jsonb_typeof(parameters)='object'),
    entity_id text NOT NULL,
    occurred_at timestamptz NOT NULL,
    retention_until timestamptz NOT NULL,
    consent_version text NOT NULL,
    teaching_session_id uuid REFERENCES teaching_sessions(id) ON DELETE SET NULL,
    FOREIGN KEY (org_id, user_id) REFERENCES learning_settings(org_id, user_id) ON DELETE CASCADE,
    UNIQUE (project_id, project_seq, event_type)
);
CREATE INDEX learning_events_owner_time ON learning_events(org_id,user_id,occurred_at);
CREATE INDEX learning_events_retention ON learning_events(retention_until);
