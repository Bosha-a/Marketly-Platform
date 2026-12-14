begin;
\ir _support/helpers.psql

select plan(32);

-- 1-3: Profile creation trigger and display_name fallback (data-model.md profiles)
select pg_temp.create_user('alice@example.test', '{"display_name": "Alice"}'::jsonb) as alice_id \gset
select pg_temp.create_user('empty-meta@example.test', '{"display_name": ""}'::jsonb) as empty_id \gset
select pg_temp.create_user('blank.user@example.test', '{"display_name": "   "}'::jsonb) as blank_id \gset

select is(
  (select display_name from public.profiles where id = :'alice_id'::uuid),
  'Alice',
  'profile uses non-blank display_name metadata'
);

select is(
  (select display_name from public.profiles where id = :'empty_id'::uuid),
  'empty-meta',
  'empty display_name falls back to email local part'
);

select is(
  (select display_name from public.profiles where id = :'blank_id'::uuid),
  'blank.user',
  'blank display_name falls back to email local part'
);

-- Seed one valid row per table with past timestamps so set_updated_at advance is observable
select gen_random_uuid() as kit_id \gset
select gen_random_uuid() as cred_id \gset
select gen_random_uuid() as asset_id \gset
select gen_random_uuid() as gen_id \gset
select gen_random_uuid() as content_id \gset

insert into public.provider_credentials (id, user_id, provider, vault_secret_id, key_hint, created_at, updated_at)
values (
  :'cred_id'::uuid,
  :'alice_id'::uuid,
  'openai',
  gen_random_uuid(),
  '…abcd',
  timezone('utc', now()) - interval '10 minutes',
  timezone('utc', now()) - interval '10 minutes'
);

insert into public.brand_kits (id, user_id, name, colors, fonts, created_at, updated_at)
values (
  :'kit_id'::uuid,
  :'alice_id'::uuid,
  'Primary Kit',
  '[{"hex":"#112233","role":"primary"}]'::jsonb,
  '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb,
  timezone('utc', now()) - interval '10 minutes',
  timezone('utc', now()) - interval '10 minutes'
);

insert into public.brand_assets (id, user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size, created_at, updated_at)
values (
  :'asset_id'::uuid,
  :'alice_id'::uuid,
  :'kit_id'::uuid,
  'primary',
  :'alice_id' || '/brand-kits/' || :'kit_id' || '/' || :'asset_id' || '.png',
  'image/png',
  128,
  128,
  2048,
  timezone('utc', now()) - interval '10 minutes',
  timezone('utc', now()) - interval '10 minutes'
);

insert into public.generations (
  id, user_id, brand_kit_id, brand_kit_snapshot, platform, provider,
  text_model, brief, goal, include_hashtags, output, prompt_version, created_at, updated_at
)
values (
  :'gen_id'::uuid,
  :'alice_id'::uuid,
  :'kit_id'::uuid,
  '{"id":"00000000-0000-0000-0000-000000000001","name":"Primary Kit","colors":[],"fonts":{},"logo_kinds":[]}'::jsonb,
  'instagram',
  'gemini',
  'gemini-3.5-flash-lite',
  'Launch campaign brief for autumn sale.',
  'awareness',
  true,
  'caption',
  'v1',
  timezone('utc', now()) - interval '10 minutes',
  timezone('utc', now()) - interval '10 minutes'
);

insert into public.content_items (
  id, user_id, generation_id, platform, provider, text_model,
  caption, original_caption, brand_kit_snapshot, created_at, updated_at
)
values (
  :'content_id'::uuid,
  :'alice_id'::uuid,
  :'gen_id'::uuid,
  'instagram',
  'gemini',
  'gemini-3.5-flash-lite',
  'Hello world',
  'Hello world',
  '{"id":"00000000-0000-0000-0000-000000000001","name":"Primary Kit","colors":[],"fonts":{},"logo_kinds":[]}'::jsonb,
  timezone('utc', now()) - interval '10 minutes',
  timezone('utc', now()) - interval '10 minutes'
);

update public.profiles
set created_at = timezone('utc', now()) - interval '10 minutes',
    updated_at = timezone('utc', now()) - interval '10 minutes'
where id = :'alice_id'::uuid;

-- 4-15: UPDATE moves updated_at forward and leaves created_at unchanged on all 6 tables
update public.profiles set display_name = 'Alice Updated' where id = :'alice_id'::uuid;
select ok(
  (select updated_at > created_at and created_at < timezone('utc', now()) - interval '5 minutes'
   from public.profiles where id = :'alice_id'::uuid),
  'profiles update advances updated_at and preserves created_at'
);
select ok(
  (select updated_at >= timezone('utc', now()) - interval '1 second' from public.profiles where id = :'alice_id'::uuid),
  'profiles updated_at is refreshed to current UTC timestamp'
);

update public.provider_credentials set key_hint = '…wxyz' where id = :'cred_id'::uuid;
select ok(
  (select updated_at > created_at and created_at < timezone('utc', now()) - interval '5 minutes'
   from public.provider_credentials where id = :'cred_id'::uuid),
  'provider_credentials update advances updated_at and preserves created_at'
);
select ok(
  (select updated_at >= timezone('utc', now()) - interval '1 second' from public.provider_credentials where id = :'cred_id'::uuid),
  'provider_credentials updated_at is refreshed'
);

update public.brand_kits set name = 'Primary Kit v2' where id = :'kit_id'::uuid;
select ok(
  (select updated_at > created_at and created_at < timezone('utc', now()) - interval '5 minutes'
   from public.brand_kits where id = :'kit_id'::uuid),
  'brand_kits update advances updated_at and preserves created_at'
);
select ok(
  (select updated_at >= timezone('utc', now()) - interval '1 second' from public.brand_kits where id = :'kit_id'::uuid),
  'brand_kits updated_at is refreshed'
);

update public.brand_assets set byte_size = 4096 where id = :'asset_id'::uuid;
select ok(
  (select updated_at > created_at and created_at < timezone('utc', now()) - interval '5 minutes'
   from public.brand_assets where id = :'asset_id'::uuid),
  'brand_assets update advances updated_at and preserves created_at'
);
select ok(
  (select updated_at >= timezone('utc', now()) - interval '1 second' from public.brand_assets where id = :'asset_id'::uuid),
  'brand_assets updated_at is refreshed'
);

update public.generations set cancel_requested = true where id = :'gen_id'::uuid;
select ok(
  (select updated_at > created_at and created_at < timezone('utc', now()) - interval '5 minutes'
   from public.generations where id = :'gen_id'::uuid),
  'generations update advances updated_at and preserves created_at'
);
select ok(
  (select updated_at >= timezone('utc', now()) - interval '1 second' from public.generations where id = :'gen_id'::uuid),
  'generations updated_at is refreshed'
);

update public.content_items set is_favorite = true where id = :'content_id'::uuid;
select ok(
  (select updated_at > created_at and created_at < timezone('utc', now()) - interval '5 minutes'
   from public.content_items where id = :'content_id'::uuid),
  'content_items update advances updated_at and preserves created_at'
);
select ok(
  (select updated_at >= timezone('utc', now()) - interval '1 second' from public.content_items where id = :'content_id'::uuid),
  'content_items updated_at is refreshed'
);

-- 16-30: Check constraints reject invalid values with SQLSTATE 23514
select throws_ok(
  format(
    $q$insert into public.provider_credentials (user_id, provider, vault_secret_id, key_hint)
       values (%L, 'anthropic', gen_random_uuid(), '…1234')$q$,
    :'alice_id'
  ),
  '23514',
  null,
  'provider_credentials.provider rejects unsupported provider'
);

select throws_ok(
  format(
    $q$insert into public.provider_credentials (user_id, provider, vault_secret_id, key_hint, status)
       values (%L, 'gemini', gen_random_uuid(), '…1234', 'broken')$q$,
    :'alice_id'
  ),
  '23514',
  null,
  'provider_credentials.status rejects invalid status'
);

select throws_ok(
  format(
    $q$insert into public.provider_credentials (user_id, provider, vault_secret_id, key_hint)
       values (%L, 'gemini', gen_random_uuid(), 'abcd')$q$,
    :'alice_id'
  ),
  '23514',
  null,
  'provider_credentials.key_hint rejects value without leading ellipsis'
);

select throws_ok(
  format(
    $q$insert into public.provider_credentials (user_id, provider, vault_secret_id, key_hint, last_error_code)
       values (%L, 'gemini', gen_random_uuid(), '…1234', 'NOT_DOTTED')$q$,
    :'alice_id'
  ),
  '23514',
  null,
  'provider_credentials.last_error_code rejects non-dotted code'
);

select throws_ok(
  format(
    $q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
       values (%L, %L, 'banner', %L, 'image/png', 100, 100, 100)$q$,
    :'alice_id', :'kit_id', :'alice_id' || '/brand-kits/' || :'kit_id' || '/bad.png'
  ),
  '23514',
  null,
  'brand_assets.kind rejects unsupported kind'
);

select throws_ok(
  format(
    $q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
       values (%L, %L, 'light', 'wrong-prefix/brand-kits/k/a.png', 'image/png', 100, 100, 100)$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'brand_assets.storage_path rejects non-owner prefix'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version)
       values (%L, %L, '{}'::jsonb, 'tiktok', 'gemini', 'gemini-3.5-flash-lite', 'Valid brief length text', 'awareness', true, 'caption', 'v1')$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'generations.platform rejects unsupported platform'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version)
       values (%L, %L, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Valid brief length text', 'virality', true, 'caption', 'v1')$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'generations.goal rejects unsupported goal'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version)
       values (%L, %L, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Valid brief length text', 'awareness', true, 'video', 'v1')$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'generations.output rejects unsupported output'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version, status)
       values (%L, %L, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Valid brief length text', 'awareness', true, 'caption', 'v1', 'done')$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'generations.status rejects invalid status'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version, stage)
       values (%L, %L, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Valid brief length text', 'awareness', true, 'caption', 'v1', 'publishing')$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'generations.stage rejects invalid stage'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version)
       values (%L, %L, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'too short', 'awareness', true, 'caption', 'v1')$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'generations.brief rejects fewer than 10 characters'
);

select throws_ok(
  format(
    $q$insert into public.generations (user_id, brand_kit_id, brand_kit_snapshot, platform, provider, text_model, brief, goal, include_hashtags, output, prompt_version, idempotency_key)
       values (%L, %L, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Valid brief length text', 'awareness', true, 'caption', 'v1', 'bad!')$q$,
    :'alice_id', :'kit_id'
  ),
  '23514',
  null,
  'generations.idempotency_key rejects invalid characters or short length'
);

select throws_ok(
  format(
    $q$insert into public.content_items (user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot, image_path, image_width, image_height)
       values (%L, %L, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cap', 'Cap', '{}'::jsonb, 'wrong/g/c.png', 100, 100)$q$,
    :'alice_id', :'gen_id'
  ),
  '23514',
  null,
  'content_items.image_path rejects non-owner prefix'
);

select throws_ok(
  format(
    $q$insert into public.content_items (user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot, image_path, image_width, image_height)
       values (%L, %L, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Cap', 'Cap', '{}'::jsonb, null, 100, null)$q$,
    :'alice_id', :'gen_id'
  ),
  '23514',
  null,
  'content_items rejects inconsistent image_path and image dimensions'
);

-- Caption-only regeneration keeps the source image: two items may share one image_path.
select lives_ok(
  format(
    $q$insert into public.content_items (user_id, generation_id, platform, provider, text_model, caption, original_caption, brand_kit_snapshot, image_path, image_width, image_height)
       values (%1$L, %2$L, 'instagram', 'gemini', 'm', 'A', 'A', '{}'::jsonb, %3$L, 10, 10),
              (%1$L, %2$L, 'instagram', 'gemini', 'm', 'B', 'B', '{}'::jsonb, %3$L, 10, 10)$q$,
    :'alice_id', :'gen_id', :'alice_id' || '/' || :'gen_id' || '/shared.png'
  ),
  'two content items can reference the same image_path'
);

-- updated_at must be the real current instant whatever the session time zone.
set local timezone = 'America/New_York';
update public.brand_kits set name = 'Timezone check' where id = :'kit_id'::uuid;
select ok(
  (select abs(extract(epoch from (updated_at - now()))) < 5 from public.brand_kits where id = :'kit_id'::uuid),
  'set_updated_at stores the current instant in a non-UTC session'
);
reset timezone;

select * from finish();
rollback;
