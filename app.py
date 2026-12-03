"""Streamlit interface for the Northstar internal assistant."""

import streamlit as st

from company_assistant.actions import ActionError, ActionStore, decide_action
from company_assistant.agent import answer_with_agent
from company_assistant.api import EMPLOYEES
from company_assistant.feedback import FeedbackRecord, save_feedback
from company_assistant.models import Answer
from company_assistant.service import (
    answer_with_retrieval,
    github_source_status,
    index_status,
    semantic_index,
)

STATUS_LABELS = {
    "answered": ("Answered", st.success),
    "evidence_found": ("Evidence found (no AI answer)", st.info),
    "insufficient_evidence": ("Not enough evidence", st.warning),
    "forbidden": ("Not permitted", st.error),
    "error": ("Error", st.error),
}
action_store = ActionStore()


def render_answer(answer: Answer) -> None:
    """Render the complete answer so citations survive Streamlit reruns."""

    label, show = STATUS_LABELS.get(answer.status, (answer.status, st.info))
    st.caption(f"Status: **{label}** | Retrieval: `{answer.retrieval_mode}`")
    st.markdown(answer.text)
    for warning in answer.warnings:
        show_warning = st.warning if answer.status != "error" else st.error
        show_warning(warning, icon="⚠️")
    if answer.inferences:
        st.caption("Inferences (not stated directly in a source): " + " ".join(answer.inferences))
    if answer.citations:
        with st.expander(f"Sources ({len(answer.citations)})"):
            for citation in answer.citations:
                date = (
                    citation.occurred_at.date().isoformat()
                    if citation.occurred_at
                    else "No date"
                )
                title = (
                    f"[{citation.title}]({citation.source_path})"
                    if citation.source_path.startswith("https://")
                    else f"{citation.title} — `{citation.source_path}`"
                )
                st.markdown(
                    f"- **{citation.source_id}** - {title} "
                    f"(`{citation.source_type}`, {date})"
                )
    with st.expander("Tool trace"):
        for step in answer.trace:
            st.markdown(f"- {step}")
    if answer.action_proposal:
        st.info(
            f"Drafted action **{answer.action_proposal.proposal_id}** is waiting for "
            "your decision below. Nothing has been sent."
        )
    render_feedback(answer)


def render_feedback(answer: Answer) -> None:
    """Useful / not-useful control with an optional reason category."""

    if not answer.answer_id:
        return
    given = st.session_state.setdefault("feedback_given", {})
    if answer.answer_id in given:
        st.caption(f"Feedback recorded: {given[answer.answer_id]}. Thank you.")
        return
    useful_col, not_useful_col, reason_col = st.columns([1, 1, 2])
    reason = reason_col.selectbox(
        "Reason (if not useful)",
        options=["none", "wrong", "outdated", "missing_source", "too_vague", "other"],
        key=f"reason-{answer.answer_id}",
        label_visibility="collapsed",
    )
    rating = None
    if useful_col.button("👍 Useful", key=f"up-{answer.answer_id}"):
        rating = "useful"
    if not_useful_col.button("👎 Not useful", key=f"down-{answer.answer_id}"):
        rating = "not_useful"
    if rating:
        save_feedback(
            FeedbackRecord(
                answer_id=answer.answer_id,
                rating=rating,
                reason=reason if rating == "not_useful" else "none",
                retrieval_mode=answer.retrieval_mode,
                answer_status=answer.status,
                employee_role=EMPLOYEES[st.session_state.employee_id].role,
            )
        )
        given[answer.answer_id] = rating
        st.rerun()


def render_pending_actions(employee_id: str) -> None:
    """Approval controls, separate from the chat input."""

    proposal_ids = st.session_state.get("proposal_ids", [])
    if not proposal_ids:
        return
    st.divider()
    st.subheader("Actions awaiting your decision")
    for proposal_id in proposal_ids:
        proposal = action_store.get(proposal_id)
        if proposal is None:
            continue
        with st.container(border=True):
            st.markdown(
                f"**{proposal.proposal_id}** · `{proposal.action_type}` · "
                f"status: **{proposal.status}**"
            )
            st.markdown(f"**Destination:** `{proposal.destination}`")
            st.caption(f"Evidence: {proposal.payload.get('evidence') or 'none'}")
            st.caption(f"Expected effect: {proposal.payload.get('expected_effect')}")
            if proposal.status != "pending_approval":
                st.text(f"Subject: {proposal.payload.get('subject')}")
                st.text(str(proposal.payload.get("body")))
                continue
            subject = st.text_input(
                "Subject", value=str(proposal.payload.get("subject")), key=f"s-{proposal_id}"
            )
            body = st.text_area(
                "Body", value=str(proposal.payload.get("body")), key=f"b-{proposal_id}", height=160
            )
            approve, edit, reject = st.columns(3)
            decision, edits = None, None
            if approve.button("Approve & send (simulated)", key=f"a-{proposal_id}", type="primary"):
                decision = "approve"
            if edit.button("Save edits", key=f"e-{proposal_id}"):
                decision, edits = "edit", {"subject": subject, "body": body}
            if reject.button("Reject", key=f"r-{proposal_id}"):
                decision = "reject"
            if decision:
                try:
                    decide_action(action_store, proposal_id, decision, EMPLOYEES[employee_id], edits)
                except ActionError as error:
                    st.error(str(error))
                else:
                    st.rerun()


st.set_page_config(page_title="Northstar Assistant", page_icon="N", layout="centered")
st.title("Northstar Internal Assistant")
st.caption("Customer Commitment Checker · permission-aware company knowledge prototype")

employee_id = st.selectbox(
    "Fictional employee profile",
    options=list(EMPLOYEES),
    format_func=lambda key: f"{EMPLOYEES[key].display_name} - {EMPLOYEES[key].role}",
)
if st.session_state.get("employee_id") != employee_id:
    # A new identity never inherits another employee's conversation.
    st.session_state.employee_id = employee_id
    st.session_state.messages = []

with st.sidebar:
    st.header("System status")
    engine = st.radio(
        "Answer engine",
        options=["agent", "evidence"],
        format_func=lambda key: {
            "agent": "AI agent (Groq)",
            "evidence": "Evidence list only (no AI)",
        }[key],
    )
    retrieval_mode = st.radio(
        "Search mode",
        options=["semantic", "hybrid", "lexical"],
        help="Semantic (default) matches meaning; lexical matches exact words; "
        "hybrid combines both rankings.",
    )
    indexed = index_status()
    if indexed and indexed.last_indexed_at:
        st.caption(
            f"Index: {indexed.chunk_count} chunks from {indexed.source_count} sources "
            f"({indexed.strategy}), last indexed "
            f"{indexed.last_indexed_at:%Y-%m-%d %H:%M} UTC"
        )
    else:
        st.caption("Index: not built yet; it is built on the first semantic search.")
    github = github_source_status()
    show_status = {"live": st.success, "fallback": st.warning}.get(github.mode, st.info)
    show_status(
        f"**GitHub source: {github.mode}**\n\n{github.message}\n\n"
        f"Live issues: {github.live_issue_count} | "
        f"Local issues: {github.local_issue_count}\n\n"
        f"Checked: {github.checked_at:%Y-%m-%d %H:%M} UTC"
    )
    if st.button("Clear conversation"):
        st.session_state.messages = []
        st.rerun()

for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        if message["role"] == "user":
            st.markdown(message["content"])
        else:
            render_answer(Answer.model_validate(message["answer"]))

render_pending_actions(employee_id)

if question := st.chat_input("Ask about customer commitments, refunds, cases, or releases"):
    history = [
        {
            "role": m["role"],
            "content": m["content"] if m["role"] == "user" else m["answer"]["text"],
        }
        for m in st.session_state.messages
    ]
    st.session_state.messages.append({"role": "user", "content": question})
    employee = EMPLOYEES[employee_id]
    with st.spinner("Checking permitted sources..."):
        if engine == "agent":
            answer = answer_with_agent(
                question, employee, retrieval_mode, history,
                index=semantic_index(), action_store=action_store,
            )
        else:
            answer = answer_with_retrieval(question, employee, retrieval_mode)
    st.session_state.messages.append(
        {"role": "assistant", "answer": answer.model_dump(mode="json")}
    )
    if answer.action_proposal:
        st.session_state.setdefault("proposal_ids", []).append(
            answer.action_proposal.proposal_id
        )
    st.rerun()
