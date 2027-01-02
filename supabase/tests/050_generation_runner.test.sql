begin;
\ir _support/helpers.psql
select pg_temp.allow_client_inserts();

select plan(20);

select pg_temp.create_user('gen-a@example.test') as user_a \gset
select pg_temp.create_user('gen-b@example.test') as user_b \gset

select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as gen_ok \gset
select gen_random_uuid() as gen_partial \gset
select gen_random_uuid() as gen_fail \gset
select gen_random_uuid() as gen_cancel_q \gset
select gen_random_uuid() as gen_cancel_r \gset
select gen_random_uuid() as gen_race \gset

insert into public.brand_kits (id, user_id, name, colors, fonts)
values (
  :'kit_a'::uuid,
  :'user_a'::uuid,
  'Runner Kit',
  '[{"hex":"#112233","role":"primary"}]'::jsonb,
  '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
);

select pg_temp.authenticate_as(:'user_a'::uuid);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output, prompt_version, status, stage, started_at
)
values
  (:'gen_ok'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Runner Kit"}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'gemini-nano-banana-2.1', 'Launch brief for happy path.', 'awareness', true, 'caption_and_image', 'v1', 'running', 'saving', now()),
  (:'gen_partial'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Runner Kit"}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'gemini-nano-banana-2.1', 'Launch brief for partial success.', 'promotion', true, 'caption_and_image', 'v1', 'running', 'saving', now()),
  (:'gen_fail'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Runner Kit"}'::jsonb, 'facebook', 'openai', 'gpt-6.2-sol', null, 'Launch brief for caption failure.', 'engagement', false, 'caption', 'v1', 'running', 'caption', now()),
  (:'gen_cancel_q'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Runner Kit"}'::jsonb, 'linkedin', 'gemini', 'gemini-3.5-flash-lite', null, 'Launch brief queued cancel.', 'announcement', true, 'caption', 'v1', 'queued', null, null),
  (:'gen_cancel_r'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Runner Kit"}'::jsonb, 'linkedin', 'gemini', 'gemini-3.5-flash-lite', null, 'Launch brief running cancel.', 'announcement', true, 'caption', 'v1', 'running', 'caption', now()),
  (:'gen_race'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Runner Kit"}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'gemini-nano-banana-2.1', 'Launch brief cancel before finish.', 'awareness', true, 'caption_and_image', 'v1', 'running', 'image', now());

-- 1-2: finish_generation inserts content_items and sets succeeded atomically
select is(
  public.finish_generation(
    :'gen_ok'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', gen_random_uuid(),
      'caption', 'Generated caption',
      'original_caption', 'Generated caption',
      'hashtags', array['#brand', '#launch'],
      'image_path', :'user_a' || '/' || :'gen_ok' || '/item.png',
      'image_width', 1024,
      'image_height', 1024
    )
  ),
  true,
  'finish_generation succeeds on running row'
);

select ok(
  (
    select g.status = 'succeeded'
      and g.stage is null
      and g.finished_at is not null
      and c.caption = 'Generated caption'
      and c.original_caption = 'Generated caption'
      and c.hashtags = array['#brand', '#launch']
    from public.generations g
    join public.content_items c on c.generation_id = g.id
    where g.id = :'gen_ok'::uuid
  ),
  'finish_generation atomically updates generation and creates content_item'
);

-- 3: finish_generation handles partially_succeeded (caption-only item with error)
select is(
  public.finish_generation(
    :'gen_partial'::uuid,
    'partially_succeeded',
    '{"code":"provider.unavailable","message":"Your provider is unavailable right now. Try again later.","details":{}}'::jsonb,
    jsonb_build_object(
      'id', gen_random_uuid(),
      'caption', 'Saved caption',
      'original_caption', 'Saved caption',
      'hashtags', array['#brand'],
      'image_path', null,
      'image_width', null,
      'image_height', null
    )
  ),
  true,
  'finish_generation supports partially_succeeded with caption-only content'
);

-- 4-5: finish_generation handles failed without content
select is(
  public.finish_generation(
    :'gen_fail'::uuid,
    'failed',
    '{"code":"provider.bad_response","message":"Your provider returned a response we could not use. Try again.","details":{}}'::jsonb,
    null
  ),
  true,
  'finish_generation supports failed with null content'
);

select is(
  (select count(*)::int from public.content_items where generation_id = :'gen_fail'::uuid),
  0,
  'failed finish_generation inserts no content_item'
);

-- 6-7: cancel_generation cancels queued and running rows and returns the row
select is(
  (select status from public.cancel_generation(:'gen_cancel_q'::uuid)),
  'canceled',
  'cancel_generation cancels a queued row'
);

select ok(
  (
    select status = 'canceled' and stage is null and cancel_requested = true and finished_at is not null
    from public.cancel_generation(:'gen_cancel_r'::uuid)
  ),
  'cancel_generation cancels a running row and sets cancel_requested and finished_at'
);

-- 8: cancel_generation returns no rows on a terminal row
select is_empty(
  format('select id from public.cancel_generation(%L)', :'gen_ok'),
  'cancel_generation returns nothing on a terminal row'
);

-- 9-10: finish_generation returns false and inserts nothing on a canceled row
select is((select status from public.cancel_generation(:'gen_race'::uuid)), 'canceled', 'race row canceled first');

select is(
  public.finish_generation(
    :'gen_race'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', gen_random_uuid(),
      'caption', 'Late caption',
      'original_caption', 'Late caption',
      'hashtags', array[]::text[]
    )
  ),
  false,
  'finish_generation returns false on an already canceled row'
);

select is(
  (select count(*)::int from public.content_items where generation_id = :'gen_race'::uuid),
  0,
  'finish_generation on canceled row inserts no content_item'
);

-- 11-16: guard trigger enforcement and cancel_requested writability
select throws_ok(
  format($q$update public.generations set status = 'running', stage = 'caption' where id = %L$q$, :'gen_race'),
  'P0001',
  'generation.terminal',
  'guard trigger refuses canceled -> running'
);

select throws_ok(
  format($q$update public.generations set status = 'failed', stage = null where id = %L$q$, :'gen_ok'),
  'P0001',
  'generation.terminal',
  'guard trigger refuses succeeded -> failed'
);

select pg_temp.reset_role();
select gen_random_uuid() as gen_guard \gset
select pg_temp.authenticate_as(:'user_a'::uuid);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, brief, goal, include_hashtags, output, prompt_version
)
values (
  :'gen_guard'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Runner Kit"}'::jsonb,
  'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Guard trigger brief check.', 'awareness', true, 'caption', 'v1'
);

select throws_ok(
  format($q$update public.generations set status = 'succeeded', stage = 'saving' where id = %L$q$, :'gen_guard'),
  'P0001',
  null,
  'guard trigger refuses queued -> succeeded with a non-null stage'
);

select throws_ok(
  format($q$update public.generations set brief = 'Tampered brief text' where id = %L$q$, :'gen_guard'),
  'P0001',
  null,
  'guard trigger refuses edits to brief'
);

select throws_ok(
  format($q$update public.generations set brand_kit_snapshot = '{}'::jsonb where id = %L$q$, :'gen_guard'),
  'P0001',
  null,
  'guard trigger refuses edits to brand_kit_snapshot'
);

update public.generations set status = 'running', stage = 'caption', started_at = now() where id = :'gen_guard'::uuid;
select lives_ok(
  format($q$update public.generations set cancel_requested = true where id = %L$q$, :'gen_guard'),
  'cancel_requested remains writable while running'
);

-- 17-18: user B cannot affect user A's row through either function
select pg_temp.authenticate_as(:'user_b'::uuid);

select is(
  public.finish_generation(
    :'gen_guard'::uuid,
    'failed',
    '{"code":"provider.unavailable","message":"hijack","details":{}}'::jsonb,
    null
  ),
  false,
  'user B cannot finish user A generation'
);

select is_empty(
  format('select id from public.cancel_generation(%L)', :'gen_guard'),
  'user B cannot cancel user A generation'
);

-- 19: function privileges
select pg_temp.reset_role();
select ok(
  has_function_privilege('authenticated', 'public.finish_generation(uuid, text, jsonb, jsonb)', 'EXECUTE')
  and has_function_privilege('authenticated', 'public.cancel_generation(uuid)', 'EXECUTE')
  and not has_function_privilege('anon', 'public.finish_generation(uuid, text, jsonb, jsonb)', 'EXECUTE')
  and not has_function_privilege('anon', 'public.cancel_generation(uuid)', 'EXECUTE'),
  'finish_generation and cancel_generation are executable by authenticated only'
);

select * from finish();
rollback;
