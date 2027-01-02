import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import tools


class EndpointHealthTests(unittest.TestCase):
    def test_healthy_endpoint_returns_status_and_elapsed_time(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def getcode(self):
                return 200

        class Opener:
            def open(self, request, timeout):
                self.request = request
                self.timeout = timeout
                return Response()

        opener = Opener()
        with (
            patch("tools._validate_web_url", return_value="https://example.com/health"),
            patch("tools.build_opener", return_value=opener),
        ):
            result = tools.check_endpoint_health("https://example.com/health", timeout=10.0)

        self.assertIn("status_code=200", result)
        self.assertIn("elapsed_ms=", result)
        self.assertIn("label=ok", result)
        self.assertEqual(opener.request.get_method(), "GET")
        self.assertEqual(opener.timeout, tools._WEB_TIMEOUT_SECONDS)

    def test_timeout_and_http_error_return_concise_error_results(self):
        with (
            patch("tools._validate_web_url", return_value="https://example.com/health"),
            patch("tools.build_opener") as build_opener,
        ):
            build_opener.return_value.open.side_effect = TimeoutError()
            timeout_result = tools.check_endpoint_health("https://example.com/health")

            build_opener.return_value.open.side_effect = HTTPError(
                "https://example.com/health", 503, "unavailable", {}, None
            )
            http_error_result = tools.check_endpoint_health("https://example.com/health")

        self.assertIn("status_code=none", timeout_result)
        self.assertIn("label=error", timeout_result)
        self.assertIn("status_code=503", http_error_result)
        self.assertIn("label=error", http_error_result)
        self.assertNotIn("unavailable", http_error_result)

    def test_private_and_invalid_urls_are_rejected_without_a_request(self):
        with (
            patch("tools.socket.getaddrinfo", return_value=[(None, None, None, None, ("127.0.0.1", 80))]),
            patch("tools.build_opener") as build_opener,
        ):
            private_result = tools.check_endpoint_health("http://private.test/health")
            invalid_result = tools.check_endpoint_health("file:///etc/passwd")

        self.assertIn("label=error", private_result)
        self.assertIn("label=error", invalid_result)
        build_opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
