import asyncio
import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import telegram_dispatch


class TelegramDispatchTests(unittest.TestCase):
    def test_dispatch_and_workflow_do_not_reference_legacy_provider_settings(self):
        repository_root = Path(__file__).resolve().parents[1]
        implementation = (repository_root / "telegram_dispatch.py").read_text()
        workflow = (
            repository_root / ".github/workflows/telegram-dispatch.yml"
        ).read_text()

        for name in (
            "OPENROUTER_API_KEY",
            "LLM_API_KEY",
            "LLM_BASE_URL",
            "LLM_MODEL",
            "LLM_PROVIDER",
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_CHAT_ID",
        ):
            with self.subTest(name=name):
                self.assertNotIn(name, implementation)
                self.assertNotIn(name, workflow)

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
                    "TELEGRAM_TOKEN": "test-token",
                    "OWNER_TELEGRAM_IDS": "12345",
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
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("telegram_dispatch.Bot") as bot,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            with self.assertRaisesRegex(RuntimeError, "credentials"):
                asyncio.run(telegram_dispatch.dispatch_prompt("hello"))
            bot.assert_not_called()

        with (
            patch.dict(
                os.environ,
                {
                    "TELEGRAM_TOKEN": "token",
                    "OWNER_TELEGRAM_IDS": "123",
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

    def test_logs_only_missing_configuration_variable_names(self):
        configured_values = {
            "TELEGRAM_TOKEN": "private-telegram-token",
            "OWNER_TELEGRAM_IDS": "private-chat-id",
            "GEMINI_API_KEY": "private-gemini-key",
        }
        missing_cases = (
            ("TELEGRAM_TOKEN",),
            ("OWNER_TELEGRAM_IDS",),
            ("GEMINI_API_KEY",),
            ("TELEGRAM_TOKEN", "OWNER_TELEGRAM_IDS", "GEMINI_API_KEY"),
        )

        for missing in missing_cases:
            with self.subTest(missing=missing):
                environment = {
                    name: value
                    for name, value in configured_values.items()
                    if name not in missing
                }
                with (
                    patch.dict(os.environ, environment, clear=True),
                    patch("telegram_dispatch.Bot") as bot,
                    contextlib.redirect_stderr(io.StringIO()) as stderr,
                ):
                    with self.assertRaisesRegex(RuntimeError, "credentials"):
                        asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

                self.assertEqual(stderr.getvalue(), "".join(f"{name}\n" for name in missing))
                for value in configured_values.values():
                    self.assertNotIn(value, stderr.getvalue())
                bot.assert_not_called()

    def test_main_does_not_add_a_generic_message_for_missing_configuration(self):
        with (
            patch.dict(
                os.environ,
                {"DISPATCH_PROMPT": "hello", "TELEGRAM_TOKEN": "private-token"},
                clear=True,
            ),
            patch("telegram_dispatch.Bot") as bot,
            contextlib.redirect_stderr(io.StringIO()) as stderr,
        ):
            result = telegram_dispatch.main()

        self.assertEqual(result, 1)
        self.assertEqual(stderr.getvalue(), "OWNER_TELEGRAM_IDS\nGEMINI_API_KEY\n")
        self.assertNotIn("private-token", stderr.getvalue())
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
                    "TELEGRAM_TOKEN": "token",
                    "OWNER_TELEGRAM_IDS": "123",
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

    def test_dispatch_ignores_non_gemini_settings_and_requires_gemini_key(self):
        settings_seen_by_agent = {}
        environment = {
            "TELEGRAM_TOKEN": "token",
            "OWNER_TELEGRAM_IDS": "123",
            "GEMINI_API_KEY": "gemini-key",
            "LLM_PROVIDER": "openrouter",
            "LLM_API_KEY": "legacy-router-key",
            "OPENROUTER_API_KEY": "router-key",
            "LLM_BASE_URL": "https://example.invalid/v1",
            "LLM_MODEL": "remote-model",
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

            self.assertEqual(os.environ, environment)

        self.assertEqual(settings_seen_by_agent["GEMINI_API_KEY"], "gemini-key")
        for name in (
            "LLM_PROVIDER",
            "LLM_API_KEY",
            "OPENROUTER_API_KEY",
            "LLM_BASE_URL",
            "LLM_MODEL",
        ):
            self.assertNotIn(name, settings_seen_by_agent)

        environment.pop("GEMINI_API_KEY")
        with (
            patch.dict(os.environ, environment, clear=True),
            patch("telegram_dispatch.Bot") as bot,
            patch("telegram_dispatch.MongezAgent") as agent,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY"):
                asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

        bot.assert_not_called()
        agent.assert_not_called()

    def test_requires_gemini_api_key(self):
        with (
            patch.dict(
                os.environ,
                {"TELEGRAM_TOKEN": "token", "OWNER_TELEGRAM_IDS": "123"},
                clear=True,
            ),
            patch("telegram_dispatch.Bot") as bot,
            patch("telegram_dispatch.MongezAgent") as agent,
            contextlib.redirect_stderr(io.StringIO()) as stderr,
        ):
            with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY"):
                asyncio.run(telegram_dispatch.dispatch_prompt("hello"))

        self.assertEqual(stderr.getvalue(), "GEMINI_API_KEY\n")
        bot.assert_not_called()
        agent.assert_not_called()

    def test_main_does_not_print_exception_or_secret_values(self):
        with (
            patch.dict(
                os.environ,
                {"DISPATCH_PROMPT": "hello", "TELEGRAM_TOKEN": "top-secret-token"},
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
