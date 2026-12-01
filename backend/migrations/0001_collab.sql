create table projects (
  id text primary key,
  seq bigint not null default 0,            -- last change_log seq for this project
  created_at timestamptz not null default now()
);

create table entities (
  project_id text not null references projects(id),
  kind text not null,                       -- shape, condition, scope_item, rfi, alternate, addon, question, issue, setting ...
  id text not null,
  data jsonb not null,
  field_versions jsonb not null default '{}',  -- {"field": seq_of_last_change}
  version bigint not null,                  -- seq of last change to any field
  order_key text,                           -- fractional index for ordered kinds
  deleted boolean not null default false,
  primary key (project_id, kind, id)
);

create table change_log (
  project_id text not null references projects(id),
  seq bigint not null,
  ts timestamptz not null default now(),
  actor text not null,
  actor_kind text not null check (actor_kind in ('user','agent','service','system')),
  on_behalf_of text not null default '',
  session_id text not null default '',
  client_op_id text,                        -- idempotency key from the client
  op text not null,                         -- create, update, delete, move, accept, reject
  kind text not null,
  entity_id text not null,
  before jsonb,                             -- only the fields that changed
  after jsonb,
  group_id text,                            -- one agent turn or one user gesture
  primary key (project_id, seq)
);
create unique index change_log_idem on change_log (project_id, client_op_id) where client_op_id is not null;

create table project_members (
  project_id text not null references projects(id),
  user_id text not null,                    -- Clerk user id, or local seat email
  role text not null check (role in ('lead','estimator','reviewer','viewer')),
  added_by text not null,
  added_at timestamptz not null default now(),
  primary key (project_id, user_id)
);

create table checkpoints (
  project_id text not null references projects(id),
  seq bigint not null,
  snapshot jsonb not null,                  -- full projected state at seq
  primary key (project_id, seq)
);
