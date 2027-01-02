import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tools


class DiagnoseRepoHealthTests(unittest.TestCase):
    def test_reports_workflow_triggers_and_test_file_count(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            workflow = root / ".github" / "workflows" / "mongez-pulse.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "name: Mongez Pulse\n"
                "on:\n"
                "  workflow_dispatch:\n"
                "  push:\n"
                "    branches: [master]\n"
                "jobs:\n"
                "  pulse:\n",
                encoding="utf-8",
            )
            tests = root / "tests"
            tests.mkdir()
            (tests / "test_one.py").touch()
            (tests / "test_two.py").touch()
            (tests / "helper.py").touch()
            (tests / "test_subdirectory").mkdir()

            with patch.object(tools, "BASE_DIR", root):
                result = json.loads(tools.diagnose_repo_health())

        self.assertEqual(
            result["workflow"],
            {
                "present": True,
                "triggers": ["workflow_dispatch", "push"],
                "metadata_truncated": False,
            },
        )
        self.assertEqual(
            result["tests"],
            {"directory_present": True, "test_file_count": 2, "count_capped": False},
        )

    def test_reports_missing_metadata_without_external_calls(self):
        with tempfile.TemporaryDirectory() as temp_dir, \
                patch.object(tools, "BASE_DIR", Path(temp_dir)), \
                patch.object(tools, "urlopen") as urlopen, \
                patch.object(tools, "build_opener") as build_opener:
            result = json.loads(tools.diagnose_repo_health())

        self.assertEqual(
            result,
            {
                "workflow": {"present": False, "triggers": [], "metadata_truncated": False},
                "tests": {"directory_present": False, "test_file_count": 0, "count_capped": False},
            },
        )
        urlopen.assert_not_called()
        build_opener.assert_not_called()

    def test_caps_test_file_count(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tests = Path(temp_dir) / "tests"
            tests.mkdir()
            for index in range(3):
                (tests / f"test_{index}.py").touch()

            with (
                patch.object(tools, "BASE_DIR", Path(temp_dir)),
                patch.object(tools, "_MAX_DIAGNOSTIC_TEST_FILES", 2),
            ):
                result = json.loads(tools.diagnose_repo_health())

        self.assertEqual(result["tests"]["test_file_count"], 2)
        self.assertTrue(result["tests"]["count_capped"])

    def test_caps_total_directory_entries_scanned(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            tests = Path(temp_dir) / "tests"
            tests.mkdir()
            for index in range(5):
                (tests / f"helper_{index}.py").touch()

            with (
                patch.object(tools, "BASE_DIR", Path(temp_dir)),
                patch.object(tools, "_MAX_DIAGNOSTIC_TEST_ENTRIES", 2),
            ):
                result = json.loads(tools.diagnose_repo_health())

        self.assertEqual(result["tests"]["test_file_count"], 0)
        self.assertTrue(result["tests"]["count_capped"])


if __name__ == "__main__":
    unittest.main()
