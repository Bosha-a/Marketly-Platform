begin;
\ir _support/helpers.psql
select pg_temp.allow_client_inserts();

select plan(28);

select pg_temp.create_user('user-a@example.test') as user_a \gset
select pg_temp.create_user('user-b@example.test') as user_b \gset

select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as kit_b \gset
select gen_random_uuid() as asset_a \gset
select gen_random_uuid() as asset_b \gset
select gen_random_uuid() as gen_a \gset
select gen_random_uuid() as gen_b \gset
select gen_random_uuid() as content_a \gset
select gen_random_uuid() as content_b \gset
select gen_random_uuid() as cred_a \gset
select gen_random_uuid() as cred_b \gset

-- Seed rows for A and B as postgres
insert into public.provider_credentials (id, user_id, provider, vault_secret_id, key_hint)
values
  (:'cred_a'::uuid, :'user_a'::uuid, 'openai', gen_random_uuid(), '…aaaa'),
  (:'cred_b'::uuid, :'user_b'::uuid, 'openai', gen_random_uuid(), '…bbbb');

insert into public.brand_kits (id, user_id, name, colors, fonts)
values
  (:'kit_a'::uuid, :'user_a'::uuid, 'Kit A', '[{"hex":"#111111","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb),
  (:'kit_b'::uuid, :'user_b'::uuid, 'Kit B', '[{"hex":"#222222","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb);

insert into public.brand_assets (id, user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
values
  (:'asset_a'::uuid, :'user_a'::uuid, :'kit_a'::uuid, 'primary', :'user_a' || '/brand-kits/' || :'kit_a' || '/' || :'asset_a' || '.png', 'image/png', 64, 64, 1024),
  (:'asset_b'::uuid, :'user_b'::uuid, :'kit_b'::uuid, 'primary', :'user_b' || '/brand-kits/' || :'kit_b' || '/' || :'asset_b' || '.png', 'image/png', 64, 64, 1024);

insert into public.generations (id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version)
values
  (:'gen_a'::uuid, :'user_a'::uuid, :'kit_a'::uuid, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Brief for user A generation.', 'awareness', true, 'caption', 'v1'),
  (:'gen_b'::uuid, :'user_b'::uuid, :'kit_b'::uuid, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Brief for user B generation.', 'awareness', true, 'caption', 'v1');

insert into public.content_items (id, user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot)
values
  (:'content_a'::uuid, :'user_a'::uuid, :'gen_a'::uuid, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Caption A', 'Caption A', '{}'::jsonb),
  (:'content_b'::uuid, :'user_b'::uuid, :'gen_b'::uuid, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Caption B', 'Caption B', '{}'::jsonb);

-- Switch to User B
select pg_temp.authenticate_as(:'user_b'::uuid);

-- profiles: B cannot select or update A's profile
select is_empty(
  format('select id from public.profiles where id = %L', :'user_a'),
  'profiles: B cannot select A profile'
);
with upd as (
  update public.profiles set display_name = 'Hacked' where id = :'user_a'::uuid returning 1
)
select is((select count(*)::int from upd), 0, 'profiles: B update on A affects 0 rows');

-- provider_credentials: B gets 42501 on all commands (including own rows)
select throws_ok('select id from public.provider_credentials', '42501', null, 'provider_credentials: B select throws 42501');
select throws_ok(
  format($q$insert into public.provider_credentials (user_id, provider, vault_secret_id, key_hint) values (%L, 'gemini', gen_random_uuid(), '…1234')$q$, :'user_b'),
  '42501', null, 'provider_credentials: B insert throws 42501'
);
select throws_ok(
  format($q$update public.provider_credentials set key_hint = '…9999' where id = %L$q$, :'cred_b'),
  '42501', null, 'provider_credentials: B update throws 42501'
);
select throws_ok(
  format($q$delete from public.provider_credentials where id = %L$q$, :'cred_b'),
  '42501', null, 'provider_credentials: B delete throws 42501'
);

-- brand_kits
select is_empty(format('select id from public.brand_kits where id = %L', :'kit_a'), 'brand_kits: B cannot select A');
with upd as (update public.brand_kits set name = 'Hacked' where id = :'kit_a'::uuid returning 1)
select is((select count(*)::int from upd), 0, 'brand_kits: B update on A affects 0 rows');
with del as (delete from public.brand_kits where id = :'kit_a'::uuid returning 1)
select is((select count(*)::int from del), 0, 'brand_kits: B delete on A affects 0 rows');
select throws_ok(
  format($q$insert into public.brand_kits (user_id, name, colors, fonts) values (%L, 'Spoof', '[{"hex":"#111111","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$, :'user_a'),
  '42501', null, 'brand_kits: B insert with user_id = A throws 42501'
);

-- brand_assets
select is_empty(format('select id from public.brand_assets where id = %L', :'asset_a'), 'brand_assets: B cannot select A');
with upd as (update public.brand_assets set byte_size = 999 where id = :'asset_a'::uuid returning 1)
select is((select count(*)::int from upd), 0, 'brand_assets: B update on A affects 0 rows');
with del as (delete from public.brand_assets where id = :'asset_a'::uuid returning 1)
select is((select count(*)::int from del), 0, 'brand_assets: B delete on A affects 0 rows');
select throws_ok(
  format($q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size) values (%L, %L, 'icon', %L, 'image/png', 10, 10, 10)$q$, :'user_a', :'kit_a', :'user_a' || '/brand-kits/' || :'kit_a' || '/y.png'),
  '42501', null, 'brand_assets: B insert with user_id = A throws 42501'
);

-- generations
select is_empty(format('select id from public.generations where id = %L', :'gen_a'), 'generations: B cannot select A');
with upd as (update public.generations set cancel_requested = true where id = :'gen_a'::uuid returning 1)
select is((select count(*)::int from upd), 0, 'generations: B update on A affects 0 rows');
with del as (delete from public.generations where id = :'gen_a'::uuid returning 1)
select is((select count(*)::int from del), 0, 'generations: B delete on A affects 0 rows');
select throws_ok(
  format($q$insert into public.generations (user_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version) values (%L, '{}'::jsonb, 'instagram', 'gemini', 'm', 'Valid brief text here', 'awareness', true, 'caption', 'v1')$q$, :'user_a'),
  '42501', null, 'generations: B insert with user_id = A throws 42501'
);

-- content_items
select is_empty(format('select id from public.content_items where id = %L', :'content_a'), 'content_items: B cannot select A');
with upd as (update public.content_items set caption = 'Hacked' where id = :'content_a'::uuid returning 1)
select is((select count(*)::int from upd), 0, 'content_items: B update on A affects 0 rows');
with del as (delete from public.content_items where id = :'content_a'::uuid returning 1)
select is((select count(*)::int from del), 0, 'content_items: B delete on A affects 0 rows');
select throws_ok(
  format($q$insert into public.content_items (user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot) values (%L, %L, 'instagram', 'gemini', 'm', 'x', 'x', '{}'::jsonb)$q$, :'user_a', :'gen_a'),
  '42501', null, 'content_items: B insert with user_id = A throws 42501'
);

-- Positive controls: without these, an always-false policy would pass every check above.
select is(
  (select count(*)::int from public.brand_kits where id = :'kit_b'::uuid),
  1,
  'brand_kits: B can select own kit'
);
with upd as (update public.content_items set caption = 'B edit' where id = :'content_b'::uuid returning 1)
select is((select count(*)::int from upd), 1, 'content_items: B can update own row');
select is(
  (select count(*)::int from public.profiles where id = :'user_b'::uuid),
  1,
  'profiles: B can select own profile'
);
-- Handing an own row over to another user must fail the policy's WITH CHECK.
select throws_ok(
  format($q$update public.content_items set user_id = %L where id = %L$q$, :'user_a', :'content_b'),
  '42501', null, 'content_items: B cannot move own row to user_id = A'
);

-- Verify as postgres that A's rows are completely unchanged and still present
select pg_temp.reset_role();
select is(
  (select name from public.brand_kits where id = :'kit_a'::uuid),
  'Kit A',
  'postgres confirms A brand_kit unchanged'
);
select is(
  (select caption from public.content_items where id = :'content_a'::uuid),
  'Caption A',
  'postgres confirms A content_item unchanged'
);

select * from finish();
rollback;
