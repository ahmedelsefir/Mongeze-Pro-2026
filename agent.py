"""Mongez's central, deterministic assistant and natural-language router."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

from tools import (
    add_client,
    calculate_price,
    list_reminders,
    list_tasks,
    list_today_jobs,
    remind_me,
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
# In-memory follow-up state is isolated per Telegram chat / API session.
_PENDING_SESSIONS: dict[str, dict[str, Any]] = {}
_PENDING_LOCK = threading.RLock()


def load_brain() -> dict[str, Any]:
    """Load local assistant configuration; keep the agent usable without it."""
    try:
        with BRAIN_PATH.open("r", encoding="utf-8") as file:
            brain = json.load(file)
        return brain if isinstance(brain, dict) else {}
    except (OSError, json.JSONDecodeError):
        logger.exception("Could not load Mongez brain from %s", BRAIN_PATH)
        return {}


def brain_text(key: str, fallback: str) -> str:
    """Read a human-facing reply from the local brain, with a safe fallback."""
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
    return (getattr(user, "username", "") or "").casefold() in {
        "ahmedelsefir", "ahmedmostafa"
    }


def extract_code(text: str) -> str:
    match = re.search(r"```(?:[A-Za-z0-9_+#.-]*)?\s*(.*?)```", text, flags=re.S)
    if match:
        return match.group(1).strip()
    parts = text.split(":", 1)
    return parts[1].strip() if len(parts) == 2 else text.strip()


def _client_fields(text: str) -> tuple[str, str, str] | None:
    """Extract a fully labelled client record from Arabic or English text."""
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
    labels = {
        "name": r"(?:الاسم|name)",
        "area": r"(?:المنطقة|المكان|area|place|location)",
        "service": r"(?:الخدمة|service)",
    }
    result: dict[str, str] = {}
    for key, label in labels.items():
        match = re.search(rf"{label}\s*[:=：]\s*([^،,\n]+)", text, re.I)
        if match:
            result[key] = match.group(1).strip()
    return result


def _session_key(session_id: str | int | None) -> str:
    return str(session_id if session_id is not None else "default")


class MongezAgent:
    """Single entry point for personal workflows and non-owner business replies."""

    def think(self, prompt: str) -> str:
        """Compatibility API for existing callers; treats input as non-owner."""
        return self.respond(prompt, is_owner=False)

    def respond(
        self,
        prompt: str,
        *,
        is_owner: bool,
        session_id: str | int | None = None,
    ) -> str:
        text = (prompt or "").strip()
        if not text:
            return brain_text("empty", "أرسل طلبك أو سؤالك حتى أساعدك.")

        session_key = _session_key(session_id)
        with _PENDING_LOCK:
            pending = _PENDING_SESSIONS.get(session_key)
            if pending:
                return self._continue_pending(session_key, pending, text)

        # Customer-facing workflows and service information are available to all.
        if re.search(r"(?:سجل\s*طلب|سجّل\s*طلب|تسجيل\s*طلب|طلب\s*جديد|create order|new order)", text, re.I):
            return self._start_order(session_key, text)
        if re.search(r"(خدمات|الخدمات|services|كاميرات|dvr|دش|شاشات|أنظمة تحكم)", text, re.I):
            return brain_text("services", tool_get_services())

        if not is_owner:
            return self._business_response(text)
        return self._personal_response(text, session_key)

    def _start_order(self, session_key: str, text: str) -> str:
        fields = _partial_client_fields(text)
        if all(fields.get(key) for key in ("name", "area", "service")):
            return add_client(fields["name"], fields["area"], fields["service"])
        if not fields:
            # Accept a compact, comma-separated record as well as labelled fields.
            parts = [part.strip() for part in re.split(r"[,،\n]+", text) if part.strip()]
            parts = [part for part in parts if part.casefold() not in {"سجل طلب", "سجّل طلب", "تسجيل طلب", "طلب جديد", "create order", "new order"}]
            if len(parts) >= 3:
                return add_client(parts[0], parts[1], ", ".join(parts[2:]))
        with _PENDING_LOCK:
            _PENDING_SESSIONS[session_key] = {"type": "order", "fields": fields}
        return brain_text("client_prompt", "تمام، هسجل الطلب. ابعت اسم العميل، المنطقة، والخدمة (مثال: الاسم: أحمد، المنطقة: المهندسين، الخدمة: كاميرات).")

    def _continue_pending(self, session_key: str, pending: dict[str, Any], text: str) -> str:
        if pending.get("type") == "order":
            fields = dict(pending.get("fields", {}))
            fields.update(_partial_client_fields(text))
            if not _partial_client_fields(text):
                parts = [part.strip() for part in re.split(r"[,،\n]+", text) if part.strip()]
                missing = [key for key in ("name", "area", "service") if not fields.get(key)]
                if len(parts) >= len(missing):
                    fields.update(dict(zip(missing, parts)))
                elif missing:
                    fields[missing[0]] = text.strip()
            missing = [key for key in ("name", "area", "service") if not fields.get(key)]
            if missing:
                pending["fields"] = fields
                labels = {"name": "اسم العميل", "area": "المنطقة", "service": "الخدمة"}
                _PENDING_SESSIONS[session_key] = pending
                return f"تمام. ابعت {labels[missing[0]]} لوحده أو أكمل البيانات بالشكل: الاسم: ...، المنطقة: ...، الخدمة: ..."
            _PENDING_SESSIONS.pop(session_key, None)
            return add_client(fields["name"], fields["area"], fields["service"])

        if pending.get("type") == "reminder":
            reminder_text = str(pending.get("text", "")).strip()
            _PENDING_SESSIONS.pop(session_key, None)
            return remind_me(reminder_text, text)

        _PENDING_SESSIONS.pop(session_key, None)
        return brain_text("unknown", "وصلتني رسالتك. وضحلي محتاج مساعدة إزاي؟")

    def _personal_response(self, text: str, session_key: str) -> str:
        if re.search(r"(?:^remember\b|^تذكر\b|^احفظ\b|تذكر أن)", text, re.I):
            fact = re.sub(r"(?:^remember\b|^تذكر\b|^احفظ\b|تذكر أن)\s*[:،,\-]?\s*", "", text, flags=re.I)
            return tool_remember(fact)

        if re.search(r"(search memory|what do you remember|ابحث في الذاكرة|ماذا تتذكر|فكر في)", text, re.I):
            query = re.sub(r"(search memory|what do you remember|ابحث في الذاكرة|ماذا تتذكر|فكر في)", "", text, flags=re.I).strip(" :؟?-")
            return tool_search_memory(query)

        if re.search(r"(لخص|تلخيص|اختصر|summari[sz]e)", text, re.I):
            content = re.sub(r"^(?:please\s+)?(?:summari[sz]e|لخص|تلخيص|اختصر)\s*[:：-]?\s*", "", text, flags=re.I).strip()
            if not content or content == text:
                return "ابعت النص بعد كلمة «لخص» وأنا ألخصهولك."
            sentences = re.split(r"(?<=[.!؟?])\s+|\n+", content)
            summary = " ".join(part.strip() for part in sentences if part.strip())
            return f"الملخص:\n{summary[:697].rsplit(' ', 1)[0] + '...' if len(summary) > 700 else summary}"

        if re.search(r"(نظملي|نظم لي|رتبلي|رتب لي)", text, re.I):
            return brain_text("organize_menu", "أقدر أساعدك في ترتيب مهامك، متابعة شغل النهارده، تسجيل تذكير، أو حساب تكلفة.")
        if re.search(r"(مهام النهارده|شغل النهارده|طلبات النهارده|list today jobs|today's jobs)", text, re.I):
            return list_today_jobs()
        if re.search(r"(?:قائمة|اعرض|عرض|كل|list|show).{0,30}(?:التذكيرات|التذكير|reminders)", text, re.I) or re.search(r"(?:التذكيرات|التذكير|reminders).{0,20}(?:عندي|المسجلة|كلها|list)", text, re.I):
            return list_reminders()
        if re.search(r"(قائمة المهام|اعرض المهام|عرض المهام|كل المهام|list tasks|show tasks|مهامي)", text, re.I):
            return list_tasks()

        if re.search(r"(فكرني|ذكرني|remind me)", text, re.I):
            match = re.search(r"(?:فكرني|ذكرني|remind me)\s*(?:بـ|ب|to)?\s*(.+?)(?:\s+(?:الساعة|at|time|يوم|بكرة|غدا|غداً)\s*[:：]?\s*(.+))?$", text, re.I)
            if not match or not match.group(1).strip():
                return "اكتب محتوى التذكير، مثال: فكرني أراجع الطلب الساعة ٥ مساءً."
            reminder_text = match.group(1).strip()
            due = (match.group(2) or "").strip()
            if due:
                return remind_me(reminder_text, due)
            with _PENDING_LOCK:
                _PENDING_SESSIONS[session_key] = {"type": "reminder", "text": reminder_text}
            return "تمام، هفكّرك بـ" + reminder_text + ". ميعاده إمتى؟"

        if re.search(r"(احسب|حساب السعر|احسبلي|calculate price|التكلفة)", text, re.I):
            items = re.sub(r".*?(?:احسبلي|احسب|حساب السعر|calculate price|التكلفة)\s*", "", text, flags=re.I).strip()
            if not items or items == text:
                return "ابعت البنود وأسعارها، مثال: جهاز ١٢٠٠، كابل ١٥٠. مش هافترض أسعار من عندي."
            return calculate_price(items)

        if re.search(r"(organize task|organize tasks|task|tasks|مهمة|مهام|نظم)", text, re.I):
            return tool_organize_tasks(text)
        if re.search(r"(explain|شرح|فسر|وضح)", text, re.I):
            code = extract_code(text)
            if code and code != text:
                return tool_explain_code(code)
            return "ابعت الكود داخل ```code``` واطلب شرحه."
        if re.search(r"(fix|debug|solve|صحح|اصلح|صلح|إصلاح|افحص الكود)", text, re.I):
            code = extract_code(text)
            if code and code != text:
                return tool_fix_code(code)
            return "ابعت الكود داخل ```code``` مع رسالة الخطأ وبيئة التشغيل عشان أساعدك."
        if re.search(r"(email|بريد|إيميل|ايميل|mail)", text, re.I):
            return self.check_gmail()
        if re.search(r"(file|files|folder|directory|ملف|ملفات|مجلد)", text, re.I):
            return "ابعت أسماء الملفات والمجلدات وطريقة التنظيم المطلوبة؛ مش هاغير ملفات جهازك من غير طلب واضح."
        return brain_text("assistant_help", "أنا منجز، مساعدك الشخصي. أقدر أنظم الشغل، أسجل العملاء والتذكيرات، أتابع طلبات النهارده، وأحسب التكلفة، وأشرح الأكواد.")

    def _business_response(self, text: str) -> str:
        if re.search(r"(create order|new order|طلب جديد|��ايز اطلب|أريد طلب|نحتاج طلب)", text, re.I):
            return self._start_order("default", text)
        if re.search(r"(كاميرات|dvr|دش|شاشات|أنظمة تحكم|الخدمات|خدمات)", text, re.I):
            return brain_text("services", tool_get_services())
        return brain_text("unknown", f"وصلتني رسالتك «{text}». وضحلي محتاج مساعدة إزاي؟")

    @staticmethod
    def business_welcome() -> str:
        return brain_text("welcome", "أهلاً، أنا منجز مساعد رؤية الخير. أقدر أساعدك في خدمات الكاميرات وصيانة DVR وأنظمة التحكم والدش والشاشات.")

    @staticmethod
    def check_gmail() -> str:
        return "أنا منجز. ابعت نص الرسالة أو بياناتها، وهساعدك تفهمها وتصيغ مسودة للمراجعة. مش بفتح البريد أو ببعت رسائل تلقائياً."

    @staticmethod
    def draft_email(email_id: str, reply_text: str) -> dict[str, str]:
        """Return a local draft record; deliberately has no send-email capability."""
        return {"email_id": email_id, "draft": reply_text, "status": "awaiting_owner_review", "sent": "false"}


def route_message(text: str, update: Any = None) -> str:
    """Backward-compatible Telegram adapter; all replies come from the agent."""
    chat = getattr(update, "effective_chat", None)
    user = getattr(update, "effective_user", None)
    session_id = getattr(chat, "id", None) or getattr(user, "id", None)
    return MongezAgent().respond(text, session_id=session_id, is_owner=is_owner(update))


async def handle_start(update: Any, context: Any) -> None:
    message = getattr(update, "effective_message", None)
    if message:
        await message.reply_text(brain_text("welcome", "أهلاً، أنا منجز. قولّي محتاج إيه؟"))
