-- Feature 014: start_generation regeneration columns, validation, isolation, limits, and idempotency (D5, D6, D8).
begin;
\ir _support/helpers.psql

select plan(17);

select pg_temp.create_user('sr-a@example.test') as user_a \gset
select pg_temp.create_user('sr-b@example.test') as user_b \gset
select pg_temp.create_user('sr-c@example.test') as user_c \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as kit_b \gset
select gen_random_uuid() as kit_c \gset
select gen_random_uuid() as gen_src_a \gset
select gen_random_uuid() as item_src_a \gset
select gen_random_uuid() as gen_regen_a \gset
select gen_random_uuid() as gen_src_c \gset
select gen_random_uuid() as item_src_c \gset
select gen_random_uuid() as gen_regen_idem \gset
select gen_random_uuid() as gen_src_del \gset
select gen_random_uuid() as item_src_del \gset
select gen_random_uuid() as gen_regen_del \gset

insert into public.brand_kits (id, user_id, name, colors, fonts)
values
  (:'kit_a'::uuid, :'user_a'::uuid, 'Regen Kit A', '[{"hex":"#112233","role":"primary"}]'::jsonb,
   '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb),
  (:'kit_b'::uuid, :'user_b'::uuid, 'Regen Kit B', '[{"hex":"#223344","role":"primary"}]'::jsonb,
   '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb),
  (:'kit_c'::uuid, :'user_c'::uuid, 'Regen Kit C', '[{"hex":"#334455","role":"primary"}]'::jsonb,
   '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb);

select set_config('test.user_a', :'user_a', true);
select set_config('test.user_b', :'user_b', true);
select set_config('test.user_c', :'user_c', true);
select set_config('test.kit_a', :'kit_a', true);
select set_config('test.kit_b', :'kit_b', true);
select set_config('test.kit_c', :'kit_c', true);

create or replace function pg_temp.regen_row(
  p_id uuid,
  p_kit_id uuid,
  p_source_content_id uuid,
  p_scope text
)
returns jsonb
language sql
as $$
  select jsonb_build_object(
    'id', p_id,
    'brand_kit_id', p_kit_id,
    'brand_kit_snapshot', '{"id":"k","name":"Regen Kit"}'::jsonb,
    'platform', 'instagram',
    'provider', 'gemini',
    'text_model', 'gemini-3.5-flash-lite',
    'image_model', 'gemini-nano-banana-2.1',
    'brief', 'Launch our new seasonal blend this Friday.',
    'goal', 'awareness',
    'call_to_action', null,
    'include_hashtags', true,
    'output', 'caption_and_image',
    'logo_overlay', null,
    'prompt_version', 'v1',
    'source_content_id', p_source_content_id,
    'regenerate_scope', p_scope
  );
$$;

-- Seed source items for user A and user C.
select pg_temp.authenticate_as(:'user_a'::uuid);
select is(
  (public.start_generation(pg_temp.regen_row(:'gen_src_a'::uuid, :'kit_a'::uuid, null, null), null, repeat('0', 64)))->>'outcome',
  'created',
  'seed source generation for user A'
);
select is(
  public.finish_generation(
    :'gen_src_a'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', :'item_src_a'::uuid,
      'caption', 'Source caption A',
      'original_caption', 'Source caption A',
      'hashtags', '[]'::jsonb,
      'image_path', null,
      'image_width', null,
      'image_height', null
    )
  ),
  true,
  'finish source item for user A'
);

-- 3-4: D5 - start_generation stores source_content_id and regenerate_scope
select is(
  (public.start_generation(pg_temp.regen_row(:'gen_regen_a'::uuid, :'kit_a'::uuid, :'item_src_a'::uuid, 'caption'), null, repeat('1', 64)))->>'outcome',
  'created',
  'start_generation creates regeneration row (D5)'
);
select ok(
  (
    select source_content_id = :'item_src_a'::uuid
      and regenerate_scope = 'caption'
    from public.generations
    where id = :'gen_regen_a'::uuid
  ),
  'generations row stores source_content_id and regenerate_scope (D5)'
);

-- 5-6: D5 - raises 22023 when exactly one of source_content_id / regenerate_scope is null
select throws_ok(
  format(
    $$ select public.start_generation(%L::jsonb, null, repeat('2', 64)) $$,
    pg_temp.regen_row(gen_random_uuid(), :'kit_a'::uuid, :'item_src_a'::uuid, null)::text
  ),
  '22023', null,
  'start_generation raises 22023 when source_content_id is set without regenerate_scope (D5)'
);
select throws_ok(
  format(
    $$ select public.start_generation(%L::jsonb, null, repeat('3', 64)) $$,
    pg_temp.regen_row(gen_random_uuid(), :'kit_a'::uuid, null, 'caption')::text
  ),
  '22023', null,
  'start_generation raises 22023 when regenerate_scope is set without source_content_id (D5)'
);

-- 7: D5 - invalid regenerate_scope value is refused (23514)
select throws_ok(
  format(
    $$ select public.start_generation(%L::jsonb, null, repeat('4', 64)) $$,
    pg_temp.regen_row(gen_random_uuid(), :'kit_a'::uuid, :'item_src_a'::uuid, 'hashtags')::text
  ),
  '23514', null,
  'invalid regenerate_scope is refused by check constraint (D5)'
);

-- 8-9: D6 - user B cannot use user A's item as source (23503) and cannot read A's generations
select pg_temp.authenticate_as(:'user_b'::uuid);
select throws_ok(
  format(
    $$ select public.start_generation(%L::jsonb, null, repeat('5', 64)) $$,
    pg_temp.regen_row(gen_random_uuid(), :'kit_b'::uuid, :'item_src_a'::uuid, 'both')::text
  ),
  '23503', null,
  'user B cannot start regeneration referencing user A''s item (D6)'
);
select is(
  (select count(*)::int from public.generations where id = :'gen_regen_a'::uuid),
  0,
  'user B cannot read user A''s regeneration row (D6)'
);

-- 10: Deleting source content nulls generations.source_content_id while leaving regenerate_scope intact
select pg_temp.authenticate_as(:'user_a'::uuid);
select public.finish_generation(:'gen_regen_a'::uuid, 'failed', '{"code":"provider.timeout","message":"Timeout","details":{}}'::jsonb, null);
select public.start_generation(pg_temp.regen_row(:'gen_src_del'::uuid, :'kit_a'::uuid, null, null), null, repeat('6', 64));
select public.finish_generation(
  :'gen_src_del'::uuid,
  'succeeded',
  null,
  jsonb_build_object(
    'id', :'item_src_del'::uuid,
    'caption', 'To delete',
    'original_caption', 'To delete',
    'hashtags', '[]'::jsonb,
    'image_path', null,
    'image_width', null,
    'image_height', null
  )
);
select public.start_generation(pg_temp.regen_row(:'gen_regen_del'::uuid, :'kit_a'::uuid, :'item_src_del'::uuid, 'image'), null, repeat('7', 64));
delete from public.content_items where id = :'item_src_del'::uuid;
select ok(
  (
    select source_content_id is null and regenerate_scope = 'image'
    from public.generations
    where id = :'gen_regen_del'::uuid
  ),
  'deleting source content nulls source_content_id while keeping regenerate_scope'
);

-- 10b: provenance is admission-only; owner writes cannot rewrite it (generations_guard_transition)
select throws_ok(
  format(
    $$ update public.generations set regenerate_scope = 'both' where id = %L::uuid $$,
    :'gen_regen_del'
  ),
  'P0001', 'generation.immutable',
  'owner cannot change regenerate_scope after admission'
);
select throws_ok(
  format(
    $$ update public.generations set source_content_id = %L::uuid where id = %L::uuid $$,
    :'item_src_a', :'gen_regen_del'
  ),
  'P0001', 'generation.immutable',
  'owner cannot set source_content_id after admission'
);

-- 11-15: D8 - idempotency, concurrent limit, and per-minute limit apply to regeneration rows
select pg_temp.reset_role();
insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output, prompt_version, status, finished_at, created_at
) values (
  :'gen_src_c'::uuid, :'user_c'::uuid, :'kit_c'::uuid, '{"id":"k","name":"Kit C"}'::jsonb, 'instagram', 'gemini',
  'm1', 'm2', 'User C source brief text.', 'awareness', true, 'caption_and_image', 'v1', 'succeeded',
  now() - interval '120 seconds', now() - interval '120 seconds'
);
insert into public.content_items (
  id, user_id, generation_id, platform, provider, text_model, image_model,
  caption, original_caption, hashtags, image_path, image_width, image_height, brand_kit_snapshot
) values (
  :'item_src_c'::uuid, :'user_c'::uuid, :'gen_src_c'::uuid, 'instagram', 'gemini', 'm1', 'm2',
  'Source C', 'Source C', array[]::text[], null, null, null, '{"id":"k","name":"Kit C"}'::jsonb
);

select pg_temp.authenticate_as(:'user_c'::uuid);
select is(
  (public.start_generation(pg_temp.regen_row(:'gen_regen_idem'::uuid, :'kit_c'::uuid, :'item_src_c'::uuid, 'caption'), 'regen-idem-0001', repeat('a', 64)))->>'outcome',
  'created',
  'first keyed regeneration is created (D8)'
);
select is(
  (public.start_generation(pg_temp.regen_row(gen_random_uuid(), :'kit_c'::uuid, :'item_src_c'::uuid, 'caption'), 'regen-idem-0001', repeat('a', 64)))->>'outcome',
  'replayed',
  'same key and hash replays regeneration row (D8)'
);
select is(
  (public.start_generation(pg_temp.regen_row(gen_random_uuid(), :'kit_c'::uuid, :'item_src_c'::uuid, 'image'), 'regen-idem-0001', repeat('b', 64)))->>'outcome',
  'key_reused',
  'same key with different hash returns key_reused (D8)'
);

-- Fill up to 3 active jobs total, then 4th regeneration is concurrent-limited.
select public.start_generation(pg_temp.regen_row(gen_random_uuid(), :'kit_c'::uuid, :'item_src_c'::uuid, 'caption'), null, repeat('c', 64));
select public.start_generation(pg_temp.regen_row(gen_random_uuid(), :'kit_c'::uuid, :'item_src_c'::uuid, 'caption'), null, repeat('d', 64));
select is(
  (public.start_generation(pg_temp.regen_row(gen_random_uuid(), :'kit_c'::uuid, :'item_src_c'::uuid, 'caption'), null, repeat('e', 64)))->>'outcome',
  'rate_limited.concurrent',
  'concurrent limit of 3 applies to regeneration rows (D8)'
);

-- Seed 7 more recent terminal rows (3 active + 7 terminal = 10 in last 60s) -> per-minute limit wins.
select pg_temp.reset_role();
insert into public.generations (
  user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output, prompt_version, status, finished_at, created_at
)
select
  :'user_c'::uuid, :'kit_c'::uuid, '{"id":"k","name":"Kit C"}'::jsonb, 'instagram', 'gemini',
  'm1', 'm2', 'Recent row filling 60s window.', 'awareness', true, 'caption_and_image', 'v1',
  'succeeded', now() - interval '10 seconds', now() - interval '10 seconds'
from generate_series(1, 7);

select pg_temp.authenticate_as(:'user_c'::uuid);
select is(
  (public.start_generation(pg_temp.regen_row(gen_random_uuid(), :'kit_c'::uuid, :'item_src_c'::uuid, 'caption'), null, repeat('f', 64)))->>'outcome',
  'rate_limited.per_minute',
  'per-minute limit of 10 applies to regeneration rows (D8)'
);

select * from finish();
rollback;
