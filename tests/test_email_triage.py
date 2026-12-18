import unittest
import json
from types import SimpleNamespace
from unittest.mock import patch

import llm_brain
from email_triage import (
    EmailCandidate,
    EmailOutcome,
    _claim_message,
    _mark_replied,
    _build_model_candidates,
    _fetch_recent_messages,
    analyze_critical_email,
    fetch_recent_messages,
    process_candidate,
    process_recent_emails,
    process_unread_emails,
    send_email_reply,
    should_ignore,
)


class EmailTriageTests(unittest.TestCase):
    def candidate(self, **overrides):
        values = {
            "message_id": "client-1@example.com",
            "sender": "customer@example.com",
            "sender_name": "Customer",
            "subject": "Request for camera installation",
            "body": "Please send a quote for installing cameras at our office.",
            "in_reply_to": "",
        }
        values.update(overrides)
        return EmailCandidate(**values)

    @patch.dict("os.environ", {
        "LLM_PROVIDER": "gemini",
        "GEMINI_API_KEY": "gemini-key",
        "LLM_BASE_URL": "https://openrouter.ai/api/v1",
        "OPENROUTER_API_KEY": "router-key",
        "OPENROUTER_MODEL": "meta-llama/llama-3.3-70b-instruct",
        "GROQ_API_KEY": "groq-key",
    }, clear=True)
    def test_email_models_use_gemini_then_free_openrouter_and_groq(self):
        candidates = _build_model_candidates()

        self.assertEqual(
            [(base_url, model) for base_url, _key, model, _label in candidates],
            [
                ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash-lite"),
                ("https://openrouter.ai/api/v1", "openrouter/free"),
                ("https://api.groq.com/openai/v1", "llama-3.1-8b-instant"),
            ],
        )

    @patch.dict("os.environ", {"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "gemini-key"}, clear=True)
    @patch("email_triage._chat_completion", return_value={"content": '{"important": false}'})
    @patch("email_triage.list_facts", return_value=[{"content": "واتساب: 0123456789"}])
    def test_email_prompt_includes_current_facts_and_contact_restrictions(self, _facts, chat):
        analyze_critical_email(self.candidate())

        system_prompt = chat.call_args.args[3][0]["content"]
        self.assertIn("واتساب: 0123456789", system_prompt)
        self.assertIn("غير متوفر حالياً", system_prompt)

    def test_ignores_no_reply_sender_before_model_or_reply(self):
        candidate = self.candidate(sender="no-reply@service.example")
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message") as update, patch("email_triage.analyze_critical_email") as analyze, patch("email_triage.send_email_reply") as send:
            result = process_candidate(candidate, own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "ignored")
        analyze.assert_not_called()
        send.assert_not_called()
        update.assert_called_once_with(candidate.message_id, "ignored")

    def test_only_critical_classification_replies_when_explicitly_enabled(self):
        candidate = self.candidate()
        critical = {"category": "business_inquiry", "summary": "طلب عرض سعر", "reply": "سنرسل عرض السعر قريباً."}
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message"), patch("email_triage.analyze_critical_email", return_value=critical), patch("email_triage.send_email_reply") as send:
            result = process_candidate(candidate, own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "replied")
        send.assert_called_once_with(candidate, critical["reply"])

    def test_direct_human_email_is_important_even_if_model_marks_it_noncritical(self):
        candidate = self.candidate(subject="A quick question")
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message"), patch("email_triage.analyze_critical_email", return_value=None) as analyze, patch("email_triage.send_email_reply") as send:
            result = process_candidate(candidate, own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "replied")
        analyze.assert_called_once_with(candidate)
        send.assert_called_once_with(candidate, result.draft)

    def test_business_keyword_in_body_is_important(self):
        candidate = self.candidate(subject="Hello", body="أحتاج عرض سعر من فضلك.")
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message"), patch("email_triage.analyze_critical_email", return_value=None), patch("email_triage.send_email_reply") as send:
            result = process_candidate(candidate, own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "replied")
        send.assert_called_once()

    def test_notifications_sender_is_ignored_before_model(self):
        candidate = self.candidate(sender="notifications@service.example")
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message") as update, patch("email_triage.analyze_critical_email") as analyze, patch("email_triage.send_email_reply") as send:
            result = process_candidate(candidate, own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "ignored")
        update.assert_called_once_with(candidate.message_id, "ignored")
        analyze.assert_not_called()
        send.assert_not_called()

    def test_automated_newsletter_is_ignored_before_model(self):
        candidate = self.candidate(subject="Weekly newsletter", list_headers=True)
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message"), patch("email_triage.analyze_critical_email") as analyze:
            result = process_candidate(candidate, own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "ignored")
        analyze.assert_not_called()

    def test_platform_notifications_are_filtered_before_model_by_default(self):
        candidate = self.candidate(
            sender="notifications@github.com",
            subject="Build failed: production",
            body="The deployment workflow failed.",
        )
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message") as update, patch("email_triage.analyze_critical_email") as analyze:
            result = process_candidate(candidate, own_address="owner@example.com")

        self.assertEqual(result.status, "ignored")
        update.assert_called_once_with(candidate.message_id, "ignored")
        analyze.assert_not_called()

    def test_explicit_sender_search_can_include_automated_messages(self):
        candidate = self.candidate(sender="notifications@github.com", is_unread=True)
        with (
            patch.dict("os.environ", {"EMAIL_AUTO_REPLY": "true"}),
            patch("email_triage._email_config", return_value=("owner@example.com", "owner", "password")),
            patch("email_triage.fetch_recent_messages", return_value=[candidate]),
            patch("email_triage._get_message_state", return_value=None),
            patch("email_triage.process_candidate", return_value=EmailOutcome(candidate.message_id, "pending")) as process,
        ):
            process_recent_emails(sender="notifications@github.com")

        self.assertTrue(process.call_args.kwargs["include_automated"])
        self.assertFalse(process.call_args.kwargs["auto_reply"])

    def test_explicit_automated_search_is_classified_without_creating_a_reply(self):
        candidate = self.candidate(sender="notifications@github.com")
        with (
            patch("email_triage._claim_message", return_value=True),
            patch("email_triage._update_message") as update,
            patch("email_triage.analyze_critical_email", return_value=None) as analyze,
            patch("email_triage.send_email_reply") as send,
        ):
            result = process_candidate(
                candidate,
                own_address="owner@example.com",
                auto_reply=True,
                include_automated=True,
            )

        self.assertEqual(result.status, "not_critical")
        self.assertIn(candidate.subject, result.summary)
        analyze.assert_called_once_with(candidate)
        update.assert_called_once_with(candidate.message_id, "not_critical", summary=result.summary)
        send.assert_not_called()

    def test_recent_processing_skips_terminal_and_previously_replied_states(self):
        candidates = [
            self.candidate(message_id=f"{status}@example.com")
            for status in ("replied", "ignored", "not_critical", "pending")
        ]
        states = [
            {"status": "replied"},
            {"status": "ignored"},
            {"status": "not_critical"},
            {"status": "pending", "replied_at": "2026-12-17T10:00:00+00:00"},
        ]
        with (
            patch("email_triage._email_config", return_value=("owner@example.com", "owner", "password")),
            patch("email_triage.fetch_recent_messages", return_value=candidates),
            patch("email_triage._get_message_state", side_effect=states),
            patch("email_triage.process_candidate") as process,
        ):
            outcomes = process_recent_emails()

        self.assertEqual([outcome.status for outcome in outcomes], ["replied"])
        process.assert_not_called()

    def test_sender_match_and_auto_generated_messages_are_ignored(self):
        self.assertTrue(should_ignore(self.candidate(), "customer@example.com"))
        self.assertTrue(should_ignore(self.candidate(auto_submitted=True), "owner@example.com"))
        self.assertTrue(should_ignore(self.candidate(list_headers=True), "owner@example.com"))

    def test_duplicate_message_id_never_reaches_classifier_or_sender(self):
        with patch("email_triage._claim_message", return_value=False), patch("email_triage.analyze_critical_email") as analyze, patch("email_triage.send_email_reply") as send:
            result = process_candidate(self.candidate(), own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "duplicate")
        analyze.assert_not_called()
        send.assert_not_called()

    def test_analysis_failed_message_can_be_claimed_again(self):
        with patch("email_triage._state_request", side_effect=[[], [{"message_id": "client-1@example.com"}]]) as request:
            self.assertTrue(_claim_message("client-1@example.com", "customer@example.com"))
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].kwargs["query"]["status"], "eq.analysis_failed")

    def test_relay_posts_required_json_and_validates_success_response(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"ok": true}'

        with (
            patch.dict("os.environ", {"EMAIL_RELAY_URL": "https://script.example/exec"}, clear=True),
            patch("email_triage.urllib.request.urlopen", return_value=Response()) as urlopen,
            patch("email_triage._email_config") as email_config,
        ):
            send_email_reply(self.candidate(), "Thanks for your email.")

        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(
            json.loads(request.data),
            {"to": "customer@example.com", "subject": "Re: Request for camera installation", "body": "Thanks for your email."},
        )
        email_config.assert_not_called()

    def test_relay_failure_does_not_fall_back_to_smtp(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self):
                return b'{"ok": false}'

        with (
            patch.dict("os.environ", {"EMAIL_RELAY_URL": "https://script.example/exec"}, clear=True),
            patch("email_triage.urllib.request.urlopen", return_value=Response()),
            patch("email_triage.smtplib.SMTP") as smtp,
            self.assertLogs("email_triage", level="ERROR"),
        ):
            with self.assertRaisesRegex(RuntimeError, "relay send failed"):
                send_email_reply(self.candidate(), "Reply")
        smtp.assert_not_called()

    def test_smtp_is_used_only_when_relay_url_is_unset(self):
        with (
            patch.dict("os.environ", {
                "EMAIL_RELAY_URL": "",
                "EMAIL_ADDRESS": "owner@example.com",
                "EMAIL_IMAP_PASSWORD": "app-password",
            }, clear=True),
            patch("email_triage.smtplib.SMTP") as smtp_factory,
        ):
            send_email_reply(self.candidate(), "Reply")

        smtp_factory.assert_called_once()
        smtp_factory.return_value.__enter__.return_value.send_message.assert_called_once()

    def test_recent_search_fetches_read_messages_and_filters_sender_subject(self):
        raw_message = (
            b"From: Customer <customer@example.com>\r\n"
            b"Subject: Quote request\r\n"
            b"Date: Tue, 15 Dec 2026 10:00:00 +0000\r\n"
            b"Message-ID: <read-message@example.com>\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
            b"Please send a quote."
        )

        class FakeImap:
            def __init__(self):
                self.search_args = []

            def login(self, *_args):
                pass

            def select(self, _mailbox, readonly=False):
                self.readonly = readonly
                return "OK", []

            def uid(self, command, *args):
                if command == "search":
                    self.search_args.append(args)
                    return "OK", [b""] if "UNSEEN" in args else [b"1"]
                if args[-1] == "(RFC822)":
                    return "OK", [(b"1 (RFC822)", raw_message)]
                return "OK", []

            def logout(self):
                pass

        client = FakeImap()
        with (
            patch("email_triage._email_config", return_value=("owner@example.com", "owner", "password")),
            patch("email_triage.imaplib.IMAP4_SSL", return_value=client),
        ):
            results = _fetch_recent_messages(limit=5, since_days=30, unread_only=False)

        self.assertTrue(client.readonly)
        self.assertIn("UNSEEN", client.search_args[0])
        self.assertNotIn("UNSEEN", client.search_args[1])
        self.assertEqual(results[0].message_id, "read-message@example.com")
        self.assertFalse(results[0].is_unread)
        self.assertEqual(results[0].received_at, "2026-12-15T10:00:00+00:00")
        with patch("email_triage._fetch_recent_messages", return_value=results):
            filtered = fetch_recent_messages(sender="CUSTOMER", subject="quote")
            no_matches = fetch_recent_messages(sender="missing")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(no_matches, [])

    def test_recent_search_skips_individually_broken_candidates(self):
        valid = self.candidate()
        missing_fields = SimpleNamespace(message_id="broken@example.com", sender="customer@example.com")
        with (
            patch("email_triage._fetch_recent_messages", return_value=[missing_fields, valid]),
            self.assertLogs("email_triage", level="ERROR") as logs,
        ):
            matches = fetch_recent_messages(sender="CUSTOMER")

        self.assertEqual(matches, [valid])
        self.assertIn("skipping it", "\n".join(logs.output))

    def test_recent_fetch_skips_a_message_that_cannot_be_parsed(self):
        class FakeImap:
            def login(self, *_args):
                pass

            def select(self, _mailbox, readonly=False):
                return "OK", []

            def uid(self, command, *args):
                if command == "search":
                    return "OK", [b"1 2"]
                if args[-1] == "(RFC822)":
                    return "OK", [(b"message", b"raw")]
                return "OK", []

            def logout(self):
                pass

        client = FakeImap()
        good = self.candidate(message_id="good@example.com")
        with (
            patch("email_triage._email_config", return_value=("owner@example.com", "owner", "password")),
            patch("email_triage.imaplib.IMAP4_SSL", return_value=client),
            patch("email_triage._from_raw", side_effect=[ValueError("broken message"), good]),
            self.assertLogs("email_triage", level="ERROR") as logs,
        ):
            results = _fetch_recent_messages(limit=5, since_days=30, unread_only=False)

        self.assertEqual(results, [good])
        self.assertIn("broken message", "\n".join(logs.output))

    def test_recent_check_returns_saved_pending_draft_without_reanalyzing(self):
        candidate = self.candidate()
        with (
            patch("email_triage._email_config", return_value=("owner@example.com", "owner", "password")),
            patch("email_triage.fetch_recent_messages", return_value=[candidate]),
            patch("email_triage._get_message_state", return_value={
                "status": "pending", "summary": "طلب عرض سعر", "draft": "سنرسل عرض السعر قريباً."
            }),
            patch("email_triage.analyze_critical_email") as analyze,
        ):
            outcomes = process_recent_emails()

        self.assertEqual(outcomes[0].status, "pending")
        self.assertEqual(outcomes[0].draft, "سنرسل عرض السعر قريباً.")
        analyze.assert_not_called()

    def test_auto_reply_does_not_send_on_read_messages(self):
        candidate = self.candidate(is_unread=False)
        with (
            patch.dict("os.environ", {"EMAIL_AUTO_REPLY": "true"}),
            patch("email_triage._email_config", return_value=("owner@example.com", "owner", "password")),
            patch("email_triage.fetch_recent_messages", return_value=[candidate]),
            patch("email_triage._get_message_state", return_value=None),
            patch("email_triage.process_candidate", return_value=EmailOutcome(candidate.message_id, "pending")) as process,
        ):
            process_recent_emails()

        self.assertFalse(process.call_args.kwargs["auto_reply"])

    def test_successful_reply_log_includes_timestamp(self):
        with patch("email_triage._update_message") as update:
            _mark_replied("message@example.com", summary="Important", draft="Thanks")

        kwargs = update.call_args.kwargs
        self.assertEqual(update.call_args.args, ("message@example.com", "replied"))
        self.assertTrue(kwargs["replied_at"].endswith("+00:00"))

    def test_recent_search_tool_is_owner_only_and_dispatched(self):
        tool_names = {item["function"]["name"] for item in llm_brain._task_tools()}
        self.assertIn("search_recent_emails", tool_names)

        with patch("llm_brain.tool_search_recent_emails", return_value="draft found") as search:
            denied = llm_brain._execute_tool("search_recent_emails", {"sender": "client@example.com"}, False)
            allowed = llm_brain._execute_tool(
                "search_recent_emails",
                {"sender": "client@example.com", "subject": "Quote", "days": 7},
                True,
            )

        self.assertIn("متاحة للمالك فقط", denied)
        self.assertEqual(allowed, "draft found")
        search.assert_called_once_with("client@example.com", "Quote", 7)

    def test_recent_search_tool_reports_found_and_not_found_results(self):
        from tools import tool_search_recent_emails

        with patch("email_triage.process_recent_emails", return_value=[EmailOutcome("mail-1", "replied")]):
            found = tool_search_recent_emails(sender="customer@example.com")
        with patch("email_triage.process_recent_emails", return_value=[]):
            missing = tool_search_recent_emails(sender="missing@example.com")

        self.assertIn("عثرت على 1 رسالة", found)
        self.assertIn("لم أعثر على رسائل", missing)

    def test_analysis_failure_is_logged_and_does_not_stop_later_messages(self):
        first, second = self.candidate(message_id="first@example.com"), self.candidate(message_id="second@example.com")
        with (
            patch("email_triage._email_config", return_value=("owner@example.com", "owner", "password")),
            patch("email_triage.fetch_recent_unread", return_value=[first, second]),
            patch("email_triage._claim_message", return_value=True),
            patch("email_triage._update_message") as update,
            patch("email_triage.analyze_critical_email", side_effect=[RuntimeError("provider unavailable"), None]),
            self.assertLogs("email_triage", level="ERROR") as logs,
        ):
            outcomes = process_unread_emails()

        self.assertEqual([outcome.status for outcome in outcomes], ["analysis_failed", "pending"])
        self.assertIn("provider unavailable", "\n".join(logs.output))
        update.assert_any_call("first@example.com", "analysis_failed")
        update.assert_any_call("second@example.com", "pending", summary=second.subject + ": " + second.body, draft="Thank you for contacting Roaya Alkhair. We have received your message and will review the details and follow up shortly.")


if __name__ == "__main__":
    unittest.main()
