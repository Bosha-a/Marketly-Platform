"""OpenAPI-driven cross-tenant isolation matrix harness and RLS seeding helpers."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from app.config import Settings
from app.db.user_db import user_db_for
from app.storage import signing
from tests.support.content import admin_db

_PARAM_RE = re.compile(r"\{([^}]+)\}")

_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


@dataclass(frozen=True)
class TestIdentity:
    """Caller identity and bearer token used by the isolation matrix."""

    __test__ = False

    id: UUID
    token: str


@dataclass(frozen=True)
class Operation:
    """Selected OpenAPI operation under test."""

    method: str
    path: str
    spec: dict[str, Any]


@dataclass
class MatrixResult:
    """Outcome summary produced by run_matrix."""

    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    not_implemented: list[str] = field(default_factory=list)


def select_operations(openapi: dict[str, Any], *, path_prefix: str = "/api/v1") -> list[Operation]:
    """Select every ID-addressed OpenAPI operation except {provider} routes."""
    selected: list[Operation] = []
    for path, methods in sorted(openapi.get("paths", {}).items()):
        if not path.startswith(path_prefix):
            continue
        if "{" not in path or "{provider}" in path:
            continue
        for method, spec in sorted(methods.items()):
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            selected.append(Operation(method=method.upper(), path=path, spec=spec))
    return selected


def _resolve_ref(schema: dict[str, Any], schemas: dict[str, Any]) -> dict[str, Any]:
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
        name = ref.rsplit("/", 1)[-1]
        return schemas.get(name, {})
    return schema


def _sample_value(schema: dict[str, Any], schemas: dict[str, Any], depth: int = 0) -> Any:
    if depth > 6:
        return None
    resolved = _resolve_ref(schema, schemas)

    if "const" in resolved:
        return resolved["const"]
    if "enum" in resolved and resolved["enum"]:
        return resolved["enum"][0]
    if "anyOf" in resolved:
        non_null = [b for b in resolved["anyOf"] if b.get("type") != "null"]
        target = non_null[0] if non_null else resolved["anyOf"][0]
        return _sample_value(target, schemas, depth + 1)

    schema_type = resolved.get("type")
    if schema_type == "object":
        props = resolved.get("properties", {})
        required = set(resolved.get("required", ()))
        obj: dict[str, Any] = {}
        for prop_name, prop_schema in props.items():
            if prop_name in required:
                obj[prop_name] = _sample_value(prop_schema, schemas, depth + 1)
        return obj
    if schema_type == "array":
        min_items = int(resolved.get("minItems", 0))
        if min_items <= 0:
            return []
        item_schema = resolved.get("items", {"type": "string"})
        return [_sample_value(item_schema, schemas, depth + 1) for _ in range(min_items)]
    if schema_type == "boolean":
        return True
    if schema_type == "integer":
        return max(1, int(resolved.get("minimum", 1)))
    if schema_type == "number":
        return float(resolved.get("minimum", 1.0))

    fmt = resolved.get("format")
    if fmt == "uuid":
        return str(uuid4())
    if fmt == "date-time":
        return "2026-12-12T10:00:00Z"

    min_len = int(resolved.get("minLength", 1))
    return "x" * max(min_len, 10)


def fill_request(
    op: Operation,
    victim_ids: dict[str, str],
    openapi: dict[str, Any],
    body_overrides: Mapping[str, Any] | None = None,
) -> tuple[str, str, dict[str, Any], dict[str, str]]:
    """Build concrete path, request kwargs, and headers for an Operation."""

    def _sub(match: re.Match[str]) -> str:
        param = match.group(1)
        if param in victim_ids:
            return victim_ids[param]
        if param == "id":
            return victim_ids.get("brand_kit_id", str(uuid4()))
        if param == "kit_id":
            return victim_ids.get("brand_kit_id", str(uuid4()))
        if param == "asset_id":
            return victim_ids.get("asset_id", str(uuid4()))
        if param == "logo_kind":
            return victim_ids.get("logo_kind", "primary")
        return str(uuid4())

    concrete_path = _PARAM_RE.sub(_sub, op.path)
    headers: dict[str, str] = {}
    for param in op.spec.get("parameters", []):
        if param.get("in") == "header" and param.get("name") == "Idempotency-Key":
            headers["Idempotency-Key"] = f"matrix-{uuid4().hex[:16]}"

    req_kwargs: dict[str, Any] = {}
    request_body = op.spec.get("requestBody", {})
    content = request_body.get("content", {})
    schemas = openapi.get("components", {}).get("schemas", {})

    override_key = f"{op.method} {op.path}"
    if body_overrides is not None and override_key in body_overrides:
        # A sampled body can fail validation (for example a PATCH whose fields are all
        # optional samples to `{}`), which would return 422 before ownership is checked.
        req_kwargs["json"] = body_overrides[override_key]
    elif "application/json" in content:
        body_schema = content["application/json"].get("schema", {})
        req_kwargs["json"] = _sample_value(body_schema, schemas)
    elif "multipart/form-data" in content:
        req_kwargs["files"] = {"file": ("logo.png", _PNG_1X1, "image/png")}

    return op.method, concrete_path, req_kwargs, headers


async def run_matrix(
    app: FastAPI,
    *,
    attacker: TestIdentity,
    victim_ids: dict[str, str],
    client: httpx.AsyncClient,
    path_prefix: str = "/api/v1",
    body_overrides: Mapping[str, Any] | None = None,
) -> MatrixResult:
    """Invoke every selected OpenAPI operation as attacker against victim's IDs."""
    openapi = app.openapi()
    operations = select_operations(openapi, path_prefix=path_prefix)
    result = MatrixResult()

    for op in operations:
        label = f"{op.method} {op.path}"
        method, concrete_path, req_kwargs, headers = fill_request(
            op, victim_ids, openapi, body_overrides
        )
        headers["Authorization"] = f"Bearer {attacker.token}"

        response = await client.request(method, concrete_path, headers=headers, **req_kwargs)
        declared_responses = op.spec.get("responses", {})

        if response.status_code == 501:
            if "501" in declared_responses:
                result.not_implemented.append(label)
            else:
                result.failed.append(f"{label}: returned undeclared 501")
            continue

        if 200 <= response.status_code < 300 or response.status_code == 403:
            result.failed.append(f"{label}: returned forbidden/success {response.status_code}")
            continue

        if response.status_code != 404:
            result.failed.append(f"{label}: expected 404, got {response.status_code}")
            continue

        try:
            code = response.json()["error"]["code"]
        except Exception:
            code = ""

        if not isinstance(code, str) or not code.endswith(".not_found"):
            result.failed.append(f"{label}: 404 error.code={code!r} does not end with .not_found")
            continue

        result.passed.append(label)

    return result


async def seed_all(
    user_id: UUID,
    access_token: SecretStr,
    settings: Settings,
) -> dict[str, Any]:
    """Seed one row of each user-owned entity and one file per bucket via UserDb."""
    db = user_db_for(user_id, access_token, settings)
    admin = admin_db(settings)
    kit_id = str(uuid4())
    asset_id = str(uuid4())
    gen_id = str(uuid4())
    content_id = str(uuid4())
    regen_id = str(uuid4())

    asset_path = f"{user_id}/brand-kits/{kit_id}/{asset_id}.png"
    image_path = f"{user_id}/{gen_id}/{content_id}.png"
    snapshot_obj = {
        "id": kit_id,
        "name": "Seeded Kit",
        "colors": [{"hex": "#112233", "role": "primary"}],
        "fonts": {
            "heading": {"family": "Inter", "fallback": "sans-serif"},
            "body": {"family": "Inter", "fallback": "sans-serif"},
        },
        "logo_kinds": ["primary"],
    }

    try:
        await (
            db.table("brand_kits")
            .insert(
                {
                    "id": kit_id,
                    "user_id": str(user_id),
                    "name": f"Seeded Kit {uuid4().hex[:6]}",
                    "colors": snapshot_obj["colors"],
                    "fonts": snapshot_obj["fonts"],
                }
            )
            .execute()
        )
        await (
            db.table("brand_assets")
            .insert(
                {
                    "id": asset_id,
                    "user_id": str(user_id),
                    "brand_kit_id": kit_id,
                    "kind": "primary",
                    "storage_path": asset_path,
                    "mime_type": "image/png",
                    "width": 1,
                    "height": 1,
                    "byte_size": len(_PNG_1X1),
                }
            )
            .execute()
        )
        await signing.upload_object(
            settings,
            "brand-assets",
            asset_path,
            _PNG_1X1,
            "image/png",
        )
        await (
            admin.table("generations")
            .insert(
                {
                    "id": gen_id,
                    "user_id": str(user_id),
                    "brand_kit_id": kit_id,
                    "brand_kit_snapshot": snapshot_obj,
                    "platform": "instagram",
                    "provider": "gemini",
                    "text_model": "gemini-3.5-flash-lite",
                    "brief": "Seeded generation brief for isolation test.",
                    "goal": "awareness",
                    "include_hashtags": True,
                    "output": "caption_and_image",
                    "prompt_version": "v1",
                    "status": "succeeded",
                }
            )
            .execute()
        )
        await (
            admin.table("content_items")
            .insert(
                {
                    "id": content_id,
                    "user_id": str(user_id),
                    "generation_id": gen_id,
                    "platform": "instagram",
                    "provider": "gemini",
                    "text_model": "gemini-3.5-flash-lite",
                    "caption": "Seeded caption",
                    "original_caption": "Seeded caption",
                    "hashtags": ["#brand"],
                    "image_path": image_path,
                    "image_width": 1,
                    "image_height": 1,
                    "brand_kit_snapshot": snapshot_obj,
                }
            )
            .execute()
        )
        await admin.storage.from_("generated-images").upload(
            image_path,
            _PNG_1X1,
            {"content-type": "image/png"},
        )
        await (
            admin.table("content_items")
            .insert(
                {
                    "id": regen_id,
                    "user_id": str(user_id),
                    "generation_id": gen_id,
                    "source_content_id": content_id,
                    "platform": "instagram",
                    "provider": "gemini",
                    "text_model": "gemini-3.5-flash-lite",
                    "caption": "Regenerated caption",
                    "original_caption": "Regenerated caption",
                    "hashtags": ["#brand"],
                    "brand_kit_snapshot": snapshot_obj,
                }
            )
            .execute()
        )
    finally:
        await admin.aclose()
        await db.aclose()

    return {
        "ids": {
            "brand_kit_id": kit_id,
            "asset_id": asset_id,
            "generation_id": gen_id,
            "content_id": content_id,
            "regen_content_id": regen_id,
            "logo_kind": "primary",
        },
        "asset_path": asset_path,
        "image_path": image_path,
    }


async def _list_files_recursive(db: Any, bucket: str, prefix: str) -> list[dict[str, Any]]:
    """List every file under prefix. Storage listing is one level deep, and folder
    entries have no id, so descend into them; a top-level list would only show folder
    names and miss a deleted or overwritten file."""
    files: list[dict[str, Any]] = []
    for item in await db.storage.from_(bucket).list(prefix, {"limit": 1000}):
        path = f"{prefix}/{item['name']}"
        if item.get("id") is None:
            files.extend(await _list_files_recursive(db, bucket, path))
        else:
            files.append(
                {
                    "path": path,
                    "id": item.get("id"),
                    "updated_at": item.get("updated_at"),
                    "metadata": item.get("metadata"),
                }
            )
    return sorted(files, key=lambda f: str(f["path"]))


async def snapshot(user_id: UUID, access_token: SecretStr, settings: Settings) -> str:
    """Capture a canonical JSON snapshot of all caller rows and storage objects."""
    db = user_db_for(user_id, access_token, settings)
    try:
        tables: dict[str, Any] = {}
        for table_name in (
            "profiles",
            "brand_kits",
            "brand_assets",
            "generations",
            "content_items",
        ):
            resp = await db.table(table_name).select("*").order("id").execute()
            tables[table_name] = resp.data

        payload = {
            "tables": tables,
            "storage": {
                bucket: await _list_files_recursive(db, bucket, str(user_id))
                for bucket in ("brand-assets", "generated-images")
            },
        }
        return json.dumps(payload, sort_keys=True, default=str)
    finally:
        await db.aclose()


async def cleanup_seeded(
    user_id: UUID,
    access_token: SecretStr,
    settings: Settings,
    seeded: dict[str, Any],
) -> None:
    """Remove seeded storage objects created during isolation matrix runs."""
    db = user_db_for(user_id, access_token, settings)
    try:
        asset_path = seeded.get("asset_path")
        image_path = seeded.get("image_path")
        if isinstance(asset_path, str):
            await signing.remove_objects(settings, "brand-assets", [asset_path])
        if isinstance(image_path, str):
            await db.storage.from_("generated-images").remove([image_path])
    except Exception:
        pass
    finally:
        await db.aclose()
