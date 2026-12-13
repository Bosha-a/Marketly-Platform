begin;
\ir _support/helpers.psql

select plan(22);

select pg_temp.create_user('lifecycle-a@example.test') as user_a \gset
select pg_temp.create_user('lifecycle-b@example.test') as user_b \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as kit_gone \gset

-- Grants: read own queue, add to it, mark removed; never delete. Tombstones are read-only.
select ok(
  has_table_privilege('authenticated', 'public.brand_asset_cleanup', 'SELECT')
  and has_table_privilege('authenticated', 'public.brand_asset_cleanup', 'INSERT')
  and not has_table_privilege('authenticated', 'public.brand_asset_cleanup', 'DELETE')
  and has_column_privilege('authenticated', 'public.brand_asset_cleanup', 'removed_at', 'UPDATE')
  and not has_column_privilege('authenticated', 'public.brand_asset_cleanup', 'storage_path', 'UPDATE'),
  'authenticated: SELECT, INSERT and UPDATE (removed_at) on brand_asset_cleanup, no DELETE'
);
select ok(
  has_table_privilege('authenticated', 'public.brand_kit_tombstones', 'SELECT')
  and not has_table_privilege('authenticated', 'public.brand_kit_tombstones', 'INSERT, UPDATE, DELETE'),
  'authenticated: SELECT only on brand_kit_tombstones'
);

select pg_temp.authenticate_as(:'user_a'::uuid);

insert into public.brand_kits (id, user_id, name, colors, fonts)
values
  (:'kit_a'::uuid, :'user_a'::uuid, 'Lifecycle Kit',
   '[{"hex":"#111111","role":"primary"}]'::jsonb,
   '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb),
  (:'kit_gone'::uuid, :'user_a'::uuid, 'Doomed Kit',
   '[{"hex":"#222222","role":"primary"}]'::jsonb,
   '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb);

select :'user_a' || '/brand-kits/' || :'kit_a' || '/v1.png' as path_v1 \gset
select :'user_a' || '/brand-kits/' || :'kit_a' || '/v2.png' as path_v2 \gset
select :'user_a' || '/brand-kits/' || :'kit_a' || '/fresh.png' as path_fresh \gset
select :'user_a' || '/brand-kits/' || :'kit_a' || '/live.png' as path_live \gset

insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
values (:'user_a'::uuid, :'kit_a'::uuid, 'primary', :'path_v1', 'image/png', 10, 10, 10);

select is(
  (select count(*)::int from public.brand_asset_cleanup where brand_kit_id = :'kit_a'::uuid),
  0,
  'nothing is queued while a row names the file'
);

-- Repointing the slot queues the displaced file in the same transaction
update public.brand_assets set storage_path = :'path_v2'
where brand_kit_id = :'kit_a'::uuid and kind = 'primary';

select results_eq(
  format('select storage_path from public.brand_asset_cleanup where brand_kit_id = %L and removed_at is null', :'kit_a'),
  array[:'path_v1'],
  'replacing a logo queues the file it displaced'
);

-- A queued path can't be attached again, to any slot
select throws_ok(
  format($q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
            values (%L, %L, 'icon', %L, 'image/png', 10, 10, 10)$q$, :'user_a', :'kit_a', :'path_v1'),
  'P0001', null,
  'a queued path cannot be attached to another slot'
);
select throws_ok(
  format($q$update public.brand_assets set storage_path = %L where brand_kit_id = %L and kind = 'primary'$q$,
         :'path_v1', :'kit_a'),
  'P0001', null,
  'a queued path cannot be put back on its old slot'
);

-- Updates that keep the path queue nothing
update public.brand_assets set width = 20 where brand_kit_id = :'kit_a'::uuid and kind = 'primary';
select is(
  (select count(*)::int from public.brand_asset_cleanup where brand_kit_id = :'kit_a'::uuid),
  1,
  'an update that keeps the path queues nothing'
);

-- Marking removed, and the queue can't be emptied to un-retire a path
update public.brand_asset_cleanup set removed_at = now() where storage_path = :'path_v1';
select is(
  (select count(*)::int from public.brand_asset_cleanup where brand_kit_id = :'kit_a'::uuid and removed_at is null),
  0,
  'a removed entry leaves the pending queue'
);
select throws_ok(
  format('delete from public.brand_asset_cleanup where storage_path = %L', :'path_v1'),
  '42501', null,
  'callers cannot delete queue entries'
);
select throws_ok(
  format($q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
            values (%L, %L, 'icon', %L, 'image/png', 10, 10, 10)$q$, :'user_a', :'kit_a', :'path_v1'),
  'P0001', null,
  'a removed path stays retired'
);

-- Deleting the row queues its file
delete from public.brand_assets where brand_kit_id = :'kit_a'::uuid and kind = 'primary';
select results_eq(
  format('select storage_path from public.brand_asset_cleanup where brand_kit_id = %L and removed_at is null', :'kit_a'),
  array[:'path_v2'],
  'deleting a logo queues its file'
);

-- The fence: an unused path is queued and can't be attached afterwards
with fenced as (
  insert into public.brand_asset_cleanup (storage_path, user_id, brand_kit_id)
  values (:'path_fresh', :'user_a'::uuid, :'kit_a'::uuid)
  returning 1
)
select is((select count(*)::int from fenced), 1, 'fence queues a path no row names');
select throws_ok(
  format($q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
            values (%L, %L, 'icon', %L, 'image/png', 10, 10, 10)$q$, :'user_a', :'kit_a', :'path_fresh'),
  'P0001', null,
  'a write naming a fenced path fails'
);

-- The fence reports a committed write by dropping the insert
insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
values (:'user_a'::uuid, :'kit_a'::uuid, 'light', :'path_live', 'image/png', 10, 10, 10);
with fenced as (
  insert into public.brand_asset_cleanup (storage_path, user_id, brand_kit_id)
  values (:'path_live', :'user_a'::uuid, :'kit_a'::uuid)
  returning 1
)
select is((select count(*)::int from fenced), 0, 'fence inserts nothing for a path a row names');

-- The fence refuses another user's path or a path outside the kit folder
select throws_ok(
  format($q$insert into public.brand_asset_cleanup (storage_path, user_id, brand_kit_id) values (%L, %L, %L)$q$,
         :'user_b' || '/brand-kits/' || :'kit_a' || '/x.png', :'user_b', :'kit_a'),
  '42501', null,
  'callers cannot queue another user''s path'
);
select throws_ok(
  format($q$insert into public.brand_asset_cleanup (storage_path, user_id, brand_kit_id) values (%L, %L, %L)$q$,
         :'user_a' || '/brand-kits/' || :'kit_gone' || '/x.png', :'user_a', :'kit_a'),
  '23514', null,
  'a queued path must sit in its kit''s folder'
);

-- Kit tombstones: a deleted kit's id can't come back, and only its owner sees the tombstone
delete from public.brand_kits where id = :'kit_gone'::uuid;
select is(
  (select count(*)::int from public.brand_kit_tombstones where id = :'kit_gone'::uuid),
  1,
  'owner sees their deleted kit''s tombstone'
);
select is(
  (select count(*)::int from public.brand_kit_tombstones where id = :'kit_a'::uuid),
  0,
  'a live kit has no tombstone'
);
select throws_ok(
  format($q$insert into public.brand_kits (id, user_id, name, colors, fonts)
            values (%L, %L, 'Reborn', '[{"hex":"#333333","role":"primary"}]'::jsonb,
                    '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
         :'kit_gone', :'user_a'),
  'P0001', null,
  'a deleted kit id cannot be reused'
);
select throws_ok(
  format($q$insert into public.brand_kit_tombstones (id, user_id) values (%L, %L)$q$, gen_random_uuid(), :'user_a'),
  '42501', null,
  'callers cannot write tombstones'
);

select pg_temp.authenticate_as(:'user_b'::uuid);
select is(
  (select count(*)::int from public.brand_kit_tombstones where id = :'kit_gone'::uuid),
  0,
  'another user does not see the tombstone'
);
select is(
  (select count(*)::int from public.brand_asset_cleanup where brand_kit_id = :'kit_a'::uuid),
  0,
  'another user does not see the queue'
);

select pg_temp.reset_role();
select * from finish();
rollback;
