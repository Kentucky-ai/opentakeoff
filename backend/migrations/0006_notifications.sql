-- Mention alerts and SMTP delivery are committed with the comment that created them.
create table notifications (
    user_id text not null,
    id text not null,
    project_id text not null references projects(id) on delete cascade,
    kind text not null,
    ref jsonb not null,
    created_at timestamptz not null default now(),
    read_at timestamptz,
    email_state text not null default 'pending' check (email_state in ('pending','sent','cancelled','failed')),
    email_attempts integer not null default 0,
    email_next_at timestamptz not null default now(),
    email_sent_at timestamptz,
    primary key(user_id,id)
);
create index notifications_unread on notifications(user_id,created_at desc) where read_at is null;
create index notifications_email on notifications(email_next_at) where email_state='pending';
