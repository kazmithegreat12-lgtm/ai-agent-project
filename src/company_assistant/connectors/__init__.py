"""Connectors that normalize local company exports."""

from company_assistant.connectors.documents import load_documents
from company_assistant.connectors.email import load_emails
from company_assistant.connectors.github import load_github_issues
from company_assistant.connectors.github_live import (
    GitHubSourceStatus,
    load_github_with_fallback,
)
from company_assistant.connectors.registry import (
    load_all_documents,
    load_all_documents_with_live,
)
from company_assistant.connectors.slack import load_slack_messages

__all__ = [
    "GitHubSourceStatus",
    "load_all_documents",
    "load_all_documents_with_live",
    "load_github_with_fallback",
    "load_documents",
    "load_emails",
    "load_github_issues",
    "load_slack_messages",
]
