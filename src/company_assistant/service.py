"""Interface-independent baseline assistant service."""

import uuid
from functools import lru_cache
from pathlib import Path
from textwrap import shorten

from company_assistant.connectors import (
    GitHubSourceStatus,
    load_all_documents,
    load_all_documents_with_live,
)
from company_assistant.indexing import IndexStatus, SemanticIndex
from company_assistant.models import (
    Answer,
    Citation,
    EmployeeContext,
    RetrievalMode,
    SearchResult,
)
from company_assistant.search import run_search


def _excerpt(content: str, width: int = 240) -> str:
    """Create a compact readable preview without cutting a word in half."""

    normalized = " ".join(content.split())
    return shorten(normalized, width=width, placeholder="...")


@lru_cache(maxsize=1)
def semantic_index() -> SemanticIndex:
    """One index object per process; the embedding model loads lazily."""

    return SemanticIndex()


def _evidence_answer(
    results: list[SearchResult], mode: RetrievalMode, trace: list[str]
) -> Answer:
    if not results:
        return Answer(
            status="insufficient_evidence",
            text="I could not find permitted evidence for this question.",
            retrieval_mode=mode,
            trace=trace,
            answer_id=f"ANS-{uuid.uuid4().hex[:10]}",
        )
    evidence_lines = [
        f"- {result.document.title}: {_excerpt(result.document.content)}"
        for result in results
    ]
    citations = [
        Citation(
            source_id=result.document.source_id,
            title=result.document.title,
            source_type=result.document.source_type,
            source_path=result.document.source_path,
            occurred_at=result.document.occurred_at,
        )
        for result in results
    ]
    return Answer(
        status="evidence_found",
        text="Evidence found:\n" + "\n".join(evidence_lines),
        retrieval_mode=mode,
        answer_id=f"ANS-{uuid.uuid4().hex[:10]}",
        citations=citations,
        trace=[
            *trace,
            f"Returned {len(results)} {mode} results",
            "No language model or agent was used",
        ],
    )


def answer_with_baseline(
    question: str,
    employee: EmployeeContext,
    data_root: Path = Path("data/raw"),
    include_live_github: bool = False,
) -> Answer:
    """Return extractive evidence from the deterministic lexical baseline.

    Kept unchanged in behavior as the comparison point. With
    ``include_live_github`` the live GitHub issues (or the local fallback) are
    added and the source state is reported in the trace.
    """

    if include_live_github:
        return answer_with_retrieval(question, employee, "lexical", data_root)
    documents = load_all_documents(data_root)
    results = run_search("lexical", question, employee, documents)
    trace = ["Loaded local exports", f"Applied role filter for {employee.role}"]
    return _evidence_answer(results, "lexical", trace)


def answer_with_retrieval(
    question: str,
    employee: EmployeeContext,
    mode: RetrievalMode = "lexical",
    data_root: Path = Path("data/raw"),
) -> Answer:
    """Return extractive evidence using the selected retrieval mode."""

    documents, github = load_all_documents_with_live(data_root)
    trace = [
        "Loaded local exports",
        f"GitHub source: {github.mode} - {github.message}",
    ]
    index = None
    if mode != "lexical":
        index = semantic_index()
        try:
            summary = index.sync(documents)
        except RuntimeError as error:
            return Answer(
                status="error",
                text=f"The semantic index is unavailable: {error}",
                retrieval_mode=mode,
                trace=trace,
            )
        trace.append(
            f"Index synced: {summary['upserted']} upserted, "
            f"{summary['deleted']} deleted, {summary['total_chunks']} chunks"
        )
    trace.append(f"Applied role filter for {employee.role} before retrieval")
    results = run_search(mode, question, employee, documents, index)
    return _evidence_answer(results, mode, trace)


def github_source_status(data_root: Path = Path("data/raw")) -> GitHubSourceStatus:
    """Report the current GitHub source state without exposing credentials."""

    _, status = load_all_documents_with_live(data_root)
    return status


def index_status() -> IndexStatus | None:
    """Report when the semantic index was last built, without loading a model."""

    return semantic_index().status()
