alter table jobs add column source_stamp text;
create table job_checkpoints (
    job_id uuid not null references jobs(id) on delete cascade,
    key text not null,
    result jsonb not null,
    primary key (job_id, key)
);
