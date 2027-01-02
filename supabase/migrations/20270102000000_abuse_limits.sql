-- Security audit 2027-01-02: owners could write their own rows and files directly, around the
-- API's limits. New generations and posts now come only from start_generation and
-- finish_generation, files only from a running generation, and everything has a size limit.
begin;

-- 1. generations: client inserts only through start_generation (it sets the flag).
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
    raise exception 'generation.admission_only' using errcode = '42501';
  elsif new.idempotency_key is distinct from old.idempotency_key
    or new.request_hash is distinct from old.request_hash
  then
    raise exception 'generation.admission_only' using errcode = '42501';
  end if;
  return new;
end;
$$;
revoke all on function private.generations_guard_request_key() from public, anon, authenticated;

-- 2. content_items: client inserts only through finish_generation.
create function private.content_items_guard_insert()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if current_user in ('authenticated', 'anon')
    and coalesce(pg_catalog.current_setting('app.generation_finish', true), '') <> 'on'
  then
    raise exception 'content.finish_only' using errcode = '42501';
  end if;
  return new;
end;
$$;
revoke all on function private.content_items_guard_insert() from public, anon, authenticated;
create trigger content_items_guard_insert
  before insert on public.content_items
  for each row execute function private.content_items_guard_insert();

-- Unchanged except that it sets app.generation_finish around its insert.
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

    perform pg_catalog.set_config('app.generation_finish', 'on', true);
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
    perform pg_catalog.set_config('app.generation_finish', '', true);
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

-- 3. Size limits. text_model and image_model go into provider URLs, so only plain ids.
alter table public.generations
  add constraint generations_snapshot_size
    check (octet_length(brand_kit_snapshot::text) <= 32768) not valid,
  add constraint generations_error_size
    check (error is null or octet_length(error::text) <= 8192) not valid,
  add constraint generations_model_ids
    check (
      text_model ~ '^[A-Za-z0-9][A-Za-z0-9._:-]*$'
      and (image_model is null or image_model ~ '^[A-Za-z0-9][A-Za-z0-9._:-]*$')
    ) not valid;
alter table public.content_items
  add constraint content_items_snapshot_size
    check (octet_length(brand_kit_snapshot::text) <= 32768) not valid,
  add constraint content_items_text_size
    check (
      char_length(original_caption) <= 63206
      and cardinality(hashtags) <= 50
      and octet_length(hashtags::text) <= 65536
    ) not valid;
alter table public.brand_kits
  add constraint brand_kits_json_size
    check (octet_length(colors::text) <= 16384 and octet_length(fonts::text) <= 8192) not valid;
alter table public.brand_assets
  add constraint brand_assets_text_size
    check (char_length(storage_path) <= 300 and char_length(mime_type) <= 100) not valid;
alter table public.brand_asset_cleanup
  add constraint brand_asset_cleanup_path_size
    check (char_length(storage_path) <= 300) not valid;

-- 4. Clients may queue at most 200 logo files an hour; the server sets the time.
create function private.limit_client_asset_cleanup()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  if current_user not in ('authenticated', 'anon') then
    return new;
  end if;
  new.queued_at := pg_catalog.now();
  if (
    select pg_catalog.count(*)
    from public.brand_asset_cleanup
    where user_id = new.user_id
      and queued_at > pg_catalog.now() - interval '1 hour'
  ) >= 200 then
    raise exception 'asset.cleanup_limit' using errcode = 'P0001';
  end if;
  return new;
end;
$$;
revoke all on function private.limit_client_asset_cleanup() from public, anon, authenticated;
create trigger brand_asset_cleanup_client_limit
  before insert on public.brand_asset_cleanup
  for each row execute function private.limit_client_asset_cleanup();

-- 5. generated-images: one file per running generation, and 1 GB per user.
create function private.generated_image_bytes(p_user_id uuid)
returns bigint
language sql
stable
security definer
set search_path = ''
as $$
  select coalesce(sum((metadata->>'size')::bigint), 0)::bigint
  from storage.objects
  where bucket_id = 'generated-images'
    and name like p_user_id::text || '/%';
$$;
revoke all on function private.generated_image_bytes(uuid) from public, anon, authenticated;

create function private.may_store_generated_image(p_name text)
returns boolean
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_uid uuid := auth.uid();
  v_parts text[] := pg_catalog.string_to_array(p_name, '/');
begin
  if v_uid is null
    or pg_catalog.cardinality(v_parts) <> 3
    or v_parts[1] <> v_uid::text
    or v_parts[3] !~ '^[0-9a-f-]{36}\.png$'
  then
    return false;
  end if;
  if not exists (
    select 1 from public.generations
    where id::text = v_parts[2] and user_id = v_uid and status = 'running'
  ) then
    return false;
  end if;
  if exists (
    select 1 from storage.objects
    where bucket_id = 'generated-images'
      and name like v_parts[1] || '/' || v_parts[2] || '/%'
  ) then
    return false;
  end if;
  return private.generated_image_bytes(v_uid) < 1073741824;
end;
$$;
revoke all on function private.may_store_generated_image(text) from public, anon;
-- The storage policy runs it as the caller. The private schema itself stays closed to clients.
grant execute on function private.may_store_generated_image(text) to authenticated;

drop policy storage_objects_insert_own on storage.objects;
create policy storage_objects_insert_own
  on storage.objects
  for insert
  to authenticated
  with check (
    bucket_id = 'generated-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
    and private.may_store_generated_image(name)
  );
-- The API never overwrites an image, so nobody needs to update one.
drop policy storage_objects_update_own on storage.objects;

-- Lets the API refuse before the user pays the provider for an image that can't be saved.
create function public.image_storage_full()
returns boolean
language sql
stable
security invoker
set search_path = ''
as $$
  select coalesce(sum((metadata->>'size')::bigint), 0) >= 1073741824
  from storage.objects
  where bucket_id = 'generated-images'
    and name like auth.uid()::text || '/%';
$$;
revoke all on function public.image_storage_full() from public, anon;
grant execute on function public.image_storage_full() to authenticated;

-- 6. API key checks: 10 a minute per user, counted in the database so restarts don't reset it.
create table private.credential_checks (
  user_id uuid primary key references auth.users (id) on delete cascade,
  window_started_at timestamptz not null default now(),
  checks integer not null default 1
);
alter table private.credential_checks enable row level security;
revoke all on table private.credential_checks from public, anon, authenticated;

create function private.admit_credential_check(p_user_id uuid)
returns integer
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_row private.credential_checks%rowtype;
begin
  insert into private.credential_checks as c (user_id)
  values (p_user_id)
  on conflict (user_id) do update
    set window_started_at = case
          when c.window_started_at <= pg_catalog.now() - interval '60 seconds'
            then pg_catalog.now() else c.window_started_at end,
        checks = case
          when c.window_started_at <= pg_catalog.now() - interval '60 seconds'
            then 1 else least(c.checks + 1, 11) end
  returning * into v_row;
  if v_row.checks <= 10 then
    return 0;
  end if;
  return greatest(1, pg_catalog.ceil(
    60 - extract(epoch from (pg_catalog.now() - v_row.window_started_at)))::integer);
end;
$$;
comment on function private.admit_credential_check(uuid) is
  'Counts one key check. Returns 0 when allowed, else the seconds to wait.';
revoke all on function private.admit_credential_check(uuid) from public, anon, authenticated;
grant execute on function private.admit_credential_check(uuid) to service_role;

commit;
