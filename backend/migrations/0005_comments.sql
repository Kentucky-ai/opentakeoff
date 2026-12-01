create table comments (
  project_id text not null references projects(id) on delete cascade,
  id text not null,
  thread_id text not null,
  anchor jsonb not null,
  body text not null,
  author text not null,
  created_at timestamptz not null,
  resolved_at timestamptz,
  resolved_by text not null default '',
  primary key (project_id, id)
);
create index comments_threads on comments (project_id, thread_id, created_at, id);
