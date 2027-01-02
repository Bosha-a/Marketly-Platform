-- Feature 013: generated_image_cleanup table, triggers, RLS, and function grants (D3–D8).
begin;
\ir _support/helpers.psql
select pg_temp.allow_client_inserts();

select plan(18);

select pg_temp.create_user('cleanup-a@example.test') as user_a \gset
select pg_temp.create_user('cleanup-b@example.test') as user_b \gset
select pg_temp.create_user('cleanup-del@example.test') as user_del \gset
select gen_random_uuid() as gen_a1 \gset
select gen_random_uuid() as gen_a2 \gset
select gen_random_uuid() as gen_del \gset
select gen_random_uuid() as item_single \gset
select gen_random_uuid() as item_shared_1 \gset
select gen_random_uuid() as item_shared_2 \gset
select gen_random_uuid() as item_upd \gset
select gen_random_uuid() as item_del \gset

select :'user_a' || '/' || :'gen_a1' || '/' || :'item_single' || '.png' as path_single \gset
select :'user_a' || '/' || :'gen_a1' || '/shared.png' as path_shared \gset
select :'user_del' || '/' || :'gen_del' || '/gone.png' as path_del \gset

-- 1-2: table privileges for authenticated and anon, plus private function execute revokes (D7, D8)
select ok(
  has_table_privilege('authenticated', 'public.generated_image_cleanup', 'SELECT')
  and not has_table_privilege('authenticated', 'public.generated_image_cleanup', 'INSERT')
  and not has_table_privilege('authenticated', 'public.generated_image_cleanup', 'DELETE')
  and has_column_privilege('authenticated', 'public.generated_image_cleanup', 'removed_at', 'UPDATE')
  and not has_column_privilege('authenticated', 'public.generated_image_cleanup', 'storage_path', 'UPDATE')
  and not has_table_privilege('anon', 'public.generated_image_cleanup', 'SELECT, INSERT, UPDATE, DELETE'),
  'authenticated has SELECT and UPDATE(removed_at) only; anon has no access (D7)'
);

select is_empty(
  $q$
  select p.oid::regprocedure::text, r.rolname
  from pg_proc p
  join pg_namespace n on n.oid = p.pronamespace
  cross join (values ('public'), ('anon'), ('authenticated')) as r(rolname)
  where n.nspname = 'private'
    and p.proname in ('lock_generated_image_path', 'retire_generated_image', 'refuse_retired_generated_image')
    and (
      case r.rolname
        when 'public' then has_function_privilege('public', p.oid, 'EXECUTE')
        else has_function_privilege(r.rolname, p.oid, 'EXECUTE')
      end
    )
  $q$,
  'private cleanup functions are not executable by public, anon, or authenticated (D8)'
);

-- 3: path-prefix check rejects a foreign prefix
select throws_ok(
  format(
    $q$insert into public.generated_image_cleanup (storage_path, user_id) values (%L, %L)$q$,
    :'user_b' || '/gen/img.png', :'user_a'
  ),
  '23514', null,
  'generated_image_cleanup rejects a foreign user prefix'
);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output, prompt_version, status
)
values
  (:'gen_a1'::uuid, :'user_a'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Cleanup test brief one.', 'awareness', true, 'caption_and_image', 'v1', 'succeeded'),
  (:'gen_a2'::uuid, :'user_a'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Cleanup test brief two.', 'awareness', true, 'caption_and_image', 'v1', 'succeeded'),
  (:'gen_del'::uuid, :'user_del'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Cleanup test brief del.', 'awareness', true, 'caption_and_image', 'v1', 'succeeded');

insert into public.content_items (
  id, user_id, generation_id, platform, provider, text_model, image_model,
  caption, original_caption, hashtags, image_path, image_width, image_height, brand_kit_snapshot
)
values
  (:'item_single'::uuid, :'user_a'::uuid, :'gen_a1'::uuid, 'instagram', 'gemini', 'fake-text-gemini', 'fake-image-gemini',
   'Single image', 'Single image', array[]::text[], :'path_single', 1080, 1350, '{"id":"k","name":"Kit"}'::jsonb),
  (:'item_shared_1'::uuid, :'user_a'::uuid, :'gen_a1'::uuid, 'instagram', 'gemini', 'fake-text-gemini', 'fake-image-gemini',
   'Shared image 1', 'Shared image 1', array[]::text[], :'path_shared', 1080, 1350, '{"id":"k","name":"Kit"}'::jsonb),
  (:'item_shared_2'::uuid, :'user_a'::uuid, :'gen_a2'::uuid, 'instagram', 'gemini', 'fake-text-gemini', 'fake-image-gemini',
   'Shared image 2', 'Shared image 2', array[]::text[], :'path_shared', 1080, 1350, '{"id":"k","name":"Kit"}'::jsonb),
  (:'item_upd'::uuid, :'user_a'::uuid, :'gen_a1'::uuid, 'instagram', 'gemini', 'fake-text-gemini', 'fake-image-gemini',
   'Update target', 'Update target', array[]::text[], null, null, null, '{"id":"k","name":"Kit"}'::jsonb),
  (:'item_del'::uuid, :'user_del'::uuid, :'gen_del'::uuid, 'instagram', 'gemini', 'fake-text-gemini', 'fake-image-gemini',
   'Account delete image', 'Account delete image', array[]::text[], :'path_del', 1080, 1350, '{"id":"k","name":"Kit"}'::jsonb);

select pg_temp.authenticate_as(:'user_a'::uuid);

-- 4-5: deleting shared item 1 queues nothing while item 2 still names path_shared (D4); deleting last queues once (D3)
delete from public.content_items where id = :'item_shared_1'::uuid;
select is(
  (select count(*)::int from public.generated_image_cleanup where storage_path = :'path_shared'),
  0,
  'deleting an item whose image another row names queues nothing (D4)'
);

delete from public.content_items where id = :'item_shared_2'::uuid;
select results_eq(
  format('select storage_path from public.generated_image_cleanup where storage_path = %L and removed_at is null', :'path_shared'),
  array[:'path_shared'],
  'deleting the last item using a shared path queues it once (D3)'
);

-- 6: deleting unshared item queues path_single once (D3)
delete from public.content_items where id = :'item_single'::uuid;
select results_eq(
  format('select storage_path from public.generated_image_cleanup where storage_path = %L and removed_at is null', :'path_single'),
  array[:'path_single'],
  'deleting an unshared item queues its image path once (D3)'
);

-- 7-8: insert or update to a queued path fails with P0001 (D5)
select throws_ok(
  format(
    $q$insert into public.content_items (
       user_id, generation_id, platform, provider, text_model, image_model,
       caption, original_caption, hashtags, image_path, image_width, image_height, brand_kit_snapshot
     ) values (%L, %L, 'instagram', 'gemini', 'fake-text-gemini', 'fake-image-gemini',
       'Reuse attempt', 'Reuse attempt', array[]::text[], %L, 1080, 1350, '{"id":"k","name":"Kit"}'::jsonb)$q$,
    :'user_a', :'gen_a1', :'path_single'
  ),
  'P0001', null,
  'inserting a content_item with a queued image_path raises P0001 (D5)'
);

select pg_temp.reset_role();
select throws_ok(
  format(
    $q$update public.content_items set image_path = %L, image_width = 1080, image_height = 1350 where id = %L$q$,
    :'path_single', :'item_upd'
  ),
  'P0001', null,
  'updating a content_item to a queued image_path raises P0001 (D5)'
);

-- 9-12: owner marks removed_at; removed path stays retired; owner cannot insert or delete cleanup rows (D5, D7)
select pg_temp.authenticate_as(:'user_a'::uuid);
select lives_ok(
  format($$ update public.generated_image_cleanup set removed_at = now() where storage_path = %L $$, :'path_single'),
  'owner can mark own cleanup entry removed_at'
);
select throws_ok(
  format(
    $q$insert into public.content_items (
       user_id, generation_id, platform, provider, text_model, image_model,
       caption, original_caption, hashtags, image_path, image_width, image_height, brand_kit_snapshot
     ) values (%L, %L, 'instagram', 'gemini', 'fake-text-gemini', 'fake-image-gemini',
       'After removal', 'After removal', array[]::text[], %L, 1080, 1350, '{"id":"k","name":"Kit"}'::jsonb)$q$,
    :'user_a', :'gen_a1', :'path_single'
  ),
  'P0001', null,
  'a removed path stays retired and cannot be attached (D5)'
);
select throws_ok(
  format($$ insert into public.generated_image_cleanup (storage_path, user_id) values (%L, %L) $$, :'user_a' || '/x/y.png', :'user_a'),
  '42501', null,
  'authenticated cannot insert into generated_image_cleanup (D7)'
);
select throws_ok(
  format($$ delete from public.generated_image_cleanup where storage_path = %L $$, :'path_single'),
  '42501', null,
  'authenticated cannot delete from generated_image_cleanup (D7)'
);

-- 13-16: user B cannot see or update A's entries; anon has no access (D7)
select pg_temp.authenticate_as(:'user_b'::uuid);
select is(
  (select count(*)::int from public.generated_image_cleanup where user_id = :'user_a'::uuid),
  0,
  'user B cannot read A''s cleanup rows (D7)'
);
with upd as (
  update public.generated_image_cleanup set removed_at = null where storage_path = :'path_single'
  returning 1
)
select is((select count(*)::int from upd), 0, 'user B updates 0 of A''s cleanup rows (D7)');

select pg_temp.reset_role();
select ok(
  (select removed_at is not null from public.generated_image_cleanup where storage_path = :'path_single'),
  'A''s removed_at was untouched by B'
);

set local role anon;
select throws_ok(
  $$ select storage_path from public.generated_image_cleanup $$,
  '42501', null,
  'anon has no access to generated_image_cleanup (D7)'
);

-- 17: deleting auth user cascades content_items without queueing cleanup (D6)
select pg_temp.reset_role();
delete from auth.users where id = :'user_del'::uuid;
select is(
  (select count(*)::int from public.generated_image_cleanup where storage_path = :'path_del'),
  0,
  'deleting the auth user queues nothing (D6)'
);

select has_index(
  'public', 'content_items', 'content_items_image_path_idx',
  'the retire trigger looks paths up by index, not by scanning every tenant'
);

select * from finish();
rollback;
