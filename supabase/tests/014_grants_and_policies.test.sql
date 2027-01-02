begin;
\ir _support/helpers.psql

select plan(11);

-- 1. anon has zero privileges on any public table
select is_empty(
  $q$
  select table_name, privilege_type
  from information_schema.role_table_grants
  where grantee = 'anon' and table_schema = 'public'
  $q$,
  'anon holds no grants on any public table'
);

-- 2. authenticated has zero privileges on provider_credentials
select is(
  has_table_privilege('authenticated', 'public.provider_credentials', 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN'),
  false,
  'authenticated has no privileges on provider_credentials'
);

-- 3. authenticated has no TRUNCATE, REFERENCES, TRIGGER or MAINTAIN on any public table
select is_empty(
  $q$
  select c.relname
  from pg_class c
  join pg_namespace n on n.oid = c.relnamespace
  where n.nspname = 'public'
    and c.relkind in ('r', 'p')
    and (
      has_table_privilege('authenticated', c.oid, 'TRUNCATE')
      or has_table_privilege('authenticated', c.oid, 'REFERENCES')
      or has_table_privilege('authenticated', c.oid, 'TRIGGER')
      or has_table_privilege('authenticated', c.oid, 'MAINTAIN')
    )
  $q$,
  'authenticated holds no TRUNCATE, REFERENCES, TRIGGER or MAINTAIN on any public table'
);

-- 4. authenticated exact grants on profiles and user tables
select ok(
  has_table_privilege('authenticated', 'public.profiles', 'SELECT')
  and has_table_privilege('authenticated', 'public.profiles', 'UPDATE')
  and not has_table_privilege('authenticated', 'public.profiles', 'INSERT')
  and not has_table_privilege('authenticated', 'public.profiles', 'DELETE'),
  'authenticated has SELECT and UPDATE only on profiles'
);

select is(
  (
    select count(*)::int
    from unnest(array['brand_kits', 'brand_assets', 'generations']) as t(name)
    where has_table_privilege('authenticated', 'public.' || t.name, 'SELECT')
      and has_table_privilege('authenticated', 'public.' || t.name, 'INSERT')
      and has_table_privilege('authenticated', 'public.' || t.name, 'UPDATE')
      and has_table_privilege('authenticated', 'public.' || t.name, 'DELETE')
  )
  + (
    select case
      when has_table_privilege('authenticated', 'public.content_items', 'SELECT')
        and has_table_privilege('authenticated', 'public.content_items', 'INSERT')
        and has_table_privilege('authenticated', 'public.content_items', 'DELETE')
        and not has_table_privilege('authenticated', 'public.content_items', 'UPDATE')
        and has_column_privilege('authenticated', 'public.content_items', 'caption', 'UPDATE')
        and has_column_privilege('authenticated', 'public.content_items', 'is_favorite', 'UPDATE')
      then 1 else 0
    end
  ),
  4,
  'authenticated has SELECT, INSERT, UPDATE (column-scoped on content_items), DELETE on all four user tables'
);

-- 5. every public table has relrowsecurity = true
select is_empty(
  $q$
  select c.relname
  from pg_class c
  join pg_namespace n on n.oid = c.relnamespace
  where n.nspname = 'public' and c.relkind in ('r', 'p') and not c.relrowsecurity
  $q$,
  'every public table has RLS enabled'
);

-- 6. no policy uses true in qual or with_check
select is_empty(
  $q$
  select schemaname, tablename, policyname
  from pg_policies
  where schemaname in ('public', 'storage')
    and (
      btrim(coalesce(qual, '')) = 'true'
      or btrim(coalesce(with_check, '')) = 'true'
    )
  $q$,
  'no policy in public or storage allows true unconditionally'
);

-- 7. no policy targets anon or public
select is_empty(
  $q$
  select schemaname, tablename, policyname
  from pg_policies
  where schemaname in ('public', 'storage')
    and ('anon' = any(roles) or 'public' = any(roles))
  $q$,
  'no policy in public or storage targets anon or public'
);

-- 8. every policy on public references auth.uid()
select is_empty(
  $q$
  select tablename, policyname
  from pg_policies
  where schemaname = 'public'
    and coalesce(qual, '') !~* 'auth\.uid\(\)'
    and coalesce(with_check, '') !~* 'auth\.uid\(\)'
  $q$,
  'every policy on public references auth.uid()'
);

-- 9. no non-built-in role has rolbypassrls
select is_empty(
  $q$
  select rolname
  from pg_roles
  where rolbypassrls
    and rolname not in (
      'postgres',
      'service_role',
      'supabase_admin',
      'supabase_etl_admin',
      'supabase_read_only_user'
    )
  $q$,
  'no custom role has rolbypassrls'
);

-- 10. no unexpected function in public is executable by anon or authenticated (RPC exposure)
select is_empty(
  $q$
  select p.oid::regprocedure::text
  from pg_proc p
  join pg_namespace n on n.oid = p.pronamespace
  where n.nspname = 'public'
    and (
      has_function_privilege('anon', p.oid, 'EXECUTE')
      or (
        has_function_privilege('authenticated', p.oid, 'EXECUTE')
        and (
          p.prosecdef
          or p.proname not in (
            'finish_generation', 'cancel_generation', 'start_generation', 'image_storage_full'
          )
        )
      )
    )
  $q$,
  'only allowlisted security-invoker RPCs in public are executable by authenticated; anon has none'
);

select * from finish();
rollback;
