begin;
\ir _support/helpers.psql
select pg_temp.allow_client_inserts();

select plan(7);

select pg_temp.create_user('xref-a@example.test') as user_a \gset
select pg_temp.create_user('xref-b@example.test') as user_b \gset

select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as gen_a \gset
select gen_random_uuid() as gen_b \gset
select gen_random_uuid() as content_a_src \gset
select gen_random_uuid() as content_a_regen \gset

-- Seed A's kit, generation, source content item, and regenerated content item
insert into public.brand_kits (id, user_id, name, colors, fonts)
values (:'kit_a'::uuid, :'user_a'::uuid, 'XRef Kit A', '[{"hex":"#111111","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, brief, goal, include_hashtags, output, prompt_version,
  status, created_at, finished_at
)
values (
  :'gen_a'::uuid,
  :'user_a'::uuid,
  :'kit_a'::uuid,
  '{"id":"00000000-0000-0000-0000-000000000001","name":"XRef Kit A"}'::jsonb,
  'instagram', 'gemini', 'gemini-3.5-flash-lite',
  'Cross-tenant test brief for user A.', 'awareness', true, 'caption', 'v1',
  -- Finished and older than 60 s, so its owner may delete it (feature 012 delete policy).
  'succeeded', now() - interval '2 minutes', now() - interval '2 minutes'
);

insert into public.content_items (
  id, user_id, generation_id, platform, provider, text_model,
  caption, original_caption, brand_kit_snapshot
)
values (
  :'content_a_src'::uuid, :'user_a'::uuid, :'gen_a'::uuid,
  'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Src', 'Src', '{}'::jsonb
);

insert into public.content_items (
  id, user_id, generation_id, source_content_id, platform, provider, text_model,
  caption, original_caption, brand_kit_snapshot
)
values (
  :'content_a_regen'::uuid, :'user_a'::uuid, :'gen_a'::uuid, :'content_a_src'::uuid,
  'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Regen', 'Regen', '{}'::jsonb
);

-- Seed B's own generation so B can attempt pointing content_items.source_content_id at A
insert into public.generations (
  id, user_id, brand_kit_snapshot, platform, provider,
  text_model, brief, goal, include_hashtags, output, prompt_version
)
values (
  :'gen_b'::uuid, :'user_b'::uuid, '{}'::jsonb,
  'instagram', 'gemini', 'gemini-3.5-flash-lite',
  'Cross-tenant test brief for user B.', 'awareness', true, 'caption', 'v1'
);

-- As B, every cross-owner FK insert throws 23503
select pg_temp.authenticate_as(:'user_b'::uuid);

select throws_ok(
  format(
    $q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
       values (%L, %L, 'primary', %L, 'image/png', 10, 10, 10)$q$,
    :'user_b', :'kit_a', :'user_b' || '/brand-kits/' || :'kit_a' || '/a.png'
  ),
  '23503', null, 'brand_assets rejects cross-tenant brand_kit_id with 23503'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version)
       values (%L, %L, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Valid brief text here', 'awareness', true, 'caption', 'v1')$q$,
    :'user_b', :'kit_a'
  ),
  '23503', null, 'generations rejects cross-tenant brand_kit_id with 23503'
);

select throws_ok(
  format(
    $q$insert into public.content_items (user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot)
       values (%L, %L, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cap', 'Cap', '{}'::jsonb)$q$,
    :'user_b', :'gen_a'
  ),
  '23503', null, 'content_items rejects cross-tenant generation_id with 23503'
);

select throws_ok(
  format(
    $q$insert into public.content_items (user_id, generation_id, source_content_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot)
       values (%L, %L, %L, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cap', 'Cap', '{}'::jsonb)$q$,
    :'user_b', :'gen_b', :'content_a_src'
  ),
  '23503', null, 'content_items rejects cross-tenant source_content_id with 23503'
);

-- As A, deleting A's kit keeps A's generation and snapshot with brand_kit_id = null
select pg_temp.authenticate_as(:'user_a'::uuid);

delete from public.brand_kits where id = :'kit_a'::uuid;
select ok(
  (
    select brand_kit_id is null
      and user_id = :'user_a'::uuid
      and brand_kit_snapshot->>'name' = 'XRef Kit A'
    from public.generations
    where id = :'gen_a'::uuid
  ),
  'deleting brand_kit nulls generations.brand_kit_id and preserves snapshot and user_id'
);

-- Deleting source content item sets source_content_id to null on regenerated item
delete from public.content_items where id = :'content_a_src'::uuid;
-- Count the row too: a deleted row would also read as NULL.
select is(
  (
    select count(*)::int
    from public.content_items
    where id = :'content_a_regen'::uuid and source_content_id is null
  ),
  1,
  'deleting source content_item keeps the regenerated item and nulls its source_content_id'
);

-- Deleting generation cascades to its content_items
delete from public.generations where id = :'gen_a'::uuid;
select is(
  (select count(*)::int from public.content_items where generation_id = :'gen_a'::uuid),
  0,
  'deleting generation cascades to its content_items'
);

select * from finish();
rollback;
