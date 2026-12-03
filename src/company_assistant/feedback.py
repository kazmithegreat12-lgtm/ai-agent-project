"""Minimal useful / not-useful feedback, stored for evaluation.

Only the fields needed for evaluation are kept: answer ID, rating, reason
category, retrieval mode, answer status, employee role, and timestamp. No
question text, answer text, or conversation is stored.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from company_assistant.models import AnswerStatus, EmployeeRole, RetrievalMode

FEEDBACK_PATH = Path("data/feedback/feedback.jsonl")
Rating = Literal["useful", "not_useful"]
Reason = Literal["none", "wrong", "outdated", "missing_source", "too_vague", "other"]


class FeedbackRecord(BaseModel):
    answer_id: str = Field(pattern=r"^ANS-[0-9a-f]{10}$")
    rating: Rating
    reason: Reason = "none"
    retrieval_mode: RetrievalMode
    answer_status: AnswerStatus
    employee_role: EmployeeRole
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def save_feedback(record: FeedbackRecord, path: Path | None = None) -> None:
    path = path or FEEDBACK_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")


def load_feedback(path: Path | None = None) -> list[FeedbackRecord]:
    path = path or FEEDBACK_PATH
    if not path.exists():
        return []
    return [
        FeedbackRecord.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def feedback_summary(path: Path | None = None) -> dict[str, object]:
    records = load_feedback(path)
    useful = sum(r.rating == "useful" for r in records)
    reasons: dict[str, int] = {}
    for record in records:
        if record.rating == "not_useful":
            reasons[record.reason] = reasons.get(record.reason, 0) + 1
    return {
        "total": len(records),
        "useful": useful,
        "not_useful": len(records) - useful,
        "useful_rate": round(useful / len(records), 2) if records else None,
        "not_useful_reasons": reasons,
    }
