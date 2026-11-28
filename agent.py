"""Mongez's central, deterministic personal/business assistant logic.

Telegram is only an interface: this module routes every message through the
agent and its local JSON brain. No paid model or external AI service is needed.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from tools import (
    add_client,
    calculate_price,
    list_today_jobs,
    remind_me,
    tool_create_order,
    tool_explain_code,
    tool_fix_code,
    tool_get_services,
    tool_organize_tasks,
    tool_remember,
    tool_search_memory,
)

BASE_DIR = Path(__file__).resolve().parent
BRAIN_PATH = BASE_DIR / "mongez_brain.json"


def load_brain() -> dict[str, Any]:
    """Load local assistant configuration; keep the agent usable without it."""
    try:
        with BRAIN_PATH.open("r", encoding="utf-8") as file:
            brain = json.load(file)
        return brain if isinstance(brain, dict) else {}
    except (OSError, json.JSONDecodeError):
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
    """Check Telegram numeric IDs, with legacy usernames as compatibility fallback."""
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


class MongezAgent:
    """Single entry point for personal workflows and non-owner business replies."""

    def think(self, prompt: str) -> str:
        """Compatibility API for existing callers; treats input as non-owner."""
        return self.respond(prompt, is_owner=False)

    def respond(self, prompt: str, *, is_owner: bool) -> str:
        text = (prompt or "").strip()
        if not text:
            return brain_text("empty", "أرسل طلبك أو سؤالك حتى أساعدك.")

        # Client registration and services are useful to the owner and customers.
        if re.search(r"(سجل\s*طلب|سجّل\s*طلب|تسجيل\s*طلب|create order|new order)", text, re.I):
            fields = _client_fields(text)
            if fields:
                return add_client(*fields)
            return brain_text(
                "client_prompt",
                "ابعت البيانات بالشكل ده: الاسم: ...، المنطقة: ...، الخدمة: ...",
            )
        if re.search(r"(خدمات|الخدمات|services|كاميرات|dvr|دش|شاشات|أنظمة تحكم)", text, re.I):
            return brain_text("services", tool_get_services())

        return self._personal_response(text) if is_owner else self._business_response(text)

    def _personal_response(self, text: str) -> str:
        lowered = text.casefold()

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
            if len(summary) > 700:
                summary = summary[:697].rsplit(" ", 1)[0] + "..."
            return f"الملخص:\n{summary}"

        if re.search(r"(نظملي|نظم لي|رتبلي|رتب لي)", text, re.I):
            return brain_text("organize_menu", "أقدر أساعدك في ترتيب مهامك، متابعة شغل النهارده، تسجيل تذكير، أو حساب تكلفة. تختار إيه؟")

        if re.search(r"(مهام النهارده|شغل النهارده|طلبات النهارده|list today jobs|today's jobs)", text, re.I):
            return list_today_jobs()

        if re.search(r"(فكرني|ذكرني|remind me)", text, re.I):
            match = re.search(r"(?:فكرني|ذكرني|remind me)\s*(?:بـ|ب|to)?\s*(.+?)(?:\s+(?:الساعة|at|time)\s*[:：]?\s*(.+))?$", text, re.I)
            if not match or not match.group(1).strip():
                return "اكتب التذكير وميعاده، مثال: فكرني أراجع الطلب الساعة ٥ مساءً."
            return remind_me(match.group(1).strip(), (match.group(2) or "بدون ميعاد محدد").strip())

        if re.search(r"(احسب|حساب السعر|احسبلي|calculate price)", text, re.I):
            items = re.sub(r".*?(?:احسبلي|احسب|حساب السعر|calculate price)\s*", "", text, flags=re.I).strip()
            if not items or items == text:
                return "ابعت البنود وأسعارها، مثال: جهاز 1200، كابل 150. مش هافترض أسعار من عندي."
            return calculate_price(items)

        if re.search(r"(organize task|organize tasks|task|tasks|مهمة|مهام|نظم)", lowered):
            return tool_organize_tasks(text)
        if re.search(r"(explain|شرح|فسر|وضح)", lowered):
            code = extract_code(text)
            if code and code != text:
                return tool_explain_code(code)
            return "ابعت الكود داخل ```code``` واطلب شرحه."
        if re.search(r"(fix|debug|solve|صحح|اصلح|صلح|إصلاح)", lowered):
            code = extract_code(text)
            if code and code != text:
                return tool_fix_code(code)
            return "ابعت الكود داخل ```code``` مع رسالة الخطأ وبيئة التشغيل عشان أساعدك."
        if re.search(r"(email|بريد|إيميل|ايميل|mail)", lowered):
            return self.check_gmail()
        if re.search(r"(file|files|folder|directory|ملف|ملفات|مجلد)", lowered):
            return "ابعت أسماء الملفات والمجلدات وطريقة التنظيم المطلوبة؛ مش هاغير ملفات جهازك من غير طلب واضح."
        return brain_text(
            "assistant_help",
            "أنا منجز، مساعدك الشخصي. أقدر أنظم الشغل، أسجل العملاء والتذكيرات، أتابع طلبات النهارده، وأحسب الأسعار اللي تبعتهالي. قولّي محتاج إيه؟",
        )

    def _business_response(self, text: str) -> str:
        if re.search(r"(create order|new order|طلب جديد|عايز اطلب|أريد طلب|نحتاج طلب)", text, re.I):
            name_match = re.search(r"(?:name|الاسم)\s*[:=]\s*([^،,\n]+)", text, re.I)
            place_match = re.search(r"(?:place|location|المكان|المنطقة)\s*[:=]\s*([^،,\n]+)", text, re.I)
            service_match = re.search(r"(?:service|الخدمة)\s*[:=]\s*([^،,\n]+)", text, re.I)
            if name_match and place_match and service_match:
                return add_client(name_match.group(1), place_match.group(1), service_match.group(1))
            return brain_text("client_prompt", "ابعت البيانات بالشكل ده: الاسم: ...، المنطقة: ...، الخدمة: ...")
        return brain_text("business_help", self.business_welcome())

    @staticmethod
    def business_welcome() -> str:
        return brain_text(
            "welcome",
            "أهلاً، أنا منجز مساعد رؤية الخير. أقدر أساعدك في الكاميرات وصيانة DVR وأنظمة التحكم والدش والشاشات. ابعت سؤالك أو اكتب «خدمات».",
        )

    @staticmethod
    def check_gmail() -> str:
        return "أنا منجز. ابعت نص الرسالة أو بياناتها، وهساعدك تفهمها وتصيغ مسودة للمراجعة. مش بفتح البريد أو ببعت أو بحذف رسائل."

    @staticmethod
    def draft_email(email_id: str, reply_text: str) -> dict[str, str]:
        """Return a local draft record; deliberately has no send-email capability."""
        return {"email_id": email_id, "draft": reply_text, "status": "awaiting_owner_review", "sent": "false"}


def route_message(text: str, update: Any = None) -> str:
    """Backward-compatible Telegram adapter; all replies come from the agent."""
    return MongezAgent().respond(text, is_owner=is_owner(update))


async def handle_start(update: Any, context: Any) -> None:
    message = getattr(update, "effective_message", None)
    if message:
        await message.reply_text(brain_text("welcome", "أهلاً، أنا منجز. قولّي محتاج إيه؟"))


async def handle_email(update: Any, context: Any) -> None:
    message = getattr(update, "effective_message", None)
    if message is None:
        return
    if not is_owner(update):
        await message.reply_text("الأمر ده متاح للمالك بس.")
        return
    await message.reply_text(MongezAgent().check_gmail())


async def handle_message(update: Any, context: Any) -> None:
    message = getattr(update, "effective_message", None)
    if message is None or not getattr(message, "text", None):
        return
    import asyncio

    answer = await asyncio.to_thread(route_message, message.text, update)
    await message.reply_text(answer)


def run_agent() -> None:
    """Start the Telegram polling interface (legacy entry point)."""
    from telegram.ext import Application, CommandHandler, MessageHandler, filters

    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_TOKEN is not configured")
    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", handle_start))
    application.add_handler(CommandHandler("email", handle_email))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    application.run_polling()


if __name__ == "__main__":
    run_agent()
