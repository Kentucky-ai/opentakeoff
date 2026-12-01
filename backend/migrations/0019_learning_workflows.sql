-- Explicitly saved personal drafts; no workflow execution or approval grants.
CREATE TABLE learning_workflows (
    id uuid PRIMARY KEY,
    org_id text NOT NULL,
    user_id text NOT NULL,
    request_id uuid NOT NULL,
    request_hash text NOT NULL,
    name text NOT NULL,
    revision integer NOT NULL DEFAULT 1,
    enabled boolean NOT NULL DEFAULT true,
    definition jsonb NOT NULL CHECK (jsonb_typeof(definition)='object'),
    source_kind text NOT NULL CHECK (source_kind IN ('pattern','teach')),
    source_digest text NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    UNIQUE (org_id,user_id,request_id),
    UNIQUE (id,org_id,user_id),
    FOREIGN KEY (org_id,user_id) REFERENCES learning_settings(org_id,user_id) ON DELETE CASCADE
);
CREATE TABLE learning_workflow_versions (
    workflow_id uuid NOT NULL,
    org_id text NOT NULL,
    user_id text NOT NULL,
    revision integer NOT NULL,
    name text NOT NULL,
    enabled boolean NOT NULL,
    definition jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (workflow_id,revision),
    FOREIGN KEY (workflow_id,org_id,user_id) REFERENCES learning_workflows(id,org_id,user_id) ON DELETE CASCADE
);
CREATE INDEX learning_workflows_owner_expiry ON learning_workflows(org_id,user_id,expires_at);
