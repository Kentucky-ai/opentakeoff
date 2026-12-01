-- Stable identities keep financial conflict ownership across display-name changes.
alter table change_log add column actor_id text not null default '';
alter table change_log add column on_behalf_of_id text not null default '';
