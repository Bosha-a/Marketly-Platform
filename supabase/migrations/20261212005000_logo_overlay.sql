-- Feature 011: logo overlay on generated images.
--
-- generations.logo_overlay (added in 004, kept null by 010) is now either null or exactly
-- {"logo": <kind>, "position": <corner>} on a caption_and_image generation. The API checks the
-- same rules first (422); this constraint keeps direct inserts honest. The value stays frozen
-- after insert through 010's generations_guard_transition trigger.

alter table public.generations
  add constraint generations_logo_overlay_shape check (
    logo_overlay is null
    or (
      jsonb_typeof(logo_overlay) = 'object'
      and logo_overlay ?& array['logo', 'position']
      and logo_overlay - 'logo' - 'position' = '{}'::jsonb
      and jsonb_typeof(logo_overlay -> 'logo') = 'string'
      and jsonb_typeof(logo_overlay -> 'position') = 'string'
      and logo_overlay ->> 'logo' in ('primary', 'light', 'icon')
      and logo_overlay ->> 'position' in ('top_left', 'top_right', 'bottom_left', 'bottom_right')
      and output = 'caption_and_image'
    )
  );
