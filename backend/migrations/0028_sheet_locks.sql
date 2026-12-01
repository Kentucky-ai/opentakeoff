-- Hard sheet locks: one holder per sheet, renewed by heartbeat, expired by time.
-- Claims (the soft "I'm taking off Drywall on A-201") are ordinary attributed entities
-- (kind 'sheet_claim'); every lock change is also written to the change log as a
-- 'sheet_lock' entity so it appears in activity and history. This table is only the
-- live, expiring enforcement state that apply_ops reads before a sheet write.
create table sheet_locks (
    project_id text not null references projects(id) on delete cascade,
    sheet_id text not null,
    holder_id text not null,
    holder_name text not null,
    lock_id text not null,
    acquired_at timestamptz not null default clock_timestamp(),
    heartbeat_at timestamptz not null default clock_timestamp(),
    expires_at timestamptz not null,
    requests jsonb not null default '[]'::jsonb,
    primary key(project_id, sheet_id)
);
create index sheet_locks_holder on sheet_locks(project_id, holder_id);
