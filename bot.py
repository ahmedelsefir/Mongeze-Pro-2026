"""FastAPI service with Telegram polling managed by the ASGI lifespan."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from agent import MongezAgent, is_owner
from tools import tool_remember

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


class ChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=10_000)
    session_id: str | None = Field(default=None, max_length=256)


def _clean_telegram_reply(text: str) -> str:
    """Remove internal reasoning and raw Markdown markers before sending to Telegram."""
    cleaned = re.sub(
        r"<(thought|thinking)\b[^>]*>.*?</\1\s*>",
        "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    cleaned = re.sub(r"^[ \t]*Plan\s*:[^\r\n]*", "", cleaned, flags=re.IGNORECASE | re.MULTILINE)
    # Telegram is sent without parse_mode, so strip raw Markdown delimiters.
    cleaned = re.sub(r"\*{1,2}|_{1,2}|~~|`{1,3}", "", cleaned)
    cleaned = re.sub(r"^[ \t]{0,3}#{1,6}[ \t]+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return "لم أتمكن من تجهيز رد مناسب."
    return cleaned


def _requested_fact(text: str) -> str | None:
    """Extract explicit remember/save commands so Telegram never relies on model claims."""
    match = re.match(
        r"^\s*(?:remember|save(?:\s+(?:this\s+)?fact)?|احفظ(?:لي)?(?:\s+المعلومة)?|تذكر(?:\s+أن)?|سجل(?:\s+عندك)?)\s*[:：،,-]?\s*(.*?)\s*$",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    return match.group(1).strip() if match else None


def _build_telegram_application(token: str) -> Application:
    application = Application.builder().token(token).build()
    application.add_handler(CommandHandler("start", handle_start))
    application.add_handler(CommandHandler("email", handle_email))
    application.add_handler(CommandHandler("services", handle_services))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply_to_message))
    application.add_error_handler(log_telegram_error)
    return application


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Run polling on FastAPI's event loop and stop it cleanly on shutdown."""
    token = os.getenv("TELEGRAM_TOKEN")
    if not token:
        logger.warning("TELEGRAM_TOKEN is not configured; starting HTTP API without Telegram polling")
        yield
        return

    telegram_application = _build_telegram_application(token)
    updater = telegram_application.updater
    initialized = False
    started = False
    polling = False
    try:
        await telegram_application.initialize()
        initialized = True
        await telegram_application.start()
        started = True
        if updater is None:
            raise RuntimeError("Telegram application has no updater; polling cannot start")
        await updater.start_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)
        polling = True
        logger.info("Telegram polling started with FastAPI")
        yield
    except Exception:
        logger.exception("Telegram polling lifecycle failed")
        raise
    finally:
        if polling and updater is not None:
            try:
                await updater.stop()
            except Exception:
                logger.exception("Failed to stop Telegram polling cleanly")
        if started:
            try:
                await telegram_application.stop()
            except Exception:
                logger.exception("Failed to stop Telegram application cleanly")
        if initialized:
            try:
                await telegram_application.shutdown()
            except Exception:
                logger.exception("Failed to shut down Telegram application cleanly")


app = FastAPI(title="Mongez AI", version="3.0.0", lifespan=lifespan)


@app.get("/")
def read_root() -> dict[str, str]:
    return {"message": "Mongez AI is running"}


@app.post("/chat")
def chat(request: ChatRequest) -> dict[str, str]:
    """HTTP conversations are intentionally treated as non-owner sessions."""
    try:
        session_id = request.session_id or "http:anonymous"
        return {
            "response": MongezAgent().respond(
                request.prompt,
                session_id=session_id,
                is_owner=False,
            )
        }
    except Exception as error:
        logger.exception("Failed to process HTTP chat request")
        raise HTTPException(status_code=500, detail="تعذر معالجة الرسالة حالياً.") from error


async def handle_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    message = update.effective_message
    if message is None:
        return
    chat = update.effective_chat
    user = update.effective_user
    session_id = str(chat.id if chat is not None else user.id if user is not None else "unknown")
    try:
        answer = await asyncio.to_thread(
            MongezAgent().respond,
            "أهلاً",
            session_id=session_id,
            is_owner=is_owner(update),
        )
        await message.reply_text(_clean_telegram_reply(answer))
    except Exception:
        logger.exception("Failed to handle /start for Telegram update %s", update.update_id)
        await message.reply_text("حصلت مشكلة أثناء معالجة رسالتك. راجع سجل الخدمة لمعرفة السبب.")


async def handle_email(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    message = update.effective_message
    if message is None:
        return
    if not is_owner(update):
        await message.reply_text("الأمر ده متاح للمالك بس.")
        return
    try:
        answer = await asyncio.to_thread(
            MongezAgent().respond,
            "افحص البريد",
            session_id=str(update.effective_chat.id if update.effective_chat else update.effective_user.id),
            is_owner=True,
        )
        await message.reply_text(_clean_telegram_reply(answer))
    except Exception:
        logger.exception("Failed to handle /email for Telegram update %s", update.update_id)
        await message.reply_text("حصلت مشكلة أثناء تنفيذ الأمر. راجع سجل الخدمة لمعرفة السبب.")


async def handle_services(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    message = update.effective_message
    if message is None:
        return
    try:
        answer = await asyncio.to_thread(
            MongezAgent().respond,
            "الخدمات",
            session_id=str(update.effective_chat.id if update.effective_chat else update.effective_user.id),
            is_owner=is_owner(update),
        )
        await message.reply_text(_clean_telegram_reply(answer))
    except Exception:
        logger.exception("Failed to handle /services for Telegram update %s", update.update_id)
        await message.reply_text("حصلت مشكلة أثناء عرض الخدمات. راجع سجل الخدمة لمعرفة السبب.")


async def reply_to_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    message = update.effective_message
    if message is None or not message.text:
        return
    chat = update.effective_chat
    user = update.effective_user
    session_id = str(chat.id if chat is not None else user.id if user is not None else "unknown")
    try:
        if is_owner(update):
            fact = _requested_fact(message.text)
            if fact is not None:
                if not fact:
                    await message.reply_text("اكتب المعلومة بعد أمر الحفظ؛ لم يتم إدراج أي شيء.")
                    return
                answer = await asyncio.to_thread(tool_remember, fact)
                await message.reply_text(_clean_telegram_reply(answer))
                return
        answer = await asyncio.to_thread(
            MongezAgent().respond,
            message.text,
            session_id=session_id,
            is_owner=is_owner(update),
        )
        await message.reply_text(_clean_telegram_reply(answer))
    except Exception as error:
        logger.exception(
            "Failed to process Telegram message (update_id=%s, session=%s)",
            update.update_id,
            session_id,
        )
        detail = _clean_telegram_reply(f"تعذر تنفيذ الطلب. السبب: {type(error).__name__}: {error}")
        await message.reply_text(detail)


async def log_telegram_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log exceptions escaping handlers, including their original traceback."""
    logger.error(
        "Unhandled Telegram update error (update=%r): %s",
        update,
        context.error,
        exc_info=(type(context.error), context.error, context.error.__traceback__)
        if context.error
        else None,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("bot:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=False)
