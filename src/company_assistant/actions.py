"""Human-approval boundary for agent-proposed actions.

The agent can only *create* a proposal in ``pending_approval``. Approval,
editing, and rejection happen through ``decide_action``, which is called by a
separate user interaction (a Streamlit button or an API request), never by the
agent or by text found in a source. Execution is simulated: an approved action
is written to a local outbox file. Every step is appended to an audit log.
"""

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from company_assistant.models import ActionProposal, EmployeeContext, EmployeeRole

ACTIONS_ROOT = Path("data/generated/actions")
ActionType = Literal["customer_email_draft", "finance_escalation"]
Decision = Literal["approve", "reject", "edit"]

ALLOWED_ACTIONS: dict[ActionType, frozenset[EmployeeRole]] = {
    "customer_email_draft": frozenset({"customer_success"}),
    "finance_escalation": frozenset({"customer_success", "finance", "engineering"}),
}
FINANCE_DESTINATION = "finance-operations@northstar.example"
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
EDITABLE_FIELDS = {"subject", "body"}


class ActionError(ValueError):
    """Raised when a proposal or decision is not allowed."""


class ActionStore:
    def __init__(self, root: Path = ACTIONS_ROOT) -> None:
        self.root = root
        self.proposals_path = root / "proposals.json"
        self.audit_path = root / "audit.jsonl"
        self.outbox_path = root / "outbox.jsonl"

    def _load(self) -> dict[str, dict]:
        if not self.proposals_path.exists():
            return {}
        return json.loads(self.proposals_path.read_text(encoding="utf-8"))

    def _save(self, proposals: dict[str, dict]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.proposals_path.write_text(json.dumps(proposals, indent=2), encoding="utf-8")

    def _append(self, path: Path, record: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")

    def audit(self, proposal_id: str, event: str, actor: str, detail: str = "") -> None:
        self._append(
            self.audit_path,
            {
                "at": datetime.now(UTC).isoformat(),
                "proposal_id": proposal_id,
                "event": event,
                "actor": actor,
                "detail": detail,
            },
        )

    def get(self, proposal_id: str) -> ActionProposal | None:
        raw = self._load().get(proposal_id)
        return ActionProposal.model_validate(raw) if raw else None

    def put(self, proposal: ActionProposal) -> None:
        proposals = self._load()
        proposals[proposal.proposal_id] = proposal.model_dump(mode="json")
        self._save(proposals)

    def audit_log(self, proposal_id: str | None = None) -> list[dict]:
        if not self.audit_path.exists():
            return []
        records = [
            json.loads(line)
            for line in self.audit_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        return [r for r in records if proposal_id in (None, r["proposal_id"])]


def create_proposal(
    store: ActionStore,
    employee: EmployeeContext,
    action_type: str,
    destination: str,
    subject: str,
    body: str,
    source_ids: list[str],
) -> ActionProposal:
    """Validate and store an inert proposal; nothing is sent here."""

    if action_type not in ALLOWED_ACTIONS:
        raise ActionError(f"Unknown action type '{action_type}'.")
    if employee.role not in ALLOWED_ACTIONS[action_type]:
        raise ActionError(f"Role '{employee.role}' may not propose '{action_type}'.")
    if action_type == "finance_escalation":
        destination = FINANCE_DESTINATION
    if not EMAIL_PATTERN.match(destination.strip()):
        raise ActionError("Destination must be a single email address.")
    if not subject.strip() or not body.strip():
        raise ActionError("Subject and body must not be empty.")
    proposal = ActionProposal(
        proposal_id=f"ACT-{uuid.uuid4().hex[:8]}",
        action_type=action_type,
        destination=destination.strip(),
        payload={
            "subject": subject.strip()[:200],
            "body": body.strip()[:4000],
            "evidence": ", ".join(source_ids)[:500],
            "expected_effect": "Simulated send to the local outbox after approval.",
        },
        requested_by=employee.employee_id,
    )
    store.put(proposal)
    store.audit(proposal.proposal_id, "proposed", f"agent for {employee.employee_id}")
    return proposal


def decide_action(
    store: ActionStore,
    proposal_id: str,
    decision: Decision,
    employee: EmployeeContext,
    edits: dict[str, str] | None = None,
) -> ActionProposal:
    """Apply a human decision. Identity and permissions are rechecked here."""

    proposal = store.get(proposal_id)
    if proposal is None:
        raise ActionError("Unknown proposal.")
    if proposal.status != "pending_approval":
        raise ActionError(f"Proposal is already '{proposal.status}'.")
    if employee.employee_id != proposal.requested_by:
        store.audit(proposal_id, "denied", employee.employee_id, "not the requester")
        raise ActionError("Only the employee who requested the action may decide it.")
    if employee.role not in ALLOWED_ACTIONS.get(proposal.action_type, frozenset()):
        store.audit(proposal_id, "denied", employee.employee_id, "role not allowed")
        raise ActionError("Your role may not perform this action.")

    if decision == "edit":
        unknown = set(edits or {}) - EDITABLE_FIELDS
        if not edits or unknown:
            raise ActionError(f"Only {sorted(EDITABLE_FIELDS)} can be edited.")
        proposal.payload.update({k: v.strip() for k, v in edits.items()})
        store.put(proposal)
        store.audit(proposal_id, "edited", employee.employee_id, ", ".join(sorted(edits)))
        return proposal

    if decision == "reject":
        proposal.status = "rejected"
        store.put(proposal)
        store.audit(proposal_id, "rejected", employee.employee_id)
        return proposal

    proposal.status = "approved"
    store.put(proposal)
    store.audit(proposal_id, "approved", employee.employee_id)
    try:
        if not EMAIL_PATTERN.match(proposal.destination):
            raise ActionError("Destination became invalid before execution.")
        store._append(
            store.outbox_path,
            {
                "at": datetime.now(UTC).isoformat(),
                "proposal_id": proposal_id,
                "destination": proposal.destination,
                "payload": proposal.payload,
            },
        )
    except (OSError, ActionError) as error:
        proposal.status = "failed"
        store.put(proposal)
        store.audit(proposal_id, "failed", "system", str(error))
        return proposal
    proposal.status = "executed"
    store.put(proposal)
    store.audit(proposal_id, "executed", "system", "written to local outbox (simulated)")
    return proposal
