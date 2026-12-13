-- Brand Kit validation check constraints and 20-kit per-user limit trigger (research R1-R3).
--
-- Rationale (R1): A `before insert` trigger acquires a per-user transaction advisory lock
-- (`pg_advisory_xact_lock`) before counting existing rows so concurrent creates at 19 kits
-- serialize per user and cannot exceed 20 kits (`P0001` `brand_kit.limit_reached`).
-- Check constraints use built-in PostgreSQL functions only so authenticated callers require no
-- extra EXECUTE grants.
--
-- Rollout: the checks are added NOT VALID, so this migration takes its exclusive lock only
-- briefly and never scans the table. They apply to every new or updated row from now on.
-- Existing rows are checked by 20261212002100_validate_brand_kit_rules.sql, in its own
-- transaction, under a lock that doesn't block reads or writes. Legacy rows that break a rule
-- (possible only through direct PostgREST writes, since the API returned 501 until now) are
-- repaired or removed first: see docs/runbooks/migrations.md, "Brand Kit rules".
--
-- The shape checks guarantee that every stored row can be read as BrandKitOut: each colour has
-- a #RRGGBB hex, one of the five roles and an optional label of at most 40 characters after
-- trimming; both fonts have a family of 1-60 characters after trimming and one of the three
-- fallbacks. "Trimming" uses exactly the 29 characters Python's str.strip() removes (the
-- bracket class below, decoded by jsonpath from \uXXXX escapes), so the database and
-- FontSpec/ColorEntry agree; tests/unit/test_brand_kit_migration.py keeps them in sync.
-- Timestamps must fit Python's datetime, and an asset's file must sit directly in its own kit's
-- folder, so deleting a kit can clear that folder without touching another kit's logo.
-- The `case` guards stop jsonb_array_length raising 22023 (instead of a 23514 check
-- violation) on a non-array, because check constraints run in no fixed order.

alter table public.brand_kits
  add constraint brand_kits_name_trimmed_len
    check (char_length(name) between 1 and 60 and name = btrim(name)) not valid,
  add constraint brand_kits_colors_count
    check (
      case when jsonb_typeof(colors) = 'array'
        then jsonb_array_length(colors) between 1 and 10
        else false
      end
    ) not valid,
  add constraint brand_kits_one_primary
    check (
      case when jsonb_typeof(colors) = 'array'
        then jsonb_array_length(
          jsonb_path_query_array(colors, '$[*] ? (@.role == "primary")')
        ) = 1
        else false
      end
    ) not valid,
  -- Every element must match; counting the matches (instead of searching for a bad one)
  -- fails closed, because an element whose predicate is "unknown" is simply not counted.
  -- The strict pass rejects non-object elements first: lax mode would unwrap a nested array.
  add constraint brand_kits_colors_shape
    check (
      case when jsonb_typeof(colors) = 'array'
        then not jsonb_path_exists(colors, 'strict $[*] ? (@.type() != "object")')
          and jsonb_array_length(jsonb_path_query_array(colors, 'lax $[*] ? (
            @.hex.type() == "string" && @.hex like_regex "^#[0-9A-Fa-f]{6}$"
            && @.role.type() == "string"
            && (@.role == "primary" || @.role == "secondary" || @.role == "accent"
                || @.role == "neutral" || @.role == "background")
            && (!(exists(@.label)) || @.label.type() == "null"
                || (@.label.type() == "string"
                    && @.label like_regex "^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*.{0,40}[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*$" flag "s"))
          )')) = jsonb_array_length(colors)
        else false
      end
    ) not valid,
  -- Strict mode: a missing key or a wrong type makes the filter unknown, so nothing matches
  -- and the row is rejected. coalesce() turns any suppressed error into a rejection too.
  add constraint brand_kits_fonts_shape
    check (
      coalesce(jsonb_path_exists(fonts, 'strict $ ? (
        @.heading.type() == "object"
        && @.heading.family.type() == "string"
        && @.heading.family like_regex "^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000](.{0,58}[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000])?[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*$" flag "s"
        && @.heading.fallback.type() == "string"
        && (@.heading.fallback == "serif" || @.heading.fallback == "sans-serif"
            || @.heading.fallback == "monospace")
        && @.body.type() == "object"
        && @.body.family.type() == "string"
        && @.body.family like_regex "^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000](.{0,58}[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000])?[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*$" flag "s"
        && @.body.fallback.type() == "string"
        && (@.body.fallback == "serif" || @.body.fallback == "sans-serif"
            || @.body.fallback == "monospace")
      )', '{}', true), false)
    ) not valid,
  add constraint brand_kits_timestamps_in_range
    check (
      created_at >= '0001-01-02 00:00:00+00' and created_at < '9999-12-31 00:00:00+00'
      and updated_at >= '0001-01-02 00:00:00+00' and updated_at < '9999-12-31 00:00:00+00'
    ) not valid;

alter table public.brand_assets
  add constraint brand_assets_path_in_kit_folder
    check (
      storage_path ~ ('^' || user_id::text || '/brand-kits/' || brand_kit_id::text || '/[^/]+$')
    ) not valid;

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

  -- An insert that collides with one of the user's kits (same id or same name) can't add a
  -- kit: ON CONFLICT turns it into an update or a no-op, and a plain insert fails with
  -- 23505. Letting it through keeps PostgREST merge-upserts working at the limit.
  if v_count >= 20 and not exists (
    select 1
    from public.brand_kits
    where id = new.id
       or (user_id = new.user_id and lower(name) = lower(new.name))
  ) then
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
