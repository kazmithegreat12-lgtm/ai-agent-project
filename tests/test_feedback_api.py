"""Feedback storage and the offline API endpoints (no model calls)."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from company_assistant import feedback
from company_assistant.api import app

client = TestClient(app)


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path = Path(self.tmp.name) / "feedback.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, rating, reason="none"):
        return feedback.FeedbackRecord(
            answer_id="ANS-0123456789", rating=rating, reason=reason,
            retrieval_mode="semantic", answer_status="answered",
            employee_role="customer_success",
        )

    def test_summary_counts_and_reasons(self):
        feedback.save_feedback(self.record("useful"), self.path)
        feedback.save_feedback(self.record("not_useful", "outdated"), self.path)
        summary = feedback.feedback_summary(self.path)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["useful_rate"], 0.5)
        self.assertEqual(summary["not_useful_reasons"], {"outdated": 1})

    def test_only_minimal_fields_are_stored(self):
        feedback.save_feedback(self.record("useful"), self.path)
        stored = self.path.read_text(encoding="utf-8")
        for field in ("question", "text", "conversation", "employee_id"):
            self.assertNotIn(f'"{field}"', stored)

    def test_invalid_records_are_rejected(self):
        with self.assertRaises(ValidationError):
            feedback.FeedbackRecord(
                answer_id="not-an-id", rating="useful", retrieval_mode="semantic",
                answer_status="answered", employee_role="finance",
            )

    def test_feedback_endpoint_and_unknown_employee(self):
        body = {
            "employee_id": "maya", "answer_id": "ANS-0123456789", "rating": "useful",
            "retrieval_mode": "semantic", "answer_status": "answered",
        }
        with patch.object(feedback, "FEEDBACK_PATH", self.path):
            response = client.post("/feedback", json=body)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(feedback.feedback_summary(self.path)["total"], 1)
        response = client.post("/feedback", json={**body, "employee_id": "mallory"})
        self.assertEqual(response.status_code, 403)


class OfflineEndpointTests(unittest.TestCase):
    def test_health_needs_no_model(self):
        response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")

    def test_unknown_employee_cannot_ask(self):
        response = client.post("/ask", json={"question": "hi", "employee_id": "mallory"})
        self.assertEqual(response.status_code, 403)

    def test_decision_on_unknown_proposal_is_rejected(self):
        response = client.post(
            "/actions/ACT-00000000/decision",
            json={"employee_id": "maya", "decision": "approve"},
        )
        self.assertEqual(response.status_code, 409)


if __name__ == "__main__":
    unittest.main()
