begin;
\ir _support/helpers.psql

select plan(7);

select pg_temp.create_user('anon-test@example.test') as user_a \gset
select gen_random_uuid() as kit_a \gset
select gen_random_uuid() as gen_a \gset

insert into public.brand_kits (id, user_id, name, colors, fonts)
values (:'kit_a'::uuid, :'user_a'::uuid, 'Anon Test Kit', '[{"hex":"#111111","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb);

select pg_temp.as_anon();

select throws_ok('select id from public.profiles', '42501', null, 'anon select profiles throws 42501');
select throws_ok('select id from public.provider_credentials', '42501', null, 'anon select provider_credentials throws 42501');
select throws_ok('select id from public.brand_kits', '42501', null, 'anon select brand_kits throws 42501');
select throws_ok('select id from public.brand_assets', '42501', null, 'anon select brand_assets throws 42501');
select throws_ok('select id from public.generations', '42501', null, 'anon select generations throws 42501');
select throws_ok('select id from public.content_items', '42501', null, 'anon select content_items throws 42501');
select throws_ok(
  format($q$insert into public.brand_kits (user_id, name, colors, fonts) values (%L, 'Anon', '[{"hex":"#111111","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$, :'user_a'),
  '42501', null, 'anon insert brand_kits throws 42501'
);

select * from finish();
rollback;
