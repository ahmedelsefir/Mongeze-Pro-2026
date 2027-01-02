import unittest
from unittest.mock import patch

import tools


class SearchVerifiedFactsTests(unittest.TestCase):
    @patch("tools._list_supabase_facts")
    def test_searches_supabase_and_filters_to_matching_fact_content(self, list_facts):
        list_facts.return_value = [
            {"content": "The office opens at 9."},
            {"content": "Office parking is on level two."},
            {"content": "not related"},
        ]

        result = tools.search_verified_facts("office")

        list_facts.assert_called_once_with("office")
        self.assertIn("The office opens at 9.", result)
        self.assertIn("Office parking is on level two.", result)
        self.assertNotIn("not related", result)

    def test_falls_back_to_local_facts_when_supabase_read_fails(self):
        with (
            patch("tools._list_supabase_facts", side_effect=RuntimeError("offline")),
            patch.object(
                tools,
                "_load_memory",
                return_value={"facts": ["Verified: service area is Mohandessin", "Unrelated fact"]},
            ) as load_memory,
        ):
            result = tools.search_verified_facts("service area")

        load_memory.assert_called_once_with()
        self.assertIn("النسخة المحلية الاحتياطية", result)
        self.assertIn("Verified: service area is Mohandessin", result)
        self.assertNotIn("Unrelated fact", result)

    def test_caps_keyword_fact_count_fact_length_and_total_output(self):
        keyword = "k" * (tools._MAX_VERIFIED_FACT_QUERY_CHARS + 50)
        long_fact = keyword[:tools._MAX_VERIFIED_FACT_QUERY_CHARS] + "x" * 500
        facts = [{"content": long_fact + f" {index}"} for index in range(10)]

        with patch("tools._list_supabase_facts", return_value=facts) as list_facts:
            result = tools.search_verified_facts(keyword)

        list_facts.assert_called_once_with(keyword[:tools._MAX_VERIFIED_FACT_QUERY_CHARS])
        self.assertLessEqual(len(result), tools._MAX_VERIFIED_FACT_OUTPUT_CHARS)
        self.assertLessEqual(result.count("• "), tools._MAX_VERIFIED_FACT_COUNT)
        for line in result.splitlines()[1:]:
            self.assertLessEqual(len(line.removeprefix("• ")), tools._MAX_VERIFIED_FACT_CHARS)

    def test_empty_keyword_does_not_query_supabase(self):
        with patch("tools._list_supabase_facts") as list_facts:
            result = tools.search_verified_facts(" \n ")

        self.assertIn("كلمة مفتاحية", result)
        list_facts.assert_not_called()

    def test_keyword_filter_rejects_wildcard_only_search(self):
        with patch("tools._list_supabase_facts") as list_facts:
            result = tools.search_verified_facts("%*")

        self.assertIn("كلمة مفتاحية", result)
        list_facts.assert_not_called()


if __name__ == "__main__":
    unittest.main()
