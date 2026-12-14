"""Canonical request fingerprinting for idempotent generation requests (012)."""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel

GENERATION_CREATE_SCOPE = "generations.create.v1"


def request_hash_for(scope: str, body: BaseModel) -> str:
    """Return lowercase hex SHA-256 of ``<scope>\\n<canonical JSON>``."""
    canonical = json.dumps(
        body.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    payload = f"{scope}\n{canonical}".encode()
    return hashlib.sha256(payload).hexdigest()
