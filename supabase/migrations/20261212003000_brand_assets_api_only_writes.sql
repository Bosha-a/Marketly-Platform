-- Restrict storage.objects write policies (insert, update, delete) to generated-images only
-- (FR-002, research R5). Authenticated users retain read access (storage_objects_select_own) to
-- both private buckets under their own prefix, while brand-assets writes are confined to the API's
-- service-role gateway after kit ownership verification and image sanitization.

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
