-- Legacy business commands keep their validation/decision replay while browser retries are safe.
alter table change_log add column request_hash text;
create table http_operation_receipts (
    project_id text not null references projects(id) on delete cascade,
    client_op_id text not null,
    actor_key text not null,
    request_hash text not null,
    seq bigint not null,
    response bytea not null,
    created_at timestamptz not null default now(),
    primary key(project_id, client_op_id)
);
