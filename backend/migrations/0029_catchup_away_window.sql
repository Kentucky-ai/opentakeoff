-- "Since you left" covers only what changed while the person was away. until_seq is the change-log sequence at the
-- moment they came back (or marked themselves caught up): the catch-up window is (baseline_seq, until_seq]. Changes
-- after until_seq happened while they were present (their heartbeat kept the visit open) and are never news.
-- A row written before this column existed reads as nothing to catch up on until the person next leaves.
alter table project_visits add column until_seq bigint;
