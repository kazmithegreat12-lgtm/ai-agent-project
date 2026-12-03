"""One entry point for the three comparable retrieval modes."""

from collections.abc import Sequence

from company_assistant.indexing import SemanticIndex
from company_assistant.models import (
    CompanyDocument,
    EmployeeContext,
    RetrievalMode,
    SearchResult,
)
from company_assistant.retrieval import lexical_search, reciprocal_rank_fusion

HYBRID_CANDIDATES = 10


def run_search(
    mode: RetrievalMode,
    query: str,
    employee: EmployeeContext,
    documents: Sequence[CompanyDocument],
    index: SemanticIndex | None = None,
    limit: int = 4,
) -> list[SearchResult]:
    """Run lexical, semantic, or hybrid retrieval with the same permissions."""

    if mode == "lexical":
        return lexical_search(query, documents, employee, limit=limit)
    if index is None:
        raise ValueError(f"Retrieval mode '{mode}' needs a semantic index.")
    if mode == "semantic":
        return index.search(query, employee, documents, limit=limit)
    lexical = lexical_search(query, documents, employee, limit=HYBRID_CANDIDATES)
    semantic = index.search(query, employee, documents, limit=HYBRID_CANDIDATES)
    return reciprocal_rank_fusion([lexical, semantic], limit=limit)
