# ADR-0006: Image Sanitization and Processing with Pillow

- **Status**: Proposed
- **Date**: 2026-12-13
- **Deciders**: Repository owner
- **Related Specs**: `009-brand-logo-assets` (Research R1–R4; BK-R4, BK-R5), `011-platform-image-formatting`

## Context

Feature `009-brand-logo-assets` accepts user-uploaded brand logos (PNG, JPEG, WebP) up to 5 MB and 4096 × 4096 pixels, and must reject disguised files, vector/scriptable formats (SVG), oversized images, and decompression bombs before decoding (`FR-003`, `FR-004`). It must also strip location/identifying metadata (EXIF, XMP, PNG text chunks) while preserving alpha transparency and color profiles (`FR-005`). Feature `011-platform-image-formatting` will reuse the same image library for platform resizing, center-cropping, and logo overlays.

## Decision

1. Add **`pillow==13.0.0`** (pinned exact version) to `[project].dependencies` in `apps/api/pyproject.toml`.
2. Keep all image decoding, format verification, header dimension checks, metadata stripping, and re-encoding in a pure, synchronous `app/images/` package (`app/images/sanitize.py`), executed off the FastAPI event loop via `anyio.to_thread.run_sync`.
3. Enforce magic-byte sniffing before opening with Pillow, check header dimensions (`<= 4096 × 4096`) before `load()` runs, configure `Image.MAX_IMAGE_PIXELS = 4096 * 4096`, treat `DecompressionBombWarning` as an error, apply `ImageOps.exif_transpose`, retain only frame 0 for animated inputs, preserve transparency (`RGBA` / `LA`, converting palette transparency to `RGBA`), and re-encode in the same format without EXIF, XMP, or text chunks (keeping ICC profiles).

## Consequences

- **Pure Python wheel deployment**: Pillow provides prebuilt manylinux/Windows wheels with no extra system-level native package installation on Railway.
- **Controlled metadata surface**: Re-encoding strips EXIF (including GPS tags), XMP, and PNG text chunks deterministically while preserving brand colors via ICC profiles.
- **Shared foundation for Feature 011**: Platform cropping and logo compositing can build directly on `app/images/` without adding another imaging dependency.

## Alternatives Considered

- **`pyvips`**: Faster on large images, but requires installing the native `libvips` shared library in runtime images and CI environments.
- **ImageMagick wrappers (`Wand`)**: Requires system ImageMagick binaries and policy hardening (`policy.xml`) against a broader codec attack surface.
