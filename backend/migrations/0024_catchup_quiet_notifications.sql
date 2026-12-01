-- "Since you left": where each person last was in a project, server-side and per account.
-- baseline_seq is the change-log sequence the catch-up compares from (where the person left off,
-- or where they last marked themselves caught up); last_seq/last_at track the visit in progress.
-- sheets maps sheet id -> the sequence at which that person last opened the sheet on the canvas.
create table project_visits (
    project_id text not null references projects(id) on delete cascade,
    user_id text not null,
    baseline_seq bigint not null,
    baseline_at timestamptz not null default now(),
    last_seq bigint not null,
    last_at timestamptz not null default now(),
    sheets jsonb not null default '{}',
    primary key (project_id, user_id)
);

-- Low-noise notifications: a burst of the same event collapses into one row (count), a snooze
-- hides a row until a time and is cancelled by new activity on the same collapse key.
alter table notifications add column collapse_key text;
alter table notifications add column count integer not null default 1;
alter table notifications add column updated_at timestamptz not null default now();
alter table notifications add column snoozed_until timestamptz;
create index notifications_collapse on notifications(user_id, collapse_key) where collapse_key is not null and read_at is null;

-- Per-person notification preferences, keyed by the stable account id. No row means the defaults.
create table notification_prefs (
    user_id text primary key,
    prefs jsonb not null default '{}',
    updated_at timestamptz not null default now()
);
