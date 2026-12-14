begin;
\ir _support/helpers.psql

select plan(12);

select pg_temp.create_user('cascade-a@example.test') as user_a \gset
select pg_temp.create_user('cascade-b@example.test') as user_b \gset

select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as kit_b \gset
select gen_random_uuid() as gen_a \gset
select gen_random_uuid() as gen_b \gset

insert into public.provider_credentials (user_id, provider, vault_secret_id, key_hint)
values
  (:'user_a'::uuid, 'gemini', gen_random_uuid(), '…aaaa'),
  (:'user_b'::uuid, 'gemini', gen_random_uuid(), '…bbbb');

insert into public.brand_kits (id, user_id, name, colors, fonts)
values
  (:'kit_a'::uuid, :'user_a'::uuid, 'Cascade Kit A', '[{"hex":"#111111","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb),
  (:'kit_b'::uuid, :'user_b'::uuid, 'Cascade Kit B', '[{"hex":"#222222","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb);

insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
values
  (:'user_a'::uuid, :'kit_a'::uuid, 'primary', :'user_a' || '/brand-kits/' || :'kit_a' || '/a.png', 'image/png', 10, 10, 10),
  (:'user_b'::uuid, :'kit_b'::uuid, 'primary', :'user_b' || '/brand-kits/' || :'kit_b' || '/b.png', 'image/png', 10, 10, 10);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, brief, goal, include_hashtags, output, prompt_version
)
values
  (:'gen_a'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cascade brief for user A.', 'awareness', true, 'caption', 'v1'),
  (:'gen_b'::uuid, :'user_b'::uuid, :'kit_b'::uuid, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cascade brief for user B.', 'awareness', true, 'caption', 'v1');

insert into public.content_items (
  user_id, generation_id, platform, provider, text_model,
  caption, original_caption, brand_kit_snapshot
)
values
  (:'user_a'::uuid, :'gen_a'::uuid, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cap A', 'Cap A', '{}'::jsonb),
  (:'user_b'::uuid, :'gen_b'::uuid, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cap B', 'Cap B', '{}'::jsonb);

delete from auth.users where id = :'user_a'::uuid;

select is((select count(*)::int from public.profiles where id = :'user_a'::uuid), 0, 'A profiles deleted by cascade');
select is((select count(*)::int from public.provider_credentials where user_id = :'user_a'::uuid), 0, 'A provider_credentials deleted by cascade');
select is((select count(*)::int from public.brand_kits where user_id = :'user_a'::uuid), 0, 'A brand_kits deleted by cascade');
select is((select count(*)::int from public.brand_assets where user_id = :'user_a'::uuid), 0, 'A brand_assets deleted by cascade');
select is((select count(*)::int from public.generations where user_id = :'user_a'::uuid), 0, 'A generations deleted by cascade');
select is((select count(*)::int from public.content_items where user_id = :'user_a'::uuid), 0, 'A content_items deleted by cascade');

select is((select count(*)::int from public.profiles where id = :'user_b'::uuid), 1, 'B profiles untouched');
select is((select count(*)::int from public.provider_credentials where user_id = :'user_b'::uuid), 1, 'B provider_credentials untouched');
select is((select count(*)::int from public.brand_kits where user_id = :'user_b'::uuid), 1, 'B brand_kits untouched');
select is((select count(*)::int from public.brand_assets where user_id = :'user_b'::uuid), 1, 'B brand_assets untouched');
select is((select count(*)::int from public.generations where user_id = :'user_b'::uuid), 1, 'B generations untouched');
select is((select count(*)::int from public.content_items where user_id = :'user_b'::uuid), 1, 'B content_items untouched');

select * from finish();
rollback;
