import unittest
from unittest.mock import patch

from email_triage import EmailCandidate, process_candidate, should_ignore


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

    def test_noncritical_classification_never_sends_reply(self):
        candidate = self.candidate(subject="Weekly newsletter")
        with patch("email_triage._claim_message", return_value=True), patch("email_triage._update_message"), patch("email_triage.analyze_critical_email", return_value=None), patch("email_triage.send_email_reply") as send:
            result = process_candidate(candidate, own_address="owner@example.com", auto_reply=True)
        self.assertEqual(result.status, "not_critical")
        send.assert_not_called()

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


if __name__ == "__main__":
    unittest.main()
