-- Generation safeguards: request-key checks, active index, and atomic start_generation RPC (012).

begin;

-- Block concurrent writes for the rest of this migration, so no row written by an older API or
-- a client can break the new checks between the clean-up below and their validation.
lock table public.generations in share row exclusive mode;

-- Owners could write these two columns freely before this migration. Clear values the new
-- checks reject instead of failing the upgrade; 010-era API rows have both null already.
update public.generations
set request_hash = null
where request_hash is not null and request_hash !~ '^[0-9a-f]{64}$';

update public.generations
set idempotency_key = null
where idempotency_key is not null and request_hash is null;

alter table public.generations
  add constraint generations_request_hash_format
    check (request_hash is null or request_hash ~ '^[0-9a-f]{64}$'),
  add constraint generations_key_has_hash
    check (idempotency_key is null or request_hash is not null);

create index generations_active_user_idx
  on public.generations (user_id, created_at)
  where status in ('queued', 'running');

-- start_generation counts the user's own rows for both limits, and a keyed row is the replay
-- record for 24 hours. An owner must not be able to delete rows that are still counted (active
-- rows; rows from the last 60 seconds) or a keyed row inside its replay window.
-- Cascades from auth.users deletion bypass RLS.
drop policy generations_delete_own on public.generations;

create policy generations_delete_own
  on public.generations
  for delete
  to authenticated
  using (
    (select auth.uid()) = user_id
    and status not in ('queued', 'running')
    and created_at <= now() - interval '60 seconds'
    and (idempotency_key is null or created_at <= now() - interval '24 hours')
  );

-- The request key and fingerprint bind a request to the generation it admitted. Only
-- start_generation may write them: it sets the transaction-local flag below. Clients
-- (authenticated, anon) can't set it, because a direct PostgREST write is one statement in its
-- own transaction and pg_catalog.set_config isn't exposed. Trusted roles (postgres,
-- service_role) are not restricted.
create or replace function private.generations_guard_request_key()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if current_user not in ('authenticated', 'anon') then
    return new;
  end if;
  if coalesce(pg_catalog.current_setting('app.generation_admission', true), '') = 'on' then
    return new;
  end if;

  if tg_op = 'INSERT' then
    if new.idempotency_key is not null or new.request_hash is not null then
      raise exception 'generation.admission_only' using errcode = '42501';
    end if;
  elsif new.idempotency_key is distinct from old.idempotency_key
    or new.request_hash is distinct from old.request_hash
  then
    raise exception 'generation.admission_only' using errcode = '42501';
  end if;
  return new;
end;
$$;

revoke all on function private.generations_guard_request_key() from public, anon, authenticated;

create trigger generations_guard_request_key
  before insert or update on public.generations
  for each row execute function private.generations_guard_request_key();

create or replace function public.start_generation(
  p_row jsonb,
  p_idempotency_key text,
  p_request_hash text,
  p_slot_available boolean default true
)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_uid uuid := auth.uid();
  v_gen public.generations%rowtype;
  v_existing public.generations%rowtype;
  v_minute_count integer;
  v_oldest_in_window timestamptz;
  v_active_count integer;
  v_retry_after integer;
begin
  -- 1. Caller identity required.
  if v_uid is null then
    raise exception 'authentication required' using errcode = '42501';
  end if;

  -- 2. Request fingerprint must be 64 lowercase hex characters.
  if p_request_hash is null or p_request_hash !~ '^[0-9a-f]{64}$' then
    raise exception 'invalid request_hash' using errcode = '22023';
  end if;

  -- 3. Serialize concurrent starts for this user only.
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('start_generation:' || v_uid::text, 0)
  );

  -- 4. Idempotency key lookup & 24h expiry release.
  if p_idempotency_key is not null then
    select *
    into v_existing
    from public.generations
    where user_id = v_uid
      and idempotency_key = p_idempotency_key
    for update;

    if found then
      if v_existing.created_at > now() - interval '24 hours' then
        if v_existing.request_hash = p_request_hash then
          return pg_catalog.jsonb_build_object(
            'outcome', 'replayed',
            'generation', pg_catalog.to_jsonb(v_existing)
          );
        end if;
        return pg_catalog.jsonb_build_object('outcome', 'key_reused');
      else
        -- The flag lets only these writes set the key and fingerprint
        -- (generations_guard_request_key); it's cleared right after each one.
        perform pg_catalog.set_config('app.generation_admission', 'on', true);
        update public.generations
        set idempotency_key = null
        where id = v_existing.id;
        perform pg_catalog.set_config('app.generation_admission', '', true);
      end if;
    end if;
  end if;

  -- 5. Per-minute limit: at most 10 starts in the last 60 seconds.
  select
    pg_catalog.count(*)::integer,
    pg_catalog.min(created_at)
  into v_minute_count, v_oldest_in_window
  from public.generations
  where user_id = v_uid
    and created_at > now() - interval '60 seconds';

  if v_minute_count >= 10 then
    v_retry_after := greatest(
      1,
      least(
        60,
        pg_catalog.ceil(60.0 - extract(epoch from (now() - v_oldest_in_window)))::integer
      )
    );
    return pg_catalog.jsonb_build_object(
      'outcome', 'rate_limited.per_minute',
      'retry_after_s', v_retry_after
    );
  end if;

  -- 6. Concurrent limit: at most 3 queued or running generations.
  select pg_catalog.count(*)::integer
  into v_active_count
  from public.generations
  where user_id = v_uid
    and status in ('queued', 'running');

  -- The API also holds an in-process slot per running job, which owner writes to status can't
  -- release. Without one it refuses here, before any insert, so the key stays free to retry.
  if v_active_count >= 3 or not coalesce(p_slot_available, false) then
    return pg_catalog.jsonb_build_object(
      'outcome', 'rate_limited.concurrent',
      'retry_after_s', 10
    );
  end if;

  -- 7. Insert queued row from allowed fields in p_row; force server-controlled columns.
  perform pg_catalog.set_config('app.generation_admission', 'on', true);
  insert into public.generations (
    id,
    user_id,
    brand_kit_id,
    brand_kit_snapshot,
    platform,
    provider,
    text_model,
    image_model,
    brief,
    goal,
    call_to_action,
    include_hashtags,
    output,
    logo_overlay,
    prompt_version,
    status,
    stage,
    idempotency_key,
    request_hash
  )
  values (
    coalesce((p_row->>'id')::uuid, pg_catalog.gen_random_uuid()),
    v_uid,
    (p_row->>'brand_kit_id')::uuid,
    p_row->'brand_kit_snapshot',
    p_row->>'platform',
    p_row->>'provider',
    p_row->>'text_model',
    p_row->>'image_model',
    p_row->>'brief',
    p_row->>'goal',
    p_row->>'call_to_action',
    (p_row->>'include_hashtags')::boolean,
    p_row->>'output',
    nullif(p_row->'logo_overlay', 'null'::jsonb),
    p_row->>'prompt_version',
    'queued',
    null,
    p_idempotency_key,
    p_request_hash
  )
  returning * into v_gen;
  perform pg_catalog.set_config('app.generation_admission', '', true);

  -- 8. Return created outcome with full persisted row.
  return pg_catalog.jsonb_build_object(
    'outcome', 'created',
    'generation', pg_catalog.to_jsonb(v_gen)
  );
end;
$$;

revoke all on function public.start_generation(jsonb, text, text, boolean) from public, anon;
grant execute on function public.start_generation(jsonb, text, text, boolean) to authenticated;

-- Part 2: interrupted-generation sweeper & pg_cron schedule (US3).

create extension if not exists pg_cron;

create or replace function private.sweep_interrupted_generations()
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_swept integer;
begin
  update public.generations
  set
    status = 'failed',
    stage = null,
    finished_at = now(),
    error = '{"code":"generation.interrupted","message":"This generation was interrupted. Please try again.","details":{}}'::jsonb
  -- A live job writes its row at every stage (status/stage), and set_updated_at stamps
  -- updated_at. No stage runs anywhere near 5 minutes (caption 60 s, image 150 s), so a row
  -- untouched for 5 minutes has no task behind it. This never fails a slow but live job.
  where status in ('queued', 'running')
    and updated_at < now() - interval '5 minutes';

  get diagnostics v_swept = row_count;
  return v_swept;
end;
$$;

revoke all on function private.sweep_interrupted_generations() from public, anon, authenticated;

select cron.schedule(
  'sweep-interrupted-generations',
  '* * * * *',
  'select private.sweep_interrupted_generations()'
);

commit;
