-- Restrict storage.objects write policies (insert, update, delete) to generated-images only
-- (FR-002, research R5). Authenticated users retain read access (storage_objects_select_own) to
-- both private buckets under their own prefix, while brand-assets writes are confined to the API's
-- service-role gateway after kit ownership verification and image sanitization.
--
-- Deploy order: release the API that writes through app.storage.signing BEFORE this migration.
-- That API works under both the old and the new policies; the previous API cleared kit folders
-- with the user's token, which this migration revokes, so running the migration first would
-- break its kit delete. Once applied, don't roll the API back below feature 009.
--
-- Provenance guard: after this migration only the service role writes brand-assets, and it only
-- writes sanitized files, so every logo the API signs passed the sanitizer. That holds only if
-- no file uploaded with a user token is already there. Uploads made with a user token record an
-- owner; the API's service-role uploads don't. Refuse to apply while any user-owned object
-- exists; docs/runbooks/migrations.md, "Brand logo cutover", explains how to review them.

do $$
declare
  v_count bigint;
begin
  select count(*) into v_count
  from storage.objects
  where bucket_id = 'brand-assets'
    and (owner is not null or owner_id is not null);

  if v_count > 0 then
    raise exception
      'brand-assets holds % object(s) uploaded with a user token; review them before API-only writes (docs/runbooks/migrations.md, "Brand logo cutover")',
      v_count
      using errcode = 'P0001';
  end if;
end;
$$;

drop policy if exists storage_objects_insert_own on storage.objects;
drop policy if exists storage_objects_update_own on storage.objects;
drop policy if exists storage_objects_delete_own on storage.objects;

create policy storage_objects_insert_own
  on storage.objects
  for insert
  to authenticated
  with check (
    bucket_id = 'generated-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

create policy storage_objects_update_own
  on storage.objects
  for update
  to authenticated
  using (
    bucket_id = 'generated-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  )
  with check (
    bucket_id = 'generated-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

create policy storage_objects_delete_own
  on storage.objects
  for delete
  to authenticated
  using (
    bucket_id = 'generated-images'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );
