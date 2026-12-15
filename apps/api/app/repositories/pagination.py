"""Shared keyset pagination filter helpers for PostgREST repositories."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID


def keyset_or_filter(after: tuple[datetime, UUID]) -> str:
    """Build a PostgREST ``or_`` filter expression for ``(created_at desc, id desc)`` keysets."""
    cursor_ts, cursor_id = after
    ts_str = cursor_ts.astimezone(UTC).isoformat().replace("+00:00", "Z")
    # PostgREST reserves `,.:()` inside logic trees; timestamps contain `.` and `:`,
    # so values are double-quoted.
    return f'created_at.lt."{ts_str}",and(created_at.eq."{ts_str}",id.lt."{cursor_id}")'
