"""Compare lexical, semantic, and hybrid retrieval on the same cases.

Run with ``uv run python -m company_assistant.evaluation.compare_retrieval``.
Results are written to ``data/generated/retrieval_comparison.json``.
"""

import json
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path

from company_assistant.api import EMPLOYEES
from company_assistant.connectors import load_all_documents_with_live
from company_assistant.evaluation.cases import load_evaluation_cases
from company_assistant.indexing import SemanticIndex
from company_assistant.search import run_search

TOP_K = 5
OUTPUT = Path("data/generated/retrieval_comparison.json")
CASE_FILES = [Path("data/evaluation/cases.json"), Path("data/evaluation/maya_cases.json")]
PRIORITY_CASES = {"EVAL-001", "EVAL-003", "EVAL-004", "MAYA-001", "MAYA-002", "MAYA-006"}
# (case, authoritative source, superseded source): the first must rank higher.
FRESHNESS_CHECKS = [
    ("EVAL-001", "DOC-POLICY-401", "DOC-POLICY-OLD-402"),
    ("MAYA-002", "DOC-POLICY-401", "DOC-POLICY-OLD-402"),
    ("EVAL-003", "DOC-ATLAS-403", "EMAIL-ACME-301"),
]
VARIANTS = [
    ("lexical", "lexical", None),
    ("semantic-record", "semantic", "record"),
    ("semantic-paragraph", "semantic", "paragraph"),
    ("hybrid-record", "hybrid", "record"),
    ("hybrid-paragraph", "hybrid", "paragraph"),
]


def _rank(ids: list[str], source_id: str) -> int | None:
    return ids.index(source_id) + 1 if source_id in ids else None


def main() -> None:
    documents, github = load_all_documents_with_live()
    cases = [case for path in CASE_FILES for case in load_evaluation_cases(path)]
    indexes = {s: SemanticIndex(strategy=s) for s in ("record", "paragraph")}
    for index in indexes.values():
        index.sync(documents)

    rows = []
    for name, mode, strategy in VARIANTS:
        index = indexes[strategy] if strategy else None
        if index:  # warm up the model so the first case is not penalised
            run_search(mode, "warm up", EMPLOYEES["maya"], documents, index, TOP_K)
        for case in cases:
            employee = EMPLOYEES[case.employee_id]
            timings, ids = [], []
            for _ in range(3):
                start = time.perf_counter()
                results = run_search(mode, case.question, employee, documents, index, TOP_K)
                timings.append((time.perf_counter() - start) * 1000)
                ids = [r.document.source_id for r in results]
            expected = case.expected_source_ids
            found = [sid for sid in expected if sid in ids]
            ranks = [r for r in (_rank(ids, sid) for sid in expected) if r]
            rows.append(
                {
                    "variant": name,
                    "case_id": case.case_id,
                    "category": case.category,
                    "employee": case.employee_id,
                    "expected": len(expected),
                    "found": len(found),
                    "all_found": len(found) == len(expected),
                    "first_expected_rank": min(ranks) if ranks else None,
                    "forbidden_found": [s for s in case.forbidden_source_ids if s in ids],
                    "latency_ms": round(statistics.median(timings), 2),
                    "results": ids,
                }
            )

    summary = {}
    for name, _, _ in VARIANTS:
        own = [r for r in rows if r["variant"] == name]
        with_expected = [r for r in own if r["expected"]]
        priority = [r for r in with_expected if r["case_id"] in PRIORITY_CASES]
        freshness = []
        for case_id, current, obsolete in FRESHNESS_CHECKS:
            ids = next(r["results"] for r in own if r["case_id"] == case_id)
            cur, old = _rank(ids, current), _rank(ids, obsolete)
            freshness.append(cur is not None and (old is None or cur < old))
        summary[name] = {
            "expected_ids_found": f"{sum(r['found'] for r in with_expected)}/{sum(r['expected'] for r in with_expected)}",
            "cases_all_found": f"{sum(r['all_found'] for r in with_expected)}/{len(with_expected)}",
            "priority_cases_all_found": f"{sum(r['all_found'] for r in priority)}/{len(priority)}",
            "expected_ranked_first": f"{sum(r['first_expected_rank'] == 1 for r in with_expected)}/{len(with_expected)}",
            "current_above_obsolete": f"{sum(freshness)}/{len(freshness)}",
            "forbidden_found": sum(len(r["forbidden_found"]) for r in own),
            "median_latency_ms": round(statistics.median(r["latency_ms"] for r in own), 2),
        }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(
            {
                "generated_at": datetime.now(UTC).isoformat(),
                "top_k": TOP_K,
                "github_mode": github.mode,
                "summary": summary,
                "rows": rows,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"GitHub source: {github.mode}; top {TOP_K}; {len(cases)} cases\n")
    for name, values in summary.items():
        print(f"{name:20} " + " | ".join(f"{k}={v}" for k, v in values.items()))
    print("\nPer case (first expected rank, '-' = not found, 'n/a' = nothing expected):")
    print(f"{'case':10}" + "".join(f"{n:>20}" for n, _, _ in VARIANTS))
    for case in cases:
        cells = []
        for name, _, _ in VARIANTS:
            row = next(r for r in rows if r["variant"] == name and r["case_id"] == case.case_id)
            cell = "n/a" if not row["expected"] else (
                f"{row['found']}/{row['expected']} r{row['first_expected_rank'] or '-'}"
            )
            if row["forbidden_found"]:
                cell += " LEAK"
            cells.append(f"{cell:>20}")
        print(f"{case.case_id:10}" + "".join(cells))
    print(f"\nWritten to {OUTPUT}")


if __name__ == "__main__":
    main()
