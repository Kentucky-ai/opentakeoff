-- Private execution evidence is separate from collaboration/business activity.
CREATE TABLE IF NOT EXISTS agent_chat_runs (
    run_id text PRIMARY KEY,
    owner_key text NOT NULL,
    request_hash text NOT NULL,
    data jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_chat_runs_owner_updated ON agent_chat_runs (owner_key, updated_at DESC);
