create table workspace_events (
    id bigserial primary key,
    path text not null,
    data jsonb not null,
    bytes integer not null check(bytes >= 0)
);
create index workspace_events_path on workspace_events(path,id);
create table assistant_turns (
    id text primary key,
    user_id text not null,
    stopped boolean not null default false,
    expires_at timestamptz not null default clock_timestamp()+interval '30 minutes'
);
create table login_failures (
    key text not null,
    at timestamptz not null default clock_timestamp()
);
create index login_failures_key on login_failures(key,at);
