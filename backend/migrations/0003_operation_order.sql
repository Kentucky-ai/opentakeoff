-- Creation order must travel with replayed operations, independently of current entities.
alter table change_log add column order_key text;

-- Recover legacy creation keys where the log/current entity still supplies them.
update change_log c set order_key = coalesce(
    (select m.before ->> 'order_key' from change_log m
     where m.project_id=c.project_id and m.kind=c.kind and m.entity_id=c.entity_id
       and m.seq>c.seq and m.op='move'
       and not exists (select 1 from change_log later where later.project_id=c.project_id
         and later.kind=c.kind and later.entity_id=c.entity_id and later.seq>c.seq
         and later.seq<m.seq and later.op in ('create','delete'))
     order by m.seq limit 1),
    (select e.order_key from entities e where e.project_id=c.project_id and e.kind=c.kind and e.id=c.entity_id
       and not exists (select 1 from change_log later where later.project_id=c.project_id
         and later.kind=c.kind and later.entity_id=c.entity_id and later.seq>c.seq
         and later.op in ('create','delete'))))
where c.op='create';
