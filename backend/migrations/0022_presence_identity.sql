-- Identity colour per project member (assigned from a curated palette, never hashed) and the per-person
-- "Allow teammates to follow me" preference that presence enforces on the server.
alter table project_members add column color text;
create unique index project_members_color on project_members (project_id, color) where color is not null;
-- Backfill: existing members take the curated colours in the order they joined. Members past the twelfth
-- (rare) are given generated colours by collab.identity_colors.ensure the first time the team is read.
with ordered as (
  select project_id, user_id, row_number() over (partition by project_id order by added_at, user_id) as n
  from project_members
)
update project_members m set color = (array['#3b6ab0','#c2477e','#2e7d32','#826035','#765ed4','#cb422a',
                                             '#26736f','#ba269d','#7f751a','#a74e44','#8a5a9e','#0f6f8f'])[o.n]
from ordered o where o.project_id = m.project_id and o.user_id = m.user_id and o.n <= 12;
-- No row means the default: teammates may follow. Keyed by the stable account id, never a display name.
create table presence_prefs (
  user_id text primary key,
  allow_follow boolean not null,
  updated_at timestamptz not null default now()
);
