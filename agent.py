"""Mongez's central conversational agent."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

from llm_brain import respond_with_llm
from tools import (
    add_client,
    calculate_price,
    list_reminders,
    list_tasks,
    list_today_jobs,
    remind_me,
    tool_approve_and_send_email_reply,
    tool_check_important_emails,
    tool_explain_code,
    tool_fix_code,
    tool_get_services,
    tool_organize_tasks,
    tool_remember,
    tool_search_memory,
)

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
BRAIN_PATH = BASE_DIR / "mongez_brain.json"
_PENDING_SESSIONS: dict[str, dict[str, Any]] = {}
_PENDING_LOCK = threading.RLock()


def load_brain() -> dict[str, Any]:
    """Load local assistant configuration; keep legacy integrations usable."""
    try:
        with BRAIN_PATH.open("r", encoding="utf-8") as file:
            brain = json.load(file)
        return brain if isinstance(brain, dict) else {}
    except (OSError, json.JSONDecodeError):
        logger.exception("Could not load Mongez brain from %s", BRAIN_PATH)
        return {}


def brain_text(key: str, fallback: str) -> str:
    """Read a legacy human-facing string (not used for ordinary chat replies)."""
    value = load_brain().get("replies", {}).get(key, fallback)
    return value if isinstance(value, str) and value.strip() else fallback


def _configured_owner_ids() -> set[str]:
    configured = load_brain().get("owner_ids", [])
    if not isinstance(configured, (list, tuple, set)):
        configured = []
    env_ids = os.getenv("OWNER_TELEGRAM_IDS", "").split(",")
    return {str(value).strip() for value in (*configured, *env_ids) if str(value).strip()}


def is_owner(update: Any) -> bool:
    """Check Telegram numeric IDs, with a legacy username compatibility fallback."""
    user = getattr(update, "effective_user", None)
    if user is None:
        return False
    telegram_id = str(getattr(user, "id", "") or "")
    if telegram_id and telegram_id in _configured_owner_ids():
        return True
    return (getattr(user, "username", "") or "").casefold() in {"ahmedelsefir", "ahmedmostafa"}


def extract_code(text: str) -> str:
    match = re.search(r"```(?:[A-Za-z0-9_+#.-]*)?\s*(.*?)```", text, flags=re.S)
    if match:
        return match.group(1).strip()
    parts = text.split(":", 1)
    return parts[1].strip() if len(parts) == 2 else text.strip()


def _client_fields(text: str) -> tuple[str, str, str] | None:
    patterns = (
        r"(?:الاسم|name)\s*[:=：]\s*([^،,\n]+)",
        r"(?:المنطقة|المكان|area|place|location)\s*[:=：]\s*([^،,\n]+)",
        r"(?:الخدمة|service)\s*[:=：]\s*([^،,\n]+)",
    )
    found = [re.search(pattern, text, re.I) for pattern in patterns]
    if not all(found):
        return None
    return tuple(match.group(1).strip() for match in found)  # type: ignore[return-value]


def _partial_client_fields(text: str) -> dict[str, str]:
    labels = {"name": r"(?:الاسم|name)", "area": r"(?:المنطقة|المكان|area|place|location)", "service": r"(?:الخدمة|service)"}
    result: dict[str, str] = {}
    for key, label in labels.items():
        match = re.search(rf"{label}\s*[:=：]\s*([^،,\n]+)", text, re.I)
        if match:
            result[key] = match.group(1).strip()
    return result


def _session_key(session_id: str | int | None) -> str:
    return str(session_id if session_id is not None else "default")


class MongezAgent:
    """Single entry point; all ordinary user messages go to the LLM first."""

    def think(self, prompt: str) -> str:
        return self.respond(prompt, is_owner=False)

    def respond(self, prompt: str, *, is_owner: bool, session_id: str | int | None = None) -> str:
        text = (prompt or "").strip()
        return respond_with_llm(text, is_owner=is_owner, session_id=_session_key(session_id))

    # Retained helper methods for backwards-compatible integrations.
    def _start_order(self, session_key: str, text: str) -> str:
        fields = _partial_client_fields(text)
        if all(fields.get(key) for key in ("name", "area", "service")):
            return add_client(fields["name"], fields["area"], fields["service"])
        with _PENDING_LOCK:
            _PENDING_SESSIONS[session_key] = {"type": "order", "fields": fields}
        return "أرسل اسم العميل والمنطقة والخدمة لتسجيل الطلب."

    def _continue_pending(self, session_key: str, pending: dict[str, Any], text: str) -> str:
        del session_key, pending
        return text

    def _personal_response(self, text: str, session_key: str) -> str:
        del session_key
        return respond_with_llm(text, is_owner=True)

    def _business_response(self, text: str) -> str:
        return respond_with_llm(text, is_owner=False)

    @staticmethod
    def business_welcome() -> str:
        return brain_text("welcome", "أهلاً، أنا منجز مساعدك الشخصي. كيف أقدر أساعدك؟")

    @staticmethod
    def check_gmail() -> str:
        return tool_check_important_emails()

    @staticmethod
    def draft_email(email_id: str, reply_text: str = "") -> dict[str, str]:
        if reply_text:
            return {"email_id": email_id, "draft": reply_text, "status": "awaiting_owner_review", "sent": "false"}
        result = tool_approve_and_send_email_reply(email_id)
        sent_ok = result.startswith("✅")
        return {
            "email_id": email_id,
            "draft": reply_text,
            "status": "sent" if sent_ok else "pending_or_failed",
            "sent": "true" if sent_ok else "false",
            "detail": result,
        }


def route_message(text: str, update: Any = None) -> str:
    chat = getattr(update, "effective_chat", None)
    user = getattr(update, "effective_user", None)
    session_id = getattr(chat, "id", None) or getattr(user, "id", None)
    return MongezAgent().respond(text, session_id=session_id, is_owner=is_owner(update))


async def handle_start(update: Any, context: Any) -> None:
    del context
    message = getattr(update, "effective_message", None)
    if message:
        await message.reply_text(respond_with_llm("أهلاً", is_owner=is_owner(update), session_id=_session_key(getattr(getattr(update, "effective_chat", None), "id", None))))
