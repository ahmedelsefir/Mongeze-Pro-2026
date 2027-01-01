import asyncio
import os
import unittest
from unittest.mock import patch

import tools
from fr_kit import FleetRegistry


class FleetRegistryTests(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=True)
    @patch("fr_kit.urllib.request.urlopen")
    def test_missing_configuration_is_a_safe_noop(self, urlopen):
        registry = FleetRegistry.from_env()

        registry.check_in()
        registry.log_action("telegram.message.sent", "Telegram response sent")

        urlopen.assert_not_called()

    def test_reports_only_after_success_and_when_result_matches(self):
        registry = FleetRegistry()

        with patch.object(registry, "log_action") as report:
            @registry.reports("task.created", summary="Task created", when=bool)
            def create_task(created):
                if created == "error":
                    raise RuntimeError("failed")
                return created

            self.assertTrue(create_task(True))
            self.assertFalse(create_task(False))
            with self.assertRaises(RuntimeError):
                create_task("error")

            report.assert_called_once_with("task.created", "Task created")

    def test_async_reports_after_successful_await(self):
        registry = FleetRegistry()
        with patch.object(registry, "log_action") as report:
            @registry.reports("telegram.sent", summary="Telegram response sent")
            async def send():
                return "sent"

            self.assertEqual(asyncio.run(send()), "sent")

        report.assert_called_once_with("telegram.sent", "Telegram response sent")

    def test_search_returns_source_url_and_summary(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit):
                return (
                    b'<a class="result__a" href="https://example.com/page">A result</a>'
                    b'<div class="result__snippet">A short summary</div>'
                )

        class Opener:
            def open(self, _request, timeout):
                self.timeout = timeout
                return Response()

        opener = Opener()
        with patch("tools.build_opener", return_value=opener):
            result = tools.tool_web_search("public information")

        self.assertIn("Source: https://example.com/page", result)
        self.assertIn("Summary: A short summary", result)
        self.assertEqual(opener.timeout, tools._WEB_TIMEOUT_SECONDS)

    def test_fetch_strips_active_markup_and_caps_extracted_text(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, limit):
                return ("<title>Page</title><script>secret</script><p>" + ("x" * (limit + 10)) + "</p>").encode()

            def geturl(self):
                return "https://example.com/page"

        class Opener:
            def open(self, _request, timeout):
                self.timeout = timeout
                return Response()

        opener = Opener()
        with (
            patch("tools._validate_web_url", return_value="https://example.com/page"),
            patch("tools.build_opener", return_value=opener),
        ):
            result = tools.tool_fetch_page("https://example.com/page")

        self.assertIn("Source: https://example.com/page", result)
        self.assertIn("Summary: ", result)
        self.assertNotIn("secret", result)
        self.assertLessEqual(result.count("x"), tools._WEB_TEXT_CHARS)
        self.assertEqual(opener.timeout, tools._WEB_TIMEOUT_SECONDS)

    def test_fetch_rejects_local_addresses(self):
        with patch("tools.socket.getaddrinfo", return_value=[(None, None, None, None, ("127.0.0.1", 80))]):
            result = tools.tool_fetch_page("http://example.test/")

        self.assertIn("تعذر جلب الصفحة بأمان", result)


if __name__ == "__main__":
    unittest.main()
