-- Content regeneration and version history (feature 014).
-- Adds regeneration provenance columns on generations, version_group_id + trigger on
-- content_items, updates start_generation to store and validate the pair, and updates
-- finish_generation to lock the source post first and keep a reused image's model.

begin;

-- 1. Regeneration columns, composite same-owner FK, and index on public.generations.
alter table public.generations
  add column source_content_id uuid,
  add column regenerate_scope text
    check (regenerate_scope is null or regenerate_scope in ('caption', 'image', 'both'));

alter table public.generations
  add constraint generations_source_content_user_fkey
  foreign key (source_content_id, user_id)
  references public.content_items (id, user_id)
  on delete set null (source_content_id);

create index generations_source_content_id_idx
  on public.generations (source_content_id)
  where source_content_id is not null;

-- 2. Version grouping on public.content_items (survives deletion of middle versions).
lock table public.content_items in share row exclusive mode;

alter table public.content_items
  add column version_group_id uuid;

-- The backfill isn't an edit: without this, every post's updated_at would become now().
alter table public.content_items disable trigger set_updated_at;

with recursive roots as (
  select id, user_id, id as root_id, array[id] as visited
  from public.content_items
  where source_content_id is null
  union all
  select c.id, c.user_id, r.root_id, r.visited || c.id
  from public.content_items c
  join roots r on c.source_content_id = r.id and c.user_id = r.user_id
  where not (c.id = any(r.visited))
)
update public.content_items ci
set version_group_id = roots.root_id
from roots
where ci.id = roots.id;

-- Defensive anchor for any orphan row (none expected under the composite FK).
update public.content_items
set version_group_id = id
where version_group_id is null;

alter table public.content_items enable trigger set_updated_at;

alter table public.content_items
  alter column version_group_id set not null;

create index content_items_user_version_group_idx
  on public.content_items (user_id, version_group_id, created_at, id);

-- 3. Assign version_group_id on insert under RLS.
-- When source_content_id is missing or owned by another user, fall back to new.id so the
-- NOT NULL check passes and the composite FK raises 23503 instead of 23502.
create or replace function private.content_items_set_version_group()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_group_id uuid;
begin
  if new.id is null then
    new.id := pg_catalog.gen_random_uuid();
  end if;

  if new.source_content_id is null then
    new.version_group_id := new.id;
  else
    select version_group_id
    into v_group_id
    from public.content_items
    where id = new.source_content_id
      and user_id = new.user_id;

    if found then
      new.version_group_id := v_group_id;
    else
      new.version_group_id := new.id;
    end if;
  end if;

  return new;
end;
$$;

revoke all on function private.content_items_set_version_group() from public, anon, authenticated;

create trigger content_items_set_version_group
  before insert on public.content_items
  for each row execute function private.content_items_set_version_group();

-- 4. Update public.start_generation (same signature) to accept and enforce the pair.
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
  v_source_content_id uuid;
  v_regenerate_scope text;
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

  -- 2b. Regeneration provenance: source_content_id and regenerate_scope must be both set or both null.
  v_source_content_id := (p_row->>'source_content_id')::uuid;
  v_regenerate_scope := p_row->>'regenerate_scope';
  if (v_source_content_id is null) <> (v_regenerate_scope is null) then
    raise exception 'source_content_id and regenerate_scope must both be set or both be null'
      using errcode = '22023';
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
    request_hash,
    source_content_id,
    regenerate_scope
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
    p_request_hash,
    v_source_content_id,
    v_regenerate_scope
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

-- 5. Regeneration provenance is admission-only: extend 010's guard so owner writes over
-- PostgREST can't rewrite it. The FK's `on delete set null (source_content_id)` may still null
-- source_content_id (same pattern as brand_kit_id).
create or replace function private.generations_guard_transition()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if old.status in ('succeeded', 'partially_succeeded', 'failed', 'canceled') then
    if new.status is distinct from old.status
      or new.stage is distinct from old.stage
      or new.error is distinct from old.error
      or new.finished_at is distinct from old.finished_at
      or new.cancel_requested is distinct from old.cancel_requested
    then
      raise exception 'generation.terminal' using errcode = 'P0001';
    end if;
  end if;

  if new.id is distinct from old.id
    or new.user_id is distinct from old.user_id
    or (new.brand_kit_id is not null and new.brand_kit_id is distinct from old.brand_kit_id)
    or new.brand_kit_snapshot is distinct from old.brand_kit_snapshot
    or new.platform is distinct from old.platform
    or new.provider is distinct from old.provider
    or new.text_model is distinct from old.text_model
    or new.image_model is distinct from old.image_model
    or new.brief is distinct from old.brief
    or new.goal is distinct from old.goal
    or new.call_to_action is distinct from old.call_to_action
    or new.include_hashtags is distinct from old.include_hashtags
    or new.output is distinct from old.output
    or new.logo_overlay is distinct from old.logo_overlay
    or new.prompt_version is distinct from old.prompt_version
    or (new.source_content_id is not null
      and new.source_content_id is distinct from old.source_content_id)
    or new.regenerate_scope is distinct from old.regenerate_scope
    or new.created_at is distinct from old.created_at
    or (old.started_at is not null and new.started_at is distinct from old.started_at)
  then
    raise exception 'generation.immutable' using errcode = 'P0001';
  end if;

  if (new.status = 'running') <> (new.stage is not null) then
    raise exception 'generation.invalid_stage' using errcode = 'P0001';
  end if;

  if new.status is distinct from old.status then
    if old.status = 'queued' and new.status in ('running', 'succeeded', 'partially_succeeded', 'failed', 'canceled') then
      null;
    elsif old.status = 'running' and new.status in ('succeeded', 'partially_succeeded', 'failed', 'canceled') then
      null;
    else
      raise exception 'generation.invalid_transition' using errcode = 'P0001';
    end if;
  end if;

  return new;
end;
$$;

revoke all on function private.generations_guard_transition() from public, anon, authenticated;

-- 6. Save a job's result (same signature as 010).
create or replace function public.finish_generation(
  p_generation_id uuid,
  p_status text,
  p_error jsonb default null,
  p_content jsonb default null
)
returns boolean
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_uid uuid := auth.uid();
  v_gen public.generations%rowtype;
  v_hashtags text[];
  v_source_image_model text;
begin
  if v_uid is null then
    raise exception 'authentication required' using errcode = '42501';
  end if;

  if p_status not in ('succeeded', 'partially_succeeded', 'failed') then
    raise exception 'invalid finish status: %', p_status using errcode = '22023';
  end if;

  if p_status in ('succeeded', 'partially_succeeded') and p_content is null then
    raise exception 'p_content is required for status %', p_status using errcode = '22023';
  end if;

  if p_status = 'failed' and p_content is not null then
    raise exception 'p_content must be null for failed status' using errcode = '22023';
  end if;

  -- Lock the source post before the generation. Deleting a post locks it first and then clears
  -- generations.source_content_id; taking the locks the other way round here would deadlock.
  -- A source that is already gone locks nothing, and the insert below raises 23503.
  if p_content is not null and p_content->>'source_content_id' is not null then
    select image_model
    into v_source_image_model
    from public.content_items
    where id = (p_content->>'source_content_id')::uuid
      and user_id = v_uid
    for key share;
  end if;

  select *
  into v_gen
  from public.generations
  where id = p_generation_id
  for update;

  if not found then
    return false;
  end if;

  if v_gen.status in ('succeeded', 'partially_succeeded', 'failed', 'canceled') then
    return false;
  end if;

  if p_content is not null then
    v_hashtags := coalesce(
      (
        select pg_catalog.array_agg(elem)
        from pg_catalog.jsonb_array_elements_text(
          coalesce(p_content->'hashtags', '[]'::jsonb)
        ) as elem
      ),
      '{}'::text[]
    );

    insert into public.content_items (
      id,
      user_id,
      generation_id,
      source_content_id,
      platform,
      provider,
      text_model,
      image_model,
      caption,
      original_caption,
      hashtags,
      image_path,
      image_width,
      image_height,
      brand_kit_snapshot,
      is_favorite
    )
    values (
      coalesce((p_content->>'id')::uuid, pg_catalog.gen_random_uuid()),
      v_uid,
      v_gen.id,
      (p_content->>'source_content_id')::uuid,
      v_gen.platform,
      v_gen.provider,
      v_gen.text_model,
      -- A caption-only version keeps the source's image, so it keeps that image's model too.
      case
        when v_gen.regenerate_scope = 'caption' and p_content->>'image_path' is not null
          then v_source_image_model
        else v_gen.image_model
      end,
      p_content->>'caption',
      p_content->>'original_caption',
      v_hashtags,
      p_content->>'image_path',
      (p_content->>'image_width')::integer,
      (p_content->>'image_height')::integer,
      v_gen.brand_kit_snapshot,
      coalesce((p_content->>'is_favorite')::boolean, false)
    );
  end if;

  update public.generations
  set
    status = p_status,
    stage = null,
    error = p_error,
    finished_at = now()
  where id = p_generation_id;

  return true;
end;
$$;

revoke all on function public.finish_generation(uuid, text, jsonb, jsonb) from public, anon;
grant execute on function public.finish_generation(uuid, text, jsonb, jsonb) to authenticated;

-- 7. Column grants on public.content_items stay unchanged: authenticated cannot update
-- version_group_id (42501).

commit;
