begin;
\ir _support/helpers.psql

select plan(10);

select pg_temp.create_user('asset-storage-a@example.test') as user_a \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as asset_a \gset
select gen_random_uuid() as gen_a \gset
select gen_random_uuid() as content_a \gset

-- Seed one object per bucket for User A as postgres
insert into storage.objects (bucket_id, name, owner)
values
  ('brand-assets', :'user_a' || '/brand-kits/' || :'kit_a' || '/' || :'asset_a' || '.png', :'user_a'::uuid),
  ('generated-images', :'user_a' || '/' || :'gen_a' || '/' || :'content_a' || '.png', :'user_a'::uuid);

-- Authenticated user A: brand-assets writes are refused, reads still work
select pg_temp.authenticate_as(:'user_a'::uuid);

select is(
  (select count(*)::int from storage.objects where bucket_id = 'brand-assets' and (storage.foldername(name))[1] = :'user_a'),
  1,
  'user A can still select own object in brand-assets'
);

select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('brand-assets', %L)$q$, :'user_a' || '/brand-kits/' || :'kit_a' || '/direct.png'),
  '42501',
  null,
  'user A cannot insert directly into brand-assets even under own prefix'
);

with upd_own as (
  update storage.objects
  set metadata = '{"tampered":true}'::jsonb
  where bucket_id = 'brand-assets' and name like :'user_a' || '/%'
  returning 1
)
select is((select count(*)::int from upd_own), 0, 'user A cannot update own object in brand-assets');

-- Authenticated user A: generated-images accepts files only for a running generation (058)
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/' || :'gen_a' || '/new.png'),
  '42501', null, 'user A cannot insert into generated-images without a running generation'
);

with upd_gen as (
  update storage.objects
  set metadata = '{"ok":true}'::jsonb
  where bucket_id = 'generated-images' and name like :'user_a' || '/%'
  returning 1
)
select is((select count(*)::int from upd_gen), 0, 'user A cannot update own object in generated-images');

select pg_temp.reset_role();
select set_config('storage.allow_delete_query', 'true', true);
select pg_temp.authenticate_as(:'user_a'::uuid);

with del_own_asset as (
  delete from storage.objects
  where bucket_id = 'brand-assets' and name like :'user_a' || '/%'
  returning 1
)
select is((select count(*)::int from del_own_asset), 0, 'user A cannot delete own object in brand-assets');

with del_own_gen as (
  delete from storage.objects
  where bucket_id = 'generated-images' and name = :'user_a' || '/' || :'gen_a' || '/' || :'content_a' || '.png'
  returning 1
)
select is((select count(*)::int from del_own_gen), 1, 'user A can still delete own object in generated-images');

-- Anonymous user is refused on both buckets
select pg_temp.as_anon();

select is_empty(
  $q$select id from storage.objects where bucket_id in ('brand-assets', 'generated-images')$q$,
  'anon sees no objects in brand-assets or generated-images'
);

select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('brand-assets', %L)$q$, :'user_a' || '/anon.png'),
  '42501',
  null,
  'anon cannot insert into brand-assets'
);

select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/anon.png'),
  '42501',
  null,
  'anon cannot insert into generated-images'
);

select * from finish();
rollback;
