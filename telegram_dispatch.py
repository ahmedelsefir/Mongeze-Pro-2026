"""Run one bounded Mongez response and deliver it to the configured Telegram chat."""

from __future__ import annotations

import asyncio
import os
import sys

from telegram import Bot

from agent import MongezAgent

_MAX_PROMPT_CHARS = 1000
_MAX_TELEGRAM_MESSAGE_UTF16_UNITS = 3500


def _bound_telegram_message(text: str) -> str:
    encoded = text.encode("utf-16-le")[:_MAX_TELEGRAM_MESSAGE_UTF16_UNITS * 2]
    return encoded.decode("utf-16-le", errors="ignore")


async def dispatch_prompt(prompt: str) -> None:
    """Generate and send one public-context response without starting polling."""
    token = (
        os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        or os.getenv("TELEGRAM_TOKEN", "").strip()
    )
    chat_id = (
        os.getenv("TELEGRAM_CHAT_ID", "").strip()
        or os.getenv("OWNER_TELEGRAM_IDS", "").split(",", 1)[0].strip()
    )
    if not token or not chat_id:
        raise RuntimeError("Telegram bot credentials are not configured.")

    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise ValueError("A non-empty prompt is required.")
    if len(clean_prompt) > _MAX_PROMPT_CHARS:
        raise ValueError(f"Prompt exceeds the {_MAX_PROMPT_CHARS}-character limit.")

    response = MongezAgent().respond(
        clean_prompt,
        session_id=os.getenv("GITHUB_RUN_ID", "telegram-dispatch"),
        is_owner=False,
    )
    message = _bound_telegram_message(response.strip())
    if not message:
        raise RuntimeError("Mongez returned an empty response.")

    async with Bot(token=token) as telegram_bot:
        await telegram_bot.send_message(chat_id=chat_id, text=message)


def main() -> int:
    """Dispatch one workflow-provided prompt and never print credential values."""
    try:
        asyncio.run(dispatch_prompt(os.getenv("DISPATCH_PROMPT", "")))
    except Exception as error:
        print(
            f"Mongez Telegram dispatch failed ({type(error).__name__}); check the workflow configuration.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
