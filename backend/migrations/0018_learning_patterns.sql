-- Private, non-executable suggestions. No cross-user or cross-company aggregation.
ALTER TABLE learning_settings ADD COLUMN suggestions_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE learning_settings ADD COLUMN analysis_after timestamptz;
ALTER TABLE learning_settings ADD COLUMN suggestion_after timestamptz;
ALTER TABLE learning_settings ADD COLUMN suggestion_source_after timestamptz;
ALTER TABLE learning_settings ADD COLUMN analysis_failures integer NOT NULL DEFAULT 0;
ALTER TABLE learning_settings ADD COLUMN analysis_error text;
ALTER TABLE learning_events ADD CONSTRAINT learning_events_scoped_id UNIQUE(id,org_id,user_id);
ALTER TABLE learning_events ADD COLUMN capture_scope text;

CREATE TABLE learning_patterns (
    id uuid PRIMARY KEY,
    org_id text NOT NULL,
    user_id text NOT NULL,
    signature text NOT NULL,
    steps jsonb NOT NULL CHECK (jsonb_typeof(steps)='array'),
    state text NOT NULL DEFAULT 'SUGGESTED' CHECK (state IN ('SUGGESTED','SAVED_DRAFT','DISMISSED')),
    revision integer NOT NULL DEFAULT 1,
    occurrence_count integer NOT NULL CHECK (occurrence_count >= 3),
    project_count integer NOT NULL CHECK (project_count >= 2),
    source_count integer NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    UNIQUE (org_id,user_id,signature),
    UNIQUE (id,org_id,user_id),
    FOREIGN KEY (org_id,user_id) REFERENCES learning_settings(org_id,user_id) ON DELETE CASCADE
);
CREATE TABLE learning_pattern_evidence (
    pattern_id uuid NOT NULL,
    event_id uuid NOT NULL,
    org_id text NOT NULL,
    user_id text NOT NULL,
    occurrence integer NOT NULL,
    PRIMARY KEY (pattern_id,event_id),
    FOREIGN KEY (pattern_id,org_id,user_id) REFERENCES learning_patterns(id,org_id,user_id) ON DELETE CASCADE,
    FOREIGN KEY (event_id,org_id,user_id) REFERENCES learning_events(id,org_id,user_id) ON DELETE CASCADE
);
CREATE TABLE learning_pattern_dismissals (
    org_id text NOT NULL,
    user_id text NOT NULL,
    signature text NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (org_id,user_id,signature),
    FOREIGN KEY (org_id,user_id) REFERENCES learning_settings(org_id,user_id) ON DELETE CASCADE
);
CREATE INDEX learning_patterns_expiry ON learning_patterns(expires_at);
CREATE INDEX learning_pattern_evidence_event ON learning_pattern_evidence(event_id);
