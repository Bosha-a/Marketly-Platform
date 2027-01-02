-- Feature 014: content_items.version_group_id trigger, deletion continuity, grants, and finish_generation errors (D1-D4, D7).
begin;
\ir _support/helpers.psql
select pg_temp.allow_client_inserts();

select plan(15);

select pg_temp.create_user('cv-a@example.test') as user_a \gset
select pg_temp.create_user('cv-b@example.test') as user_b \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as gen_v1 \gset
select gen_random_uuid() as gen_v2 \gset
select gen_random_uuid() as gen_v3 \gset
select gen_random_uuid() as gen_deleted_src \gset
select gen_random_uuid() as gen_retired_img \gset
select gen_random_uuid() as gen_cross_tenant \gset
select gen_random_uuid() as item_v1 \gset
select gen_random_uuid() as item_v2 \gset
select gen_random_uuid() as item_v3 \gset
select gen_random_uuid() as item_to_delete \gset
select gen_random_uuid() as gen_img_del \gset
select :'user_a' || '/' || :'gen_img_del' || '/retired.png' as retired_path \gset

insert into public.brand_kits (id, user_id, name, colors, fonts)
values (
  :'kit_a'::uuid,
  :'user_a'::uuid,
  'Versions Kit A',
  '[{"hex":"#112233","role":"primary"}]'::jsonb,
  '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
);

select pg_temp.authenticate_as(:'user_a'::uuid);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output, prompt_version, status
)
values
  (:'gen_v1'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Version chain brief one.', 'awareness', true, 'caption_and_image', 'v1', 'queued'),
  (:'gen_v2'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Version chain brief two.', 'awareness', true, 'caption_and_image', 'v1', 'queued'),
  (:'gen_v3'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Version chain brief three.', 'awareness', true, 'caption_and_image', 'v1', 'queued'),
  (:'gen_img_del'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Retired image source brief.', 'awareness', true, 'caption_and_image', 'v1', 'queued'),
  (:'gen_deleted_src'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Deleted source brief.', 'awareness', true, 'caption', 'v1', 'queued'),
  (:'gen_retired_img'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', 'fake-image-gemini', 'Retired path brief.', 'awareness', true, 'caption', 'v1', 'queued');

-- 1: D1 - item with no source gets version_group_id = id
select is(
  public.finish_generation(
    :'gen_v1'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', :'item_v1'::uuid,
      'source_content_id', null,
      'caption', 'Version 1 caption',
      'original_caption', 'Version 1 caption',
      'hashtags', '[]'::jsonb,
      'image_path', null,
      'image_width', null,
      'image_height', null,
      'is_favorite', false
    )
  ),
  true,
  'finish_generation succeeds for root item v1'
);

select is(
  (select version_group_id from public.content_items where id = :'item_v1'::uuid),
  :'item_v1'::uuid,
  'item with no source gets version_group_id = own id (D1)'
);

-- 2-3: D2 - second and third versions inherit root version_group_id
select is(
  public.finish_generation(
    :'gen_v2'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', :'item_v2'::uuid,
      'source_content_id', :'item_v1'::uuid,
      'caption', 'Version 2 caption',
      'original_caption', 'Version 2 caption',
      'hashtags', '[]'::jsonb,
      'image_path', null,
      'image_width', null,
      'image_height', null,
      'is_favorite', false
    )
  ),
  true,
  'finish_generation succeeds for v2 referencing v1'
);

select is(
  public.finish_generation(
    :'gen_v3'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', :'item_v3'::uuid,
      'source_content_id', :'item_v2'::uuid,
      'caption', 'Version 3 caption',
      'original_caption', 'Version 3 caption',
      'hashtags', '[]'::jsonb,
      'image_path', null,
      'image_width', null,
      'image_height', null,
      'is_favorite', false
    )
  ),
  true,
  'finish_generation succeeds for v3 referencing v2'
);

select pg_temp.reset_role();
update public.content_items set created_at = now() - interval '3 seconds' where id = :'item_v1'::uuid;
update public.content_items set created_at = now() - interval '2 seconds' where id = :'item_v2'::uuid;
update public.content_items set created_at = now() - interval '1 second' where id = :'item_v3'::uuid;
select pg_temp.authenticate_as(:'user_a'::uuid);

select results_eq(
  format(
    $$ select id from public.content_items where version_group_id = %L::uuid order by created_at, id $$,
    :'item_v1'
  ),
  array[:'item_v1'::uuid, :'item_v2'::uuid, :'item_v3'::uuid],
  'v1, v2, and v3 all share v1''s version_group_id (D2)'
);

-- 4: D3 - deleting the middle version leaves v1 and v3 in one group (with v3.source_content_id nulled)
delete from public.content_items where id = :'item_v2'::uuid;

select results_eq(
  format(
    $$ select id from public.content_items where version_group_id = %L::uuid order by created_at, id $$,
    :'item_v1'
  ),
  array[:'item_v1'::uuid, :'item_v3'::uuid],
  'deleting the middle version leaves v1 and v3 in the same version_group_id (D3)'
);

-- 5: D4 - authenticated cannot update version_group_id
select throws_ok(
  format(
    $$ update public.content_items set version_group_id = %L::uuid where id = %L::uuid $$,
    gen_random_uuid(),
    :'item_v3'
  ),
  '42501',
  null,
  'authenticated update of version_group_id raises 42501 (D4)'
);

-- 6: D7a - finish_generation with a deleted source_content_id raises 23503 (not 23502)
select throws_ok(
  format(
    $$
      select public.finish_generation(
        %L::uuid,
        'succeeded',
        null,
        jsonb_build_object(
          'id', gen_random_uuid(),
          'source_content_id', %L::uuid,
          'caption', 'After source delete',
          'original_caption', 'After source delete',
          'hashtags', '[]'::jsonb,
          'image_path', null,
          'image_width', null,
          'image_height', null,
          'is_favorite', false
        )
      )
    $$,
    :'gen_deleted_src',
    :'item_v2'
  ),
  '23503',
  null,
  'finish_generation with a deleted source_content_id raises 23503 (D7)'
);

-- 7: D7b - finish_generation with a retired image_path raises P0001
select is(
  public.finish_generation(
    :'gen_img_del'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', :'item_to_delete'::uuid,
      'source_content_id', null,
      'caption', 'Source with image',
      'original_caption', 'Source with image',
      'hashtags', '[]'::jsonb,
      'image_path', :'retired_path',
      'image_width', 1080,
      'image_height', 1350,
      'is_favorite', false
    )
  ),
  true,
  'seed item with image path to retire'
);
delete from public.content_items where id = :'item_to_delete'::uuid;

select throws_ok(
  format(
    $$
      select public.finish_generation(
        %L::uuid,
        'succeeded',
        null,
        jsonb_build_object(
          'id', gen_random_uuid(),
          'source_content_id', null,
          'caption', 'Using retired path',
          'original_caption', 'Using retired path',
          'hashtags', '[]'::jsonb,
          'image_path', %L,
          'image_width', 1080,
          'image_height', 1350,
          'is_favorite', false
        )
      )
    $$,
    :'gen_retired_img',
    :'retired_path'
  ),
  'P0001',
  null,
  'finish_generation with a retired image_path raises P0001 (D7)'
);

-- 8: cross-tenant source_content_id at finish_generation raises 23503
select pg_temp.reset_role();
insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output, prompt_version, status
) values (
  :'gen_cross_tenant'::uuid, :'user_b'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
  'fake-text-gemini', null, 'Cross-tenant finish brief.', 'awareness', true, 'caption', 'v1', 'queued'
);
select pg_temp.authenticate_as(:'user_b'::uuid);
select throws_ok(
  format(
    $$
      select public.finish_generation(
        %L::uuid,
        'succeeded',
        null,
        jsonb_build_object(
          'id', gen_random_uuid(),
          'source_content_id', %L::uuid,
          'caption', 'Cross tenant attempt',
          'original_caption', 'Cross tenant attempt',
          'hashtags', '[]'::jsonb,
          'image_path', null,
          'image_width', null,
          'image_height', null,
          'is_favorite', false
        )
      )
    $$,
    :'gen_cross_tenant',
    :'item_v1'
  ),
  '23503',
  null,
  'user B cannot finish_generation linking to user A''s item'
);

-- 9: index and function privilege checks
select pg_temp.reset_role();
select has_index(
  'public', 'content_items', 'content_items_user_version_group_idx',
  'content_items_user_version_group_idx supports version group reads'
);

select is_empty(
  $q$
  select p.oid::regprocedure::text, r.rolname
  from pg_proc p
  join pg_namespace n on n.oid = p.pronamespace
  cross join (values ('public'), ('anon'), ('authenticated')) as r(rolname)
  where n.nspname = 'private'
    and p.proname = 'content_items_set_version_group'
    and (
      case r.rolname
        when 'public' then has_function_privilege('public', p.oid, 'EXECUTE')
        else has_function_privilege(r.rolname, p.oid, 'EXECUTE')
      end
    )
  $q$,
  'private.content_items_set_version_group is not executable by public, anon, or authenticated'
);

-- A caption-only version reuses the source's image, so it keeps that image's model.
select pg_temp.reset_role();
select gen_random_uuid() as gen_reuse \gset
select gen_random_uuid() as item_img \gset
select gen_random_uuid() as item_reuse \gset
insert into public.content_items (
  id, user_id, generation_id, platform, provider, text_model, image_model, caption,
  original_caption, hashtags, image_path, image_width, image_height, brand_kit_snapshot
)
values (
  :'item_img'::uuid, :'user_a'::uuid, :'gen_v1'::uuid, 'instagram', 'gemini', 'fake-text-gemini',
  'image-model-x', 'With image', 'With image', '{}',
  :'user_a' || '/' || :'gen_v1' || '/reused.png', 1080, 1350, '{"id":"k","name":"Kit"}'::jsonb
);
select pg_temp.authenticate_as(:'user_a'::uuid);
insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, image_model,
  brief, goal, include_hashtags, output, prompt_version, status, source_content_id, regenerate_scope
)
values (
  :'gen_reuse'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{"id":"k","name":"Kit"}'::jsonb,
  'instagram', 'gemini', 'fake-text-gemini', null, 'Caption only brief.', 'awareness', true,
  'caption', 'v1', 'queued', :'item_img'::uuid, 'caption'
);
select is(
  public.finish_generation(
    :'gen_reuse'::uuid,
    'succeeded',
    null,
    jsonb_build_object(
      'id', :'item_reuse'::uuid,
      'source_content_id', :'item_img'::uuid,
      'caption', 'New caption',
      'original_caption', 'New caption',
      'image_path', :'user_a' || '/' || :'gen_v1' || '/reused.png',
      'image_width', 1080,
      'image_height', 1350
    )
  ),
  true,
  'finish_generation saves a caption-only version that reuses the image'
);
select is(
  (select image_model from public.content_items where id = :'item_reuse'::uuid),
  'image-model-x',
  'a version that reuses an image keeps the model that made it'
);

select * from finish();
rollback;
