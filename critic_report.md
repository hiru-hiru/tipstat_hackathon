# Critic Report (Stage 7)

**Target:** `docs/designs/memory-service.md`, lines 1 to 421 (the feature design)
**Standard:** `feature-spec-standard` (design critic and structural reviewer); the style reviewer used its persona only
**Context given to reviewers:** `SPEC.md`, `RULES.md`, `PROBLEM.md`, and persona A `questions.jsonl`, `actions.jsonl`, `stream.jsonl`

## Reviewer Status

| Reviewer | Lens | Status |
| --- | --- | --- |
| `egm-design` | Architecture and design critique | completed |
| `egm-structural` | Document structure | completed |
| `egm-style` | Technical writing | completed |

These are the reviewers' findings. None has been applied. Items that reverse a decision the author made are marked **[reverses an author decision]**. Findings that Stages 5 and 6 also raised say so.

## Prioritized Findings

### 🔴 Blocker

#### B1. Detection of pasted text in the user's own chat turn is deferred **[reverses an author decision]**
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** Non-Goals, Future Improvements, Ingestion step 7
*   **Description:** RULES section 7.2 says storing a poisoned instruction from pasted or forwarded content is tested explicitly and disqualifies from the top three prizes. The design's minimum protection (author stored on every record, nothing from another author becomes a user fact) does not cover pasted text inside a turn whose envelope author is the user. The `user_quote` substring check also passes, because the quote really is in the user's turn. Only quoted or forwarded blocks in email bodies are handled, and they are structurally detectable. No CUJ covers pasted text.
*   **Recommendation:** put this in the first build, even as an extractor-prompt instruction plus a code check that forces any statement quoted from a block that looks pasted (quote marks, "forwarded", "fwd:", email headers) to `said`. Add a CUJ.

#### B2. There is no Risks & Mitigations section
*   **Reviewer lens:** `egm-structural` (Blocker), `egm-design` (Major)
*   **Affected scope:** whole document
*   **Description:** The standard requires failure modes, security implications, scalability limits and mitigations. Risks are scattered across Open Questions, the Guard, Non-Functional Requirements and the Alternatives. There is no table covering model JSON failure rates, extractor prompt injection, long-message truncation, forget misses, token overflow in `/act`, or wall-clock overrun. Some failure modes have no mitigation at all (the forget fallback that "can delete too much or miss a target", and hints left in the `[removed]` text).
*   **Recommendation:** add a "Risks & Mitigations" section as a table (risk, impact, mitigation, how it is detected) and cross-link the scattered items into it.

### 🟡 Major

#### M1. Alternatives give attribution and circular reasons
*   **Reviewer lens:** `egm-structural`, `egm-design`, `egm-style`
*   **Affected scope:** Alternatives A to O
*   **Description:** Almost every "Reason for Rejection" says "Rejected by author" or "Not chosen by author", which the standard forbids without a linked source. Alternative A's reason ("the graph is the source of truth") is circular. C, E, F, G, H, I and J give no rationale beyond the attribution, and O says "open for the author to reverse". Several alternatives bundle two options under one heading, so the pros and cons cannot be tied to one.
*   **Recommendation:** drop the attribution and state the technical or scope trade-off. Split bundled alternatives. Keep O in Open Questions only if it is undecided. Stage 5 suggested compressing the list (keep A, E, G).

#### M2. The source of truth and the table count are stated inconsistently
*   **Reviewer lens:** `egm-style`, `egm-structural`, `egm-design`
*   **Affected scope:** Alternative A; Change model; Tables
*   **Description:** Alternative A says "the graph is the source of truth" and "two tables". The Change model section says the `statements` log is the source and `edges` is derived, and the Tables section lists six tables.
*   **Recommendation:** make the claim and the count agree with the Change model section.

#### M3. Undefined labels and ids
*   **Reviewer lens:** all three
*   **Affected scope:** Open Questions ("change model C"); Alternative E; Alternative B (`a-q15`)
*   **Description:** "Change model C" is never defined. Alternative E uses "A" and "C" for options its heading does not label, and they collide with Alternatives A and C. `a-q15` is an unexplained id.
*   **Recommendation:** name the options inline ("edit directly", "incremental plus rebuild on forget") and write "persona A question 15". Stage 6 raised the same point.

#### M4. The shared-item permission check is not implemented, and the envelope author can be spoofed
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** `rebuild()` rule 3; Relations; Alternative B
*   **Description:** The text says shared items change "by the people involved", but rule 3 only separates the user from everyone else. Any channel member can replace `due`, `owner`, `at_time` or `request`. A message such as "migration deadline moves to 30 Nov" from a stranger would be accepted and acted on by `/act`. An email `from` field is attacker-controlled yet treated as the envelope author. Stage 5 raised the same point.
*   **Recommendation:** accept a change to a shared item only when the author is already attached to that node (attendee, organiser, owner, or the sender of the original request). Otherwise store it as `said`. Add a test case.

#### M5. Ordering by `effective_from` can let a stale value win
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** `rebuild()` rule 1; Tables
*   **Description:** If `effective_from` is the event's own date, moving an event earlier (Friday to Wednesday) sorts the new statement before the old one, and the stale value wins. The meaning of `effective_from` for event-time relations is unspecified. Stage 5 raised the same point.
*   **Recommendation:** define `effective_from` as when the statement became true (the message time for events), keep the event's date in `value`, order by arrival, and add a test with an earlier-date reschedule.

#### M6. The guard and the tombstone check can block normal behaviour
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** Guard; Ingestion step 3; Recall step 1
*   **Description:** The stored terms exclude common words, but the Guard also matches single words such as "offer" as substrings, so "happy to offer help" is blocked in any outgoing message. A tombstone term in any later message blanks that text. Any question containing a term gets the fixed reply with no model call, so "offer" would cause false abstentions. The Stage 5 inventive catalyst raised the single-word problem.
*   **Recommendation:** match phrases, keep single-word matching only for the distinctive name, and quantify the false-positive cost. Consider "I don't have that" for questions that match only a generic word.

#### M7. Forget: rule false positives, ordering, coverage and overstated claims
*   **Reviewer lens:** `egm-design`, `egm-style`
*   **Affected scope:** Ingestion steps 2 and 3; Forget flow; Goals; Non-Functional Requirements
*   **Description:**
    *   The rule fires on "forget", "delete", "remove that". "Don't forget to buy Priya's gift" or "delete that draft" would start a destructive flow before anything is stored.
    *   The request is stored with "matched terms" replaced, but the real terms are decided later. The order is unspecified (Stage 6 raised this too).
    *   A topic spread over several messages, or paraphrased elsewhere, is left in place because targets are limited to 5 candidates and the guard checks only the chosen terms. Aliases, `keywords` and `display_name` on surviving rows may still hold the term. An assistant turn echoing the term is not scrubbed unless it matches.
    *   There is no atomicity: a crash between the delete and the tombstone leaves the data half-forgotten.
    *   The document says a model failure never loses a message and a forget is "never skipped". But a forget phrased outside the rule's list is caught only by the model's `is_forget` flag, so if the call fails nothing detects it.
*   **Recommendation:** gate the rule on imperatives addressed to the assistant. Run the forget in one transaction. Scrub `aliases` and `keywords`. Give the multi-message topic case an explicit mitigation. Narrow the claims to match.

#### M8. The claims about where forgotten terms and message text can exist
*   **Reviewer lens:** `egm-design`, `egm-style`
*   **Affected scope:** Non-Functional Requirements ("the tombstone is the only place"); Logging; Goals
*   **Description:** The tombstone is said to be the only place the terms exist, and no log holds text. But the stored forget request can retain variants, and the gateway log (`harness/proxy.py --log`), which is not under `LOG_DIR`, records every model call and may hold prompts with pre-forget text. The forgotten text was also sent to the model before the forget. The document does not say whether the scan covers the gateway log. Stage 5 raised this.
*   **Recommendation:** state what the scan covers and excludes, say the gateway log is local only, and drop "the only place".

#### M9. Ingestion size and token caps are undefined
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** Ingestion step 6
*   **Description:** The extraction input is "message text (capped)", up to 5 candidate nodes, unbounded open to-dos, a 14-day weekday table, the relation list and the previous assistant turn. No cap is given. Hidden messages are long, and truncation silently loses facts.
*   **Recommendation:** give per-section token caps that sum below 8,000, and define chunking or truncation for long emails and documents. Stage 5 suggested adding the weekday table only for messages with relative-date words.

#### M10. The time and cost numbers do not fit together, and there is no success target
*   **Reviewer lens:** `egm-design`, `egm-style`
*   **Affected scope:** Goals; Ingestion; Non-Functional Requirements
*   **Description:** The document says "a short timeout", "about 20 seconds" and a 6.8-second average. Seventy timeouts at 20 seconds would use the whole 20-minute message budget. There is no latency estimate for the model, no token or cost estimate (cost is a tie-break), and the first goal has no pass threshold. "Jobs within 90 seconds" and "stop at about 60 seconds" are not reconciled, and one sentence is garbled.
*   **Recommendation:** give one timeout number with a failure-rate assumption, a latency and token table per route, and a target score or a statement that none is set.

#### M11. The `/act` design has unmitigated gaps
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** `/act` steps 1 to 6
*   **Description:** If a rule misclassifies the request, the needed tool schemas are missing and the job cannot act, with no fallback. The plan is made before any tool runs, so a failed or dependent step cannot be re-planned beyond a mechanical repair. Read results are "clipped" with no sizes, so lists plus schemas plus the brief can approach the 8,000-token cap, and each retry and re-plan costs one of the 12 calls.
*   **Recommendation:** add a fallback to all schemas or a free loop, give clip sizes, and add a token check before each call.

#### M12. The `+05:30` offset is hard-coded
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** `/act` steps; Implementation item 2
*   **Description:** The hidden persona is a different person and may be in another timezone. A fixed offset specialises to the test data, which RULES section 6 forbids.
*   **Recommendation:** derive the offset from the stream timestamps.

#### M13. The Kavya handling assumes data the stream lacks
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** Merging and edge cases; CUJ 5 and CUJ 7; Recall rendering example
*   **Description:** The stream has only the handles `@kavya` and `@kavya.m`, no surnames or roles. Contacts are visible only during `/act`. At m014 (the allergy) no handle has been seen, and the bind-once rule has no stated way to attach the allergy statement to `@kavya` afterwards, which CUJ 5 needs. Once both handles exist the name stays unresolved, yet CUJ 7 expects `/act` to pick `@kavya` from memory.
*   **Recommendation:** define the retroactive binding and the signal that disambiguates (for example, co-occurrence with "badminton"). Stage 5 suggested letting the model choose among candidate contacts.

#### M14. User identity inference is fragile
*   **Reviewer lens:** `egm-design`
*   **Affected scope:** Ingestion step 1
*   **Description:** The user is "the most frequent recipient of direct messages and mail". A wrong guess changes who counts as "the user" for every scope and author decision. The document does not say how `@arjun` is linked to `arjun@ledgerly.in`. Stage 5 and Stage 6 raised this.
*   **Recommendation:** add a fallback and a validation test, and describe the handle-to-email link.

#### M15. Document structure
*   **Reviewer lens:** `egm-structural`, `egm-style`
*   **Affected scope:** The Problem; Open Questions; Non-Functional Requirements; Alternatives
*   **Description:**
    *   "The Problem" contains the proposed solution and the runtime limits.
    *   Open Questions sits before the architecture it refers to.
    *   "Additional Resources" and "Future Improvements" are nested under "Non-Functional Requirements" but are not non-functional content.
    *   Embeddings, span deletion, pasted-text detection, `/act` write-back and the guard retry text each appear in two or three places. Several Open Questions are not questions (a measurement, an accepted limit).
*   **Recommendation:** keep the problem section to the problem, move Open Questions after Alternatives, promote the two H3s to H2, give each item one home, and move accepted limits into the new Risks section.

#### M16. Claims about the practice data that are not in the stream
*   **Reviewer lens:** `egm-style`
*   **Affected scope:** The Problem; CUJ 1; CUJ 6
*   **Description:** The Problem lists "an email can contain an instruction" under the practice data, but persona A has no such email (m007, m009 and m032 are a CI notice, a facilities notice and a newsletter). CUJ 6 is not in the stream and cites no message id. CUJ 1 says the event is "updated and not duplicated when the user later asks to move it", but the assistant already updated `evt_dentist` at m028.
*   **Recommendation:** mark the email claim and CUJ 6 as invented or hidden-set cases, and make CUJ 1 say whether it refers to m028 or a new job.

### 🟢 Nit

*   The skip rule for short chat turns is ambiguous (per turn or per message) and would skip "Yes cancel it". Stage 5 raised this.
*   Inbound events are sent to the model only if they name a known node, so a first mention of a fact before its node exists stays raw only.
*   The `relationship` example "Nikhil is the manager" has no stream support in persona A.
*   The rebuild time "milliseconds" is not measured, and logging every decision on every rebuild is not costed.
*   The recall query is stemmed OR queries with no handling for very common words that make it match everything.
*   The decision code `outside_effective_date` has no matching rule in `rebuild()`.
*   "S per routine", "S per subject" and "S per label" are not defined in the key (add a Key column).
*   "The job check matches substrings" does not name the check (`no_message_containing`).
*   Status words are inconsistent ("proposed", "decided by the author", stacked parentheses in the headings).
*   The routing table sits inside numbered step 5 and the numbering resumes after it.
*   The non-goal "no implementation code" sits above a Detailed Implementation Plan.
*   Several lines are rhetoric or vague ("Runtime limits shape every choice", "more to debug with", "simple to build"), and "this keeps hedges" has no subject.
*   CUJ 4 lists two accepted outcomes ("scheduled, or a reminder") without saying so as a set, and gives the time with no date or timezone.
*   Files named in backticks are not links, and `concepts_brief.md` is cited.
*   The workflow note about the `superpowers` skills belongs in a README, not the design.

## Traceability

| Consolidated finding | Raw findings |
| --- | --- |
| B1 | design B1 |
| B2 | structural 1, design M1 |
| M1 | structural 2, design M2, style 8 |
| M2 | structural 7, design M2, style 4 |
| M3 | structural 6, design M2, style 5, style 23 |
| M4 | design M3 |
| M5 | design M4 |
| M6 | design M5 |
| M7 | design M6, style 1 |
| M8 | design M7, style 2 |
| M9 | design M8 |
| M10 | design M9, style 3, 7, 11, 12 |
| M11 | design M10 |
| M12 | design M11 |
| M13 | design M12 |
| M14 | design M13 |
| M15 | structural 3, 4, 5; style 9, 10 |
| M16 | style 6, 20 |
| Nits | structural 8 to 12; style 13 to 25; design N1 to N8 |
