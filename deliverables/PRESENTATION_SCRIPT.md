# Presentation Script

Speaker: Kashif Kazmi · ~10 minutes · same text as the PowerPoint speaker notes.

## Before you start

1. Start the app: `uv run streamlit run app.py` · and the API: `uv run uvicorn company_assistant.api:app`
2. Open http://localhost:8501, choose **Maya Chen** (AI agent + semantic).
3. F5 for the slideshow; the ▶ buttons open the app — back with Alt + Tab. Ask each demo question only once.

## Slide 1 — Customer Commitment Checker

- I'm Kashif Kazmi, AI Product Manager. This assistant helps Customer Success check facts before replying to a customer.

## Slide 2 — Agenda

- Five parts: overview, live demo, security, results, decision. About ten minutes, then questions.

## Slide 3 — Five systems. Conflicting facts.

- Northstar's facts are spread over five systems — and they don't always agree.

## Slide 4 — 4 contradictions Maya runs into

- Red is what Maya might find, green is what is actually true.
- A wrong date or refund limit to a €180k customer — or a salary leak — is the real risk.

## Slide 5 — Check before you reply

- Maya asks, the agent searches only what she may see, and answers with a source — or says “I don't know”.

## Slide 6 — How it works

- One AI agent with five safe tools, an access check before any data is read, and a hard stop after six steps.

## Slide 7 — Live demo in the real app

- Click “Open live app”, choose Maya. Ask: Atlas date for Acme · status of CASE-481 · salary review · draft a Finance escalation, then approve.
- If the free AI quota runs out: switch to “Evidence list only” and show the dashboard.

## Slide 8 — Access is enforced in code — not in the prompt

- Five checkpoints, default deny. Only Priya from HR can see the salary file; a fake “SYSTEM OVERRIDE” in Slack is ignored.

## Slide 9 — Nothing is sent without a human click

- The AI can only draft. Maya approves, edits or rejects — and every step is logged.

## Slide 10 — The numbers that decide the release

- Zero leaks and zero unapproved actions — our two release blockers. 16 of 17 AI scenarios and all 68 automated tests passed.

## Slide 11 — Smarter search puts the current source first

- Smart search found the right source first most often — and always ranked the current rule above the outdated one.

## Slide 12 — What was tested

- Answers, safety and approval were tested separately. The one miss was an AI service error after the draft was safely held.

## Slide 13 — What is not solved yet

- Free AI plan, rare AI glitches, a small test set and no real login — each with a clear next step.

## Slide 14 — Release recommendation

- My recommendation: demonstrate with explicit limitations. Safe and useful today, not yet production-ready.

## Slide 15 — Thank you

- Thank you — happy to take questions or show anything again in the app.
