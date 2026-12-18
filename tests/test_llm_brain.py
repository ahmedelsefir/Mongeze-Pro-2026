import json
import unittest
from unittest.mock import patch

import llm_brain


class LLMRetryAndToolTests(unittest.TestCase):
    def setUp(self):
        llm_brain._HISTORY.clear()

    def test_safe_str_maps_none_to_empty_text(self):
        self.assertEqual(llm_brain.safe_str(None), "")
        self.assertEqual(llm_brain.safe_str(12), "12")

    @patch("llm_brain.urllib.request.urlopen")
    def test_chat_completion_sanitizes_text_and_null_content_before_request(self, urlopen):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"choices":[{"message":{"content":"ok"}}]}'

        urlopen.return_value = Response()
        llm_brain._chat_completion(
            "https://llm.example/v1",
            "key",
            "model",
            [{"role": "user", "content": None, "parts": [{"text": 42}]}],
            [{"type": "function", "function": {"name": "tool", "description": None}}],
        )

        payload = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(payload["messages"][0]["content"], "")
        self.assertEqual(payload["messages"][0]["parts"][0]["text"], "42")
        self.assertEqual(payload["tools"][0]["function"]["description"], "")

    @patch.dict("os.environ", {"OPENROUTER_API_KEY": "router-key"}, clear=True)
    def test_openrouter_is_the_default_provider_and_model(self):
        self.assertEqual(
            llm_brain._provider_config(),
            ("https://openrouter.ai/api/v1", "router-key", "openai/gpt-4o-mini"),
        )

    @patch.dict("os.environ", {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "gemini-key"}, clear=True)
    def test_gemini_uses_flash_lite_as_its_default_model(self):
        self.assertEqual(
            llm_brain._provider_config(),
            ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-key", "gemini-3.5-flash-lite"),
        )

    def test_remember_tool_requires_an_explicit_save_request(self):
        self.assertTrue(llm_brain._explicit_memory_save_request("احفظ أن موعد الاجتماع يوم الأحد"))
        self.assertTrue(llm_brain._explicit_memory_save_request("Please remember that the office closes at 5."))
        self.assertFalse(llm_brain._explicit_memory_save_request("شكراً، موعد الاجتماع يوم الأحد"))
        self.assertFalse(llm_brain._explicit_memory_save_request("لا تحفظ هذه المعلومة"))

        with patch("llm_brain.tool_remember", return_value="saved") as remember:
            blocked = llm_brain._execute_tool("remember", {"fact": "ordinary message"}, True)
            allowed = llm_brain._execute_tool(
                "remember",
                {"fact": "explicit request"},
                True,
                allow_memory_save=llm_brain._explicit_memory_save_request("احفظ هذه المعلومة"),
            )

        self.assertIn("لم أحفظ شيئاً", blocked)
        self.assertEqual(allowed, "saved")
        remember.assert_called_once_with("explicit request")

    @patch.dict("os.environ", {"LLM_PROVIDER": "openrouter"}, clear=True)
    @patch("llm_brain._provider_config", return_value=("https://llm.example/v1", "key", "model"))
    @patch("llm_brain._chat_completion_with_fallback")
    def test_remember_tool_is_gated_by_the_current_user_message(self, chat, _provider):
        remember_call = {
            "id": "remember-1",
            "type": "function",
            "function": {"name": "remember", "arguments": '{"fact":"office closes at 5"}'},
        }
        chat.side_effect = [
            ({"tool_calls": [remember_call]}, "model"),
            ({"content": "Done."}, "model"),
            ({"tool_calls": [remember_call]}, "model"),
            ({"content": "Saved."}, "model"),
        ]

        with patch("llm_brain.tool_remember", return_value="saved") as remember:
            normal_reply = llm_brain.respond_with_llm(
                "The office closes at 5.",
                is_owner=True,
                session_id="normal-memory-turn",
            )
            remember.assert_not_called()
            explicit_reply = llm_brain.respond_with_llm(
                "احفظ أن المكتب يغلق الساعة الخامسة.",
                is_owner=True,
                session_id="explicit-memory-turn",
            )

        self.assertEqual(normal_reply, "Done.")
        self.assertEqual(explicit_reply, "Saved.")
        remember.assert_called_once_with("office closes at 5")

    @patch.dict("os.environ", {}, clear=True)
    def test_default_fallbacks_start_with_gemini_and_avoid_free_models(self):
        models = llm_brain._configured_fallback_models()
        self.assertEqual(models[0], "gemini-3.5-flash-lite")
        self.assertFalse(any(":free" in model for model in models))
        self.assertEqual(llm_brain._GEMINI_FALLBACK_MODELS[0], "gemini-3.5-flash-lite")
        self.assertFalse(any(":free" in model for model in llm_brain._GEMINI_FALLBACK_MODELS))

    @patch.dict("os.environ", {"LLM_FALLBACK_MODELS": "custom/one:free, custom/two:free"}, clear=True)
    def test_fallback_models_can_be_configured(self):
        self.assertEqual(
            llm_brain._configured_fallback_models(),
            ["custom/one:free", "custom/two:free"],
        )

    @patch.dict("os.environ", {"LLM_PROVIDER": "openrouter", "GEMINI_API_KEY": "gemini-key", "OPENROUTER_API_KEY": "router-key"}, clear=True)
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

    @patch.dict("os.environ", {"LLM_PROVIDER": "openrouter", "GEMINI_API_KEY": "gemini-key", "OPENROUTER_API_KEY": "router-key"}, clear=True)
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
        self.assertEqual(chat.call_args_list[0].args[2], "openai/gpt-4o-mini")
        self.assertEqual(chat.call_args_list[1].args[:3], (
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-key",
            "gemini-3.5-flash-lite",
        ))
        self.assertEqual(chat.call_args_list[0].args[4], chat.call_args_list[1].args[4])
        execute_tool.assert_called_once_with("get_services", {}, False)

    @patch.dict("os.environ", {"LLM_PROVIDER": "openrouter", "GEMINI_API_KEY": "gemini-key", "OPENROUTER_API_KEY": "router-key"}, clear=True)
    @patch("llm_brain._chat_completion")
    def test_all_openrouter_models_fail_then_uses_direct_gemini(self, chat):
        chat.side_effect = [
            llm_brain.LLMProviderError("unavailable", retryable=False, status=404),
            {"content": "Gemini response"},
        ]

        answer, model = llm_brain._chat_completion_with_fallback(
            "https://openrouter.ai/api/v1",
            "router-key",
            "openai/gpt-4o-mini",
            [{"role": "user", "content": "hello"}],
            [],
            "openrouter",
        )

        self.assertEqual(answer["content"], "Gemini response")
        self.assertEqual(model, "gemini-3.5-flash-lite")
        self.assertEqual(chat.call_args_list[-1].args[:3], (
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-key",
            "gemini-3.5-flash-lite",
        ))

    def test_thinking_tags_are_removed_from_history(self):
        self.assertEqual(llm_brain._clean_message({"role": "assistant", "content": "hello <think>private reasoning</think> world"})["content"], "hello  world")


if __name__ == "__main__":
    unittest.main()
