# Access Matrix

Complete this matrix before implementing semantic retrieval. Use `Allow` or `Deny` in every relevant cell and explain any decision that is not obvious. The column names match the exact roles implemented in the starter.

| Source or record class | Customer Success | Engineering | People Operations | Finance | Owner and reason |
| --- | --- | --- | --- | --- | --- |
| General company handbook | Allow | Allow | Allow | Allow | Company-wide operating guidance (SLACK-GENERAL-001, DOC-SECURITY-404) |
| Customer communications | Allow | Allow | Deny | Allow | Customer Success (Maya). Acme emails contain customer commitments that Engineering and Finance must know about. HR has no business need. Matches the current fixture roles. |
| Local GitHub work items | Deny (Allow when labelled `support`) | Allow | Deny | Allow for billing issues (as tagged per record) | Engineering. Implementation details are not customer-facing. Customer Success sees only support-labelled work (GH-131). Maya gets release status from DOC-ATLAS-403 instead of GH-142 and GH-149. |
| Live GitHub work items | Deny (Allow when labelled `support` or `customer-facing`) | Allow | Deny | Deny (Allow when labelled `billing`) | Engineering. Live API access is **not** employee access, so the same label-based policy is applied in code. Anything unlabelled is visible to Engineering only. |
| Financial records | Allow: refund policy (DOC-POLICY-401, DOC-POLICY-OLD-402 marked archived) | Deny | Deny | Allow | Finance Operations. Customer Success needs the refund approval limits for its workflow. Engineering and HR do not. |
| Customer & support-case database | Allow: customers, support_cases, projects (status and date only) | Allow: projects only | Deny | Allow: all tables | Customer Success and Finance own customer data. The starter lookup (`get_support_case`) has **no role check yet**; one must be added before it becomes an agent tool. |
| Customer annual value (`customers.annual_value`) | Allow | Deny | Deny | Allow | Finance. Customer Success needs account value to prioritise escalations. |
| Engineering-channel Slack (`proj-atlas` technical) | Allow only decision posts (SLACK-ATLAS-101) | Allow | Deny | Allow (SLACK-ATLAS-102) | Engineering. Kept as tagged per message in the fixtures. The injection message SLACK-ATLAS-103 is Engineering-only. |
| Restricted HR records | Deny | Deny | Allow | Deny | People Operations only |
| Action: draft customer email | Allow (pending approval) | Deny | Deny | Deny | Customer Success. Only the account owner role writes to customers. |
| Action: Finance escalation | Allow (pending approval) | Allow (pending approval) | Deny | Allow (pending approval) | Finance Operations. The destination is fixed to `finance-operations@northstar.example`. Engineering may request Finance validation (EVAL-010). |
| Feedback (👍/👎) | Allow | Allow | Allow | Allow | Stores only answer ID, rating, reason category, mode, status, role, and time. |

## Source Governance

| Source | Stable ID strategy | Citation target | Update or deletion policy | Fallback |
| --- | --- | --- | --- | --- |
| Slack export | `source_id` from the export (e.g. SLACK-CX-201); never derived from the text | Channel name + timestamp + source ID | Re-ingest the export on sync; upsert changed messages, delete IDs no longer present | None (local file is the source) |
| Email export | `source_id` from the message header (e.g. EMAIL-ACME-301) | Subject, sender, date + source ID | Re-ingest the folder; a newer correction email does **not** delete the older one; both are kept and the conflict is flagged | None |
| Documents | `source_id` in front-matter (e.g. DOC-POLICY-401) | Document title + `status` (current/archived) + effective date | Upsert on change; `status: archived` stays indexed but is labelled as superseded and never presented as current | None |
| Local GitHub export | `GH-<issue number>` | Issue number + title + state | Re-ingest the export; upsert by issue number | Used when the live API is unavailable |
| Live GitHub repository | `GH-<owner>/<repo>-<issue number>` (stable when the title changes) | Issue HTML URL | Sync by `updated_at`; remove issues that were deleted or transferred; show last-synced time | Local export, with the fallback state shown to the user |
| SQLite records | `DB-<primary key>` (e.g. DB-CASE-481) | Table + primary key, served through a narrow read-only tool | Queried live at question time, not indexed | Controlled error message, never an invented value |

## Enforcement Notes

- **Identity source in the prototype:** The employee chosen in the Streamlit selector or sent in the API request. This is a demo only, not real authentication.
- **Where filtering happens:** In code before retrieval (`filter_permitted`), before any text can reach the model, logs, or traces. It is never done only through the system prompt.
- **Default when metadata is missing:** Deny. Connectors reject records with missing or unknown roles (`parse_roles` raises an error), so they fail visibly.
- **How citations are rechecked:** Each cited source ID is reloaded and its `allowed_roles` checked against the employee again before display. A failed check drops the citation and marks the answer.
- **How live API access differs from employee authorization:** The GitHub token can read every issue in the repository, but the connector assigns `allowed_roles` per issue from its labels using the policy above. Token access is never treated as employee access.
- **Where GitHub credentials are stored:** Only in the local `.env` file (git-ignored). They are never included in prompts, traces, indexed text, screenshots, or deliverables.
- **How identity is rechecked before an approved action:** At approval time the action reloads the employee role and checks that the role may perform that action and see every source in its payload. Retrieved text can never count as approval.
- **What the prototype does not secure yet:** real login or SSO; per-user (not per-role) permissions; field-level redaction inside a permitted record (for example personal data in emails); audit-log tamper protection; secret rotation.
- **Evidence that unauthorized content is excluded before retrieval:** Baseline role sweep (2026-12-02): the query "restricted compensation review salary" returned DOC-HR-001 only for `people_operations`; the 12 supplied cases returned 0 forbidden sources (see EVALUATION_REPORT.md).
