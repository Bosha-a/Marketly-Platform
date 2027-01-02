-- Security audit 2027-01-02: direct client writes, size limits, storage allowance, key-check limit.
begin;
\ir _support/helpers.psql

select plan(21);

select pg_temp.create_user('limits-a@example.test') as user_a \gset
select gen_random_uuid() as gen_run \gset
select gen_random_uuid() as gen_done \gset
select gen_random_uuid() as item \gset
select gen_random_uuid() as img \gset

create function pg_temp.insert_gen(p_user uuid, p_id uuid, p_status text, p_snapshot jsonb, p_model text)
returns void language sql as $$
  insert into public.generations (
    id, user_id, brand_kit_snapshot, platform, provider, text_model, brief, goal,
    include_hashtags, output, prompt_version, status
  ) values (
    p_id, p_user, p_snapshot, 'instagram', 'gemini', p_model, 'Limits test brief.', 'awareness',
    true, 'caption', 'v1', p_status
  );
$$;
select pg_temp.insert_gen(:'user_a'::uuid, :'gen_run'::uuid, 'running', '{}', 'm');
select pg_temp.insert_gen(:'user_a'::uuid, :'gen_done'::uuid, 'succeeded', '{}', 'm');

-- 1-2: no direct inserts
select pg_temp.authenticate_as(:'user_a'::uuid);
select throws_ok(
  format($q$select pg_temp.insert_gen(%L, gen_random_uuid(), 'queued', '{}', 'm')$q$, :'user_a'),
  '42501', 'generation.admission_only', 'a client cannot insert a generation directly'
);
select throws_ok(
  format($q$insert into public.content_items (user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot)
    values (%L, %L, 'instagram', 'gemini', 'm', 'x', 'x', '{}')$q$, :'user_a', :'gen_run'),
  '42501', 'content.finish_only', 'a client cannot insert a post directly'
);

-- 3-8: one file, in the right place, for a running generation
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/' || :'gen_done' || '/' || :'img' || '.png'),
  '42501', null, 'no upload for a finished generation'
);
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/' || gen_random_uuid() || '/' || :'img' || '.png'),
  '42501', null, 'no upload for an unknown generation'
);
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/' || :'gen_run' || '/junk.bin'),
  '42501', null, 'no upload under another file name'
);
select lives_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/' || :'gen_run' || '/' || :'img' || '.png'),
  'the running generation can store its image'
);
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/' || :'gen_run' || '/' || gen_random_uuid() || '.png'),
  '42501', null, 'a generation stores only one image'
);
select is(public.image_storage_full(), false, 'storage is not full yet');

-- 9-10: 1 GB per user
select pg_temp.reset_role();
select set_config('storage.allow_delete_query', 'true', true);
delete from storage.objects where name like :'user_a' || '/%';
insert into storage.objects (bucket_id, name, owner, metadata)
values ('generated-images', :'user_a' || '/old/big.png', :'user_a'::uuid, '{"size":1073741824}');
select pg_temp.authenticate_as(:'user_a'::uuid);
select is(public.image_storage_full(), true, 'storage is full at 1 GB');
select throws_ok(
  format($q$insert into storage.objects (bucket_id, name) values ('generated-images', %L)$q$, :'user_a' || '/' || :'gen_run' || '/' || :'img' || '.png'),
  '42501', null, 'no upload once storage is full'
);

-- 11-12: finish_generation still works, and closes the door behind it
select is(
  public.finish_generation(:'gen_run'::uuid, 'succeeded', null, jsonb_build_object(
    'id', :'item'::uuid, 'caption', 'c', 'original_caption', 'c', 'hashtags', '[]'::jsonb)),
  true, 'finish_generation still saves a post'
);
select throws_ok(
  format($q$insert into public.content_items (user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot)
    values (%L, %L, 'instagram', 'gemini', 'm', 'x', 'x', '{}')$q$, :'user_a', :'gen_done'),
  '42501', 'content.finish_only', 'no direct insert after finish_generation in the same transaction'
);

-- 13-16: size limits
select pg_temp.reset_role();
select throws_ok(
  format($q$select pg_temp.insert_gen(%L, gen_random_uuid(), 'queued', jsonb_build_object('a', repeat('x', 40000)), 'm')$q$, :'user_a'),
  '23514', null, 'an oversized snapshot is refused'
);
select throws_ok(
  format($q$select pg_temp.insert_gen(%L, gen_random_uuid(), 'queued', '{}', '../other')$q$, :'user_a'),
  '23514', null, 'a model id with a path in it is refused'
);
select throws_ok(
  format($q$insert into public.generations (user_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version, status, error)
    values (%L, '{}', 'instagram', 'gemini', 'm', 'Limits test brief.', 'awareness', true, 'caption', 'v1', 'failed', jsonb_build_object('m', repeat('x', 9000)))$q$, :'user_a'),
  '23514', null, 'an oversized error is refused'
);
select throws_ok(
  format($q$insert into public.brand_asset_cleanup (storage_path, user_id, brand_kit_id) values (repeat('x', 301), %L, gen_random_uuid())$q$, :'user_a'),
  '23514', null, 'an oversized cleanup path is refused'
);

-- 17-21: key checks
set local role service_role;
select is((select max(private.admit_credential_check(:'user_a'::uuid)) from generate_series(1, 10)), 0, 'ten key checks are allowed');
select ok(private.admit_credential_check(:'user_a'::uuid) between 1 and 60, 'the eleventh must wait');
reset role;
update private.credential_checks set window_started_at = now() - interval '61 seconds' where user_id = :'user_a'::uuid;
set local role service_role;
select is(private.admit_credential_check(:'user_a'::uuid), 0, 'checks are allowed again after a minute');
reset role;
select ok(not has_function_privilege('authenticated', 'private.admit_credential_check(uuid)', 'EXECUTE'), 'clients cannot call the key-check counter');
select ok(not has_table_privilege('authenticated', 'private.credential_checks', 'SELECT,INSERT,UPDATE,DELETE'), 'clients cannot touch the key-check table');

select * from finish();
rollback;
