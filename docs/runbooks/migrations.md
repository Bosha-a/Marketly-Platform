# Runbook: Database Migrations and Schema Safety

All schema, grant, and RLS policy changes in Marketly El Posts follow strict forward-only migration rules (`FR-010`, `FR-011`, `FR-012`).

## Core Rules

1. **Migrations only — never edit schemas in the Supabase Dashboard**:
   - Every database change MUST be delivered as a new SQL file under `supabase/migrations/` and applied via `supabase db push` (staging/production) or `supabase db reset` (local).
   - Manual schema edits in staging or production dashboards are strictly forbidden.
2. **Immutable history**:
   - Once a migration file is merged to `main`, it MUST NEVER be modified, renamed, or deleted.
   - One-time exception (2026-12-25): `20261212003000` and `20261212006000` gained `begin;`/`commit;`, because their `LOCK TABLE` stopped new databases from being set up and no later migration could repair that. `APPROVED_REWRITES` in `scripts/ci/check_migrations.py` allows only that exact content.
3. **Naming and chronological order**:
   - Every migration filename MUST match `^\d{14}_[a-z0-9_]+\.sql$` and sort strictly after the newest migration already on the base branch.
4. **Expand, then contract**:
   - Migrations MUST remain forward-only and compatible with the currently running release.
   - Destructive operations (`DROP TABLE`, `DROP COLUMN`, `ALTER COLUMN ... TYPE`, `RENAME`, `TRUNCATE`) MUST NOT appear in the same release that removes code references. They may only run in a subsequent release and MUST include a `-- contract: <reason>` comment line naming the release that stopped using the object.
5. **Policy tests travel with schema changes**:
   - Any PR that adds or alters a table or policy in `public` or `storage` (`CREATE TABLE`, `ALTER TABLE`, `CREATE POLICY`, `ALTER POLICY`, including unqualified table names, which land in `public`) MUST also add or update pgTAP tests under `supabase/tests/`.
6. **No RLS bypass or anonymous exposure**:
   - Migrations MUST NOT contain `BYPASSRLS`, `DISABLE ROW LEVEL SECURITY`, policies targeting `anon`, `USING (true)` or `WITH CHECK (true)` on user tables, or `GRANT ... TO anon` / `GRANT ... TO public` (PUBLIC includes `anon`).
7. **Functions in `public` are not callable by default; `private` needs `USAGE` for `service_role`**:
   - PostgREST exposes every `public` function at `/rest/v1/rpc/<name>`, and PostgreSQL lets PUBLIC execute new functions. Each new function in `public` MUST `revoke execute on function … from public, anon, authenticated;`, then `grant execute … to authenticated` only if signed-in users should call it.
   - `supabase/tests/014_grants_and_policies.test.sql` fails while any `public` function is executable by `anon` or `authenticated`, so a function meant for users also needs that test's allowlist updated in the same PR.
   - Schema `private` has no `USAGE` grant for `service_role` by default: migrations adding privileged functions there must ensure `grant usage on schema private to service_role;` and explicitly `revoke all … from public, anon, authenticated; grant execute … to service_role;`.

## Local Workflow

With Docker Desktop running and Node 24 on `PATH`:

```powershell
# Reset local database from scratch, apply all migrations, and load seed.sql
pnpm dev:reset-db
# or directly:
pnpm exec supabase db reset

# Run all pgTAP tests under supabase/tests/
pnpm exec supabase test db

# Run RLS, grant, and migration-rule CI checks locally
uv run --project scripts/ci python scripts/ci/check_rls.py
uv run --project scripts/ci python scripts/ci/check_migrations.py --base origin/main
```

## Schema Drift Detection

In the staging and production deployment pipeline (feature `016`), `supabase db diff --linked` runs before release and **fails if any diff is non-empty**, catching out-of-band dashboard edits immediately (`FR-010`).

## Brand Kit rules (feature 008)

`20261212002000_brand_kit_rules.sql` adds the Brand Kit checks `NOT VALID`: they apply to every
new or updated row at once, without scanning the table under an exclusive lock.
`20261212002100_validate_brand_kit_rules.sql` then validates them in its own transaction, under a
lock that doesn't block reads or writes.

Legacy rows that break a rule can only exist from direct PostgREST writes, because the API
returned 501 until feature 008. Before deploying, find them:

```sql
select id, user_id, name from public.brand_kits
where not (char_length(name) between 1 and 60 and name = btrim(name))
   or jsonb_typeof(colors) <> 'array'
   or jsonb_array_length(colors) not between 1 and 10
   or jsonb_array_length(jsonb_path_query_array(colors, '$[*] ? (@.role == "primary")')) <> 1
   or not (created_at >= '0001-01-02 00:00:00+00' and created_at < '9999-12-31 00:00:00+00')
   or not (updated_at >= '0001-01-02 00:00:00+00' and updated_at < '9999-12-31 00:00:00+00');

select a.id, a.user_id, a.brand_kit_id, a.storage_path from public.brand_assets a
where a.storage_path !~ ('^' || a.user_id::text || '/brand-kits/' || a.brand_kit_id::text || '/[^/]+$');
```

The colour and font shape checks are listed in the migration; if the validate migration fails on
one of them, its error names the constraint. For each row found:

1. **Untrimmed or over-long name.** Names are unique per user ignoring case, so pick the first
   free candidate: the trimmed name itself, then `<base> (2)`, `<base> (3)`, and so on, where
   `<base>` is cut short enough that the whole candidate fits in 60 characters:

   ```sql
   with k as (
     select id, user_id, left(btrim(name), 60) as base
     from public.brand_kits where id = '<kit id>'
   ), candidate as (
     select c.name
     from k, lateral (
       select k.base as name, 1 as n
       union all
       select btrim(left(k.base, 60 - char_length(format(' (%s)', n)))) || format(' (%s)', n), n
       from generate_series(2, 99) as n
     ) c
     where not exists (
       select 1 from public.brand_kits other
       where other.user_id = k.user_id and other.id <> k.id
         and lower(other.name) = lower(c.name)
     )
     order by c.n
     limit 1
   )
   update public.brand_kits set name = (select name from candidate)
   where id = '<kit id>';
   ```

   If the base trims to an empty string, choose a name with the owner instead.
2. **Bad colours, fonts or timestamps:** there is no safe automatic fix. Contact the owner, or
   delete the kit if it was a test row. Past generations keep their `brand_kit_snapshot`.
3. **Asset file outside its kit's folder:** move the object in Storage to
   `<user_id>/brand-kits/<brand_kit_id>/<file>` and update `storage_path`, or delete the asset.
   Deleting a kit clears that folder, so a misplaced file is never removed with the wrong kit.

If the validate migration fails, it changes no data and the constraints stay `NOT VALID` (still
enforced for new rows). Repair the rows, then re-run it.

At the 20-kit limit, an insert that collides with one of the user's existing kits (same id, or
same name ignoring case) is let through the limit trigger, so a PostgREST merge-upsert of an
existing kit still works; it updates the row or fails with `23505`, never adding a 21st kit.

## Brand logo cutover (feature 009)

`20261212003000_brand_assets_api_only_writes.sql` removes the signed-in user's write access to
the `brand-assets` bucket. After it, only the API writes there, through the service role, and
only files that passed the image sanitizer.

1. **Apply both migrations first, then deploy the API.** `…003000` cuts browser writes and
   `…003100_brand_asset_lifecycle.sql` adds the cleanup queue and kit tombstones the API relies
   on. The order matters for provenance: if the API ran first, it would sign links while a
   browser could still upload a raw file and attach it to a logo slot with a direct PostgREST
   write. Migration-first is safe for the feature 008 API still running: the guard below proves
   the bucket holds no user upload, and nothing else wrote there before 009, so its kit delete
   has nothing to clear. `…003000` locks `storage.objects` against writers from the count to the
   commit, so no upload can land between the check and the cutover. Once logos exist, don't roll
   the API back below feature 009: the old kit delete can't remove service-role files.
2. **The migration refuses to apply while user-uploaded files exist.** Before feature 009 a
   signed-in user could upload to their own `brand-assets` prefix directly, bypassing the
   sanitizer. Such files record an owner; service-role uploads don't. Find them:

   ```sql
   select name, owner, owner_id, created_at from storage.objects
   where bucket_id = 'brand-assets' and (owner is not null or owner_id is not null);
   ```

   The logo API returned 501 until feature 009 and no screen uploaded logos, so these should be
   test files. Delete them through the Storage API with the service role (not with SQL, which
   leaves the stored bytes behind), along with any `brand_assets` rows that point at them, then
   re-run the migration.
3. **Logo files are removed through a queue.** When a logo row is replaced or deleted (also by a
   kit delete), the database queues the file it named in `public.brand_asset_cleanup` in the
   same transaction, and a queued path can never be attached to a row again. The API removes
   queued files after each logo or kit request on that kit and sets `removed_at`. Entries that
   stay pending (`removed_at is null`) mean Storage removal failed; the next request on that kit
   retries them. Deleted kit ids are kept in `public.brand_kit_tombstones` and can't be reused.

## Content Library rollback (feature 013)

`20261212007000_content_library.sql` tightens `content_items` updates to `(caption, is_favorite)`,
adds `content_items_caption_length`, adds `public.generated_image_cleanup`, and adds the two
cleanup triggers on `content_items`. Forward-fix is preferred; if a manual rollback is required:

1. List any pending image removals **before** dropping the cleanup table, then remove those
   objects via the Storage API so no orphaned files remain under users' prefixes:

   ```sql
   select storage_path
   from public.generated_image_cleanup
   where removed_at is null;
   ```

2. Drop the triggers, functions, cleanup table, caption check, and restore the table-wide
   `UPDATE` grant:

   ```sql
   drop trigger if exists content_items_retire_image on public.content_items;
   drop trigger if exists content_items_refuse_retired_image on public.content_items;
   drop function if exists private.retire_generated_image();
   drop function if exists private.refuse_retired_generated_image();
   drop function if exists private.lock_generated_image_path(text);
   drop table if exists public.generated_image_cleanup;
   alter table public.content_items drop constraint if exists content_items_caption_length;
   grant update on public.content_items to authenticated;
   ```

## Content Regeneration rollback (feature 014)

`20261212008000_content_regeneration.sql` adds `generations.source_content_id`,
`generations.regenerate_scope`, `content_items.version_group_id`, the
`content_items_set_version_group` trigger, and updates `public.start_generation`,
`public.finish_generation` (which now locks the source post first) and
`private.generations_guard_transition` (which now also keeps the two new columns immutable).
Deploy it together with the 014 API: the second foreign key between `content_items` and
`generations` makes the previous API's embedded reads ambiguous (`PGRST201`).
Forward-fix is preferred; if a manual rollback is required:

```sql
drop trigger content_items_set_version_group on public.content_items;
drop function private.content_items_set_version_group();
alter table public.content_items drop column version_group_id;
-- Re-apply all three functions before dropping the columns: the 014 versions name them, so every
-- generations update, start and finish would fail in between.
-- re-apply private.generations_guard_transition from 20261212004000_generation_runner.sql
-- re-apply public.finish_generation from 20261212004000_generation_runner.sql
-- re-apply public.start_generation from 20261212006000_generation_safeguards.sql
alter table public.generations drop column regenerate_scope, drop column source_content_id;
```

Regenerated items stay valid 010 items after a rollback.
