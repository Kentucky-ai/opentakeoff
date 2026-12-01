-- Per-person "email me when I'm mentioned". Keyed by the stable account id, never a display name.
-- No row means the default (ON). Each tenant has its own database, so this is per tenant.
create table mention_email_prefs (
    user_id text primary key,
    enabled boolean not null,
    updated_at timestamptz not null default now()
);
