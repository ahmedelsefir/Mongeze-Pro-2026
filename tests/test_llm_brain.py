import json
import unittest
from unittest.mock import patch

import llm_brain


class LLMRetryAndToolTests(unittest.TestCase):
    def setUp(self):
        llm_brain._HISTORY.clear()
        facts_patcher = patch("llm_brain.list_facts", return_value=[])
        facts_patcher.start()
        self.addCleanup(facts_patcher.stop)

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

    @patch.dict("os.environ", {
        "LLM_PROVIDER": "openrouter",
        "LLM_MODEL": "openai/gpt-4o-mini",
        "GEMINI_API_KEY": "gemini-key",
        "LLM_API_KEY": "legacy-router-key",
        "OPENROUTER_API_KEY": "router-key",
        "LLM_BASE_URL": "https://openrouter.ai/api/v1",
    }, clear=True)
    def test_gemini_is_default_and_ignores_openrouter_base_url(self):
        self.assertEqual(
            llm_brain._provider_config(),
            ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-key", "gemini-3.5-flash-lite"),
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

    def test_web_tools_are_public_and_dispatched_without_owner_access(self):
        names = {item["function"]["name"] for item in llm_brain._public_tools()}
        self.assertTrue({"web_search", "fetch_page", "check_endpoint_health"}.issubset(names))

        with (
            patch("llm_brain.tool_web_search", return_value="search result") as search,
            patch("llm_brain.tool_fetch_page", return_value="page result") as fetch,
            patch("llm_brain.check_endpoint_health", return_value="endpoint result") as health,
        ):
            self.assertEqual(llm_brain._execute_tool("web_search", {"query": "topic"}, False), "search result")
            self.assertEqual(llm_brain._execute_tool("fetch_page", {"url": "https://example.com"}, False), "page result")
            self.assertEqual(
                llm_brain._execute_tool("check_endpoint_health", {"url": "https://example.com"}, False),
                "endpoint result",
            )

        search.assert_called_once_with("topic")
        fetch.assert_called_once_with("https://example.com")
        health.assert_called_once_with("https://example.com", 5.0)

    def test_diagnose_repo_health_is_public_and_dispatched_without_owner_access(self):
        specs = {item["function"]["name"]: item["function"] for item in llm_brain._public_tools()}
        self.assertEqual(specs["diagnose_repo_health"]["parameters"], {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        })
        self.assertIn("للقراءة فقط", specs["diagnose_repo_health"]["description"])

        with (
            patch("llm_brain.diagnose_repo_health", return_value='{"tests":{"test_file_count":2}}') as diagnose,
            patch("llm_brain.fr.log_action") as report,
        ):
            result = llm_brain._execute_tool("diagnose_repo_health", {}, False)

        self.assertEqual(result, '{"tests":{"test_file_count":2}}')
        diagnose.assert_called_once_with()
        report.assert_not_called()

    def test_draft_copilot_task_is_public_and_dispatched_without_owner_access(self):
        specs = {item["function"]["name"]: item["function"] for item in llm_brain._public_tools()}
        self.assertEqual(specs["draft_copilot_task"]["parameters"], {
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 1, "maxLength": 120},
                "target_area": {"type": "string", "minLength": 1, "maxLength": 160},
                "error_summary": {"type": "string", "minLength": 1, "maxLength": 500},
            },
            "required": ["title", "target_area", "error_summary"],
            "additionalProperties": False,
        })
        self.assertIn("لا تتصل بالشبكة", specs["draft_copilot_task"]["description"])

        with (
            patch("llm_brain.draft_copilot_task", return_value="scoped prompt") as draft,
            patch("llm_brain.fr.log_action") as report,
        ):
            result = llm_brain._execute_tool(
                "draft_copilot_task",
                {"title": "Fix login", "target_area": "auth.py", "error_summary": "HTTP 500"},
                False,
            )

        self.assertEqual(result, "scoped prompt")
        draft.assert_called_once_with("Fix login", "auth.py", "HTTP 500")
        report.assert_not_called()

    def test_search_verified_facts_is_owner_only_and_dispatched(self):
        specs = {item["function"]["name"]: item["function"] for item in llm_brain._task_tools()}
        self.assertEqual(specs["search_verified_facts"]["parameters"], {
            "type": "object",
            "properties": {"keyword": {"type": "string", "minLength": 1, "maxLength": 100}},
            "required": ["keyword"],
            "additionalProperties": False,
        })

        with patch("llm_brain.search_verified_facts", return_value="verified results") as search:
            denied = llm_brain._execute_tool(
                "search_verified_facts",
                {"keyword": "service area"},
                False,
            )
            allowed = llm_brain._execute_tool(
                "search_verified_facts",
                {"keyword": "service area"},
                True,
            )

        self.assertIn("للمالك فقط", denied)
        self.assertEqual(allowed, "verified results")
        search.assert_called_once_with("service area")

    def test_diagnose_traceback_plan_is_owner_only_and_dispatched(self):
        specs = {item["function"]["name"]: item["function"] for item in llm_brain._task_tools()}
        self.assertEqual(specs["diagnose_traceback_plan"]["parameters"], {
            "type": "object",
            "properties": {
                "error_snippet": {"type": "string", "minLength": 1, "maxLength": 1600},
                "file_hint": {"type": "string", "maxLength": 180},
            },
            "required": ["error_snippet"],
            "additionalProperties": False,
        })
        self.assertIn("لا تشغّل أوامر", specs["diagnose_traceback_plan"]["description"])

        with patch("llm_brain.diagnose_traceback_plan", return_value='{"root_cause_hypothesis":"test"}') as diagnose:
            denied = llm_brain._execute_tool(
                "diagnose_traceback_plan",
                {"error_snippet": "KeyError: 'id'"},
                False,
            )
            allowed = llm_brain._execute_tool(
                "diagnose_traceback_plan",
                {"error_snippet": "KeyError: 'id'", "file_hint": "src/app.py"},
                True,
            )

        self.assertIn("للمالك فقط", denied)
        self.assertEqual(allowed, '{"root_cause_hypothesis":"test"}')
        diagnose.assert_called_once_with("KeyError: 'id'", "src/app.py")

    def test_web_tool_selection_instructions_are_explicit(self):
        prompt = llm_brain.build_system_prompt([], is_owner=False)
        specs = {item["function"]["name"]: item["function"] for item in llm_brain._public_tools()}

        self.assertIn("check_endpoint_health", prompt)
        self.assertIn("فحص حالة", prompt)
        self.assertIn("web_search", prompt)
        self.assertIn("fetch_page", prompt)
        self.assertIn("لا تخترع رابطاً", prompt)
        self.assertIn("localhost", prompt)
        self.assertIn("IP خاصة", prompt)

        self.assertIn("الأداة المفضلة", specs["check_endpoint_health"]["description"])
        self.assertIn("حقائق عامة تحتاج إلى مصادر", specs["web_search"]["description"])
        self.assertIn("لا تخترع URL", specs["fetch_page"]["description"])

    @patch("llm_brain._provider_config", return_value=("https://llm.example/v1", "key", "model"))
    @patch("llm_brain._chat_completion_with_fallback")
    def test_status_and_fact_requests_dispatch_bounded_web_tools(self, chat, _provider):
        status_call = {
            "id": "status-1",
            "type": "function",
            "function": {"name": "check_endpoint_health", "arguments": '{"url":"https://example.com/health"}'},
        }
        fact_call = {
            "id": "fact-1",
            "type": "function",
            "function": {"name": "web_search", "arguments": '{"query":"public information"}'},
        }
        chat.side_effect = [
            ({"tool_calls": [status_call]}, "model"),
            ({"content": "The endpoint is healthy."}, "model"),
            ({"tool_calls": [fact_call]}, "model"),
            ({"content": "Search results found."}, "model"),
        ]

        with (
            patch("llm_brain.check_endpoint_health", return_value="status_code=200") as health,
            patch("llm_brain.tool_web_search", return_value="Source: https://example.com/page") as search,
        ):
            status_reply = llm_brain.respond_with_llm(
                "هل example.com يعمل؟",
                is_owner=False,
                session_id="status-tool-test",
            )
            fact_reply = llm_brain.respond_with_llm(
                "ابحث عن معلومة عامة موثوقة",
                is_owner=False,
                session_id="fact-tool-test",
            )

        self.assertEqual(status_reply, "The endpoint is healthy.")
        self.assertEqual(fact_reply, "Search results found.")
        health.assert_called_once_with("https://example.com/health", 5.0)
        search.assert_called_once_with("public information")

    @patch("llm_brain.fr.log_action")
    @patch("llm_brain._supabase_request")
    def test_only_confirmed_agent_task_writes_are_reported(self, request, report):
        request.return_value = [{"id": "task-id", "title": "Safe summary", "status": "open"}]
        llm_brain._execute_tool("add_task", {"title": "Private task title"}, True)
        self.assertEqual(
            report.call_args.args,
            ("supabase.agent_tasks.created", "Agent task created"),
        )

        report.reset_mock()
        request.return_value = []
        result = llm_brain._execute_tool(
            "update_task",
            {"task_id": "task-id", "status": "completed"},
            True,
        )
        self.assertIn("لم أعثر", result)
        report.assert_not_called()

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
    def test_default_fallbacks_use_only_free_openrouter_models(self):
        models = llm_brain._configured_fallback_models()
        self.assertEqual(models, ["openrouter/free"])
        self.assertTrue(all(model == "openrouter/free" or model.endswith(":free") for model in models))

    @patch.dict("os.environ", {"LLM_FALLBACK_MODELS": "custom/one:free, custom/two:free"}, clear=True)
    def test_fallback_models_can_be_configured(self):
        self.assertEqual(
            llm_brain._configured_fallback_models(),
            ["custom/one:free", "custom/two:free"],
        )

    @patch.dict("os.environ", {"LLM_FALLBACK_MODELS": "meta-llama/llama-3.3-70b-instruct, custom/free:free"}, clear=True)
    def test_fallback_configuration_rejects_paid_models(self):
        self.assertEqual(llm_brain._configured_fallback_models(), ["custom/free:free"])

    @patch.dict("os.environ", {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "gemini-key", "OPENROUTER_API_KEY": "router-key"}, clear=True)
    @patch("llm_brain._chat_completion")
    def test_gemini_402_falls_back_to_free_openrouter_route(self, chat):
        chat.side_effect = [
            llm_brain.LLMProviderError("payment required", retryable=False, status=402),
            {"content": "Fallback response"},
        ]

        answer, model = llm_brain._chat_completion_with_fallback(
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-key",
            "gemini-3.5-flash-lite",
            [{"role": "user", "content": "hello"}],
            [],
            "gemini",
        )

        self.assertEqual(answer["content"], "Fallback response")
        self.assertEqual(model, "openrouter/free")
        self.assertEqual(chat.call_args_list[1].args[:3], (
            "https://openrouter.ai/api/v1",
            "router-key",
            "openrouter/free",
        ))

    @patch("llm_brain._provider_config", return_value=("https://llm.example/v1", "key", "model"))
    @patch("llm_brain.list_facts")
    @patch("llm_brain._chat_completion_with_fallback", return_value=({"content": "ok"}, "model"))
    def test_each_turn_loads_latest_facts_into_system_prompt(self, chat, list_facts, _provider):
        list_facts.side_effect = [
            [{"content": "الهاتف: 0123456789"}],
            [{"content": "الهاتف: 0987654321"}],
        ]

        llm_brain.respond_with_llm("رقم الهاتف؟", is_owner=False, session_id="fresh-facts")
        llm_brain.respond_with_llm("رقم الهاتف؟", is_owner=False, session_id="fresh-facts")

        prompts = [call.args[3][0]["content"] for call in chat.call_args_list]
        self.assertIn("الهاتف: 0123456789", prompts[0])
        self.assertIn("الهاتف: 0987654321", prompts[1])
        self.assertIn("غير متوفر حالياً", prompts[0])
        self.assertNotIn("01000000000", prompts[0])
        self.assertEqual(list_facts.call_count, 2)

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
        self.assertEqual(chat.call_args_list[0].args[:3], (
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-key",
            "gemini-3.5-flash-lite",
        ))
        self.assertEqual(chat.call_args_list[1].args[:3], (
            "https://openrouter.ai/api/v1",
            "router-key",
            "openrouter/free",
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
