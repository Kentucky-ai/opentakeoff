-- Compatibility labels/payloads for named snapshots; canonical state is checkpointed at seq.
create table named_checkpoints (
    project_id text not null references projects(id) on delete cascade,
    id text not null,
    seq bigint not null,
    record jsonb not null,
    primary key(project_id,id)
);
