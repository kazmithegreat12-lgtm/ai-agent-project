"""Read-only live GitHub Issues connector with a local-export fallback.

The connector only performs GET requests against the public Issues REST API.
API access is never treated as employee access: every live issue receives
explicit roles from the label policy below, and unlabelled issues are visible
to Engineering only.
"""

import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError

from company_assistant.connectors.common import parse_roles
from company_assistant.connectors.github import load_github_issues
from company_assistant.models import CompanyDocument, EmployeeRole

API_ROOT = "https://api.github.com"
REQUEST_TIMEOUT_SECONDS = 10.0
PAGE_SIZE = 100
MAX_PAGES = 5
CACHE_SECONDS = 300
REPOSITORY_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

# Label-based access policy (see deliverables/ACCESS_MATRIX.md).
BASE_ROLES: frozenset[EmployeeRole] = frozenset({"engineering"})
LABEL_ROLES: dict[str, frozenset[EmployeeRole]] = {
    "support": frozenset({"customer_success"}),
    "customer-facing": frozenset({"customer_success"}),
    "billing": frozenset({"finance"}),
}

GitHubMode = Literal["live", "fallback", "local_only"]


class GitHubConnectorError(RuntimeError):
    """Controlled failure that never contains credentials."""


class GitHubSettings(BaseModel):
    repository: str | None = None
    token: str | None = Field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> "GitHubSettings":
        load_dotenv(Path(__file__).resolve().parents[3] / ".env")
        repository = os.getenv("GITHUB_REPOSITORY", "").strip() or None
        token = os.getenv("GITHUB_TOKEN", "").strip() or None
        return cls(repository=repository, token=token)


class GitHubSourceStatus(BaseModel):
    """Visible state of the GitHub source for the interface and traces."""

    mode: GitHubMode
    repository: str | None = None
    live_issue_count: int = 0
    local_issue_count: int = 0
    checked_at: datetime
    message: str


class LiveIssue(BaseModel):
    number: int
    title: str
    body: str | None = None
    state: str
    html_url: str
    updated_at: datetime
    user: dict[str, object] | None = None
    assignees: list[dict[str, object]] = Field(default_factory=list)
    labels: list[dict[str, object]] = Field(default_factory=list)


def roles_for_labels(labels: list[str]) -> frozenset[EmployeeRole]:
    """Map issue labels to employee roles; unknown labels add nothing."""

    roles: set[EmployeeRole] = set(BASE_ROLES)
    for label in labels:
        roles.update(LABEL_ROLES.get(label.strip().lower(), frozenset()))
    return parse_roles(roles)


def live_source_id(repository: str, number: int) -> str:
    """Stable ID that survives title changes."""

    return f"GH-{repository}-{number}"


def _headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "company-assistant-prototype",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _raise_for_response(response: httpx.Response, repository: str) -> None:
    if response.status_code == 200:
        return
    if response.status_code == 404:
        raise GitHubConnectorError(
            f"Repository '{repository}' was not found or is not accessible."
        )
    if response.status_code in (403, 429) and (
        response.headers.get("x-ratelimit-remaining") == "0"
        or response.status_code == 429
    ):
        raise GitHubConnectorError("GitHub API rate limit reached.")
    if response.status_code == 401:
        raise GitHubConnectorError("GitHub rejected the configured credentials.")
    raise GitHubConnectorError(
        f"GitHub API returned an unexpected status {response.status_code}."
    )


def fetch_live_issues(
    settings: GitHubSettings, client: httpx.Client | None = None
) -> list[CompanyDocument]:
    """Fetch every issue (not pull request) from one repository, read-only."""

    repository = settings.repository
    if not repository or not REPOSITORY_PATTERN.match(repository):
        raise GitHubConnectorError("GITHUB_REPOSITORY must look like 'owner/name'.")

    owns_client = client is None
    http = client or httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS)
    url: str | None = f"{API_ROOT}/repos/{repository}/issues"
    params: dict[str, str | int] | None = {"state": "all", "per_page": PAGE_SIZE}
    documents: list[CompanyDocument] = []
    try:
        for _ in range(MAX_PAGES):
            if url is None:
                break
            try:
                response = http.get(url, params=params, headers=_headers(settings.token))
            except httpx.HTTPError as error:
                raise GitHubConnectorError(
                    f"GitHub could not be reached ({type(error).__name__})."
                ) from None
            _raise_for_response(response, repository)
            try:
                payload = response.json()
            except ValueError:
                raise GitHubConnectorError("GitHub returned malformed JSON.") from None
            if not isinstance(payload, list):
                raise GitHubConnectorError("GitHub returned an unexpected payload.")
            for raw in payload:
                if not isinstance(raw, dict) or "pull_request" in raw:
                    continue
                documents.append(_normalize(raw, repository))
            next_link = response.links.get("next", {}).get("url")
            url, params = (next_link, None) if next_link else (None, None)
    finally:
        if owns_client:
            http.close()
    return documents


def _normalize(raw: dict[str, object], repository: str) -> CompanyDocument:
    try:
        issue = LiveIssue.model_validate(raw)
    except ValidationError:
        raise GitHubConnectorError(
            f"GitHub issue {raw.get('number', '?')} has malformed fields."
        ) from None
    labels = [str(label.get("name", "")) for label in issue.labels if label.get("name")]
    assignees = [str(a.get("login")) for a in issue.assignees if a.get("login")]
    author = str(issue.user.get("login")) if issue.user else None
    content = (
        f"State: {issue.state}\nLabels: {', '.join(labels) or 'none'}\n"
        f"Assignees: {', '.join(assignees) or 'Unassigned'}\n\n{issue.body or ''}"
    )
    return CompanyDocument(
        source_id=live_source_id(repository, issue.number),
        source_type="github",
        title=f"Issue #{issue.number}: {issue.title}",
        content=content,
        source_path=issue.html_url,
        allowed_roles=roles_for_labels(labels),
        author=author,
        occurred_at=issue.updated_at,
        metadata={
            "number": issue.number,
            "state": issue.state,
            "url": issue.html_url,
            "labels": ",".join(labels),
            "repository": repository,
            "live": True,
        },
    )


_cache: dict[str, tuple[float, list[CompanyDocument]]] = {}


def load_github_with_fallback(
    folder: Path,
    settings: GitHubSettings | None = None,
    client: httpx.Client | None = None,
    use_cache: bool = True,
) -> tuple[list[CompanyDocument], GitHubSourceStatus]:
    """Return local fixture issues plus live issues when available.

    The local export always stays loaded because it is the company's
    evaluation fixture. Live issues are added on top. When the live call
    fails, only the local export is returned and the status says so; no live
    freshness is ever claimed for local data.
    """

    settings = settings or GitHubSettings.from_env()
    local = load_github_issues(folder)
    now = datetime.now(UTC)

    if not settings.repository:
        return local, GitHubSourceStatus(
            mode="local_only",
            local_issue_count=len(local),
            checked_at=now,
            message="No live repository configured; using the local export.",
        )

    cached = _cache.get(settings.repository) if use_cache else None
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        live = cached[1]
    else:
        try:
            live = fetch_live_issues(settings, client)
        except GitHubConnectorError as error:
            return local, GitHubSourceStatus(
                mode="fallback",
                repository=settings.repository,
                local_issue_count=len(local),
                checked_at=now,
                message=f"Live GitHub unavailable: {error} Using the local export.",
            )
        if use_cache:
            _cache[settings.repository] = (time.monotonic(), live)

    return [*local, *live], GitHubSourceStatus(
        mode="live",
        repository=settings.repository,
        live_issue_count=len(live),
        local_issue_count=len(local),
        checked_at=now,
        message=f"Live issues from {settings.repository} plus the local export.",
    )
