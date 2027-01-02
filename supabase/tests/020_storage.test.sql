begin;
\ir _support/helpers.psql

select plan(16);

select pg_temp.create_user('storage-a@example.test') as user_a \gset
select pg_temp.create_user('storage-b@example.test') as user_b \gset

select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as asset_a \gset
select gen_random_uuid() as gen_a \gset
select gen_random_uuid() as content_a \gset

-- Both buckets exist and are private
select is(
  (select public from storage.buckets where id = 'brand-assets'),
  false,
  'brand-assets bucket exists and is private'
);
select is(
  (select public from storage.buckets where id = 'generated-images'),
  false,
  'generated-images bucket exists and is private'
);

select ok(
  (select not ('image/svg+xml' = any (allowed_mime_types)) from storage.buckets where id = 'brand-assets'),
  'brand-assets does not accept SVG'
);

-- Seed one object per bucket for User A as postgres
insert into storage.objects (bucket_id, name, owner)
values
  ('brand-assets', :'user_a' || '/brand-kits/' || :'kit_a' || '/' || :'asset_a' || '.png', :'user_a'::uuid),
  ('generated-images', :'user_a' || '/' || :'gen_a' || '/' || :'content_a' || '.png', :'user_a'::uuid);

-- User A can see A's objects in both buckets
select pg_temp.authenticate_as(:'user_a'::uuid);
select is(
  (select count(*)::int from storage.objects where bucket_id in ('brand-assets', 'generated-images') and (storage.foldername(name))[1] = :'user_a'),
  2,
  'user A can select own objects in both buckets'
);

-- User B cannot list/select, insert, update, or delete A's objects
select pg_temp.authenticate_as(:'user_b'::uuid);

select is_empty(
  format('select id from storage.objects where bucket_id = %L and name like %L', 'brand-assets', :'user_a' || '/%'),
  'user B cannot select or list A objects in brand-assets'
);
select is_empty(
  format('select id from storage.objects where bucket_id = %L and name like %L', 'generated-images', :'user_a' || '/%'),
  'user B cannot select or list A objects in generated-images'
);

select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('brand-assets', %L)$q$, :'user_a' || '/x.png'),
  '42501', null, 'user B cannot upload under A prefix in brand-assets'
);
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/x.png'),
  '42501', null, 'user B cannot upload under A prefix in generated-images'
);

with upd_assets as (
  update storage.objects
  set name = :'user_b' || '/stolen.png'
  where bucket_id = 'brand-assets' and name like :'user_a' || '/%'
  returning 1
)
select is((select count(*)::int from upd_assets), 0, 'user B cannot update/rename A object in brand-assets');

with upd_gen as (
  update storage.objects
  set metadata = '{"tampered":true}'::jsonb
  where bucket_id = 'generated-images' and name like :'user_a' || '/%'
  returning 1
)
select is((select count(*)::int from upd_gen), 0, 'user B cannot update A object in generated-images');

-- B cannot upload directly into brand-assets even under B's own prefix (API-only writes).
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('brand-assets', %L)$q$, :'user_b' || '/own.png'),
  '42501', null, 'user B cannot upload directly to brand-assets under own prefix'
);

-- B has no running generation, so B can't upload even under B's own prefix, and can't rename files.
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_b' || '/own.png'),
  '42501', null, 'user B cannot upload to generated-images without a running generation'
);
select pg_temp.reset_role();
insert into storage.objects (bucket_id, name, owner)
values ('generated-images', :'user_b' || '/own.png', :'user_b'::uuid);
select pg_temp.authenticate_as(:'user_b'::uuid);
with moved as (
  update storage.objects set name = :'user_a' || '/planted.png'
  where bucket_id = 'generated-images' and name = :'user_b' || '/own.png'
  returning 1
)
select is((select count(*)::int from moved), 0, 'user B cannot move own object into A prefix');

select pg_temp.reset_role();
select set_config('storage.allow_delete_query', 'true', true);
select pg_temp.authenticate_as(:'user_b'::uuid);

with del_assets as (
  delete from storage.objects
  where bucket_id = 'brand-assets' and name like :'user_a' || '/%'
  returning 1
)
select is((select count(*)::int from del_assets), 0, 'user B cannot delete A object in brand-assets');

with del_gen as (
  delete from storage.objects
  where bucket_id = 'generated-images' and name like :'user_a' || '/%'
  returning 1
)
select is((select count(*)::int from del_gen), 0, 'user B cannot delete A object in generated-images');

-- anon sees nothing in storage.objects
select pg_temp.as_anon();
select is_empty(
  $q$select id from storage.objects where bucket_id in ('brand-assets', 'generated-images')$q$,
  'anon sees no objects in private buckets'
);

select * from finish();
rollback;
