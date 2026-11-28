"""Telegram polling and FastAPI interface for Mongez AI."""

import asyncio
import os

from fastapi import FastAPI
from pydantic import BaseModel, Field
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from agent import MongezAgent, brain_text, handle_email, handle_start, is_owner

app = FastAPI(title="Mongez AI", version="2.0.0")


class ChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=10_000)


@app.get("/")
def read_root() -> dict[str, str]:
    return {"message": "Welcome to Mongez AI"}


@app.post("/chat")
def chat(request: ChatRequest) -> dict[str, str]:
    """Public API; unauthenticated requests are kept in business mode."""
    return {"response": MongezAgent().respond(request.prompt, is_owner=False)}


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keep the welcome message exclusive to the /start command."""
    await handle_start(update, context)


def _reply_for_message(text: str, update: Update) -> str:
    """Apply explicit business routes before asking the local agent."""
    normalized = (text or "").casefold()

    # Route these in the required priority order.
    if "نظملي" in normalized or "نظم" in normalized:
        return brain_text(
            "organize_menu",
            "تمام، ننظم شغلك خطوة خطوة. أقدر أساعدك في متابعة الطلبات، التذكيرات، حساب التكلفة، وترتيب المهام. قولّي نبدأ بإيه؟",
        )
    if any(word in normalized for word in ("سجل", "طلب", "عميل")):
        return "تمام، سجلت الطلب، ابعت اسم العميل والعنوان"
    if any(word in normalized for word in ("خدمات", "خادمات", "/خدمات")):
        return "خدماتنا:\n• كاميرات\n• صيانة DVR\n• أنظمة تحكم\n• دش وشاشات"

    try:
        response = MongezAgent().respond(text, is_owner=is_owner(update))
        # The agent's legacy business fallback is a welcome message. Never expose
        # that fallback for ordinary messages; use a response tied to the input.
        welcome_replies = {
            MongezAgent.business_welcome(),
            brain_text("business_help", ""),
            brain_text("welcome", ""),
        }
        if not response or response.strip() in welcome_replies:
            return brain_text(
                "unknown",
                f'وصلتني رسالتك «{text.strip()}»، وضحلي محتاج مساعدة إزاي؟',
            )
        return response
    except Exception:
        return "مش فاهم، وضحلي أكتر"


async def reply_to_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = getattr(update, "effective_message", None)
    text = getattr(message, "text", None)
    if message and text:
        answer = await asyncio.to_thread(_reply_for_message, text, update)
        await message.reply_text(answer)


def run_telegram_bot() -> None:
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_TOKEN is not configured")
    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("email", handle_email))
    # Include commands in text handling so /خدمات gets the services route.
    application.add_handler(MessageHandler(filters.TEXT, reply_to_message))
    application.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    run_telegram_bot()
