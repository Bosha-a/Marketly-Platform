-- Feature 013: column-level update grants and caption length check on content_items (D1, D2, D9).
begin;
\ir _support/helpers.psql

select plan(20);

select pg_temp.create_user('edit-grants-a@example.test') as user_a \gset
select pg_temp.create_user('edit-grants-b@example.test') as user_b \gset
select gen_random_uuid() as gen_ig \gset
select gen_random_uuid() as gen_li \gset
select gen_random_uuid() as gen_fb \gset
select gen_random_uuid() as gen_fin \gset
select gen_random_uuid() as content_ig \gset
select gen_random_uuid() as content_li \gset
select gen_random_uuid() as content_fb \gset

select set_config('test.user_a', :'user_a', true);
select set_config('test.user_b', :'user_b', true);
select set_config('test.content_ig', :'content_ig', true);
select set_config('test.content_li', :'content_li', true);
select set_config('test.content_fb', :'content_fb', true);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, image_model, brief, goal, include_hashtags, output, prompt_version, status
)
values
  (:'gen_ig'::uuid, :'user_a'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', null, 'Edit grants ig brief.', 'awareness', true, 'caption', 'v1', 'succeeded'),
  (:'gen_li'::uuid, :'user_a'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'linkedin', 'gemini',
   'fake-text-gemini', null, 'Edit grants li brief.', 'awareness', true, 'caption', 'v1', 'succeeded'),
  (:'gen_fb'::uuid, :'user_a'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'facebook', 'gemini',
   'fake-text-gemini', null, 'Edit grants fb brief.', 'awareness', true, 'caption', 'v1', 'succeeded'),
  (:'gen_fin'::uuid, :'user_a'::uuid, null, '{"id":"k","name":"Kit"}'::jsonb, 'instagram', 'gemini',
   'fake-text-gemini', null, 'Edit grants finish brief.', 'awareness', true, 'caption', 'v1', 'queued');

insert into public.content_items (
  id, user_id, generation_id, platform, provider, text_model, image_model,
  caption, original_caption, hashtags, brand_kit_snapshot
)
values
  (:'content_ig'::uuid, :'user_a'::uuid, :'gen_ig'::uuid, 'instagram', 'gemini', 'fake-text-gemini', null,
   'Original IG caption', 'Original IG caption', array['a'], '{"id":"k","name":"Kit"}'::jsonb),
  (:'content_li'::uuid, :'user_a'::uuid, :'gen_li'::uuid, 'linkedin', 'gemini', 'fake-text-gemini', null,
   'Original LI caption', 'Original LI caption', array['a'], '{"id":"k","name":"Kit"}'::jsonb),
  (:'content_fb'::uuid, :'user_a'::uuid, :'gen_fb'::uuid, 'facebook', 'gemini', 'fake-text-gemini', null,
   'Original FB caption', 'Original FB caption', array['a'], '{"id":"k","name":"Kit"}'::jsonb);

select pg_temp.authenticate_as(:'user_a'::uuid);

-- 1-2: user A can update caption and is_favorite of their own item
select lives_ok(
  format($$ update public.content_items set caption = 'Edited IG caption', is_favorite = true where id = %L $$, :'content_ig'),
  'authenticated owner can update caption and is_favorite'
);
select ok(
  (select caption = 'Edited IG caption' and is_favorite = true from public.content_items where id = :'content_ig'::uuid),
  'caption and is_favorite updates persist'
);

-- 3-10: updating any immutable column as authenticated fails with 42501
select throws_ok(
  format($$ update public.content_items set original_caption = 'Tampered' where id = %L $$, :'content_ig'),
  '42501', null, 'authenticated cannot update original_caption'
);
select throws_ok(
  format($$ update public.content_items set image_path = %L where id = %L $$, :'user_a' || '/x/y.png', :'content_ig'),
  '42501', null, 'authenticated cannot update image_path'
);
select throws_ok(
  format($$ update public.content_items set generation_id = %L where id = %L $$, gen_random_uuid(), :'content_ig'),
  '42501', null, 'authenticated cannot update generation_id'
);
select throws_ok(
  format($$ update public.content_items set brand_kit_snapshot = '{}'::jsonb where id = %L $$, :'content_ig'),
  '42501', null, 'authenticated cannot update brand_kit_snapshot'
);
select throws_ok(
  format($$ update public.content_items set hashtags = array['hacked'] where id = %L $$, :'content_ig'),
  '42501', null, 'authenticated cannot update hashtags'
);
select throws_ok(
  format($$ update public.content_items set platform = 'facebook' where id = %L $$, :'content_ig'),
  '42501', null, 'authenticated cannot update platform'
);
select throws_ok(
  format($$ update public.content_items set text_model = 'other' where id = %L $$, :'content_ig'),
  '42501', null, 'authenticated cannot update text_model'
);
select throws_ok(
  format($$ update public.content_items set user_id = %L where id = %L $$, :'user_b', :'content_ig'),
  '42501', null, 'authenticated cannot update user_id'
);

-- 11-17: caption length check (blank, over-limit refused; exact limit accepted for each platform)
select throws_ok(
  format($$ update public.content_items set caption = '   ' where id = %L $$, :'content_ig'),
  '23514', null, 'blank caption is refused'
);
select throws_ok(
  format($$ update public.content_items set caption = repeat('a', 2201) where id = %L $$, :'content_ig'),
  '23514', null, 'instagram caption over 2200 chars is refused'
);
select lives_ok(
  format($$ update public.content_items set caption = repeat('a', 2200) where id = %L $$, :'content_ig'),
  'instagram caption at exact 2200 limit passes'
);
select throws_ok(
  format($$ update public.content_items set caption = repeat('a', 3001) where id = %L $$, :'content_li'),
  '23514', null, 'linkedin caption over 3000 chars is refused'
);
select lives_ok(
  format($$ update public.content_items set caption = repeat('a', 3000) where id = %L $$, :'content_li'),
  'linkedin caption at exact 3000 limit passes'
);
select throws_ok(
  format($$ update public.content_items set caption = repeat('a', 63207) where id = %L $$, :'content_fb'),
  '23514', null, 'facebook caption over 63206 chars is refused'
);
select lives_ok(
  format($$ update public.content_items set caption = repeat('a', 63206) where id = %L $$, :'content_fb'),
  'facebook caption at exact 63206 limit passes'
);

-- 18: finish_generation still inserts an item
select is(
  public.finish_generation(
    :'gen_fin'::uuid,
    'succeeded',
    null,
    '{"caption":"Finished caption","original_caption":"Finished caption","hashtags":["ok"],"image_path":null,"image_width":null,"image_height":null,"is_favorite":false}'::jsonb
  ),
  true,
  'finish_generation still succeeds and inserts item (D9)'
);

-- 19-20: user B updates 0 rows of A's item
select pg_temp.authenticate_as(:'user_b'::uuid);
with upd as (
  update public.content_items set caption = 'User B hijack', is_favorite = true
  where id = :'content_ig'::uuid
  returning 1
)
select is((select count(*)::int from upd), 0, 'user B updates 0 rows of A''s item');

select pg_temp.reset_role();
select is(
  (select caption from public.content_items where id = :'content_ig'::uuid),
  repeat('a', 2200),
  'A''s item caption was untouched by B'
);

select * from finish();
rollback;
