begin;
\ir _support/helpers.psql

select plan(25);

select pg_temp.create_user('bk-a@example.test') as user_a \gset
select pg_temp.create_user('bk-b@example.test') as user_b \gset

-- Authenticate as user A and verify 20 kits succeed, 21st raises P0001 brand_kit.limit_reached
select pg_temp.authenticate_as(:'user_a'::uuid);

select lives_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       select %L, 'Kit ' || s, '[{"hex":"#112233","role":"primary"}]'::jsonb,
              '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb
       from generate_series(1, 20) as s$q$,
    :'user_a'
  ),
  'user A can create 20 brand kits'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Kit 21', '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_a'
  ),
  'P0001',
  'brand_kit.limit_reached',
  '21st brand kit for user A raises P0001 brand_kit.limit_reached'
);

-- At the limit, an upsert that only updates an existing kit is not a new kit (no inventory growth).
select lives_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'kit 1', '[{"hex":"#445566","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)
       on conflict (user_id, lower(name)) do update set colors = excluded.colors$q$,
    :'user_a'
  ),
  'merge-upsert of an existing kit name succeeds at 20 kits'
);

select is(
  (select count(*)::int from public.brand_kits where user_id = :'user_a'::uuid),
  20,
  'the upsert updated a kit instead of adding a 21st'
);

-- Authenticate as user B: A's 20 kits do not count towards B's limit
select pg_temp.authenticate_as(:'user_b'::uuid);

select lives_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'User B Kit 1', '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  'user B can still create a kit when user A is at 20'
);

select lives_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'User B Multi', '[{"hex":"#112233","role":"primary"},{"hex":"#AABBCC","role":"secondary"}]'::jsonb,
               '{"heading":{"family":"Georgia","fallback":"serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  'valid brand kit with one primary and multiple colors is accepted'
);

-- Check constraints (SQLSTATE 23514)
select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, ' Spaced ', '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_name_trimmed_len"',
  'brand_kits_name_trimmed_len rejects name with surrounding spaces'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, '', '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  null,
  'empty brand kit name is rejected with 23514'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, repeat('a', 61), '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_name_trimmed_len"',
  'brand_kits_name_trimmed_len rejects 61-character name'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Zero Colors', '[]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_colors_count"',
  'brand_kits_colors_count rejects 0 colors'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Eleven Colors', (
         select jsonb_agg(
           case when s = 1
             then jsonb_build_object('hex', '#112233', 'role', 'primary')
             else jsonb_build_object('hex', '#445566', 'role', 'secondary')
           end
         ) from generate_series(1, 11) as s
       ), '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_colors_count"',
  'brand_kits_colors_count rejects 11 colors'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'No Primary', '[{"hex":"#112233","role":"secondary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_one_primary"',
  'brand_kits_one_primary rejects zero primaries'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Two Primaries', '[{"hex":"#112233","role":"primary"},{"hex":"#445566","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_one_primary"',
  'brand_kits_one_primary rejects two primaries'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Bad Hex', '[{"hex":"#12345G","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_colors_shape"',
  'brand_kits_colors_shape rejects a malformed hex'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Bad Role', '[{"hex":"#112233","role":"primary"},{"hex":"#445566","role":"brand"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_colors_shape"',
  'brand_kits_colors_shape rejects an unknown role'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Long Label', '[{"hex":"#112233","role":"primary","label":"xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_colors_shape"',
  'brand_kits_colors_shape rejects a label over 40 characters'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Bad Fonts', '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"cursive"},"body":{"family":"Inter","fallback":"serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_fonts_shape"',
  'brand_kits_fonts_shape rejects an unknown fallback'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Nested Colour', '[{"hex":"#112233","role":"primary"},[{"hex":"#445566","role":"accent"}]]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_colors_shape"',
  'brand_kits_colors_shape rejects a nested array element'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Numeric Role', '[{"hex":"#112233","role":"primary"},{"hex":"#445566","role":7}]'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_colors_shape"',
  'brand_kits_colors_shape rejects a non-string role'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Nbsp Font', '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"\u00a0\u3000","fallback":"serif"},"body":{"family":"Inter","fallback":"serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_fonts_shape"',
  'a family of only non-breaking and ideographic spaces is rejected, as in FontSpec'
);

select lives_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Nbsp Padded', '[{"hex":"#112233","role":"primary"}]'::jsonb,
               '{"heading":{"family":"\u00a0Inter\u00a0","fallback":"serif"},"body":{"family":"Inter","fallback":"serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  'a family padded with non-breaking spaces is accepted, as in FontSpec'
);

select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts, created_at)
       values (%L, 'Forever', '[{"hex":"#112233","role":"primary"}]'::jsonb, '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb, 'infinity')$q$,
    :'user_b'
  ),
  '23514',
  'new row for relation "brand_kits" violates check constraint "brand_kits_timestamps_in_range"',
  'a timestamp outside Python datetime range is rejected'
);

select throws_ok(
  format(
    $q$insert into public.brand_assets (user_id, brand_kit_id, kind, storage_path, mime_type, width, height, byte_size)
       select %L, id, 'icon', %L || '/brand-kits/' || gen_random_uuid() || '/a.png', 'image/png', 10, 10, 10
       from public.brand_kits where name = 'User B Kit 1'$q$,
    :'user_b', :'user_b'
  ),
  '23514',
  'new row for relation "brand_assets" violates check constraint "brand_assets_path_in_kit_folder"',
  'an asset file outside its own kit folder is rejected'
);

-- A non-array colors value is a check violation (23514), never a 22023 runtime error.
select throws_ok(
  format(
    $q$insert into public.brand_kits (user_id, name, colors, fonts)
       values (%L, 'Not An Array', '{"hex":"#112233","role":"primary"}'::jsonb,
               '{"heading":{"family":"Inter","fallback":"sans-serif"},"body":{"family":"Inter","fallback":"sans-serif"}}'::jsonb)$q$,
    :'user_b'
  ),
  '23514',
  null,
  'non-array colors is a check violation, not a runtime error'
);

select pg_temp.reset_role();

select ok(
  not has_function_privilege('authenticated', 'private.enforce_brand_kit_limit()', 'EXECUTE')
  and not has_function_privilege('anon', 'private.enforce_brand_kit_limit()', 'EXECUTE'),
  'nobody but the owner can execute private.enforce_brand_kit_limit()'
);

select * from finish();
rollback;
