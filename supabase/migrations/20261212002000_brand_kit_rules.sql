-- Brand Kit validation check constraints and 20-kit per-user limit trigger (research R1-R3).
--
-- Rationale (R1): A `before insert` trigger acquires a per-user transaction advisory lock
-- (`pg_advisory_xact_lock`) before counting existing rows so concurrent creates at 19 kits
-- serialize per user and cannot exceed 20 kits (`P0001` `brand_kit.limit_reached`).
-- Check constraints use built-in PostgreSQL functions only so authenticated callers require no
-- extra EXECUTE grants.

alter table public.brand_kits
  add constraint brand_kits_name_trimmed_len
    check (char_length(name) between 1 and 60 and name = btrim(name)),
  -- `case` guards: check constraints run in no fixed order, and jsonb_array_length raises
  -- 22023 (not 23514) on a non-array, which would surface as a 500 instead of a check
  -- violation. The existing jsonb_typeof check still reports the wrong type.
  add constraint brand_kits_colors_count
    check (
      case when jsonb_typeof(colors) = 'array'
        then jsonb_array_length(colors) between 1 and 10
        else false
      end
    ),
  add constraint brand_kits_one_primary
    check (
      case when jsonb_typeof(colors) = 'array'
        then jsonb_array_length(
          jsonb_path_query_array(colors, '$[*] ? (@.role == "primary")')
        ) = 1
        else false
      end
    );

create or replace function private.enforce_brand_kit_limit()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_count integer;
begin
  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('brand_kits:' || new.user_id::text, 0)
  );

  select count(*) into v_count
  from public.brand_kits
  where user_id = new.user_id;

  if v_count >= 20 then
    raise exception 'brand_kit.limit_reached' using errcode = 'P0001';
  end if;

  return new;
end;
$$;

-- Triggers don't check EXECUTE when they fire, so nobody needs it. Revoke the default PUBLIC
-- grant, as for private.handle_new_user().
revoke all on function private.enforce_brand_kit_limit() from public, anon, authenticated;

create trigger brand_kits_limit
  before insert on public.brand_kits
  for each row execute function private.enforce_brand_kit_limit();
