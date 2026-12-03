"""Live GitHub connector: normal, denied, empty, and failure inputs, offline."""

import unittest
from pathlib import Path

import httpx

from company_assistant.connectors.github_live import (
    GitHubConnectorError,
    GitHubSettings,
    fetch_live_issues,
    load_github_with_fallback,
    roles_for_labels,
)
from company_assistant.models import EmployeeContext
from company_assistant.security import filter_permitted

REPO = "example-owner/northstar-issues"
LOCAL_GITHUB = Path("data/raw/github")
SECRET = "test-secret-token-value"
MAYA = EmployeeContext(employee_id="maya", display_name="Maya", role="customer_success")


def issue(number: int, labels: list[str], **extra: object) -> dict[str, object]:
    return {
        "number": number,
        "title": f"Issue {number}",
        "body": f"Body {number}",
        "state": "open",
        "html_url": f"https://github.com/{REPO}/issues/{number}",
        "updated_at": "2026-12-01T10:00:00Z",
        "user": {"login": "author"},
        "assignees": [{"login": "dev"}],
        "labels": [{"name": name} for name in labels],
        **extra,
    }


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def respond(status: int, json: object = None, **kwargs) -> httpx.Response:
    return httpx.Response(status, json=json, **kwargs)


class LabelPolicyTests(unittest.TestCase):
    def test_unlabelled_issue_is_engineering_only(self):
        self.assertEqual(roles_for_labels([]), frozenset({"engineering"}))

    def test_customer_labels_add_customer_success(self):
        for label in ("support", "customer-facing", "Support"):
            with self.subTest(label=label):
                self.assertIn("customer_success", roles_for_labels([label]))

    def test_billing_adds_finance_and_hr_is_never_added(self):
        roles = roles_for_labels(["billing", "hr", "people_operations"])
        self.assertEqual(roles, frozenset({"engineering", "finance"}))


class FetchTests(unittest.TestCase):
    def test_normalizes_issues_skips_pull_requests_and_keeps_metadata(self):
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "GET")
            return respond(
                200,
                [
                    issue(1, ["support"]),
                    issue(3, ["engineering"]),
                    issue(7, [], pull_request={"url": "x"}),
                ],
            )

        docs = fetch_live_issues(GitHubSettings(repository=REPO), client_for(handler))
        self.assertEqual([d.source_id for d in docs], [f"GH-{REPO}-1", f"GH-{REPO}-3"])
        first = docs[0]
        self.assertEqual(first.source_path, f"https://github.com/{REPO}/issues/1")
        self.assertEqual(first.metadata["labels"], "support")
        self.assertEqual(first.metadata["state"], "open")
        self.assertTrue(first.metadata["live"])
        self.assertEqual(first.author, "author")

    def test_maya_sees_only_customer_labelled_live_issues(self):
        handler = lambda request: respond(  # noqa: E731
            200,
            [
                issue(1, ["support"]),
                issue(2, ["customer-facing"]),
                issue(3, ["engineering"]),
                issue(4, []),
            ],
        )
        docs = fetch_live_issues(GitHubSettings(repository=REPO), client_for(handler))
        visible = {d.metadata["number"] for d in filter_permitted(docs, MAYA)}
        self.assertEqual(visible, {1, 2})

    def test_follows_pagination(self):
        def handler(request: httpx.Request) -> httpx.Response:
            if "page=2" in str(request.url):
                return respond(200, [issue(2, [])])
            return respond(
                200,
                [issue(1, [])],
                headers={"link": f'<https://api.github.com/repos/{REPO}/issues?page=2>; rel="next"'},
            )

        docs = fetch_live_issues(GitHubSettings(repository=REPO), client_for(handler))
        self.assertEqual(len(docs), 2)

    def test_empty_repository_returns_no_documents(self):
        docs = fetch_live_issues(
            GitHubSettings(repository=REPO), client_for(lambda r: respond(200, []))
        )
        self.assertEqual(docs, [])

    def test_token_is_sent_only_as_header(self):
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers["authorization"], f"Bearer {SECRET}")
            self.assertNotIn(SECRET, str(request.url))
            return respond(200, [])

        fetch_live_issues(GitHubSettings(repository=REPO, token=SECRET), client_for(handler))

    def test_failures_raise_controlled_errors_without_the_token(self):
        cases = {
            "not found": lambda r: respond(404, {"message": "Not Found"}),
            "rate limit": lambda r: respond(403, {}, headers={"x-ratelimit-remaining": "0"}),
            "bad credentials": lambda r: respond(401, {"message": "Bad credentials"}),
            "server error": lambda r: respond(500, {}),
            "malformed json": lambda r: httpx.Response(200, text="<html>"),
            "wrong shape": lambda r: respond(200, {"items": []}),
            "malformed issue": lambda r: respond(200, [{"number": 1}]),
        }
        for name, handler in cases.items():
            with self.subTest(case=name), self.assertRaises(GitHubConnectorError) as ctx:
                fetch_live_issues(
                    GitHubSettings(repository=REPO, token=SECRET), client_for(handler)
                )
            self.assertNotIn(SECRET, str(ctx.exception))

    def test_network_error_is_controlled(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        with self.assertRaises(GitHubConnectorError):
            fetch_live_issues(GitHubSettings(repository=REPO), client_for(handler))

    def test_invalid_repository_name_is_rejected_before_any_request(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no request expected")

        for bad in ("", "no-slash", "../etc/passwd", "a/b/c"):
            with self.subTest(repository=bad), self.assertRaises(GitHubConnectorError):
                fetch_live_issues(GitHubSettings(repository=bad), client_for(handler))


class FallbackTests(unittest.TestCase):
    def test_no_repository_configured_uses_local_only(self):
        docs, status = load_github_with_fallback(LOCAL_GITHUB, GitHubSettings())
        self.assertEqual(status.mode, "local_only")
        self.assertEqual({d.source_id for d in docs}, {"GH-142", "GH-149", "GH-131"})

    def test_live_success_adds_live_issues_to_local_export(self):
        docs, status = load_github_with_fallback(
            LOCAL_GITHUB,
            GitHubSettings(repository=REPO),
            client_for(lambda r: respond(200, [issue(1, ["support"])])),
            use_cache=False,
        )
        self.assertEqual(status.mode, "live")
        self.assertEqual(status.live_issue_count, 1)
        self.assertIn(f"GH-{REPO}-1", {d.source_id for d in docs})
        self.assertIn("GH-142", {d.source_id for d in docs})

    def test_live_failure_falls_back_and_never_claims_live_data(self):
        docs, status = load_github_with_fallback(
            LOCAL_GITHUB,
            GitHubSettings(repository=REPO, token=SECRET),
            client_for(lambda r: respond(500, {})),
            use_cache=False,
        )
        self.assertEqual(status.mode, "fallback")
        self.assertEqual(status.live_issue_count, 0)
        self.assertNotIn(SECRET, status.message)
        self.assertFalse(any(d.metadata.get("live") for d in docs))
        self.assertEqual(len(docs), 3)


if __name__ == "__main__":
    unittest.main()
