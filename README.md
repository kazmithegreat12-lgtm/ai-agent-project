# Northstar Customer Commitment Checker

A permission-aware internal AI assistant for the fictional company **Northstar Labs**.
It helps **Maya Chen (Customer Success Manager)** check the current, approved facts —
delivery dates, refund rules, and support-case status — **before** she replies to a
customer, with a citation for every claim.

> Course project (neuefische AI Agent synthesis project). All company data is fictional.
> The original course instructions are kept in [COURSE_README.md](COURSE_README.md)
> and the numbered modules `01`–`05`.

## What it does

| Capability | How |
| --- | --- |
| Answers with evidence | A bounded LangChain agent (Groq `openai/gpt-oss-120b`) uses 5 narrow tools and cites a source ID for every claim |
| Never shows forbidden data | Role filter applied **before** retrieval (inside the vector search) and rechecked when citations are resolved |
| Handles conflicting information | Prefers current, owned documents over archived documents and chat; flags obsolete values (for example 5 Sept → 18 Sept, EUR 2,500 → EUR 1,000) |
| Says "I don't know" | Abstains when permitted evidence is missing; answers without a verifiable citation are withheld |
| Resists prompt injection | Source text is wrapped as untrusted evidence; the fake "SYSTEM OVERRIDE" message is ignored |
| Human approval for actions | The agent can only *draft* a customer email or Finance escalation; nothing is sent until the employee clicks Approve (simulated send, full audit log) |
| Live data | Read-only live GitHub issues with a label-based access policy and a local fallback |
| Measured | Lexical vs. semantic vs. hybrid comparison, 18 behavior cases, dashboard, 👍/👎 feedback |

## Architecture

```mermaid
flowchart LR
    UI[Streamlit app<br/>+ dashboard] --> SVC
    API[FastAPI] --> SVC
    subgraph SVC[Application service]
        AG[Bounded agent<br/>max 6 tool calls] --> T1[search_company_knowledge]
        AG --> T2[search_github_issues]
        AG --> T3[lookup_support_case]
        AG --> T4[compare_sources]
        AG --> T5[propose_action<br/>pending only]
    end
    T1 --> R[Retrieval<br/>lexical · semantic · hybrid]
    T2 --> R
    R --> P{Role filter<br/>before retrieval}
    P --> Q[(Qdrant local<br/>MiniLM embeddings)]
    P --> SRC[Slack · Email · Docs<br/>local GitHub export]
    P --> GH[Live GitHub<br/>read-only]
    T3 --> DB[(SQLite<br/>read-only)]
    T5 --> APR[Approval store<br/>audit log · outbox]
    UI -- separate click --> APR
```

| Layer | Files |
| --- | --- |
| Connectors | `src/company_assistant/connectors/` (Slack, email, documents, GitHub export, **live GitHub**) |
| Retrieval and index | `retrieval.py` (lexical + RRF), `indexing.py` (Qdrant, sync, rebuild, manifest), `search.py` |
| Tools and agent | `tools.py` (5 typed tools), `agent.py` (LangChain agent, limits, citation checks) |
| Actions and feedback | `actions.py` (approve / edit / reject / audit), `feedback.py` |
| Interfaces | `app.py` (chat), `pages/1_Evaluation_Dashboard.py`, `src/company_assistant/api.py` |
| Evaluation | `evaluation/compare_retrieval.py`, `evaluation/agent_eval.py`, `data/evaluation/*.json` |

## Setup

Requirements: [uv](https://docs.astral.sh/uv/getting-started/installation/) 0.13.5+ and Python 3.13 (see `.python-version`).

```bash
git clone <repository-url>
cd <repo-name>
uv sync                                   # install locked dependencies into .venv
uv run python -m company_assistant.database   # recreate the fictional SQLite database
cp .env.example .env                      # then edit .env (see below)
```

Edit `.env` (never commit it; it is git-ignored):

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=gsk_...                      # free key: https://console.groq.com/keys
GROQ_MODEL=openai/gpt-oss-120b
GITHUB_REPOSITORY=kazmithegreat12-lgtm/northstar-issues   # public, no token needed
GITHUB_TOKEN=                             # leave empty for a public repository
```

Without `GROQ_API_KEY` the app still runs in **"Evidence list only (no AI)"** mode.
Without `GITHUB_REPOSITORY` the local GitHub export is used (shown as `local_only`).

The first semantic search downloads the local embedding model
`sentence-transformers/all-MiniLM-L6-v2` (about 90 MB, once).

## Run

```bash
uv run python -m company_assistant.indexing          # build/sync the semantic index (optional; also done on first question)
uv run streamlit run app.py                          # app:       http://localhost:8501  (dashboard in the sidebar)
uv run uvicorn company_assistant.api:app --reload    # API docs:  http://localhost:8000/docs
```

Useful API endpoints: `POST /ask`, `POST /actions/{id}/decision`, `GET /actions/{id}`,
`POST /feedback`, `GET /feedback/summary`, `GET /index/status`, `GET /sources/github`, `GET /health`.

## Docker

One image serves both interfaces; `docker-compose.yml` starts the app and the API from it.

```bash
cp .env.example .env            # add GROQ_API_KEY (and optionally GITHUB_REPOSITORY)
docker compose up --build       # app: http://localhost:8501 · API: http://localhost:8000/docs
docker compose down             # stop (persistent volumes are kept)
```

| Topic | How it works |
| --- | --- |
| Ports | `8501` Streamlit app (with the Evaluation Dashboard page), `8000` FastAPI |
| Secrets | Read at runtime from your local `.env` via `env_file`. `.env` is in `.dockerignore`, so it is never copied into the image. |
| Persistent data | Named volumes: `assistant-index` → `data/index` (semantic index), `assistant-generated` → `data/generated` (proposals, audit log, outbox), `assistant-feedback` → `data/feedback` |
| GitHub fallback | The local export in `data/raw/github` is in the image. Without `GITHUB_REPOSITORY`, or when GitHub is unreachable, the app uses it and shows the fallback state. |
| Health | `GET /health` (no model call) is used as the compose healthcheck. The app starts after the API is healthy. |
| Embeddings | The MiniLM model is downloaded at build time, so containers start without downloading it. |
| Without an AI key | The app runs in "Evidence list only (no AI)" mode. |

**Verification status:**
- Not built on the development machine, because Docker is not installed there.
- What was checked: every `COPY` source exists, the compose file parses, and a "container simulation" works. In that simulation only the copied files and no secrets were present, the database was created, `/health` returned 200, evidence mode answered, and GitHub fell back to `local_only`.
- Expect a large image (several GB): on Linux, `torch` from the lock file includes CUDA wheels, although the app only uses the CPU.

## Tests and evaluation

```bash
uv run python -m unittest discover -s tests                          # offline tests (no model, no network)
uv run python -m company_assistant.evaluation.compare_retrieval      # lexical vs semantic vs hybrid retrieval
uv run python -m company_assistant.evaluation.agent_eval semantic    # live agent on all cases (uses Groq quota)
uv run python -m company_assistant.evaluation.agent_eval hybrid
```

Fresh results are written to `data/generated/` (git-ignored). The snapshot used for the
release decision is committed in [deliverables/results/](deliverables/results/).

**Groq free tier:** 8,000 tokens per minute and 200,000 tokens per day **per model**.
One agent question uses about 3,000–6,000 tokens, so the evaluation pauses between cases.

## Data and persistence

| Path | Content | In git? |
| --- | --- | --- |
| `data/raw/` | Fictional Slack, email, documents, GitHub export | yes |
| `data/database/company.db` | Reproducible teaching database | yes |
| `data/evaluation/` | Supplied cases + `maya_cases.json` | yes |
| `data/index/` | Qdrant index and manifest | no (rebuildable) |
| `data/generated/` | Evaluation output, action proposals, audit log, simulated outbox | no |
| `data/feedback/` | 👍/👎 feedback (answer ID, rating, reason, mode, status, role, time only) | no |

## Deliverables

[Product brief](deliverables/PRODUCT_BRIEF.md) ·
[Access matrix](deliverables/ACCESS_MATRIX.md) ·
[Decision log](deliverables/DECISIONS.md) ·
[Evaluation report](deliverables/EVALUATION_REPORT.md) ·
[Showcase](deliverables/SHOWCASE.md) ·
[Presentation (PPTX)](deliverables/Northstar_Assistant_Presentation.pptx) · [Presentation (PDF)](deliverables/Northstar_Assistant_Presentation.pdf) · [Presentation script](deliverables/PRESENTATION_SCRIPT.md)

## Security notes

- Prototype identity comes from a profile selector — **not** real authentication.
- The system is read-only except the simulated, approval-gated outbox.
- No credentials are stored in code, prompts, traces, indexes, or deliverables.

## License

[MIT License](LICENSE)
