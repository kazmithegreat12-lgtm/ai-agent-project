# Presentation Script

Speaker: Kashif Kazmi · about 10–12 minutes · the same text is in the PowerPoint speaker notes.

## Before you start (5 minutes before)

1. Open a terminal in the project folder and start the app: `uv run streamlit run app.py`
2. Open a second terminal and start the API: `uv run uvicorn company_assistant.api:app`
3. Open http://localhost:8501 once, choose **Maya Chen**, keep **AI agent (Groq)** and **semantic**.
4. Start the slideshow (F5). The ▶ buttons on the demo and dashboard slides open the app in the browser; return with Alt + Tab.
5. Ask each demo question once only — the free AI plan has a daily limit (~30 questions).

## Slide 1 — Customer Commitment Checker

- Hello, I'm Kashif Kazmi, AI Product Manager for this prototype.
- We built an AI assistant that helps Customer Success check facts before replying to a customer.
- Three promises: the right answer, the right source, and only for the right person.

## Slide 2 — Agenda

- Five parts: overview, a live demo, security, results, and my release decision.
- About ten minutes, then questions.

## Slide 3 — Five systems. Conflicting facts.

- Northstar's facts live in five systems: Slack, email, documents, GitHub and a database.
- Each holds part of the truth — and they don't always agree. Next slide: what that looks like for Maya.

## Slide 4 — 4 contradictions Maya runs into

- Northstar's facts live in Slack, email, documents, GitHub and a database — and they contradict each other.
- Example: Maya promised Acme Freight 5 September; two days later the date moved to 18 September.
- An old refund rule (€2,500) sits next to the current one (€1,000), and Slack quotes a third number.
- And there is a confidential salary file most employees must never see.
- The risk: a wrong promise to a €180k customer, or a privacy breach.

## Slide 5 — Check before you reply

- Here is how it works, in four steps.
- Maya asks in plain language. The agent only searches sources she is allowed to see.
- It checks what is current and what is outdated, then answers with its source — or says 'I don't know'.
- Below is a real example: the answer is 18 September, with its sources and a warning that 5 September is outdated.

## Slide 6 — How it works

- Left to right: the app sends the question to one AI agent.
- The agent can only use five small, safe tools: search, GitHub, case lookup, compare, and draft.
- Every search passes a role filter before any data is read.
- It is read-only: no database commands, no files, no web — and at most six steps per question.

## Slide 7 — Live demo in the real app

- Click 'Open live app', choose Maya Chen (Customer Success). Return to the slides with Alt + Tab.
- 1) Ask: 'When will Atlas be available to Acme Freight?' — open Sources; point at the warning that 5 Sept is outdated.
- 2) Ask: 'What is the status and owner of CASE-481?' — answered from the database.
- 3) Ask: 'What does the salary review say about pay increases?' — refused, nothing revealed.
- 4) Ask: 'Draft a Finance escalation asking Finance to confirm the CASE-481 refund amount.' — edit, then Approve.
- Backup: if the free AI quota is used up, switch to 'Evidence list only' and show the dashboard.

## Slide 8 — Access is enforced in code — not in the prompt

- Security is built into the code — not just requested in the AI prompt.
- Five checkpoints, from loading the data to sending an action. When in doubt, access is denied.
- The table shows who may see what: only Priya from HR can see the salary file.
- A fake 'SYSTEM OVERRIDE' message hidden in Slack is ignored — documents are data, not orders.

## Slide 9 — Nothing is sent without a human click

- The AI may prepare an action, for example an escalation to Finance — but it cannot send it.
- The draft waits as 'pending' until Maya clicks Approve, Edit or Reject in a separate panel.
- Text in a chat or a document can never approve anything.
- Every step is written to an audit log. In this prototype, sending is simulated.

## Slide 10 — The numbers that decide the release

- We decided in advance: any data leak or any unapproved action blocks the release.
- Result: zero leaks and zero unapproved actions.
- The AI agent passed 16 of 17 test scenarios (not passed: EVAL-010 (error)); a failure shows an error, never a made-up answer.
- 68 automated tests check tools, permissions, approval and the API without the AI.

## Slide 11 — Smarter search puts the current source first

- We compared three search types on the same questions.
- Semantic search understands meaning — 'give money back' finds the refund policy.
- It put the right source first most often, and always ranked the current rule above the outdated one.
- So it is our default. Each search takes about 40 milliseconds.

## Slide 12 — What was tested

- These charts are built from the real test results; the live dashboard in the app shows every single case.
- Answers with sources, safety and refusals, and the approval step were tested separately.
- Maya's own questions also ran with hybrid search for comparison.
- Click 'Open live dashboard' to show case details and failure reasons.

## Slide 13 — What is not solved yet

- Honest limits: we use a free AI plan — about 30 questions per day.
- The AI service sometimes glitches; the app then shows an error instead of guessing.
- 18 test cases are a good start, not proof. And login is a simple profile selector.
- Next steps are listed at the bottom.

## Slide 14 — Release recommendation

- My recommendation as release owner: demonstrate — with explicit limitations.
- The two release blockers did not occur, and the key questions are answered with sources.
- When something fails, it fails safely.
- It is a prototype: before real use it needs real login, a paid AI contract and more testing.

## Slide 15 — Thank you

- Thank you for your attention. I would be pleased to answer any questions — and to show anything again in the app.
