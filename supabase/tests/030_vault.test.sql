begin;
\ir _support/helpers.psql

select plan(25);

select pg_temp.create_user('vault-a@example.test') as user_a \gset
select pg_temp.create_user('vault-b@example.test') as user_b \gset

select ok(
  has_schema_privilege('service_role', 'private', 'USAGE'),
  'service_role has USAGE privilege on private schema'
);

-- As service_role: save and read back for A, verify null for B
set local role service_role;

select private.store_provider_key(
  :'user_a'::uuid,
  'openai',
  'sk-test-secret-0000000001',
  '…0001'
) as revision_1 \gset

select vault_secret_id as vault_id_1
  from public.provider_credentials
 where user_id = :'user_a'::uuid and provider = 'openai' \gset

select is(
  (select api_key from private.read_provider_key(:'user_a'::uuid, 'openai')),
  'sk-test-secret-0000000001',
  'service_role can store and read back key for user A'
);

select is(
  (select count(*)::int from private.read_provider_key(:'user_b'::uuid, 'openai')),
  0,
  'read_provider_key for user B returns null (KEY-AC3)'
);

reset role;

-- As authenticated: all 5 private functions refuse with 42501
select pg_temp.authenticate_as(:'user_a'::uuid);

select throws_ok(
  format($q$select private.store_provider_key(%L::uuid, 'openai', 'sk-test-0000000000000000', '…0000')$q$, :'user_a'),
  '42501', null, 'authenticated cannot execute private.store_provider_key'
);
select throws_ok(
  format($q$select * from private.read_provider_key(%L::uuid, 'openai')$q$, :'user_a'),
  '42501', null, 'authenticated cannot execute private.read_provider_key'
);
select throws_ok(
  format($q$select private.delete_provider_key(%L::uuid, 'openai')$q$, :'user_a'),
  '42501', null, 'authenticated cannot execute private.delete_provider_key'
);
select throws_ok(
  format($q$select * from private.set_credential_status(%L::uuid, 'openai', %L::uuid, 'valid', null, true, now())$q$, :'user_a', :'revision_1'),
  '42501', null, 'authenticated cannot execute private.set_credential_status'
);
select throws_ok(
  format($q$select * from private.list_credentials(%L::uuid)$q$, :'user_a'),
  '42501', null, 'authenticated cannot execute private.list_credentials'
);

select pg_temp.reset_role();

-- Replace keeps exact same vault_secret_id and 1 row in vault.secrets
set local role service_role;

select private.store_provider_key(
  :'user_a'::uuid,
  'openai',
  'sk-test-secret-0000000002',
  '…0002'
) as revision_2 \gset

select is(
  (select vault_secret_id from public.provider_credentials
    where user_id = :'user_a'::uuid and provider = 'openai'),
  :'vault_id_1'::uuid,
  'replacing key reuses the existing vault_secret_id (KEY-AC6)'
);

select isnt(
  :'revision_2'::uuid,
  :'revision_1'::uuid,
  'replacing key issues a new key_revision'
);

-- A result for the replaced revision must not touch the new key.
select is(
  (select count(*)::int from private.set_credential_status(
     :'user_a'::uuid, 'openai', :'revision_1'::uuid, 'valid', null, true, now())),
  0,
  'set_credential_status for a stale revision updates nothing'
);

select is(
  (select status from private.read_provider_key(:'user_a'::uuid, 'openai')),
  'unverified',
  'stale verification result leaves the replacement unverified'
);

select is(
  (select status from private.set_credential_status(
     :'user_a'::uuid, 'openai', :'revision_2'::uuid, 'invalid',
     'provider.invalid_credentials', true, now())),
  'invalid',
  'set_credential_status for the current revision returns the written row'
);

-- An older check of the same revision (it started an hour ago) finishing late must not
-- overwrite the newer result just recorded.
select is(
  (select count(*)::int from private.set_credential_status(
     :'user_a'::uuid, 'openai', :'revision_2'::uuid, 'valid', null, true,
     now() - interval '1 hour')),
  0,
  'an older-started check cannot overwrite a newer result for the same revision'
);

select is(
  (select status from private.read_provider_key(:'user_a'::uuid, 'openai')),
  'invalid',
  'the newer result survives the late older check'
);


select is(
  (select api_key from private.read_provider_key(:'user_a'::uuid, 'openai')),
  'sk-test-secret-0000000002',
  'read_provider_key returns the replaced secret value'
);

-- Replacing the key clears the check order, so the new key's checks are never compared
-- with the old key's.
select private.store_provider_key(
  :'user_a'::uuid,
  'openai',
  'sk-test-secret-0000000003',
  '…0003'
) as revision_3 \gset

select is(
  (select verdict_checked_at from public.provider_credentials
    where user_id = :'user_a'::uuid and provider = 'openai'),
  null,
  'replacing the key resets verdict_checked_at'
);

select throws_ok(
  format($q$select private.store_provider_key(%L::uuid, 'anthropic', 'sk-bad-0000000000000000', '…0000')$q$, :'user_a'),
  '22023', null, 'invalid p_provider raises 22023'
);

select throws_ok(
  format($q$select * from private.set_credential_status(%L::uuid, 'openai', %L::uuid, 'bogus', null, true, now())$q$, :'user_a', :'revision_2'),
  '22023', null, 'invalid p_status raises 22023'
);

-- RETURNS TABLE has no row type (typrelid = 0), so check the declared output names.
select ok(
  (
    select 'provider' = any (p.proargnames)
      and not ('vault_secret_id' = any (p.proargnames))
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'private' and p.proname = 'list_credentials'
  ),
  'private.list_credentials does not expose vault_secret_id'
);

reset role;

select is(
  (select count(*)::int from vault.secrets where name = 'provider_key:' || :'user_a' || ':openai'),
  1,
  'exactly one row exists in vault.secrets for user_a openai after two saves'
);

select is(
  (
    select count(*)::int
    from public.provider_credentials
    where user_id = :'user_a'::uuid
      -- Every column, so a column added later can't hold the key unnoticed.
      and row_to_json(provider_credentials)::text like '%sk-test-secret-0000000002%'
  ),
  0,
  'public.provider_credentials does not store raw key in any column (KEY-R1)'
);

-- Delete removes row and secret via trigger
set local role service_role;
select ok(
  private.delete_provider_key(:'user_a'::uuid, 'openai'),
  'delete_provider_key returns true when row existed'
);
reset role;

select is(
  (select count(*)::int from vault.secrets where id = :'vault_id_1'::uuid),
  0,
  'trigger removes secret from vault.secrets on delete_provider_key (KEY-R7)'
);

-- Deleting auth.users row cascades and removes secrets via trigger (DB-AC7)
set local role service_role;
select private.store_provider_key(
  :'user_a'::uuid,
  'gemini',
  'AIza' || repeat('0', 35),
  '…0000'
) \gset
reset role;

delete from auth.users where id = :'user_a'::uuid;

select is(
  (select count(*)::int from vault.secrets where name like 'provider_key:' || :'user_a' || ':%'),
  0,
  'deleting user from auth.users cascades and removes all vault secrets (DB-AC7)'
);

select * from finish();
rollback;
