-- Checkpoints created by earlier versions remain readable.
alter table checkpoints add column created_at timestamptz not null default now();
