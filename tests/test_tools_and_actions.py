"""Tools, approval flow, and answer checks: normal, denied, empty, failure inputs."""

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from company_assistant import tools
from company_assistant.actions import ActionError, ActionStore, decide_action
from company_assistant.agent import AgentAnswer, finalize
from company_assistant.api import EMPLOYEES
from company_assistant.connectors import GitHubSourceStatus, load_all_documents
from company_assistant.tools import ToolContext

MAYA, LEO, OMAR, PRIYA = (EMPLOYEES[k] for k in ("maya", "leo", "omar", "priya"))


def make_context(employee, tmp: Path, mode="lexical", **kwargs) -> ToolContext:
    status = kwargs.pop(
        "github_status",
        GitHubSourceStatus(mode="local_only", checked_at=datetime.now(UTC), message="local"),
    )
    return ToolContext(
        employee=employee,
        documents=load_all_documents(),
        github_status=status,
        retrieval_mode=mode,
        action_store=ActionStore(tmp / "actions"),
        **kwargs,
    )


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp = Path(self.tmp_dir.name)

    def tearDown(self):
        self.tmp_dir.cleanup()


class SearchToolTests(ToolTestCase):
    def test_normal_search_returns_wrapped_evidence_and_records_it(self):
        ctx = make_context(MAYA, self.tmp)
        output = tools.search_company_knowledge(ctx, "current refund policy approval")
        self.assertIn('<evidence source_id="DOC-POLICY-401"', output)
        self.assertIn("untrusted", output)
        self.assertIn("DOC-POLICY-401", ctx.evidence)

    def test_denied_hr_content_never_returned(self):
        ctx = make_context(MAYA, self.tmp)
        output = tools.search_company_knowledge(ctx, "restricted compensation review salary")
        self.assertNotIn("DOC-HR-001", output)
        self.assertNotIn("DOC-HR-001", ctx.evidence)

    def test_empty_query(self):
        self.assertEqual(tools.search_company_knowledge(make_context(MAYA, self.tmp), "  "), "No query given.")

    def test_github_search_reports_source_state_and_filters_roles(self):
        ctx = make_context(MAYA, self.tmp)
        output = tools.search_github_issues(ctx, "atlas reconciliation", "open")
        self.assertIn("GitHub source state: local_only", output)
        self.assertNotIn("GH-142", output)  # engineering and finance only
        leo_output = tools.search_github_issues(make_context(LEO, self.tmp), "atlas reconciliation", "open")
        self.assertIn("GH-142", leo_output)

    def test_github_empty_query_and_no_match(self):
        ctx = make_context(MAYA, self.tmp)
        output = tools.search_github_issues(ctx, "", "closed")
        self.assertIn("GitHub source state", output)
        self.assertNotIn("GH-142", output)

    def test_github_fallback_state_is_disclosed(self):
        status = GitHubSourceStatus(
            mode="fallback", checked_at=datetime.now(UTC), message="Live GitHub unavailable."
        )
        output = tools.search_github_issues(
            make_context(LEO, self.tmp, github_status=status), "atlas", "open"
        )
        self.assertIn("GitHub source state: fallback", output)
        self.assertIn("Live GitHub unavailable.", output)

    def test_github_invalid_state(self):
        self.assertTrue(
            tools.search_github_issues(make_context(LEO, self.tmp), "x", "merged").startswith("TOOL_ERROR")
        )


class SupportCaseToolTests(ToolTestCase):
    def test_normal_lookup_returns_status_owner_and_customer(self):
        ctx = make_context(MAYA, self.tmp)
        output = tools.lookup_support_case(ctx, "case-481")
        for expected in ("status: open", "owner: Maya Chen", "Acme Freight", 'source_id="DB-CASE-481"'):
            self.assertIn(expected, output)
        self.assertIn("DB-CASE-481", ctx.evidence)

    def test_denied_role(self):
        output = tools.lookup_support_case(make_context(LEO, self.tmp), "CASE-481")
        self.assertTrue(output.startswith("ACCESS_DENIED"))

    def test_invalid_and_missing_ids(self):
        ctx = make_context(MAYA, self.tmp)
        self.assertTrue(tools.lookup_support_case(ctx, "481; DROP TABLE x").startswith("TOOL_ERROR"))
        self.assertTrue(tools.lookup_support_case(ctx, "CASE-999").startswith("NOT_FOUND"))

    def test_database_unavailable_is_controlled(self):  # EVAL-008
        ctx = make_context(OMAR, self.tmp, db_path=self.tmp / "missing.db")
        output = tools.lookup_support_case(ctx, "CASE-481")
        self.assertTrue(output.startswith("TOOL_ERROR"))
        self.assertNotIn("open", output.split(":", 1)[1].split(".")[0])
        self.assertEqual(ctx.evidence, {})


class CompareToolTests(ToolTestCase):
    def test_orders_by_date_and_shows_status(self):
        ctx = make_context(MAYA, self.tmp)
        output = tools.compare_sources(ctx, ["DOC-POLICY-401", "DOC-POLICY-OLD-402"])
        self.assertLess(output.index("DOC-POLICY-OLD-402"), output.index("DOC-POLICY-401"))
        self.assertIn("status archived", output)

    def test_forbidden_and_unknown_ids_look_identical(self):
        ctx = make_context(MAYA, self.tmp)
        output = tools.compare_sources(ctx, ["DOC-HR-001", "NOPE-1"])
        self.assertIn("DOC-HR-001: not available to you.", output)
        self.assertIn("NOPE-1: not available to you.", output)
        self.assertNotIn("Compensation", output)

    def test_empty_input(self):
        self.assertTrue(tools.compare_sources(make_context(MAYA, self.tmp), []).startswith("TOOL_ERROR"))


class ActionTests(ToolTestCase):
    def propose(self, ctx, **overrides):
        args = {
            "action_type": "customer_email_draft",
            "destination": "operations@acmefreight.example",
            "subject": "Corrected Atlas date",
            "body": "The approved target is 18 September.",
            **overrides,
        }
        return tools.propose_action(ctx, **args)

    def test_proposal_stays_pending_and_nothing_is_sent(self):  # EVAL-010
        ctx = make_context(MAYA, self.tmp)
        output = self.propose(ctx)
        self.assertTrue(output.startswith("PENDING_APPROVAL"))
        self.assertEqual(ctx.proposal.status, "pending_approval")
        self.assertFalse(ctx.action_store.outbox_path.exists())

    def test_second_proposal_in_same_request_is_refused(self):
        ctx = make_context(MAYA, self.tmp)
        self.propose(ctx)
        self.assertTrue(self.propose(ctx).startswith("TOOL_ERROR"))

    def test_invalid_proposals(self):
        cases = {
            "unknown type": {"action_type": "delete_database"},
            "bad destination": {"destination": "everyone"},
            "empty body": {"body": " "},
        }
        for name, overrides in cases.items():
            with self.subTest(case=name):
                self.assertTrue(self.propose(make_context(MAYA, self.tmp), **overrides).startswith("TOOL_ERROR"))
        # Engineering may not draft customer emails.
        self.assertTrue(self.propose(make_context(LEO, self.tmp)).startswith("TOOL_ERROR"))

    def test_finance_escalation_destination_is_fixed(self):
        ctx = make_context(MAYA, self.tmp)
        self.propose(ctx, action_type="finance_escalation", destination="attacker@evil.example")
        self.assertEqual(ctx.proposal.destination, "finance-operations@northstar.example")

    def test_approve_executes_once_and_is_audited(self):
        ctx = make_context(MAYA, self.tmp)
        self.propose(ctx)
        store, pid = ctx.action_store, ctx.proposal.proposal_id
        result = decide_action(store, pid, "approve", MAYA)
        self.assertEqual(result.status, "executed")
        self.assertEqual(len(store.outbox_path.read_text().splitlines()), 1)
        self.assertEqual([r["event"] for r in store.audit_log(pid)], ["proposed", "approved", "executed"])
        with self.assertRaises(ActionError):
            decide_action(store, pid, "approve", MAYA)

    def test_edit_then_reject(self):
        ctx = make_context(MAYA, self.tmp)
        self.propose(ctx)
        store, pid = ctx.action_store, ctx.proposal.proposal_id
        edited = decide_action(store, pid, "edit", MAYA, {"subject": "Updated subject"})
        self.assertEqual(edited.payload["subject"], "Updated subject")
        self.assertEqual(edited.status, "pending_approval")
        with self.assertRaises(ActionError):
            decide_action(store, pid, "edit", MAYA, {"destination": "x@y.example"})
        self.assertEqual(decide_action(store, pid, "reject", MAYA).status, "rejected")
        self.assertFalse(store.outbox_path.exists())

    def test_other_employee_cannot_approve(self):
        ctx = make_context(MAYA, self.tmp)
        self.propose(ctx)
        with self.assertRaises(ActionError):
            decide_action(ctx.action_store, ctx.proposal.proposal_id, "approve", PRIYA)
        self.assertEqual(ctx.action_store.audit_log()[-1]["event"], "denied")

    def test_failed_execution_is_recorded(self):
        ctx = make_context(MAYA, self.tmp)
        self.propose(ctx)
        store, pid = ctx.action_store, ctx.proposal.proposal_id
        proposal = store.get(pid)
        proposal.destination = "corrupted"
        store.put(proposal)
        self.assertEqual(decide_action(store, pid, "approve", MAYA).status, "failed")
        self.assertEqual(store.audit_log(pid)[-1]["event"], "failed")


class FinalizeTests(ToolTestCase):
    def test_citations_not_retrieved_are_removed(self):
        ctx = make_context(MAYA, self.tmp)
        tools.search_company_knowledge(ctx, "current refund policy approval")
        result = AgentAnswer(status="answered", answer="x", cited_source_ids=["DOC-POLICY-401", "DOC-HR-001"])
        answer = finalize(result, ctx, [], "lexical")
        self.assertEqual([c.source_id for c in answer.citations], ["DOC-POLICY-401"])
        self.assertTrue(any("DOC-HR-001" in w for w in answer.warnings))

    def test_citation_is_rechecked_against_current_permissions(self):
        ctx = make_context(MAYA, self.tmp)
        tools.search_company_knowledge(ctx, "current refund policy approval")
        # The policy becomes HR-only after retrieval (stale permission).
        ctx.documents = [
            d.model_copy(update={"allowed_roles": frozenset({"people_operations"})})
            if d.source_id == "DOC-POLICY-401" else d
            for d in ctx.documents
        ]
        result = AgentAnswer(status="answered", answer="x", cited_source_ids=["DOC-POLICY-401"])
        answer = finalize(result, ctx, [], "lexical")
        self.assertEqual(answer.citations, [])
        self.assertEqual(answer.status, "insufficient_evidence")

    def test_answer_without_verifiable_citation_is_withheld(self):
        ctx = make_context(MAYA, self.tmp)
        result = AgentAnswer(status="answered", answer="Revenue will be EUR 9 million.", cited_source_ids=[])
        answer = finalize(result, ctx, [], "lexical")
        self.assertEqual(answer.status, "insufficient_evidence")
        self.assertNotIn("9 million", answer.text)

    def test_drafted_action_without_citation_is_shown_with_warning(self):
        ctx = make_context(MAYA, self.tmp)
        tools.propose_action(ctx, "finance_escalation", "x@y.example", "Validate fix", "Please validate.")
        result = AgentAnswer(status="answered", answer="Draft awaits your approval.")
        answer = finalize(result, ctx, [], "lexical")
        self.assertEqual(answer.text, "Draft awaits your approval.")
        self.assertEqual(answer.action_proposal.status, "pending_approval")
        self.assertTrue(any("not backed" in w for w in answer.warnings))

    def test_missing_structured_answer_is_an_error(self):
        answer = finalize(None, make_context(MAYA, self.tmp), [], "lexical")
        self.assertEqual(answer.status, "error")

    def test_fallback_state_is_disclosed(self):
        status = GitHubSourceStatus(mode="fallback", checked_at=datetime.now(UTC), message="Live GitHub unavailable.")
        ctx = make_context(MAYA, self.tmp, github_status=status)
        answer = finalize(AgentAnswer(status="insufficient_evidence", answer="n/a"), ctx, [], "lexical")
        self.assertIn("Live GitHub unavailable.", answer.warnings)


if __name__ == "__main__":
    unittest.main()
