import base64
import json
import os
import unittest
from unittest.mock import patch

import llm_brain
import tools


class RepositoryReadToolsTests(unittest.TestCase):
    @patch.dict(os.environ, {"GITHUB_TOKEN": "read-token"}, clear=True)
    @patch("tools.urlopen")
    def test_api_request_uses_bearer_token_and_get_only(self, urlopen):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b"[]"

        urlopen.return_value = Response()

        self.assertEqual(tools._github_api_get("contents/src"), b"[]")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.github.com/repos/ahmedelsefir/Mongeze-Pro-2026/contents/src")
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.get_header("Authorization"), "Bearer read-token")

    @patch("tools._github_api_get", return_value=json.dumps([
        {"type": "file", "path": "src/app.py"},
        {"type": "dir", "path": "src/lib"},
    ]).encode())
    def test_lists_files_and_directories_at_requested_path(self, api_get):
        result = tools.list_repo_files("src")

        self.assertIn("ملف: src/app.py", result)
        self.assertIn("مجلد: src/lib", result)
        self.assertEqual(api_get.call_args.args[0], "contents/src")

    @patch("tools._github_api_get")
    def test_reads_and_truncates_long_file_content(self, api_get):
        content = "x" * (tools._MAX_REPO_OUTPUT_CHARS + 100)
        api_get.return_value = json.dumps({
            "type": "file",
            "encoding": "base64",
            "content": base64.b64encode(content.encode()).decode(),
        }).encode()

        result = tools.read_repo_file("src/app.py")

        self.assertEqual(result.count("x"), tools._MAX_REPO_OUTPUT_CHARS)
        self.assertIn("تم اختصار الملف", result)

    @patch("tools._github_api_get")
    def test_reads_large_file_with_bounded_raw_response(self, api_get):
        api_get.side_effect = [
            json.dumps({"type": "file", "encoding": "none", "sha": "abc123"}).encode(),
            ("💠" * tools._MAX_REPO_OUTPUT_CHARS).encode() + b"\xf0",
        ]

        result = tools.read_repo_file("large.txt")

        self.assertEqual(result.count("💠"), tools._MAX_REPO_OUTPUT_CHARS)
        self.assertIn("تم اختصار الملف", result)
        self.assertEqual(api_get.call_args.kwargs["max_bytes"], tools._MAX_REPO_OUTPUT_CHARS * 4)

    @patch("tools._github_api_get", side_effect=FileNotFoundError("المسار غير موجود."))
    def test_missing_file_error_is_explicit(self, _api_get):
        self.assertIn("المسار غير موجود", tools.read_repo_file("missing.py"))

    @patch("tools._github_api_get", side_effect=PermissionError("تحقق من صلاحية Contents: read."))
    def test_permission_error_is_explicit(self, _api_get):
        self.assertIn("صلاحية Contents: read", tools.list_repo_files())

    def test_repository_tools_are_registered_and_dispatched(self):
        tool_names = {item["function"]["name"] for item in llm_brain._public_tools()}
        self.assertTrue({"list_repo_files", "read_repo_file"}.issubset(tool_names))

        with patch("llm_brain.read_repo_file", return_value="file-content") as read_file:
            result = llm_brain._execute_tool("read_repo_file", {"file_path": "README.md"}, False)

        self.assertEqual(result, "file-content")
        read_file.assert_called_once_with("README.md")


if __name__ == "__main__":
    unittest.main()
