"""FastAPI boundary for the internal assistant application layer."""

from typing import Literal

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

from company_assistant.connectors import GitHubSourceStatus
from company_assistant.evaluation.cases import ConversationTurn
from company_assistant.indexing import IndexStatus
from company_assistant.models import (
    ActionProposal,
    Answer,
    EmployeeContext,
    EmployeeRole,
    RetrievalMode,
)

app = FastAPI(title="Northstar Internal Assistant", version="0.2.0")

EMPLOYEES = {
    "maya": EmployeeContext(
        employee_id="maya", display_name="Maya Chen", role="customer_success"
    ),
    "leo": EmployeeContext(
        employee_id="leo", display_name="Leo Martins", role="engineering"
    ),
    "priya": EmployeeContext(
        employee_id="priya", display_name="Priya Shah", role="people_operations"
    ),
    "omar": EmployeeContext(
        employee_id="omar", display_name="Omar Haddad", role="finance"
    ),
}


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    employee_id: str
    conversation_id: str | None = None
    retrieval_mode: RetrievalMode = "semantic"
    engine: Literal["agent", "evidence"] = "agent"
    conversation_history: list[ConversationTurn] = Field(default_factory=list, max_length=12)


class DecisionRequest(BaseModel):
    employee_id: str
    decision: Literal["approve", "reject", "edit"]
    edits: dict[str, str] | None = None


class ActionView(BaseModel):
    proposal: ActionProposal
    audit: list[dict]


class HealthResponse(BaseModel):
    status: str
    employee_roles: list[EmployeeRole]


def _employee(employee_id: str) -> EmployeeContext:
    employee = EMPLOYEES.get(employee_id)
    if employee is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Unknown employee profile.")
    return employee


@app.get("/health")
def health() -> HealthResponse:
    """Return a small readiness response without calling a model."""

    return HealthResponse(
        status="ok",
        employee_roles=["customer_success", "engineering", "people_operations", "finance"],
    )


@app.post("/ask", response_model=Answer)
def ask(request: AskRequest) -> Answer:
    """Answer with the bounded agent, or list evidence without a model."""

    from company_assistant.agent import answer_with_agent
    from company_assistant.service import answer_with_retrieval, semantic_index

    employee = _employee(request.employee_id)
    if request.engine == "evidence":
        return answer_with_retrieval(request.question, employee, request.retrieval_mode)
    history = [turn.model_dump() for turn in request.conversation_history]
    return answer_with_agent(
        request.question, employee, request.retrieval_mode, history, index=semantic_index()
    )


@app.get("/actions/{proposal_id}", response_model=ActionView)
def get_action(proposal_id: str, employee_id: str) -> ActionView:
    """Show a proposal and its audit trail to the employee who requested it."""

    from company_assistant.actions import ActionStore

    store = ActionStore()
    proposal = store.get(proposal_id)
    if proposal is None or proposal.requested_by != _employee(employee_id).employee_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Unknown proposal.")
    return ActionView(proposal=proposal, audit=store.audit_log(proposal_id))


@app.post("/actions/{proposal_id}/decision", response_model=ActionProposal)
def decide(proposal_id: str, request: DecisionRequest) -> ActionProposal:
    """Separate human decision: approve, edit, or reject a pending proposal."""

    from company_assistant.actions import ActionError, ActionStore, decide_action

    try:
        return decide_action(
            ActionStore(), proposal_id, request.decision,
            _employee(request.employee_id), request.edits,
        )
    except ActionError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from None


class FeedbackRequest(BaseModel):
    employee_id: str
    answer_id: str = Field(pattern=r"^ANS-[0-9a-f]{10}$")
    rating: Literal["useful", "not_useful"]
    reason: Literal["none", "wrong", "outdated", "missing_source", "too_vague", "other"] = "none"
    retrieval_mode: RetrievalMode
    answer_status: Literal[
        "evidence_found", "answered", "insufficient_evidence", "forbidden", "error"
    ]


@app.post("/feedback", status_code=status.HTTP_201_CREATED)
def feedback(request: FeedbackRequest) -> dict[str, str]:
    """Store minimal feedback (no question or answer text)."""

    from company_assistant.feedback import FeedbackRecord, save_feedback

    employee = _employee(request.employee_id)
    save_feedback(
        FeedbackRecord(
            answer_id=request.answer_id,
            rating=request.rating,
            reason=request.reason,
            retrieval_mode=request.retrieval_mode,
            answer_status=request.answer_status,
            employee_role=employee.role,
        )
    )
    return {"status": "recorded"}


@app.get("/feedback/summary")
def feedback_summary() -> dict[str, object]:
    """Aggregate useful / not-useful counts for the evaluation view."""

    from company_assistant.feedback import feedback_summary as summarize

    return summarize()


@app.get("/index/status", response_model=IndexStatus | None)
def semantic_index_status() -> IndexStatus | None:
    """Show when the semantic index was last synchronized."""

    from company_assistant.service import index_status

    return index_status()


@app.get("/sources/github", response_model=GitHubSourceStatus)
def github_status() -> GitHubSourceStatus:
    """Show whether GitHub issues come from the live API or the local fallback."""

    from company_assistant.service import github_source_status

    return github_source_status()
