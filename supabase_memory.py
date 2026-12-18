"""Helpers for persisting agent memory facts in Supabase's public schema."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

_FACTS_PAGE_SIZE = 1000


def _configuration() -> tuple[str, str]:
    base = (os.getenv("EXTERNAL_SUPABASE_URL") or os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (
        (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
        or (os.getenv("EXTERNAL_SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY") or "").strip()
    )
    if not base:
        raise RuntimeError("Supabase URL missing: set EXTERNAL_SUPABASE_URL or SUPABASE_URL.")
    if not key:
        raise RuntimeError(
            "Supabase key missing: set SUPABASE_SERVICE_ROLE_KEY or EXTERNAL_SUPABASE_ANON_KEY/SUPABASE_ANON_KEY."
        )
    if not base.startswith(("https://", "http://")):
        raise RuntimeError("Supabase URL must be an absolute http(s) URL.")
    return base, key


def _request(*, method: str, query: dict[str, str] | None = None, body: dict[str, Any] | None = None) -> Any:
    base, key = _configuration()
    url = f"{base}/rest/v1/agent_facts"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "Accept-Profile": "public",
        "Content-Profile": "public",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Prefer"] = "return=representation"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Supabase public.agent_facts {method} failed (HTTP {error.code}): {detail}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"Could not reach Supabase at {base}: {error.reason}") from error
    except TimeoutError as error:
        raise RuntimeError(f"Supabase public.agent_facts {method} timed out: {error}") from error
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Supabase public.agent_facts returned invalid JSON: {error}") from error


def save_fact(content: str) -> dict[str, Any]:
    """Insert a fact and return the actual representation returned by PostgREST."""
    rows = _request(
        method="POST",
        query={"select": "id,content,created_at"},
        body={"content": content},
    )
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise RuntimeError(
            "Supabase returned no inserted fact row from public.agent_facts; "
            "check table migration and INSERT/SELECT permissions."
        )
    row = rows[0]
    if not all(row.get(field) for field in ("id", "content", "created_at")):
        raise RuntimeError("Supabase inserted fact response is missing id, content, or created_at.")
    return row


def list_facts(query: str = "") -> list[dict[str, Any]]:
    """Read every saved text fact, paging through public.agent_facts."""
    if query.strip():
        content_filter = f"ilike.%{query.strip()}%"
    else:
        content_filter = ""

    facts: list[dict[str, Any]] = []
    offset = 0
    while True:
        params = {
            "select": "id,content,created_at",
            "order": "created_at.desc,id.desc",
            "limit": str(_FACTS_PAGE_SIZE),
            "offset": str(offset),
        }
        if content_filter:
            params["content"] = content_filter
        rows = _request(method="GET", query=params)
        if not isinstance(rows, list):
            raise RuntimeError("Supabase returned an invalid fact list from public.agent_facts.")
        facts.extend(row for row in rows if isinstance(row, dict) and isinstance(row.get("content"), str))
        if len(rows) < _FACTS_PAGE_SIZE:
            return facts
        offset += _FACTS_PAGE_SIZE
