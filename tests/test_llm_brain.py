import json
import unittest
from unittest.mock import patch

import llm_brain


class LLMRetryAndToolTests(unittest.TestCase):
    def setUp(self):
        llm_brain._HISTORY.clear()

    @patch.dict("os.environ", {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "gemini-key", "OPENROUTER_API_KEY": "router-key"}, clear=True)
    @patch("llm_brain._execute_tool", return_value="services-result")
    @patch("llm_brain.time.sleep")
    @patch("llm_brain._chat_completion")
    def test_429_retries_twice_then_tool_call_completes(self, chat, sleep, execute_tool):
        tool_call = {"id": "call-1", "type": "function", "function": {"name": "get_services", "arguments": "{}"}}
        chat.side_effect = [
            llm_brain.LLMProviderError("rate limited", retryable=True, status=429),
            llm_brain.LLMProviderError("rate limited", retryable=True, status=429),
            {"tool_calls": [tool_call]},
            {"content": "تم."},
        ]

        reply = llm_brain.respond_with_llm("اعرض الخدمات", is_owner=False, session_id="rate-test")

        self.assertEqual(reply, "تم.")
        self.assertEqual(chat.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4])
        sent_tools = chat.call_args_list[0].args[4]
        self.assertIn("get_services", [item["function"]["name"] for item in sent_tools])
        execute_tool.assert_called_once_with("get_services", {}, False)
        self.assertEqual(chat.call_args_list[2].args[3][-1]["role"], "tool")

    @patch.dict("os.environ", {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "gemini-key", "OPENROUTER_API_KEY": "router-key"}, clear=True)
    @patch("llm_brain._execute_tool", return_value="services-result")
    @patch("llm_brain._chat_completion")
    def test_404_moves_to_next_model_without_retry_and_keeps_tools(self, chat, execute_tool):
        tool_call = {"id": "call-404", "type": "function", "function": {"name": "get_services", "arguments": "{}"}}
        chat.side_effect = [
            llm_brain.LLMProviderError("model missing", retryable=False, status=404),
            {"tool_calls": [tool_call]},
            {"content": "الخدمات متاحة."},
        ]

        reply = llm_brain.respond_with_llm("اعرض الخدمات", is_owner=False, session_id="404-test")

        self.assertEqual(reply, "الخدمات متاحة.")
        self.assertEqual(chat.call_count, 3)
        self.assertEqual(chat.call_args_list[0].args[2], "gemini-2.5-flash")
        self.assertEqual(chat.call_args_list[1].args[2], "gemini-2.5-flash-lite")
        self.assertEqual(chat.call_args_list[0].args[4], chat.call_args_list[1].args[4])
        execute_tool.assert_called_once_with("get_services", {}, False)

    def test_thinking_tags_are_removed_from_history(self):
        self.assertEqual(llm_brain._clean_message({"role": "assistant", "content": "hello <think>private reasoning</think> world"})["content"], "hello  world")


if __name__ == "__main__":
    unittest.main()
