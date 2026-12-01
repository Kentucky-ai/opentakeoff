-- Private canonical previews and one-use human grants. Native history owns undo.
CREATE TABLE learning_workflow_previews (
    id uuid PRIMARY KEY,
    org_id text NOT NULL,
    user_id text NOT NULL,
    workflow_id uuid NOT NULL,
    project_id text NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    request_id uuid NOT NULL,
    request_hash text NOT NULL,
    inputs jsonb NOT NULL,
    preview jsonb NOT NULL,
    binding jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    retain_until timestamptz NOT NULL,
    approval_request_id uuid,
    nonce text,
    approved_at timestamptz,
    apply_request_id uuid,
    apply_hash text,
    receipt jsonb,
    UNIQUE (org_id,user_id,request_id),
    FOREIGN KEY (workflow_id,org_id,user_id) REFERENCES learning_workflows(id,org_id,user_id) ON DELETE CASCADE,
    CHECK ((approval_request_id IS NULL) = (nonce IS NULL)),
    CHECK ((approval_request_id IS NULL) = (approved_at IS NULL)),
    CHECK ((apply_request_id IS NULL) = (receipt IS NULL)),
    CHECK ((apply_hash IS NULL) = (receipt IS NULL))
);
CREATE INDEX learning_workflow_previews_owner ON learning_workflow_previews(org_id,user_id,retain_until);
