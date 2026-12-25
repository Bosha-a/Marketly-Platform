-- Content Library (feature 013): column-level edit grants and caption length check.

-- Part 1: edit safety on public.content_items.
-- Only caption and is_favorite may be updated by authenticated callers; original_caption,
-- image_path, generation_id, brand_kit_snapshot, hashtags, platform, text_model, and
-- user_id stay immutable to users even over direct PostgREST calls.
revoke update on public.content_items from authenticated;
grant update (caption, is_favorite) on public.content_items to authenticated;

do $$
declare
  v_bad_ids text;
begin
  select string_agg(id::text, ', ' order by created_at, id)
  into v_bad_ids
  from public.content_items
  where btrim(caption) = ''
    or char_length(caption) > case platform
      when 'instagram' then 2200
      when 'linkedin' then 3000
      when 'facebook' then 63206
    end;

  if v_bad_ids is not null then
    raise exception 'content_items_caption_length pre-check failed for row ids: %', v_bad_ids;
  end if;
end;
$$;

alter table public.content_items
  add constraint content_items_caption_length check (
    btrim(caption) <> ''
    and char_length(caption) <= case platform
      when 'instagram' then 2200
      when 'linkedin' then 3000
      when 'facebook' then 63206
    end
  );

-- Part 2: generated image cleanup queue and triggers.
-- Decides in the same transaction as a content_items delete whether the image is still
-- referenced by any other item (014 sharing), queues unreferenced paths, and refuses
-- attaching a retired path so concurrent inserts cannot reuse a file being removed.
create table public.generated_image_cleanup (
  storage_path text primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  queued_at timestamptz not null default now(),
  removed_at timestamptz,
  constraint generated_image_cleanup_path_prefix check (
    split_part(storage_path, '/', 1) = user_id::text
  )
);

-- The retire trigger asks "does any other item still name this path?" on every delete. Without
-- this index that is a sequential scan of every tenant's content_items.
create index content_items_image_path_idx
  on public.content_items (image_path)
  where image_path is not null;

create index generated_image_cleanup_pending_idx
  on public.generated_image_cleanup (user_id)
  where removed_at is null;

alter table public.generated_image_cleanup enable row level security;

revoke all on table public.generated_image_cleanup from public, anon, authenticated;
grant select on table public.generated_image_cleanup to authenticated;
grant update (removed_at) on table public.generated_image_cleanup to authenticated;

create policy generated_image_cleanup_select_own
  on public.generated_image_cleanup for select to authenticated
  using (user_id = (select auth.uid()));

create policy generated_image_cleanup_update_own
  on public.generated_image_cleanup for update to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

create or replace function private.lock_generated_image_path(p_path text)
returns void
language sql
security definer
set search_path = ''
as $$
  select pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('generated_image_path:' || p_path, 0)
  );
$$;

create or replace function private.retire_generated_image()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if old.image_path is null then
    return null;
  end if;
  perform private.lock_generated_image_path(old.image_path);
  -- Skip queueing when the owning user is being deleted (account deletion removes the prefix).
  if not exists (select 1 from auth.users where id = old.user_id) then
    return null;
  end if;
  -- Keep the file if another content item still references it (014 shared images).
  if exists (select 1 from public.content_items where image_path = old.image_path) then
    return null;
  end if;
  insert into public.generated_image_cleanup (storage_path, user_id)
  values (old.image_path, old.user_id)
  on conflict (storage_path) do nothing;
  return null;
end;
$$;

create or replace function private.refuse_retired_generated_image()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if new.image_path is null then
    return new;
  end if;
  if tg_op = 'UPDATE' and new.image_path = old.image_path then
    return new;
  end if;
  perform private.lock_generated_image_path(new.image_path);
  if exists (select 1 from public.generated_image_cleanup where storage_path = new.image_path) then
    raise exception 'generated image path % is retired and cannot be attached', new.image_path
      using errcode = 'P0001';
  end if;
  return new;
end;
$$;

create trigger content_items_refuse_retired_image
  before insert or update of image_path on public.content_items
  for each row execute function private.refuse_retired_generated_image();

create trigger content_items_retire_image
  after delete on public.content_items
  for each row execute function private.retire_generated_image();

revoke all on function private.lock_generated_image_path(text) from public, anon, authenticated;
revoke all on function private.retire_generated_image() from public, anon, authenticated;
revoke all on function private.refuse_retired_generated_image() from public, anon, authenticated;
