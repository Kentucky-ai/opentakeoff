-- Awareness/exclusion for large actions, independent of normal entity editing.
create table locks (
    project_id text not null references projects(id) on delete cascade,
    name text not null,
    holder text not null,
    holder_name text not null,
    lease_id text not null,
    expires_at timestamptz not null,
    primary key(project_id,name)
);
