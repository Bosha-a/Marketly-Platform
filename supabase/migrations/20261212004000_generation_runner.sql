-- Generation runner schema additions, state-machine guard, and atomic finish/cancel RPCs (010).

alter table public.generations
  add column prompt_version text not null default 'v1'
    constraint generations_prompt_version_format check (prompt_version ~ '^v[0-9]+$');

alter table public.generations
  alter column prompt_version drop default;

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

create trigger generations_guard_transition
  before update on public.generations
  for each row execute function private.generations_guard_transition();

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
      v_gen.image_model,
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

create or replace function public.cancel_generation(p_generation_id uuid)
returns setof public.generations
language sql
security invoker
set search_path = ''
as $$
  update public.generations
  set
    status = 'canceled',
    stage = null,
    cancel_requested = true,
    finished_at = now()
  where id = p_generation_id
    and status in ('queued', 'running')
  returning *;
$$;

revoke all on function public.cancel_generation(uuid) from public, anon;
grant execute on function public.cancel_generation(uuid) to authenticated;
