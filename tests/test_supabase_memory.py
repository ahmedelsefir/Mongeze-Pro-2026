import json
import unittest
import urllib.parse
from unittest.mock import patch

import supabase_memory
from tools import tool_remember


class SupabaseMemoryTests(unittest.TestCase):
    @patch.dict("os.environ", {"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_ANON_KEY": "test-key"}, clear=True)
    @patch("supabase_memory.urllib.request.urlopen")
    def test_list_facts_reads_all_pages_without_embedding_or_user_filters(self, urlopen):
        class Response:
            def __init__(self, rows):
                self.rows = rows

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return json.dumps(self.rows).encode()

        first_page = [{"id": str(index), "content": f"fact {index}", "created_at": "2026-12-02T00:00:00Z"} for index in range(1000)]
        last_page = [{"id": "1000", "content": "fact 1000", "created_at": "2026-12-01T00:00:00Z"}]
        urlopen.side_effect = [Response(first_page), Response(last_page)]

        facts = supabase_memory.list_facts()

        self.assertEqual(len(facts), 1001)
        requests = [call.args[0] for call in urlopen.call_args_list]
        queries = [urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query) for request in requests]
        self.assertEqual([query["offset"] for query in queries], [["0"], ["1000"]])
        self.assertTrue(all(query["select"] == ["id,content,created_at"] for query in queries))
        self.assertTrue(all("user_id" not in query and "embedding" not in query for query in queries))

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
