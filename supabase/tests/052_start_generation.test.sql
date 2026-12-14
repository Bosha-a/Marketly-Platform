-- Feature 012: atomic start_generation admission gate and request-key constraints.
begin;
\ir _support/helpers.psql

select plan(41);

select pg_temp.create_user('sg-a@example.test') as user_a \gset
select pg_temp.create_user('sg-b@example.test') as user_b \gset
select pg_temp.create_user('sg-c@example.test') as user_c \gset
select pg_temp.create_user('sg-d@example.test') as user_d \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as kit_b \gset
select gen_random_uuid() as kit_c \gset
select gen_random_uuid() as kit_d \gset
select gen_random_uuid() as gen_created \gset
select gen_random_uuid() as gen_protected \gset
select gen_random_uuid() as gen_replay \gset
select gen_random_uuid() as gen_old_key \gset
select gen_random_uuid() as gen_new_after_old \gset
select gen_random_uuid() as gen_user_b \gset
select gen_random_uuid() as other_user \gset

insert into public.brand_kits (id, user_id, name, colors, fonts)
values
  (
    :'kit_a'::uuid,
    :'user_a'::uuid,
    'Safeguards Kit A',
    '[{"hex":"#112233","role":"primary"}]'::jsonb,
    '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
  ),
  (
    :'kit_b'::uuid,
    :'user_b'::uuid,
    'Safeguards Kit B',
    '[{"hex":"#223344","role":"primary"}]'::jsonb,
    '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
  ),
  (
    :'kit_c'::uuid,
    :'user_c'::uuid,
    'Safeguards Kit C',
    '[{"hex":"#334455","role":"primary"}]'::jsonb,
    '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
  ),
  (
    :'kit_d'::uuid,
    :'user_d'::uuid,
    'Safeguards Kit D',
    '[{"hex":"#445566","role":"primary"}]'::jsonb,
    '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
  );

select set_config('test.user_a', :'user_a', true);
select set_config('test.user_b', :'user_b', true);
select set_config('test.user_c', :'user_c', true);
select set_config('test.user_d', :'user_d', true);
select set_config('test.kit_a', :'kit_a', true);
select set_config('test.kit_b', :'kit_b', true);
select set_config('test.kit_c', :'kit_c', true);
select set_config('test.kit_d', :'kit_d', true);
select set_config('test.other_user', :'other_user', true);

create or replace function pg_temp.base_row(p_id uuid default gen_random_uuid())
returns jsonb
language sql
as $$
  select jsonb_build_object(
    'id', p_id,
    'brand_kit_id', current_setting('test.kit_a')::uuid,
    'brand_kit_snapshot', '{"id":"k","name":"Safeguards Kit"}'::jsonb,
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
    'prompt_version', 'v1'
  );
$$;

-- 1: anon cannot execute start_generation
select pg_temp.as_anon();
select throws_ok(
  format(
    $$ select public.start_generation(%L::jsonb, null, repeat('a', 64)) $$,
    pg_temp.base_row()::text
  ),
  '42501', null, 'anon cannot execute start_generation'
);

-- 2: authenticated role without auth.uid() raises 42501
select pg_temp.reset_role();
set local role authenticated;
select set_config('request.jwt.claims', '{}', true);
select throws_ok(
  format(
    $$ select public.start_generation(%L::jsonb, null, repeat('a', 64)) $$,
    pg_temp.base_row()::text
  ),
  '42501', null, 'missing auth.uid() raises 42501'
);

-- Authenticate as user A for remaining checks.
select pg_temp.authenticate_as(:'user_a'::uuid);

-- 3: malformed p_request_hash raises 22023
select throws_ok(
  format(
    $$ select public.start_generation(%L::jsonb, null, 'not-a-sha256') $$,
    pg_temp.base_row()::text
  ),
  '22023', null, 'malformed p_request_hash raises 22023'
);

-- 4-5: created returns full row with status = 'queued'
select is(
  (public.start_generation(pg_temp.base_row(:'gen_created'::uuid), null, repeat('0', 64)))->>'outcome',
  'created',
  'start_generation returns outcome=created'
);
select is(
  (select status from public.generations where id = :'gen_created'::uuid),
  'queued',
  'created generation row is inserted as queued'
);

-- 6-8: p_row cannot set protected columns (contracts/database.md G4)
select lives_ok(
  format(
    $$
      select public.start_generation(
        %L::jsonb || jsonb_build_object(
          'user_id', %L,
          'status', 'succeeded',
          'stage', 'saving',
          'error', '{"code":"fake"}'::jsonb,
          'started_at', '2026-01-01T00:00:00Z',
          'finished_at', '2026-01-01T00:01:00Z',
          'cancel_requested', true,
          'idempotency_key', 'forged-key-1234',
          'request_hash', repeat('f', 64)
        ),
        null,
        repeat('1', 64)
      )
    $$,
    pg_temp.base_row(:'gen_protected'::uuid)::text,
    :'other_user'
  ),
  'start_generation ignores protected columns inside p_row'
);
select ok(
  (
    select user_id = :'user_a'::uuid
      and status = 'queued'
      and stage is null
      and error is null
      and started_at is null
      and finished_at is null
      and cancel_requested = false
      and idempotency_key is null
      and request_hash = repeat('1', 64)
    from public.generations
    where id = :'gen_protected'::uuid
  ),
  'protected columns retain server-controlled values'
);
select is(
  (select count(*) from public.generations where id = :'gen_protected'::uuid),
  1::bigint,
  'only one row inserted for protected-column test'
);

-- 9-12: table check constraints on request_hash and idempotency_key (as postgres: clients can't write these columns)
select pg_temp.reset_role();
select throws_ok(
  format(
    $$
      insert into public.generations (
        user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
        text_model, image_model, brief, goal, include_hashtags, output,
        prompt_version, request_hash
      ) values (
        %L::uuid, %L::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
        'm1', 'm2', 'Constraint brief text.', 'awareness', true, 'caption_and_image',
        'v1', 'UPPERCASE_NOT_HEX'
      )
    $$,
    :'user_a', :'kit_a'
  ),
  '23514', null, 'generations_request_hash_format rejects non-64-hex string'
);
select throws_ok(
  format(
    $$
      insert into public.generations (
        user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
        text_model, image_model, brief, goal, include_hashtags, output,
        prompt_version, idempotency_key, request_hash
      ) values (
        %L::uuid, %L::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
        'm1', 'm2', 'Constraint brief text.', 'awareness', true, 'caption_and_image',
        'v1', 'valid-key-1234', null
      )
    $$,
    :'user_a', :'kit_a'
  ),
  '23514', null, 'generations_key_has_hash rejects idempotency_key without request_hash'
);
select lives_ok(
  format(
    $$
      insert into public.generations (
        user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
        text_model, image_model, brief, goal, include_hashtags, output,
        prompt_version, idempotency_key, request_hash
      ) values (
        %L::uuid, %L::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
        'm1', 'm2', 'Constraint brief text.', 'awareness', true, 'caption_and_image',
        'v1', null, null
      )
    $$,
    :'user_a', :'kit_a'
  ),
  'both idempotency_key and request_hash null (010-era row) remain valid'
);
select lives_ok(
  format(
    $$
      insert into public.generations (
        user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
        text_model, image_model, brief, goal, include_hashtags, output,
        prompt_version, idempotency_key, request_hash
      ) values (
        %L::uuid, %L::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
        'm1', 'm2', 'Constraint brief text.', 'awareness', true, 'caption_and_image',
        'v1', 'valid-key-5678', repeat('2', 64)
      )
    $$,
    :'user_a', :'kit_a'
  ),
  'valid idempotency_key and 64-hex request_hash accepted'
);

-- Mark user_a's earlier foundational test rows finished so they don't fill the 3-active limit.
select pg_temp.reset_role();
update public.generations
set status = 'succeeded', finished_at = now()
where user_id = :'user_a'::uuid
  and status in ('queued', 'running');
select pg_temp.authenticate_as(:'user_a'::uuid);

-- 13-20: US1 idempotency replay, reuse conflict, 24h expiry, cross-user isolation
select is(
  (public.start_generation(pg_temp.base_row(:'gen_replay'::uuid), 'idem-replay-001', repeat('3', 64)))->>'outcome',
  'created',
  'first call with idempotency key creates row'
);
select is(
  (public.start_generation(pg_temp.base_row(gen_random_uuid()), 'idem-replay-001', repeat('3', 64)))#>>'{outcome}',
  'replayed',
  'same key and same hash within 24h returns replayed'
);
select is(
  ((public.start_generation(pg_temp.base_row(gen_random_uuid()), 'idem-replay-001', repeat('3', 64)))->'generation'->>'id')::uuid,
  :'gen_replay'::uuid,
  'replayed outcome returns the original generation id'
);
select is(
  (public.start_generation(pg_temp.base_row(gen_random_uuid()), 'idem-replay-001', repeat('4', 64)))->>'outcome',
  'key_reused',
  'same key with different hash returns key_reused'
);
select is(
  (select count(*) from public.generations where user_id = :'user_a'::uuid and request_hash = repeat('4', 64)),
  0::bigint,
  'key_reused inserts no row'
);

-- Insert a row older than 24h with an idempotency key (as superuser before switching back)
select pg_temp.reset_role();
insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, idempotency_key, request_hash, created_at
) values (
  :'gen_old_key'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k"}'::jsonb,
  'instagram', 'gemini', 'm1', 'm2', 'Expired key brief text.', 'awareness',
  true, 'caption_and_image', 'v1', 'idem-expired-25h', repeat('5', 64),
  now() - interval '25 hours'
);

select pg_temp.authenticate_as(:'user_a'::uuid);
select is(
  (public.start_generation(pg_temp.base_row(:'gen_new_after_old'::uuid), 'idem-expired-25h', repeat('5', 64)))->>'outcome',
  'created',
  'key older than 24h creates a new generation'
);
select ok(
  (
    select idempotency_key is null and request_hash = repeat('5', 64)
    from public.generations
    where id = :'gen_old_key'::uuid
  ),
  'old row releases its idempotency_key while keeping its request_hash'
);

-- User B using User A's key and hash creates B's own row
select pg_temp.authenticate_as(:'user_b'::uuid);
select is(
  (
    public.start_generation(
      pg_temp.base_row(:'gen_user_b'::uuid) || jsonb_build_object('brand_kit_id', :'kit_b'::uuid),
      'idem-replay-001',
      repeat('3', 64)
    )
  )->>'outcome',
  'created',
  'user B using user A key and hash gets created for B'
);

-- 21-29: US2 per-minute (10/60s) and concurrent (3 active) limits at the boundary
-- Seed user_c with: 2 rows 61s old (don't count), 1 row 45s old (oldest in window),
-- 8 terminal rows 10s old (total 9 in window, 0 active).
select pg_temp.reset_role();
insert into public.generations (
  user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, status, finished_at, created_at
)
select
  :'user_c'::uuid, :'kit_c'::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
  'm1', 'm2', 'Old outside window.', 'awareness', true, 'caption_and_image',
  'v1', 'succeeded', now() - interval '61 seconds', now() - interval '61 seconds'
from generate_series(1, 2);

insert into public.generations (
  user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, status, finished_at, created_at
) values (
  :'user_c'::uuid, :'kit_c'::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
  'm1', 'm2', 'Oldest inside 60s window.', 'awareness', true, 'caption_and_image',
  'v1', 'succeeded', now() - interval '45 seconds', now() - interval '45 seconds'
);

insert into public.generations (
  user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, status, finished_at, created_at
)
select
  :'user_c'::uuid, :'kit_c'::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
  'm1', 'm2', 'Recent terminal row.', 'awareness', true, 'caption_and_image',
  'v1', 'succeeded', now() - interval '10 seconds', now() - interval '10 seconds'
from generate_series(1, 8);

select pg_temp.authenticate_as(:'user_c'::uuid);

-- 9 rows in last 60s (61s old rows don't count) -> 10th creates
select is(
  (
    public.start_generation(
      pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_c'::uuid),
      null,
      repeat('6', 64)
    )
  )->>'outcome',
  'created',
  'with 9 rows in last 60s (plus 61s-old rows), start_generation creates the 10th'
);

-- Now 10 rows in last 60s, oldest is 45s old -> rate_limited.per_minute with retry_after_s = 15
select is(
  (
    public.start_generation(
      pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_c'::uuid),
      null,
      repeat('7', 64)
    )
  )::jsonb,
  '{"outcome": "rate_limited.per_minute", "retry_after_s": 15}'::jsonb,
  'at 10 rows in 60s with oldest 45s old, returns rate_limited.per_minute and retry_after_s = 15'
);

-- User D is unaffected by User C and tests concurrent limit (3 active)
select pg_temp.reset_role();
-- Terminal rows don't count toward active limit
insert into public.generations (
  user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, status, finished_at, created_at
)
select
  :'user_d'::uuid, :'kit_d'::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
  'm1', 'm2', 'Terminal for D.', 'awareness', true, 'caption_and_image',
  'v1', 'failed', now() - interval '10 seconds', now() - interval '10 seconds'
from generate_series(1, 4);

-- 2 active rows (1 queued, 1 running)
insert into public.generations (
  user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, status, stage, created_at
) values
  (
    :'user_d'::uuid, :'kit_d'::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
    'm1', 'm2', 'Active queued D.', 'awareness', true, 'caption_and_image',
    'v1', 'queued', null, now() - interval '5 seconds'
  ),
  (
    :'user_d'::uuid, :'kit_d'::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
    'm1', 'm2', 'Active running D.', 'awareness', true, 'caption_and_image',
    'v1', 'running', 'caption', now() - interval '4 seconds'
  );

select pg_temp.authenticate_as(:'user_d'::uuid);

-- 3rd active succeeds (4 terminal rows + 2 active + 7 in window -> created)
select is(
  (
    public.start_generation(
      pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_d'::uuid),
      null,
      repeat('8', 64)
    )
  )->>'outcome',
  'created',
  'terminal rows do not count toward concurrent limit and user C rows do not block user D'
);

-- 4th active refused with rate_limited.concurrent and retry_after_s = 10
select is(
  (
    public.start_generation(
      pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_d'::uuid),
      null,
      repeat('9', 64)
    )
  )::jsonb,
  '{"outcome": "rate_limited.concurrent", "retry_after_s": 10}'::jsonb,
  'at 3 active rows returns rate_limited.concurrent with retry_after_s = 10'
);

-- Add 3 more rows for user D so user D has both 10 in 60s AND 3 active -> per-minute wins
select pg_temp.reset_role();
insert into public.generations (
  user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output,
  prompt_version, status, finished_at, created_at
)
select
  :'user_d'::uuid, :'kit_d'::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini',
  'm1', 'm2', 'Fill per-minute for D.', 'awareness', true, 'caption_and_image',
  'v1', 'canceled', now() - interval '2 seconds', now() - interval '2 seconds'
from generate_series(1, 3);

select pg_temp.authenticate_as(:'user_d'::uuid);
select is(
  (
    public.start_generation(
      pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_d'::uuid),
      null,
      repeat('a', 64)
    )
  )->>'outcome',
  'rate_limited.per_minute',
  'when both per-minute and concurrent limits apply, per-minute outcome wins'
);
select ok(
  (
    (
      public.start_generation(
        pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_d'::uuid),
        null,
        repeat('b', 64)
      )
    )->>'retry_after_s'
  )::integer between 1 and 60,
  'per-minute retry_after_s is clamped between 1 and 60'
);
select is(
  (select count(*) from public.generations where user_id = :'user_d'::uuid and status in ('queued', 'running')),
  3::bigint,
  'concurrent count remains capped at 3 after refusals'
);

-- Another user's rows still do not count when C is at limit and D is at limit
select pg_temp.authenticate_as(:'user_b'::uuid);
select is(
  (
    public.start_generation(
      pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_b'::uuid),
      null,
      repeat('c', 64)
    )
  )->>'outcome',
  'created',
  'another user can still create when C and D are rate limited'
);
select pg_temp.authenticate_as(:'user_c'::uuid);
select ok(
  (select count(*) from public.generations where user_id = :'user_c'::uuid and created_at > now() - interval '60 seconds') = 10,
  'refused calls do not add rows to the 60s window'
);

-- Deleting counted rows must not reopen the limits.
with del as (
  delete from public.generations
  where user_id = :'user_c'::uuid and created_at > now() - interval '60 seconds'
  returning 1
)
select is(
  (select count(*)::int from del),
  0,
  'rows created in the last 60s cannot be deleted by their owner'
);
select is(
  (public.start_generation(pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_c'::uuid), null, repeat('e', 64)))->>'outcome',
  'rate_limited.per_minute',
  'after a delete attempt the per-minute limit still refuses'
);

select pg_temp.reset_role();
select gen_random_uuid() as gen_old_done \gset
insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, image_model,
  brief, goal, include_hashtags, output, prompt_version, status, created_at, finished_at
)
values (
  :'gen_old_done'::uuid, :'user_c'::uuid, :'kit_c'::uuid, '{"id":"k","name":"Old"}'::jsonb,
  'instagram', 'gemini', 'gemini-3.5-flash-lite', null,
  'An old finished generation that may be deleted.', 'awareness', true, 'caption', 'v1',
  'failed', now() - interval '2 minutes', now() - interval '2 minutes'
);
select pg_temp.authenticate_as(:'user_c'::uuid);
with del as (
  delete from public.generations where id = :'gen_old_done'::uuid returning 1
)
select is(
  (select count(*)::int from del),
  1,
  'a finished generation older than 60s can still be deleted by its owner'
);

-- Request-key binding: only start_generation writes the key and fingerprint.
select pg_temp.reset_role();
select pg_temp.create_user('sg-e@example.test') as user_e \gset
select gen_random_uuid() as kit_e \gset
select gen_random_uuid() as gen_e \gset
insert into public.brand_kits (id, user_id, name, colors, fonts)
values (
  :'kit_e'::uuid, :'user_e'::uuid, 'Safeguards Kit E',
  '[{"hex":"#556677","role":"primary"}]'::jsonb,
  '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
);
select pg_temp.authenticate_as(:'user_e'::uuid);

select throws_ok(
  format(
    $$
      insert into public.generations (
        user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, image_model,
        brief, goal, include_hashtags, output, prompt_version, idempotency_key, request_hash
      ) values (
        %L::uuid, %L::uuid, '{"id":"k"}'::jsonb, 'instagram', 'gemini', 'm1', 'm2',
        'Forged binding brief text.', 'awareness', true, 'caption_and_image', 'v1',
        'forged-key-0001', repeat('9', 64)
      )
    $$,
    :'user_e', :'kit_e'
  ),
  '42501', null, 'an owner cannot insert a row with a request key directly'
);

select is(
  (public.start_generation(
    pg_temp.base_row(:'gen_e'::uuid) || jsonb_build_object('brand_kit_id', :'kit_e'::uuid),
    'idem-e-0001', repeat('6', 64), false
  ))->>'outcome',
  'rate_limited.concurrent',
  'no in-process slot: refused before insert'
);
select is(
  (select count(*)::int from public.generations where user_id = :'user_e'::uuid),
  0,
  'a slot refusal inserts nothing, so the key stays free'
);
select is(
  (public.start_generation(
    pg_temp.base_row(:'gen_e'::uuid) || jsonb_build_object('brand_kit_id', :'kit_e'::uuid),
    'idem-e-0001', repeat('6', 64)
  ))->>'outcome',
  'created',
  'the same key is admitted once a slot is available'
);
select is(
  (public.start_generation(
    pg_temp.base_row(gen_random_uuid()) || jsonb_build_object('brand_kit_id', :'kit_e'::uuid),
    'idem-e-0001', repeat('6', 64), false
  ))->>'outcome',
  'replayed',
  'a replay needs no slot'
);

select throws_ok(
  format(
    $$ update public.generations set request_hash = repeat('7', 64) where id = %L::uuid $$,
    :'gen_e'
  ),
  '42501', null, 'an owner cannot rewrite the fingerprint of a keyed row'
);
select throws_ok(
  format(
    $$ update public.generations set idempotency_key = 'other-key-0001' where id = %L::uuid $$,
    :'gen_e'
  ),
  '42501', null, 'an owner cannot reassign the request key'
);
select throws_ok(
  format(
    $$ update public.generations set idempotency_key = null where id = %L::uuid $$,
    :'gen_e'
  ),
  '42501', null, 'an owner cannot clear the request key inside its window'
);

select pg_temp.reset_role();
select gen_random_uuid() as gen_e_old \gset
insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, image_model,
  brief, goal, include_hashtags, output, prompt_version, status, created_at, finished_at,
  idempotency_key, request_hash
) values (
  :'gen_e_old'::uuid, :'user_e'::uuid, :'kit_e'::uuid, '{"id":"k"}'::jsonb, 'instagram',
  'gemini', 'm1', 'm2', 'Keyed finished row two hours old.', 'awareness', true,
  'caption_and_image', 'v1', 'succeeded', now() - interval '2 hours', now() - interval '2 hours',
  'idem-e-0002', repeat('8', 64)
);
select pg_temp.authenticate_as(:'user_e'::uuid);
with del as (
  delete from public.generations where id = :'gen_e_old'::uuid returning 1
)
select is(
  (select count(*)::int from del),
  0,
  'a keyed generation inside its 24h replay window cannot be deleted'
);

select * from finish();
rollback;
