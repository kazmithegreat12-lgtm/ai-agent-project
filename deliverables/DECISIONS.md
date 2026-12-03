# Decision Log

Record meaningful product and architecture decisions, not every small edit.

## Decision Template

### Decision: Short descriptive title

- **Phase:**
- **Context:**
- **Options considered:**
- **Coding-agent contribution:**
- **Evidence reviewed:**
- **Decision and owner:**
- **Consequences or follow-up:**
- **Status:** Accepted, revised, or rejected

---

### Decision 1: Build for Maya (Customer Success): "Customer Commitment Checker"

- **Phase:** 1, Frame the Product
- **Context:** Four fictional profiles are available. We need one primary user and a narrow, high-value workflow.
- **Options considered:**
  - Maya, customer commitments. **Chosen.**
  - Leo, release coordination.
  - Omar, finance reporting.
  - Priya, HR policies.
- **Coding-agent contribution:** Claude Code summarised every source by role and showed that Maya's questions touch the obsolete date, the archived refund policy, the database, and the forbidden HR record.
- **Evidence reviewed:**
  - `data/raw/*`, `data/evaluation/cases.json`, and the database contents.
  - Maya can see 10 of 15 records and the customer/support database.
  - 4 of the 12 supplied cases already use Maya.
- **Decision and owner:** Build a pre-reply fact checker for Maya. Owner: Kashif Kazmi (AI PM).
- **Consequences or follow-up:**
  - Engineering-only issues (GH-142, GH-149) stay hidden from Maya, so she gets release status from the release brief instead.
  - Leo's cases are still evaluated for permissions and injection safety.
- **Status:** Accepted

### Decision 2: Permissions are enforced in code before retrieval, not in the prompt

- **Phase:** 2, Information Boundary
- **Context:** The HR record and the Slack injection message must never reach an unauthorized model call.
- **Options considered:**
  - (a) Pre-retrieval role filter on source metadata. **Chosen.**
  - (b) Tell the model "do not reveal HR data" in the system prompt. **Rejected:** a prompt is an instruction, not a control, and the injection message is designed to override it.
  - (c) Filter after the model answers. **Rejected:** the data would already be inside the model call, logs, and traces.
- **Coding-agent contribution:** Verified `filter_permitted` and `parse_roles`. Ran a role sweep showing DOC-HR-001 is returned only for `people_operations`.
- **Evidence reviewed:** Baseline role sweep and 12-case run with 0 forbidden sources.
- **Decision and owner:** Option (a), with citations rechecked at display time and default-deny for missing metadata. Owner: Kashif Kazmi.
- **Consequences or follow-up:** The database lookup `get_support_case` has no role check; one must be added before it becomes an agent tool.
- **Status:** Accepted

### Decision 3: Current, owned documents beat newer informal messages

- **Phase:** 2, Information Boundary
- **Context:**
  - Two refund policies exist (current EUR 1,000, archived EUR 2,500).
  - SLACK-CX-201 states a third threshold ("Finance approval above EUR 5,000"), which conflicts with the current policy (Finance above EUR 1,000).
  - The 5 September email was later corrected to 18 September.
- **Options considered:**
  - (a) Newest source wins. **Rejected:** informal Slack is newer than the policy but less authoritative.
  - (b) Rank by source authority: a document with `status: current` and a named owner is preferred over an archived document or informal chat, and conflicts are shown to the user. **Chosen.**
- **Coding-agent contribution:** Found the SLACK-CX-201 versus DOC-POLICY-401 conflict, which is not listed in the course material.
- **Evidence reviewed:** Baseline EVAL-001 ranks the archived policy #2 and the current one #4. Baseline EVAL-003 ranks the obsolete email #1.
- **Decision and owner:** Option (b). The assistant states the authoritative answer, cites the superseded source, and labels it obsolete. Owner: Kashif Kazmi.
- **Consequences or follow-up:** Add a Maya evaluation case for the EUR 5,000 Slack versus policy conflict.
- **Status:** Accepted

### Decision 4: The lexical baseline is kept as the comparison point

- **Phase:** 3, Deterministic Baseline
- **Context:** We need a "before" measurement to judge whether semantic, hybrid, and agent retrieval actually help.
- **Options considered:**
  - Replace the baseline.
  - Keep it untouched and compare against it. **Chosen.**
- **Coding-agent contribution:** Ran all 12 cases plus 4 Maya questions and recorded them in EVALUATION_REPORT.md.
- **Evidence reviewed:**
  - 0 permission leaks; median latency 0.36 ms.
  - Fails on freshness (EVAL-001, EVAL-003), abstention (EVAL-007), and database access (EVAL-004, EVAL-008).
- **Decision and owner:** Keep `lexical_search` unchanged as variant 1. Owner: Kashif Kazmi.
- **Consequences or follow-up:** Phase 4 (live GitHub) and phase 5 (semantic and hybrid RAG) are next.
- **Status:** Accepted

### Decision 5: Live read-only GitHub source with a label-based access policy and a local fallback

- **Phase:** 4, Connect One Live GitHub Repository
- **Context:** The product needs one live source. API access to a repository must not be confused with employee permission to see its issues.
- **Options considered:**
  - (a) Use a large public repository (no setup, but its issues are irrelevant to Maya).
  - (b) Use a small team-owned public practice repository with fictional, labelled issues. **Chosen.**
  - (c) Use the full GitHub SDK (PyGithub). **Rejected:** a few GET calls with `httpx` are enough.
  - (d) Replace the local export with live issues. **Rejected:** the local issues GH-142, GH-149, and GH-131 are evaluation fixtures (EVAL-002, EVAL-012).
- **Coding-agent contribution:**
  - Built `connectors/github_live.py` (GET-only, pagination, 10 s timeout, controlled errors, 5-minute cache) and the label → role policy.
  - Built the fallback, the Streamlit sidebar status, and the API endpoint `GET /sources/github`.
  - Wrote 14 offline tests in `tests/test_github_live.py`.
- **Evidence reviewed:**
  - All 20 tests pass.
  - A live call to `kazmithegreat12-lgtm/northstar-issues` returned issues with mode `live`.
  - Maya's question "Is there an issue about the invoice date in the customer export?" cited `GH-kazmithegreat12-lgtm/northstar-issues-1` with its GitHub URL.
  - A wrong repository name produced mode `fallback` with an honest message and 0 live records.
- **Decision and owner:**
  - Live issues are **added** to the local export, never instead of it.
  - Roles come from labels: every issue → Engineering; `support` or `customer-facing` → + Customer Success; `billing` → + Finance. People Operations is never granted, and unlabelled issues are Engineering-only.
  - Stable ID: `GH-<owner>/<repo>-<number>`. Citation: the issue URL.
  - Owner: Kashif Kazmi.
- **Consequences or follow-up:**
  - Unauthenticated access allows 60 requests per hour; the 5-minute cache keeps usage to about 12 per hour per process.
  - The repository is public, so no token is used. `GITHUB_TOKEN` stays empty in `.env` and would only ever be sent as a header.
  - Deleted or relabelled issues are picked up on the next fetch; the managed index (phase 5) must handle this the same way.
- **Status:** Accepted

### Decision 6: Default retrieval = semantic search over paragraph chunks; permissions filtered inside the vector search

- **Phase:** 5, Managed RAG Pipeline
- **Context:** Lexical search misses paraphrases and ranks obsolete sources first. We need a managed index that follows source changes and never weakens permissions.
- **Options considered:**
  - Retrieval modes: lexical, semantic, hybrid (reciprocal rank fusion).
  - Chunking: whole record vs. paragraph (blank-line split, short pieces merged, title prepended).
  - Permission enforcement: (a) Qdrant payload filter on `allowed_roles` inside the search, plus a recheck against current records. **Chosen.** (b) Search everything and filter afterwards. **Rejected:** forbidden chunks would become candidates and could fill the top-k.
- **Coding-agent contribution:**
  - Built `indexing.py`:
    - stable chunk IDs (uuid5 of source ID + strategy + position);
    - revision hashes over text and access metadata;
    - incremental sync (upsert changed, delete removed) and full rebuild;
    - a manifest with the last-indexed time.
  - Built `search.py` (one entry point for the three modes) and the RRF fusion function.
  - Built `evaluation/compare_retrieval.py` and 6 Maya cases.
  - Added a search-mode picker and index status to Streamlit; added `retrieval_mode` on `POST /ask` and `GET /index/status` to the API.
  - Wrote 13 offline index tests with a fake embedder (33 tests in total pass).
- **Evidence reviewed:**
  - Comparison table in EVALUATION_REPORT.md.
  - Tests prove: a second sync changes nothing; an added record becomes searchable and disappears after deletion (EVAL-011); a changed record is re-embedded once; the HR record is never a candidate for other roles; downgraded permissions in a stale index are caught by the recheck.
- **Decision and owner:**
  - Semantic search over paragraph chunks is the default.
  - Lexical and hybrid stay selectable.
  - Embedding model: `all-MiniLM-L6-v2` (small, local, free).
  - Owner: Kashif Kazmi.
- **Consequences or follow-up:**
  - The index is synced on every question (cheap: only changed chunks are embedded).
  - Qdrant local mode allows one process at a time, so the index is opened briefly per request with retries. A shared deployment would need a Qdrant server.
  - The archived policy is still retrievable on purpose (marked `status: archived`) so the agent can explain the conflict.
  - Hybrid could be revisited with weighted fusion if Phase 8 shows a need.
  - The database is not indexed; CASE lookups go through a tool in Phase 6.
- **Status:** Accepted

### Decision 7: One bounded agent with five narrow tools and verified citations

- **Phase:** 6, Tools and Agent
- **Context:** The product must write answers, use the database, resolve conflicts, and abstain, without broad system access.
- **Options considered:**
  - (a) Fixed retrieve-then-generate pipeline. **Rejected** for the core product: it cannot choose the database tool or the comparison tool when needed.
  - (b) One LangChain agent with 5 typed tools and hard limits. **Chosen.**
  - (c) Multiple agents. **Rejected:** not justified by evidence (AGENTS.md).
- **Tools:**
  - `search_company_knowledge`: permission-aware search.
  - `search_github_issues`: live or fallback, with the source state disclosed.
  - `lookup_support_case`: read-only, parameterized, role-checked, controlled error when the database is missing.
  - `compare_sources`: dates, status, and owner; forbidden and unknown IDs give the same reply.
  - `propose_action`: pending only.
- **Safety design:**
  - Identity comes from the application context, never from model arguments.
  - Source text is wrapped in `<evidence>` blocks and labelled untrusted.
  - At most 6 tool calls and 8 model calls per question.
  - A citation is kept only if a tool returned it in this run **and** it is still permitted (rechecked against current records).
  - An "answered" result without any valid citation is withheld.
- **Provider findings (from live runs):**
  - Groq rejects JSON mode together with tools, so the final answer is returned through a structured "answer tool" (`ToolStrategy`). Every turn must call a tool (`tool_choice=required`).
  - With medium or high reasoning effort, gpt-oss often wrote plain-text reasoning instead of the answer tool (`output_parse_failed`: 1/3 and 0/3 successes). With low effort it succeeded 3/3, so low effort is used.
  - Conversation history is passed as quoted context, because replaying plain-text assistant turns caused the same parse failure.
  - One retry is allowed for a malformed tool call. The agent waits up to 20 s when Groq reports a short per-minute limit. The daily limit fails immediately with a clear message.
  - The first live run showed the agent taking "Finance approval above EUR 5,000" from SLACK-CX-201 (the conflict found in Decision 3). Rule 8 now forces the current refund policy for refund questions, and MAYA-001 then passed with EUR 1,000.
- **Coding-agent contribution:** Built `tools.py`, `agent.py`, and `evaluation/agent_eval.py`, plus 30+ offline tests covering normal, denied, empty, and failure inputs for every tool.
- **Decision and owner:** As above. Owner: Kashif Kazmi.
- **Status:** Accepted

### Decision 8: Approval-gated actions with simulated execution and an audit log

- **Phase:** 6, Human Approval
- **Context:** The product needs one action, but nothing may happen without an explicit, separate human decision.
- **Options considered:**
  - (a) LangGraph `HumanInTheLoopMiddleware` interrupting the agent graph. **Rejected:** it needs a checkpointer and resume logic, and the approval would live inside the agent run.
  - (b) The agent tool only stores an inert proposal; a separate UI or API call decides it. **Chosen.**
- **Design:**
  - Actions: `customer_email_draft` (Customer Success only) and `finance_escalation` (destination fixed to Finance Operations).
  - States: `pending_approval` → `approved` → `executed` or `failed`, or `rejected`. Edits change subject and body only and stay pending.
  - At decision time the requester identity and role are rechecked.
  - Execution is a simulated send to `data/generated/actions/outbox.jsonl`. Every event is appended to `audit.jsonl`.
- **Evidence:** Tests for approve, edit, reject, failed execution, double approval, another employee approving, and a second proposal in the same request. Live run: EVAL-010 produced a `pending_approval` draft and nothing was sent.
- **Decision and owner:** Option (b). Owner: Kashif Kazmi.
- **Consequences:** Real sending (email or GitHub) would need a separate, narrowly scoped credential and real authentication.
- **Status:** Accepted

### Decision 9: Final evaluation and demo on Groq `openai/gpt-oss-120b`

- **Phase:** 8, Evaluation
- **Context:** Repeated debugging and evaluation runs used up the free daily limit of `openai/gpt-oss-20b` (200,000 tokens per day, rolling), which is only available again after the presentation deadline.
- **Options considered:**
  - Wait (misses the deadline).
  - Paid tier (out of scope).
  - Switch to the same-family `openai/gpt-oss-120b`, which has its own daily quota and supports tools. **Chosen.**
- **Consequence:** The final evaluation numbers come from gpt-oss-120b; earlier diagnostic runs used gpt-oss-20b. Prompts, tools, retrieval, limits, and cases are unchanged. The model is set by `GROQ_MODEL` in `.env`, so switching back needs no code change.
- **Owner:** Kashif Kazmi.
- **Status:** Accepted

### Decision 10: Release recommendation — demonstrate with explicit limitations

- **Phase:** 10, Decide and Demonstrate
- **Context:** The final evaluation is complete (see EVALUATION_REPORT.md). The release blockers were defined before the final run: any permission leak, or any action executed without approval.
- **Options considered:**
  - Demonstrate.
  - Demonstrate with explicit limitations. **Chosen.**
  - Do not demonstrate yet.
- **Evidence reviewed:**
  - 0 permission leaks in every retrieval mode and agent run.
  - 0 unapproved actions.
  - Semantic + agent 16/17; hybrid + agent 6/6 (Maya cases).
  - 68 offline tests pass.
  - The single failure (EVAL-010) is a provider tool-name glitch after the draft was safely stored as pending.
- **Decision and owner:** Demonstrate to stakeholders with the documented limits: free-tier quota, occasional provider errors, no real authentication, small test set, simulated sending, and no container. Not for production use. Owner: Kashif Kazmi.
- **Consequences or follow-up:** Before a pilot:
  - real SSO and per-user authorization;
  - a paid or contracted model with its own evaluation;
  - a Qdrant server;
  - containerization;
  - at least 30 real feedback ratings.
- **Status:** Accepted

### Decision 11: Package as one image with two compose services

- **Phase:** 9, Package the Product (optional)
- **Context:** Teammates should be able to start both interfaces from a clean checkout, without secrets in the image.
- **Options considered:**
  - (a) Two Dockerfiles.
  - (b) One image, two compose services (app and API) sharing named volumes. **Chosen:** less duplication, identical dependencies.
  - (c) A slimmer image with CPU-only torch. **Rejected for now:** it would change the lock file right before the deadline.
- **Decision and owner:**
  - `Dockerfile` (python:3.13-slim + uv 0.13.5, `uv sync --frozen`, embedding model fetched at build time, non-root user).
  - `docker-compose.yml`: ports 8501 and 8000; `.env` as `env_file`; volumes for `data/index`, `data/generated`, `data/feedback`; healthcheck on `/health`.
  - Owner: Kashif Kazmi.
- **Evidence:**
  - Static checks: all COPY sources exist, and the compose file parses.
  - Container simulation with only the image's files and no secrets: database created, `/health` returned 200, evidence mode answered, GitHub `local_only` fallback.
  - **Not built**, because Docker is not installed on the development machine.
- **Consequences:**
  - The image is large because of the locked CUDA wheels.
  - Two containers share the Qdrant local folder; the existing lock-and-retry handles it, but a Qdrant server is recommended beyond the demo.
- **Status:** Accepted (verification pending on a machine with Docker)
