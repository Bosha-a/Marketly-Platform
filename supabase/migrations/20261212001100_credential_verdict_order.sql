-- Keep an older verification result from overwriting a newer one for the same key.
--
-- Two rechecks of the same key revision can finish out of order. Without this, a check
-- that started earlier (say, the provider accepted the key) could land after a later check
-- (the provider rejected it) and restore a stale "valid". Each result now carries the time
-- its check started, and a result is written only if no later-started check has already
-- been recorded for that revision.

alter table public.provider_credentials
  add column verdict_checked_at timestamptz;

drop function private.set_credential_status(uuid, text, uuid, text, text, boolean);

create function private.set_credential_status(
  p_user_id uuid,
  p_provider text,
  p_revision uuid,
  p_status text,
  p_error_code text,
  p_verified boolean,
  p_checked_at timestamptz
)
returns table (
  provider text,
  key_hint text,
  status text,
  last_verified_at timestamptz,
  last_error_code text
)
language plpgsql
security definer
set search_path = ''
as $$
begin
  if p_provider not in ('gemini', 'openai') then
    raise exception 'Invalid provider: %', p_provider using errcode = '22023';
  end if;

  if p_status not in ('unverified', 'valid', 'invalid') then
    raise exception 'Invalid status: %', p_status using errcode = '22023';
  end if;

  if p_revision is null then
    raise exception 'p_revision is required' using errcode = '22023';
  end if;

  if p_checked_at is null then
    raise exception 'p_checked_at is required' using errcode = '22023';
  end if;

  -- Only the revision that was checked, and only if no later-started check already
  -- recorded a result. Returns no row when the result is superseded.
  return query
  update public.provider_credentials as pc
     set status = p_status,
         last_error_code = p_error_code,
         last_verified_at = case
           when p_verified then pg_catalog.now()
           else pc.last_verified_at
         end,
         verdict_checked_at = p_checked_at
   where pc.user_id = p_user_id
     and pc.provider = p_provider
     and pc.key_revision = p_revision
     and (pc.verdict_checked_at is null or pc.verdict_checked_at <= p_checked_at)
  returning pc.provider, pc.key_hint, pc.status, pc.last_verified_at, pc.last_error_code;
end;
$$;

revoke all on function private.set_credential_status(uuid, text, uuid, text, text, boolean, timestamptz)
  from public, anon, authenticated;
grant execute on function private.set_credential_status(uuid, text, uuid, text, text, boolean, timestamptz)
  to service_role;

-- A replaced key starts fresh: its checks are never compared with the previous key's.
create function private.reset_verdict_order()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if new.key_revision is distinct from old.key_revision then
    new.verdict_checked_at := null;
  end if;
  return new;
end;
$$;

revoke all on function private.reset_verdict_order() from public, anon, authenticated;

create trigger provider_credentials_reset_verdict_order
  before update of key_revision on public.provider_credentials
  for each row execute function private.reset_verdict_order();
