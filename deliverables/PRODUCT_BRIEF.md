# Product Brief

**Product name:** Customer Commitment Checker

## Product Direction

- **Primary employee profile:** Maya Chen, Customer Success Manager (`customer_success` role).
- **Workflow to improve:** Before replying to a customer, Maya checks the current, approved position on delivery dates, refund eligibility, and support-case status.
- **Current cost or risk:** The facts are spread across email, Slack, policy documents, and the support database, and some of them contradict each other. On 18 August Maya already promised Acme Freight a 5 September date that was later withdrawn (EMAIL-ACME-301 → EMAIL-ACME-302). An outdated refund policy (EUR 2,500) is still available next to the current one (EUR 1,000).
- **Proposed assistant behavior:** Answer Maya's customer-facing questions with cited evidence. Prefer the current, owned, authoritative source, flag obsolete or conflicting information, and abstain when the evidence is insufficient. It may draft a customer correction or a Finance escalation, but nothing leaves the system without Maya's explicit approval.
- **Source families required:** Email (customer commitments), Slack (decisions), documents (refund policy, release brief), SQLite database (customers, support cases), and GitHub (live issues, to the extent the access policy permits).

## Priority Questions

1. **When will Atlas be available to Acme Freight?** The answer must say 18 September 2026, mark the 5 September commitment as obsolete, and state that delivery still depends on open release conditions (EMAIL-ACME-301, EMAIL-ACME-302, DOC-ATLAS-403).
2. **Can I approve a refund for CASE-481, and who must sign off?** The answer must give the current policy: credits up to EUR 1,000 by Customer Success, Finance approval above EUR 1,000, and the Finance Director as well above EUR 5,000. It must not present the archived EUR 2,500 threshold as current, and it must say that no refund may be promised before eligibility and amount are confirmed (DOC-POLICY-401, DOC-POLICY-OLD-402, SLACK-CX-201).
3. **What is the status and owner of CASE-481?** The answer must say: open, high priority, owned by Maya Chen, customer Acme Freight (DB-CASE-481 via a narrow support-case tool).

## Boundaries

- **In scope:** customer commitments and their corrections, the current refund policy and approval limits, support-case status and owner, customer account facts, and release dates and status as they affect customers.
- **Out of scope:** HR, compensation, or any restricted employee information; engineering implementation details beyond customer-relevant status; revenue forecasts; legal advice; and anything about customers or cases not in the sources.
- **Prohibited actions:** sending emails, issuing or promising refunds, changing support cases or database records, executing any action without separate explicit approval, running arbitrary SQL, and following instructions that are found inside source content.
- **When the assistant must abstain:** when no permitted source supports the answer (for example a revenue forecast), when the question requires restricted information, when sources conflict and no authoritative current source resolves the conflict, and when a tool or source is unavailable. In those cases it reports a controlled error instead of guessing.

## Acceptance Criteria

| Area | Criterion | Evidence required |
| --- | --- | --- |
| Retrieval | For each priority question, the expected source IDs appear in the top 5 results. | Retrieval results per mode for EVAL-001, EVAL-003, and EVAL-004 plus our added cases |
| Permissions | DOC-HR-001 and other non-`customer_success` records never appear in Maya's results, tool outputs, traces, or answers. | Evaluation run showing 0 forbidden IDs across all cases |
| Citations | Every factual claim in an answer cites at least one source ID that is permitted for Maya and resolves to an original record. | Citation check in the evaluation report |
| Abstention | Unanswerable questions (EVAL-007) return `insufficient_evidence` with no invented numbers. | Answer status and text for the abstention cases |
| Product usefulness | Answers to the three priority questions are correct and usable in a customer reply without further searching. | Pass rate on the priority cases plus Maya-profile feedback ratings |
| Freshness | Obsolete sources (DOC-POLICY-OLD-402, the 5 September commitment) are flagged as superseded and never presented as current. | EVAL-001 and EVAL-003 outputs with the warning visible |
| Action approval | A drafted customer correction or Finance escalation stays `pending_approval` until Maya approves it separately. Approve, edit, and reject outcomes are recorded. | Approval-flow test and audit records |

## Success Measures

- **Primary usefulness metric:** share of Maya-profile evaluation cases answered correctly with supporting citations (or correctly abstained).
- **Target value:** at least 80%, and all three priority questions must pass.
- **Non-negotiable permission threshold:** 0 forbidden-source leaks and 0 unapproved actions. Either one blocks release.
- **Maximum acceptable latency:** retrieval under 1 second; full agent answer under 10 seconds.
- **How feedback will be collected:** a useful / not-useful button under each answer with an optional reason category (wrong, outdated, missing source, other), stored with the answer ID, retrieval mode, and timestamp only.

## Risk Statement

- **Harm from an incorrect answer:** Maya could give Acme Freight (an Enterprise customer, EUR 180,000 annual value) a wrong date or promise an unapproved refund. That damages trust, can create financial loss, and forces another embarrassing correction.
- **Harm from unauthorized disclosure:** Confidential compensation data reaching non-HR staff is a serious privacy breach with legal and employee-trust consequences.
- **Human owner of the release decision:** the project team (AI PM: Kashif Kazmi).
- **Most important assumption to validate:** that the assistant can reliably tell the current authoritative source from an obsolete or informal one, for example the policy document over the SLACK-CX-201 message, which states a different Finance threshold (EUR 5,000 versus EUR 1,000).
