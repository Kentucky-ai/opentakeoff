-- Ancillary tenant documents stay outside the canonical project operation log.
create table workspace_documents (
    path text primary key,
    data jsonb not null,
    updated_at timestamptz not null default clock_timestamp()
);
create table workspace_files (
    path text primary key,
    object_key text not null,
    sha256 text not null,
    bytes bigint not null check (bytes >= 0),
    updated_at timestamptz not null default clock_timestamp()
);
create table turn_tokens (
    digest text primary key,
    name text not null,
    user_id text not null,
    expires_at timestamptz not null
);
create table revoked_sessions (
    jti text primary key,
    expires_at timestamptz not null
);
