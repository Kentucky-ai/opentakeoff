create table jobs (
    id uuid primary key,
    project_id text not null references projects(id) on delete cascade,
    kind text not null,
    args jsonb not null,
    actor jsonb,
    base_rev bigint not null,
    action_lease jsonb,
    state text not null check(state in ('queued','running','done','error')),
    message text not null default '',
    started timestamptz not null default clock_timestamp(),
    finished timestamptz,
    owner text,
    lease_until timestamptz,
    attempt integer not null default 0
);
create unique index jobs_one_active_project on jobs(project_id) where state in ('queued','running');
create index jobs_claim on jobs(started) where state in ('queued','running');
