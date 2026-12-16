import unittest
from unittest.mock import patch

from email_triage import EmailCandidate, _claim_message, process_candidate, process_unread_emails, should_ignore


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
