import asyncio
import contextlib
import io
import os
import unittest
from unittest.mock import patch

import telegram_dispatch


class TelegramDispatchTests(unittest.TestCase):
    def test_dispatches_one_response_without_polling(self):
        sent_messages = []
        created_bots = []

        class FakeBot:
            def __init__(self, token):
                created_bots.append(token)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def send_message(self, *, chat_id, text):
                sent_messages.append((chat_id, text))

        with (
            patch.dict(
                os.environ,
                {
                    "TELEGRAM_BOT_TOKEN": "test-token",
                    "TELEGRAM_CHAT_ID": "12345",
                    "GITHUB_RUN_ID": "run-123",
                    "GEMINI_API_KEY": "gemini-key",
                },
                clear=True,
            ),
            patch("telegram_dispatch.Bot", FakeBot),
            patch("telegram_dispatch.MongezAgent") as agent,
        ):
            agent.return_value.respond.return_value = "  Mongez response  "
            asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

        agent.return_value.respond.assert_called_once_with(
            "hello",
            session_id="run-123",
            is_owner=False,
        )
        self.assertEqual(created_bots, ["test-token"])
        self.assertEqual(sent_messages, [("12345", "Mongez response")])

    def test_rejects_missing_secrets_and_out_of_bounds_prompt(self):
        with patch.dict(os.environ, {}, clear=True), patch("telegram_dispatch.Bot") as bot:
            with self.assertRaisesRegex(RuntimeError, "credentials"):
                asyncio.run(telegram_dispatch.dispatch_prompt("hello"))
            bot.assert_not_called()

        with (
            patch.dict(
                os.environ,
                {
                    "TELEGRAM_BOT_TOKEN": "token",
                    "TELEGRAM_CHAT_ID": "123",
                    "GEMINI_API_KEY": "gemini-key",
                },
                clear=True,
            ),
            patch("telegram_dispatch.Bot") as bot,
        ):
            with self.assertRaisesRegex(ValueError, "character limit"):
                asyncio.run(
                    telegram_dispatch.dispatch_prompt("x" * (telegram_dispatch._MAX_PROMPT_CHARS + 1))
                )
            bot.assert_not_called()

    def test_accepts_legacy_telegram_token_and_owner_chat_id(self):
        sent_messages = []

        class FakeBot:
            def __init__(self, token):
                self.token = token

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def send_message(self, *, chat_id, text):
                sent_messages.append((self.token, chat_id, text))

        with (
            patch.dict(
                os.environ,
                {
                    "TELEGRAM_TOKEN": "legacy-token",
                    "OWNER_TELEGRAM_IDS": "12345,67890",
                    "GEMINI_API_KEY": "gemini-key",
                },
                clear=True,
            ),
            patch("telegram_dispatch.Bot", FakeBot),
            patch("telegram_dispatch.MongezAgent") as agent,
        ):
            agent.return_value.respond.return_value = "Legacy response"
            asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

        self.assertEqual(sent_messages, [("legacy-token", "12345", "Legacy response")])

    def test_caps_response_to_telegram_message_limit(self):
        sent_messages = []

        class FakeBot:
            def __init__(self, token):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def send_message(self, *, chat_id, text):
                sent_messages.append((chat_id, text))

        with (
            patch.dict(
                os.environ,
                {
                    "TELEGRAM_BOT_TOKEN": "token",
                    "TELEGRAM_CHAT_ID": "123",
                    "GEMINI_API_KEY": "gemini-key",
                },
                clear=True,
            ),
            patch("telegram_dispatch.Bot", FakeBot),
            patch("telegram_dispatch.MongezAgent") as agent,
        ):
            agent.return_value.respond.return_value = "😀" * 2000
            asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

        self.assertEqual(
            len(sent_messages[0][1].encode("utf-16-le")) // 2,
            telegram_dispatch._MAX_TELEGRAM_MESSAGE_UTF16_UNITS,
        )

    def test_dispatch_forces_gemini_and_restores_other_provider_settings(self):
        settings_seen_by_agent = {}
        environment = {
            "TELEGRAM_BOT_TOKEN": "token",
            "TELEGRAM_CHAT_ID": "123",
            "GEMINI_API_KEY": "gemini-key",
            "LLM_PROVIDER": "openrouter",
            "LLM_API_KEY": "legacy-router-key",
            "OPENROUTER_API_KEY": "router-key",
            "GROQ_API_KEY": "groq-key",
        }

        class FakeBot:
            def __init__(self, token):
                self.token = token

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def send_message(self, **_kwargs):
                pass

        def respond(*_args, **_kwargs):
            settings_seen_by_agent.update(os.environ)
            return "Gemini response"

        with (
            patch.dict(os.environ, environment, clear=True),
            patch("telegram_dispatch.Bot", FakeBot),
            patch("telegram_dispatch.MongezAgent") as agent,
        ):
            agent.return_value.respond.side_effect = respond
            asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

            self.assertEqual(os.environ["LLM_PROVIDER"], "openrouter")
            self.assertEqual(os.environ["OPENROUTER_API_KEY"], "router-key")

        self.assertEqual(settings_seen_by_agent["LLM_PROVIDER"], "gemini")
        self.assertEqual(settings_seen_by_agent["GEMINI_API_KEY"], "gemini-key")
        self.assertNotIn("LLM_API_KEY", settings_seen_by_agent)
        self.assertNotIn("OPENROUTER_API_KEY", settings_seen_by_agent)
        self.assertNotIn("GROQ_API_KEY", settings_seen_by_agent)

    def test_requires_gemini_api_key(self):
        with (
            patch.dict(
                os.environ,
                {"TELEGRAM_BOT_TOKEN": "token", "TELEGRAM_CHAT_ID": "123"},
                clear=True,
            ),
            patch("telegram_dispatch.Bot") as bot,
            patch("telegram_dispatch.MongezAgent") as agent,
        ):
            with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY"):
                asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

        bot.assert_not_called()
        agent.assert_not_called()

    def test_main_does_not_print_exception_or_secret_values(self):
        with (
            patch.dict(
                os.environ,
                {"DISPATCH_PROMPT": "hello", "TELEGRAM_BOT_TOKEN": "top-secret-token"},
                clear=True,
            ),
            patch("telegram_dispatch.dispatch_prompt", side_effect=RuntimeError("top-secret-token")),
            contextlib.redirect_stderr(io.StringIO()) as stderr,
        ):
            result = telegram_dispatch.main()

        self.assertEqual(result, 1)
        self.assertNotIn("top-secret-token", stderr.getvalue())
        self.assertNotIn("RuntimeError: top-secret-token", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
