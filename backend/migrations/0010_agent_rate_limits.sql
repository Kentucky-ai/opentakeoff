-- Shared per-token operation budget; no raw tokens are stored.
create table agent_rate_limits (
    token_hash text not null,
    minute timestamptz not null,
    operations integer not null,
    primary key(token_hash,minute)
);
