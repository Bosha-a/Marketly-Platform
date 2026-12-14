-- Feature 012: interrupted-generation sweeper and pg_cron schedule (T027).
begin;
\ir _support/helpers.psql

select plan(14);

select pg_temp.create_user('sweep-a@example.test') as user_a \gset
select pg_temp.create_user('sweep-b@example.test') as user_b \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as kit_b \gset
select gen_random_uuid() as gen_running_6m \gset
select gen_random_uuid() as gen_queued_6m \gset
select gen_random_uuid() as gen_running_4m \gset
select gen_random_uuid() as gen_queued_4m \gset
select gen_random_uuid() as gen_succeeded \gset
select gen_random_uuid() as gen_failed \gset
select gen_random_uuid() as gen_canceled \gset
select gen_random_uuid() as gen_user_b_6m \gset
select gen_random_uuid() as gen_live_heartbeat \gset

insert into public.brand_kits (id, user_id, name, colors, fonts)
values
  (
    :'kit_a'::uuid,
    :'user_a'::uuid,
    'Sweep Kit A',
    '[{"hex":"#112233","role":"primary"}]'::jsonb,
    '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
  ),
  (
    :'kit_b'::uuid,
    :'user_b'::uuid,
    'Sweep Kit B',
    '[{"hex":"#223344","role":"primary"}]'::jsonb,
    '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
  );

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, status, stage, started_at, finished_at, error, created_at, updated_at
) values
  -- Should be swept (3 rows: running 6m, queued 6m, user B running 6m)
  (
    :'gen_running_6m'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Running 6m ago.', 'awareness', true,
    'caption_and_image', 'v1', 'running', 'image', now() - interval '6 minutes', null, null,
    now() - interval '6 minutes', now() - interval '6 minutes'
  ),
  (
    :'gen_queued_6m'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Queued 6m ago.', 'awareness', true,
    'caption_and_image', 'v1', 'queued', null, null, null, null,
    now() - interval '6 minutes', now() - interval '6 minutes'
  ),
  (
    :'gen_user_b_6m'::uuid, :'user_b'::uuid, :'kit_b'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'User B running 6m ago.', 'awareness', true,
    'caption_and_image', 'v1', 'running', 'caption', now() - interval '6 minutes', null, null,
    now() - interval '6 minutes', now() - interval '6 minutes'
  ),
  -- Started 6 min ago but wrote its row 1 min ago: a live job, never swept
  (
    :'gen_live_heartbeat'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Live job in its image stage.', 'awareness', true,
    'caption_and_image', 'v1', 'running', 'image', now() - interval '6 minutes', null, null,
    now() - interval '6 minutes', now() - interval '1 minutes'
  ),
  -- Should remain untouched (4 min old)
  (
    :'gen_running_4m'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Running 4m ago.', 'awareness', true,
    'caption_and_image', 'v1', 'running', 'caption', now() - interval '4 minutes', null, null,
    now() - interval '4 minutes', now() - interval '4 minutes'
  ),
  (
    :'gen_queued_4m'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Queued 4m ago.', 'awareness', true,
    'caption_and_image', 'v1', 'queued', null, null, null, null,
    now() - interval '4 minutes', now() - interval '4 minutes'
  ),
  -- Terminal rows (even > 5 min old) must remain untouched
  (
    :'gen_succeeded'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Already succeeded.', 'awareness', true,
    'caption_and_image', 'v1', 'succeeded', null, now() - interval '10 minutes',
    now() - interval '9 minutes', null, now() - interval '10 minutes', now()
  ),
  (
    :'gen_failed'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Already failed.', 'awareness', true,
    'caption_and_image', 'v1', 'failed', null, now() - interval '10 minutes',
    now() - interval '9 minutes', '{"code":"provider.timeout","message":"m","details":{}}'::jsonb,
    now() - interval '10 minutes', now() - interval '10 minutes'
  ),
  (
    :'gen_canceled'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
    'instagram', 'gemini', 'm1', 'm2', 'Already canceled.', 'awareness', true,
    'caption_and_image', 'v1', 'canceled', null, now() - interval '10 minutes',
    now() - interval '9 minutes', null, now() - interval '10 minutes', now()
  );

-- 1-2: anon and authenticated cannot execute private.sweep_interrupted_generations()
select pg_temp.as_anon();
select throws_ok(
  $$ select private.sweep_interrupted_generations() $$,
  '42501', null, 'anon cannot execute sweep_interrupted_generations'
);

select pg_temp.authenticate_as(:'user_a'::uuid);
select throws_ok(
  $$ select private.sweep_interrupted_generations() $$,
  '42501', null, 'authenticated cannot execute sweep_interrupted_generations'
);

-- 3: cron.job has exactly one sweep-interrupted-generations entry on * * * * *
select pg_temp.reset_role();
select is(
  (
    select count(*)
    from cron.job
    where jobname = 'sweep-interrupted-generations'
      and schedule = '* * * * *'
      and command = 'select private.sweep_interrupted_generations()'
  ),
  1::bigint,
  'cron.job has one sweep-interrupted-generations schedule every minute'
);

-- 4: sweeper updates only the stale rows across both users and returns exact count (3)
select is(
  private.sweep_interrupted_generations(),
  3,
  'sweeper returns exact count of rows marked interrupted'
);

-- 5-7: running 6m -> failed, stage null, finished_at set, error.code = generation.interrupted
select ok(
  (
    select status = 'failed'
      and stage is null
      and finished_at is not null
      and error->>'code' = 'generation.interrupted'
      and error->>'message' = 'This generation was interrupted. Please try again.'
    from public.generations
    where id = :'gen_running_6m'::uuid
  ),
  'running row 6m old is failed with generation.interrupted'
);
select ok(
  (
    select status = 'failed'
      and stage is null
      and finished_at is not null
      and error->>'code' = 'generation.interrupted'
    from public.generations
    where id = :'gen_queued_6m'::uuid
  ),
  'queued row 6m old with null started_at is failed with generation.interrupted'
);
select ok(
  (
    select status = 'failed'
      and stage is null
      and error->>'code' = 'generation.interrupted'
    from public.generations
    where id = :'gen_user_b_6m'::uuid
  ),
  'sweeper covers rows for all users'
);

-- 8-9: 4m old rows untouched
select is(
  (select status || ':' || coalesce(stage, 'null') from public.generations where id = :'gen_running_4m'::uuid),
  'running:caption',
  'running row 4m old is untouched'
);
select is(
  (select status from public.generations where id = :'gen_queued_4m'::uuid),
  'queued',
  'queued row 4m old is untouched'
);
select is(
  (select status || ':' || coalesce(stage, 'null') from public.generations where id = :'gen_live_heartbeat'::uuid),
  'running:image',
  'a job started 6m ago that wrote its row 1m ago is live and untouched'
);

-- 10-12: terminal rows untouched
select is(
  (select status from public.generations where id = :'gen_succeeded'::uuid),
  'succeeded',
  'succeeded row is untouched'
);
select is(
  (select error->>'code' from public.generations where id = :'gen_failed'::uuid),
  'provider.timeout',
  'already-failed row keeps its original error'
);
select is(
  (select status from public.generations where id = :'gen_canceled'::uuid),
  'canceled',
  'canceled row is untouched'
);

-- 13: second sweep finds 0 rows
select is(
  private.sweep_interrupted_generations(),
  0,
  'second sweep immediately returns 0'
);

select * from finish();
rollback;
