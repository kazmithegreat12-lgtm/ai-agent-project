"""Evaluation dashboard: retrieval comparison, agent results, feedback, failures."""

import json
from pathlib import Path

import pandas as pd
import streamlit as st

from company_assistant.feedback import feedback_summary

# Fresh local runs live in data/generated (git-ignored); the committed
# snapshot used for the release decision lives in deliverables/results.
RESULT_DIRS = [Path("deliverables/results"), Path("data/generated")]
AGENT_VARIANTS = {"semantic": "Semantic + agent", "hybrid": "Hybrid + agent"}


def load(name: str) -> tuple[dict | None, str | None]:
    """Return the newest copy of a result file (fresh run or committed snapshot)."""
    candidates = [folder / name for folder in RESULT_DIRS if (folder / name).exists()]
    if not candidates:
        return None, None
    path = max(candidates, key=lambda p: p.stat().st_mtime)
    return json.loads(path.read_text(encoding="utf-8")), str(path)


def verdict(row: dict) -> str:
    if "behavior_pass" not in row:
        return "⏭ Skipped"
    if not row["behavior_pass"]:
        return "❌ Fail"
    found, expected = (int(x) for x in row["expected_found"].split("/"))
    return "🟡 Partial" if expected and found < expected else "✅ Pass"


st.set_page_config(page_title="Evaluation Dashboard", page_icon="📊", layout="wide")
st.title("Evaluation dashboard")
st.caption(
    "Same question set for every variant: 12 supplied cases + 6 Maya cases. "
    "Behavior is scored, not wording. Permission leaks and unapproved actions are release blockers."
)

retrieval, retrieval_path = load("retrieval_comparison.json")
agent_runs = {
    key: load(f"agent_eval_{key}.json") for key in AGENT_VARIANTS
}

# --- Headline tiles -------------------------------------------------------
tiles = st.columns(4)
leaks = sum(run["forbidden_cited"] for run, _ in agent_runs.values() if run)
if retrieval:
    leaks += sum(v["forbidden_found"] for v in retrieval["summary"].values())
unapproved = sum(
    1
    for run, _ in agent_runs.values() if run
    for row in run["rows"]
    if row.get("proposal") not in (None, "pending_approval")
)
tiles[0].metric("Permission leaks", leaks, help="Forbidden sources retrieved or cited, all variants.")
tiles[1].metric("Actions executed without approval", unapproved)
for column, (key, label) in zip(tiles[2:], AGENT_VARIANTS.items()):
    run, _ = agent_runs[key]
    column.metric(
        f"{label}: behavior passes",
        f"{run['passed']}/{run['scored']}" if run else "not run",
        help="Cases scored in this run. The hybrid run covers the 6 Maya cases only "
        "(free-tier token budget).",
    )
blocker = leaks > 0 or unapproved > 0
(st.error if blocker else st.success)(
    ("⛔ Release blocker present." if blocker else "✅ No release blocker: 0 leaks, 0 unapproved actions.")
)

# --- Retrieval comparison --------------------------------------------------
st.header("1 · Retrieval comparison (no model)")
if retrieval:
    summary = pd.DataFrame(retrieval["summary"]).T
    summary.index.name = "variant"
    st.dataframe(summary, use_container_width=True)
    first = summary["expected_ranked_first"].str.split("/").str[0].astype(int)
    latency = summary["median_latency_ms"].astype(float)
    left, right = st.columns(2)
    left.subheader("Expected source ranked #1 (cases)")
    left.bar_chart(first, horizontal=True, x_label="", y_label="cases (higher is better)")
    right.subheader("Median retrieval latency (ms)")
    right.bar_chart(latency, horizontal=True, x_label="", y_label="milliseconds (lower is better)")
    st.caption(f"Source: `{retrieval_path}` · top {retrieval['top_k']} · GitHub {retrieval['github_mode']}")
else:
    st.info("Run `uv run python -m company_assistant.evaluation.compare_retrieval`.")

# --- Agent results -----------------------------------------------------------
st.header("2 · Agent results by case")
tables, failures = [], []
for key, label in AGENT_VARIANTS.items():
    run, path = agent_runs[key]
    if not run:
        continue
    for row in run["rows"]:
        tables.append(
            {
                "variant": label,
                "case": row["case_id"],
                "category": row.get("category", ""),
                "result": verdict(row),
                "status": row.get("status", ""),
                "expected found": row.get("expected_found", ""),
                "tools": ", ".join(row.get("tools", [])),
                "latency s": row.get("latency_s"),
            }
        )
        if row.get("behavior_pass") is False:
            failures.append((label, row))
if tables:
    frame = pd.DataFrame(tables)
    counts = frame.pivot_table(
        index="category", columns=["variant", "result"], values="case", aggfunc="count", fill_value=0
    )
    st.subheader("Pass / partial / fail by category")
    st.dataframe(counts, use_container_width=True)
    st.subheader("Median end-to-end latency (s)")
    st.dataframe(
        frame.groupby("variant")["latency s"].median().rename("median seconds"),
        use_container_width=True,
    )
    st.subheader("All cases")
    variant = st.radio("Variant", list(frame["variant"].unique()), horizontal=True)
    st.dataframe(frame[frame["variant"] == variant], use_container_width=True, hide_index=True)
else:
    st.info("Run `uv run python -m company_assistant.evaluation.agent_eval semantic` (and `hybrid`).")

# --- Feedback ----------------------------------------------------------------
st.header("3 · Employee feedback")
fb = feedback_summary()
cols = st.columns(3)
cols[0].metric("Feedback received", fb["total"])
cols[1].metric("👍 Useful", fb["useful"])
cols[2].metric("👎 Not useful", fb["not_useful"])
if fb["not_useful_reasons"]:
    st.dataframe(pd.Series(fb["not_useful_reasons"], name="count"), use_container_width=True)
st.caption("Collected from the 👍/👎 controls under each answer; no question or answer text is stored.")

# --- Failures ------------------------------------------------------------------
st.header("4 · Unresolved failures")
if failures:
    for label, row in failures:
        with st.expander(f"❌ {label} · {row['case_id']} ({row.get('category')}) · status {row.get('status')}"):
            st.markdown(f"**Answer:** {row.get('answer', '')}")
            if row.get("warnings"):
                st.markdown("**Warnings:** " + "; ".join(row["warnings"]))
            if row.get("provider_error"):
                st.code(row["provider_error"])
            st.markdown(f"**Tools used:** {', '.join(row.get('tools', [])) or 'none'}")
else:
    st.success("No failed cases in the loaded runs.")
