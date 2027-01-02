import json
import unittest
from unittest.mock import patch

import tools


class DiagnoseTracebackPlanTests(unittest.TestCase):
    def test_returns_structured_hypothesis_verification_and_scoped_prompt(self):
        result = json.loads(
            tools.diagnose_traceback_plan(
                'Traceback: KeyError: "account_id"',
                "src/accounts.py",
            )
        )

        self.assertIn("root_cause_hypothesis", result)
        self.assertIn("mapping key", result["root_cause_hypothesis"])
        self.assertIn("focused test", result["verification_step"])
        self.assertIn("smallest evidence-based fix", result["copilot_fix_prompt"])
        self.assertIn("Do not access the network or execute commands", result["copilot_fix_prompt"])
        self.assertEqual(result["file_hint"], "src/accounts.py")
        self.assertIn("KeyError", result["error_snippet"])

    def test_bounds_and_normalizes_inputs_and_output_without_side_effects(self):
        snippet = "TypeError: " + "x" * (tools._MAX_TRACEBACK_SNIPPET_CHARS + 100)
        hint = "src/" + "y" * (tools._MAX_TRACEBACK_FILE_HINT_CHARS + 100)
        with (
            patch.object(tools, "urlopen") as urlopen,
            patch("subprocess.run") as run,
        ):
            result = json.loads(tools.diagnose_traceback_plan(snippet, hint))

        self.assertLessEqual(len(result["error_snippet"]), tools._MAX_TRACEBACK_SNIPPET_CHARS)
        self.assertLessEqual(len(result["file_hint"]), tools._MAX_TRACEBACK_FILE_HINT_CHARS)
        self.assertLessEqual(
            len(json.dumps(result, ensure_ascii=False)),
            tools._MAX_TRACEBACK_PLAN_OUTPUT_CHARS,
        )
        urlopen.assert_not_called()
        run.assert_not_called()

    def test_worst_case_json_escaping_stays_within_output_cap(self):
        result = tools.diagnose_traceback_plan(
            '"' * tools._MAX_TRACEBACK_SNIPPET_CHARS,
            "\\" * tools._MAX_TRACEBACK_FILE_HINT_CHARS,
        )

        self.assertLessEqual(len(result), tools._MAX_TRACEBACK_PLAN_OUTPUT_CHARS)
        parsed = json.loads(result)
        self.assertEqual(len(parsed["error_snippet"]), tools._MAX_TRACEBACK_SNIPPET_CHARS)
        self.assertEqual(len(parsed["file_hint"]), tools._MAX_TRACEBACK_FILE_HINT_CHARS)

    def test_infers_common_errors_and_handles_empty_input(self):
        missing_import = json.loads(
            tools.diagnose_traceback_plan("ModuleNotFoundError: No module named 'widget'")
        )
        empty = json.loads(tools.diagnose_traceback_plan(""))

        self.assertIn("import cannot be resolved", missing_import["root_cause_hypothesis"])
        self.assertIn("No traceback details", empty["root_cause_hypothesis"])
        self.assertEqual(empty["error_snippet"], "")

    def test_normalizes_control_characters_in_untrusted_inputs(self):
        result = json.loads(tools.diagnose_traceback_plan("ValueError:\n\0invalid", "src/\nfile.py"))

        self.assertNotIn("\n", result["error_snippet"])
        self.assertNotIn("\0", result["error_snippet"])
        self.assertEqual(result["file_hint"], "src/ file.py")


if __name__ == "__main__":
    unittest.main()
