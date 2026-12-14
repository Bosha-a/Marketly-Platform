begin;
\ir _support/helpers.psql

select plan(2);

select pg_temp.create_user('idx-a@example.test') as user_a \gset
select pg_temp.create_user('idx-b@example.test') as user_b \gset

select gen_random_uuid() as gen_a \gset
select gen_random_uuid() as gen_b \gset

insert into public.generations (
  id, user_id, brand_kit_snapshot, platform, provider,
  text_model, brief, goal, include_hashtags, output, prompt_version
)
values
  (:'gen_a'::uuid, :'user_a'::uuid, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Index test brief for user A.', 'awareness', true, 'caption', 'v1'),
  (:'gen_b'::uuid, :'user_b'::uuid, '{}'::jsonb, 'instagram', 'gemini', 'gemini-3.5-flash-lite', 'Index test brief for user B.', 'awareness', true, 'caption', 'v1');

insert into public.content_items (
  user_id, generation_id, platform, provider, text_model,
  caption, original_caption, brand_kit_snapshot, created_at
)
select
  u,
  g,
  'instagram',
  'gemini',
  'gemini-3.5-flash-lite',
  'Caption ' || s,
  'Caption ' || s,
  '{}'::jsonb,
  now() - (s || ' seconds')::interval
from (
  values
    (:'user_a'::uuid, :'gen_a'::uuid),
    (:'user_b'::uuid, :'gen_b'::uuid)
) as owners(u, g)
cross join generate_series(1, 5000) as s;

alter table public.brand_kits disable trigger brand_kits_limit;

insert into public.brand_kits (user_id, name, colors, fonts, created_at)
select
  u,
  'Kit ' || s,
  '[{"hex":"#111111","role":"primary"}]'::jsonb,
  '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb,
  now() - (s || ' seconds')::interval
from (
  values
    (:'user_a'::uuid),
    (:'user_b'::uuid)
) as owners(u)
cross join generate_series(1, 100) as s;

alter table public.brand_kits enable trigger brand_kits_limit;

analyze public.content_items;
analyze public.brand_kits;

create or replace function pg_temp.explain_json(p_sql text)
returns text
language plpgsql
as $$
declare
  v_plan json;
begin
  execute 'explain (format json) ' || p_sql into v_plan;
  return v_plan::text;
end;
$$;

select pg_temp.authenticate_as(:'user_a'::uuid);

select ok(
  pg_temp.explain_json(
    'select id from public.content_items order by created_at desc, id desc limit 21'
  ) not like '%"Seq Scan"%',
  'content_items keyset list avoids Seq Scan'
);

-- About 200 rows fit in two pages, where a Seq Scan is a legitimate plan choice, so
-- asserting "no Seq Scan" here would depend on statistics. With seq scans disabled, the
-- planner can only avoid one if the keyset index serves both the RLS filter and the order.
set local enable_seqscan = off;
select ok(
  pg_temp.explain_json(
    'select id from public.brand_kits order by created_at desc, id desc limit 21'
  ) like '%brand_kits_user_created_id_idx%',
  'brand_kits keyset list is served by brand_kits_user_created_id_idx'
);
reset enable_seqscan;

select * from finish();
rollback;
