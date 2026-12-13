-- Brand logo lifecycle (feature 009): cleanup bound to the database change that made a file
-- unused, and kit identities that can't be reused.
--
-- 1. Cleanup queue (public.brand_asset_cleanup). When a brand_assets row is deleted (directly,
--    or by a kit cascade) or repointed at another file, the path it named is queued in the same
--    transaction. The API removes queued files and marks them done; a lost response or an
--    interrupted request leaves the entry queued, and the next logo or kit request on that kit
--    finishes the job.
-- 2. A queued path can never be attached again. Otherwise a direct PostgREST write could attach
--    a just-displaced path to another slot before the API removes the file, and the API would
--    delete bytes a live row names. Queueing and attaching take the same per-path advisory lock,
--    so neither slips past the other.
-- 3. The fence: the API inserts a path it uploaded but may not have recorded. Under the same lock
--    the insert either finds a row naming the path (the insert is dropped: the write committed)
--    or queues it, after which any still-in-flight write naming it fails. Both answers are final.
-- 4. Kit tombstones (public.brand_kit_tombstones). A deleted kit's id can't be used again, so a
--    request authorised against one kit can never land on a successor with the same id, and a
--    DELETE that finds no kit can tell "you deleted it" (finish its cleanup) from "it never
--    existed" (touch nothing).
--
-- Both tables are reached through RLS like the other user tables; no public function is added
-- (supabase/tests/014 forbids executable public functions). Both tables cascade from auth.users,
-- and the triggers skip a user who is being deleted: their whole storage prefix goes with the
-- account, so nothing is queued or tombstoned for them.

create table public.brand_asset_cleanup (
  storage_path text primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  brand_kit_id uuid not null,
  queued_at timestamptz not null default now(),
  removed_at timestamptz,
  constraint brand_asset_cleanup_path_in_kit_folder check (
    split_part(storage_path, '/', 1) = user_id::text
    and split_part(storage_path, '/', 2) = 'brand-kits'
    and split_part(storage_path, '/', 3) = brand_kit_id::text
  )
);

create index brand_asset_cleanup_pending_idx
  on public.brand_asset_cleanup (user_id, brand_kit_id)
  where removed_at is null;

create table public.brand_kit_tombstones (
  id uuid primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  deleted_at timestamptz not null default now()
);

alter table public.brand_asset_cleanup enable row level security;
alter table public.brand_kit_tombstones enable row level security;

revoke all on table public.brand_asset_cleanup from public, anon, authenticated;
revoke all on table public.brand_kit_tombstones from public, anon, authenticated;

-- Callers may read their queue, add to it (the fence), and mark entries removed. They can't
-- delete entries, so a queued path stays unattachable.
grant select, insert on table public.brand_asset_cleanup to authenticated;
grant update (removed_at) on table public.brand_asset_cleanup to authenticated;
grant select on table public.brand_kit_tombstones to authenticated;

create policy brand_asset_cleanup_select_own
  on public.brand_asset_cleanup for select to authenticated
  using (user_id = (select auth.uid()));

create policy brand_asset_cleanup_insert_own
  on public.brand_asset_cleanup for insert to authenticated
  with check (user_id = (select auth.uid()) and removed_at is null);

create policy brand_asset_cleanup_update_own
  on public.brand_asset_cleanup for update to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

create policy brand_kit_tombstones_select_own
  on public.brand_kit_tombstones for select to authenticated
  using (user_id = (select auth.uid()));

-- One lock key per path, shared by every trigger below.
create or replace function private.lock_brand_asset_path(p_path text)
returns void
language sql
set search_path = ''
as $$
  select pg_advisory_xact_lock(hashtextextended('brand_asset_path:' || p_path, 0));
$$;

-- ---------------------------------------------------------------------------------------------
-- Queue entries: drop an entry for a path a row still names (the fence's "committed" answer)
-- ---------------------------------------------------------------------------------------------

create or replace function private.queue_brand_asset_cleanup()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  perform private.lock_brand_asset_path(new.storage_path);
  if exists (select 1 from public.brand_assets where storage_path = new.storage_path) then
    return null;
  end if;
  return new;
end;
$$;

create trigger brand_asset_cleanup_queue
  before insert on public.brand_asset_cleanup
  for each row execute function private.queue_brand_asset_cleanup();

-- ---------------------------------------------------------------------------------------------
-- brand_assets: queue displaced paths, refuse queued ones
-- ---------------------------------------------------------------------------------------------

create or replace function private.retire_brand_asset_path()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if tg_op = 'UPDATE' and new.storage_path = old.storage_path then
    return null;
  end if;
  if not exists (select 1 from auth.users where id = old.user_id) then
    return null;
  end if;
  insert into public.brand_asset_cleanup (storage_path, user_id, brand_kit_id)
  values (old.storage_path, old.user_id, old.brand_kit_id)
  on conflict (storage_path) do nothing;
  return null;
end;
$$;

create or replace function private.refuse_retired_brand_asset_path()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if tg_op = 'UPDATE' and new.storage_path = old.storage_path then
    return new;
  end if;
  perform private.lock_brand_asset_path(new.storage_path);
  if exists (select 1 from public.brand_asset_cleanup where storage_path = new.storage_path) then
    raise exception 'brand asset path % is retired and cannot be attached again', new.storage_path
      using errcode = 'P0001';
  end if;
  return new;
end;
$$;

create trigger brand_assets_refuse_retired_path
  before insert or update of storage_path on public.brand_assets
  for each row execute function private.refuse_retired_brand_asset_path();

create trigger brand_assets_retire_path
  after update of storage_path or delete on public.brand_assets
  for each row execute function private.retire_brand_asset_path();

-- ---------------------------------------------------------------------------------------------
-- brand_kits: tombstone deleted ids, refuse their reuse
-- ---------------------------------------------------------------------------------------------

create or replace function private.tombstone_brand_kit()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if exists (select 1 from auth.users where id = old.user_id) then
    insert into public.brand_kit_tombstones (id, user_id)
    values (old.id, old.user_id)
    on conflict (id) do nothing;
  end if;
  return null;
end;
$$;

create or replace function private.refuse_reused_brand_kit_id()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  if exists (select 1 from public.brand_kit_tombstones where id = new.id) then
    raise exception 'brand kit id % belonged to a deleted kit and cannot be reused', new.id
      using errcode = 'P0001';
  end if;
  return new;
end;
$$;

create trigger brand_kits_tombstone
  after delete on public.brand_kits
  for each row execute function private.tombstone_brand_kit();

create trigger brand_kits_refuse_reused_id
  before insert on public.brand_kits
  for each row execute function private.refuse_reused_brand_kit_id();

revoke all on function private.lock_brand_asset_path(text) from public, anon, authenticated;
revoke all on function private.queue_brand_asset_cleanup() from public, anon, authenticated;
revoke all on function private.retire_brand_asset_path() from public, anon, authenticated;
revoke all on function private.refuse_retired_brand_asset_path() from public, anon, authenticated;
revoke all on function private.tombstone_brand_kit() from public, anon, authenticated;
revoke all on function private.refuse_reused_brand_kit_id() from public, anon, authenticated;
