-- Check existing rows outside the transaction that took the locks.
alter table public.generations validate constraint generations_snapshot_size;
alter table public.generations validate constraint generations_error_size;
alter table public.generations validate constraint generations_model_ids;
alter table public.content_items validate constraint content_items_snapshot_size;
alter table public.content_items validate constraint content_items_text_size;
alter table public.brand_kits validate constraint brand_kits_json_size;
alter table public.brand_assets validate constraint brand_assets_text_size;
alter table public.brand_asset_cleanup validate constraint brand_asset_cleanup_path_size;
