"""Unit tests for BrandKit immutable snapshot builder (T022, research R7)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from app.schemas.brand_kits import BrandKitOut
from app.services.brand_kits import snapshot


def _sample_kit() -> BrandKitOut:
    now = datetime.now(UTC)
    return BrandKitOut.model_validate(
        {
            "id": uuid4(),
            "name": "Acme Brand",
            "colors": [
                {"hex": "#1A2B3C", "label": "Primary", "role": "primary"},
                {"hex": "#FFFFFF", "label": None, "role": "background"},
            ],
            "fonts": {
                "heading": {"family": "Playfair Display", "fallback": "serif"},
                "body": {"family": "Inter", "fallback": "sans-serif"},
            },
            "logos": [
                {
                    "kind": "primary",
                    "url": "https://signed.example.com/logo.png?token=secret",
                    "mime_type": "image/png",
                    "width": 128,
                    "height": 128,
                    "expires_at": now,
                }
            ],
            "created_at": now,
            "updated_at": now,
        }
    )


def test_snapshot_shape_storage_paths_only_and_immutability() -> None:
    kit = _sample_kit()

    default_snap = snapshot(kit)
    assert set(default_snap.keys()) == {"id", "name", "colors", "fonts", "logos"}
    assert default_snap["id"] == str(kit.id)
    assert default_snap["name"] == "Acme Brand"
    assert default_snap["logos"] == []

    asset_rows = [
        {
            "kind": "primary",
            "storage_path": f"{uuid4()}/brand-kits/{kit.id}/primary.png",
            "url": "https://signed.example.com/must-not-leak",
        }
    ]
    with_assets = snapshot(kit, assets=asset_rows)
    assert with_assets["logos"] == [
        {
            "kind": "primary",
            "storage_path": asset_rows[0]["storage_path"],
        }
    ]
    assert "url" not in with_assets["logos"][0]

    # Mutating kit or input assets afterwards does not affect the returned snapshot.
    kit.colors[0].hex = "#000000"
    asset_rows[0]["storage_path"] = "mutated"
    assert with_assets["colors"][0]["hex"] == "#1A2B3C"
    assert with_assets["logos"][0]["storage_path"] != "mutated"
