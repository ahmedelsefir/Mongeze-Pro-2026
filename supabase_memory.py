"""Supabase-backed agent facts with validated text embeddings."""

from __future__ import annotations

import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

FACT_EMBEDDING_DIMENSIONS = int(os.getenv("EMBEDDING_DIMENSIONS", "1536"))


def clean_plain_text(value: Any) -> str:
    """Reject internal reasoning/tool protocol markers rather than storing them as prose."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if re.search(r"<\s*/?\s*thought\b|<\|\s*tool_call\s*\|>", text, re.IGNORECASE):
        return ""
    return text


def _supabase_request(table: str, *, method: str = "GET", query: dict[str, str] | None = None,
                      body: dict[str, Any] | None = None) -> Any:
    base = (os.getenv("EXTERNAL_SUPABASE_URL") or os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    service_key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    anon_key = (os.getenv("EXTERNAL_SUPABASE_ANON_KEY") or os.getenv("SUPABASE_ANON_KEY") or "").strip()
    key = service_key or anon_key
    if not base or not key:
        raise RuntimeError("Supabase URL/key missing; configure EXTERNAL_SUPABASE_URL and EXTERNAL_SUPABASE_ANON_KEY (or legacy names).")
    if not base.startswith(("https://", "http://")):
        raise RuntimeError("EXTERNAL_SUPABASE_URL must be an absolute http(s) URL.")
    url = f"{base}/rest/v1/{urllib.parse.quote(table, safe='')}"
    if query:
        url += "?" + urllib.parse.urlencode(query)
    headers = {"apikey": key, "Authorization": f"Bearer {key}", "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Prefer"] = "return=representation"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Supabase {table} {method} failed (HTTP {error.code}): {detail}") from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Supabase {table} {method} request failed: {error}") from error


def _embedding_config() -> tuple[str, str, str]:
    provider = (os.getenv("LLM_PROVIDER") or "openai").strip().lower()
    defaults = {
        "openai": "https://api.openai.com/v1",
        "groq": "https://api.groq.com/openai/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    }
    base = (os.getenv("EMBEDDING_API_BASE_URL") or os.getenv("LLM_BASE_URL") or defaults.get(provider, defaults["openai"])).strip().rstrip("/")
    key = (os.getenv("EMBEDDING_API_KEY") or os.getenv("LLM_API_KEY") or os.getenv(f"{provider.upper()}_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
    model = (os.getenv("EMBEDDING_MODEL") or "text-embedding-3-small").strip()
    if not key:
        raise RuntimeError("Embedding API key missing; set EMBEDDING_API_KEY (or a compatible LLM API key).")
    if not base.startswith(("https://", "http://")) or not model:
        raise RuntimeError("Embedding endpoint/model configuration is invalid.")
    return base, key, model


def _create_embedding(text: str) -> list[float]:
    base, key, model = _embedding_config()
    payload = json.dumps({"model": model, "input": text, "dimensions": FACT_EMBEDDING_DIMENSIONS}).encode("utf-8")
    request = urllib.request.Request(
        f"{base}/embeddings", data=payload,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"Embedding request failed (HTTP {error.code}): {detail}") from error
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Embedding request failed: {error}") from error
    try:
        vector = [float(item) for item in result["data"][0]["embedding"]]
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise RuntimeError("Embedding provider returned an invalid embedding vector.") from error
    if len(vector) != FACT_EMBEDDING_DIMENSIONS or not all(math.isfinite(item) for item in vector):
        raise RuntimeError(f"Embedding vector must contain exactly {FACT_EMBEDDING_DIMENSIONS} finite values.")
    return vector


def save_fact(content: str, *, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    clean = clean_plain_text(content)
    if not clean:
        raise ValueError("Fact is empty or contains internal thought/tool protocol markers; it was not saved.")
    vector = _create_embedding(clean)
    rows = _supabase_request(
        "agent_facts", method="POST",
        query={"select": "id,content,metadata,is_active,embedding,created_at"},
        body={"content": clean, "metadata": metadata or {}, "is_active": True,
              # pgvector's scalar input representation is a bracketed vector string.
              "embedding": "[" + ",".join(format(value, ".9g") for value in vector) + "]"},
    )
    if not isinstance(rows, list) or not rows:
        raise RuntimeError("Supabase returned no inserted agent_facts row.")
    return rows[0]


def list_active_facts(query: str = "", *, limit: int = 20) -> list[dict[str, Any]]:
    clean_query = clean_plain_text(query)
    params = {
        "select": "id,content,metadata,created_at",
        "is_active": "eq.true",
        "order": "created_at.desc",
        "limit": str(max(1, min(int(limit), 100))),
    }
    if clean_query:
        params["content"] = f"ilike.*{clean_query}*"
    rows = _supabase_request("agent_facts", query=params)
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict) and clean_plain_text(row.get("content"))]


def search_facts(query: str = "") -> list[str]:
    return [clean_plain_text(row.get("content")) for row in list_active_facts(query, limit=100)]
