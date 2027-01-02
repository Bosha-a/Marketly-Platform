-- Feature 011: shape of generations.logo_overlay (constraint generations_logo_overlay_shape).
begin;
\ir _support/helpers.psql
select pg_temp.allow_client_inserts();

select plan(11);

select pg_temp.create_user('overlay-a@example.test') as user_a \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as gen_frozen \gset

insert into public.brand_kits (id, user_id, name, colors, fonts)
values (
  :'kit_a'::uuid,
  :'user_a'::uuid,
  'Overlay Kit',
  '[{"hex":"#112233","role":"primary"}]'::jsonb,
  '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
);

select set_config('test.user_a', :'user_a', true);
select set_config('test.kit_a', :'kit_a', true);

-- Inserts one generation for user A with the given overlay and output.
create or replace function pg_temp.insert_gen(
  p_overlay jsonb,
  p_output text default 'caption_and_image',
  p_id uuid default gen_random_uuid()
) returns void
language sql
as $$
  insert into public.generations (
    id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
    text_model, image_model, brief, goal, include_hashtags, output, prompt_version, logo_overlay
  )
  values (
    p_id,
    current_setting('test.user_a')::uuid,
    current_setting('test.kit_a')::uuid,
    '{"id":"k","name":"Overlay Kit"}'::jsonb,
    'instagram', 'gemini', 'gemini-3.5-flash-lite',
    case when p_output = 'caption' then null else 'gemini-nano-banana-2.1' end,
    'Overlay constraint brief.', 'awareness', true, p_output, 'v1', p_overlay
  );
$$;

select pg_temp.authenticate_as(:'user_a'::uuid);

-- 1-2: accepted shapes
select lives_ok(
  $$ select pg_temp.insert_gen(null) $$,
  'null overlay is accepted'
);
select lives_ok(
  $$ select pg_temp.insert_gen('{"logo":"primary","position":"bottom_right"}') $$,
  'a known logo and corner with caption_and_image is accepted'
);

-- 3-9: rejected shapes (check_violation)
select throws_ok(
  $$ select pg_temp.insert_gen('{"logo":"watermark","position":"bottom_right"}') $$,
  '23514', null, 'unknown logo kind is refused'
);
select throws_ok(
  $$ select pg_temp.insert_gen('{"logo":"primary","position":"center"}') $$,
  '23514', null, 'unknown position is refused'
);
select throws_ok(
  $$ select pg_temp.insert_gen('{"logo":"primary"}') $$,
  '23514', null, 'a missing key is refused'
);
select throws_ok(
  $$ select pg_temp.insert_gen('{"logo":"primary","position":"top_left","opacity":0.5}') $$,
  '23514', null, 'an extra key is refused'
);
select throws_ok(
  $$ select pg_temp.insert_gen('["primary","top_left"]') $$,
  '23514', null, 'a JSON array is refused'
);
select throws_ok(
  $$ select pg_temp.insert_gen('{"logo":1,"position":"top_left"}') $$,
  '23514', null, 'a non-string logo value is refused'
);
select throws_ok(
  $$ select pg_temp.insert_gen('{"logo":"primary","position":"top_left"}', 'caption') $$,
  '23514', null, 'an overlay on a caption-only generation is refused'
);

-- 10-11: the overlay is frozen after insert (010 guard trigger) and readable by its owner
select pg_temp.insert_gen('{"logo":"icon","position":"top_left"}', 'caption_and_image', :'gen_frozen'::uuid);

select throws_ok(
  format(
    $$ update public.generations set logo_overlay = '{"logo":"light","position":"top_left"}'
       where id = %L $$,
    :'gen_frozen'
  ),
  'P0001', 'generation.immutable', 'the overlay cannot change after insert'
);
select is(
  (select logo_overlay from public.generations where id = :'gen_frozen'::uuid),
  '{"logo":"icon","position":"top_left"}'::jsonb,
  'the owner reads back the stored overlay'
);

select * from finish();
rollback;
