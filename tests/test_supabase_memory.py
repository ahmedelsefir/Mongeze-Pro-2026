import json
import unittest
from unittest.mock import patch

import supabase_memory
from tools import tool_remember


class SupabaseMemoryTests(unittest.TestCase):
    @patch.dict("os.environ", {"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_ANON_KEY": "test-key"}, clear=True)
    @patch("supabase_memory.urllib.request.urlopen")
    def test_save_fact_returns_inserted_representation(self, urlopen):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return json.dumps([{"id": "fact-id", "content": "remembered", "created_at": "2026-12-02T00:00:00Z"}]).encode()

        urlopen.return_value = Response()
        row = supabase_memory.save_fact("remembered")
        self.assertEqual(row["id"], "fact-id")
        self.assertEqual(row["content"], "remembered")
        request = urlopen.call_args.args[0]
        self.assertIn("/rest/v1/agent_facts?", request.full_url)
        self.assertEqual(request.get_header("Content-profile"), "public")
        self.assertEqual(json.loads(request.data), {"content": "remembered"})

    @patch("tools._save_supabase_fact", side_effect=RuntimeError("permission denied"))
    def test_remember_reports_insert_failure_without_claiming_success(self, _save_fact):
        reply = tool_remember("remembered")
        self.assertIn("فشل حفظ المعلومة", reply)
        self.assertIn("public.agent_facts", reply)
        self.assertIn("permission denied", reply)
        self.assertNotIn("تم حفظ", reply)


if __name__ == "__main__":
    unittest.main()
