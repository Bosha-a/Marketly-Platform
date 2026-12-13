-- Validate the Brand Kit checks added NOT VALID by 20261212002000_brand_kit_rules.sql.
--
-- Runs in its own transaction. VALIDATE CONSTRAINT takes SHARE UPDATE EXCLUSIVE, so reads and
-- writes continue while existing rows are scanned. If any legacy row breaks a rule, this
-- migration fails without changing data, and the constraints stay NOT VALID (still enforced
-- for new and updated rows). Repair or remove those rows (docs/runbooks/migrations.md,
-- "Brand Kit rules"), then re-run the migration.

alter table public.brand_kits validate constraint brand_kits_name_trimmed_len;
alter table public.brand_kits validate constraint brand_kits_colors_count;
alter table public.brand_kits validate constraint brand_kits_one_primary;
alter table public.brand_kits validate constraint brand_kits_colors_shape;
alter table public.brand_kits validate constraint brand_kits_fonts_shape;
alter table public.brand_kits validate constraint brand_kits_timestamps_in_range;
alter table public.brand_assets validate constraint brand_assets_path_in_kit_folder;
