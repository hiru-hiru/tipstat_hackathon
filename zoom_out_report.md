# Zoom-Out Report (Stage 5)

**Target:** `docs/designs/memory-service.md` (full file)
**Context given to reviewers:** `SPEC.md`, `RULES.md`, `PROBLEM.md`, and persona A `questions.jsonl`, `actions.jsonl`, `stream.jsonl`

## Reviewer Status

| Reviewer | Lens | Status |
| --- | --- | --- |
| `egm-zoom-out` | Simplicity and scope (zoom-out standard) | completed |
| `egm-inventive-catalyst` | Contradictions and transforms (Mode: REVIEW) | completed |

These are the reviewers' findings and proposals. None has been applied. Items that reverse a decision the author made are marked **[reverses an author decision]**.

## Verdict

- **Zoom-out:** passes context sufficiency and root-problem focus. The handling of the two hard rules (leak, poisoned instruction) is strong. It does not pass the simplicity bar for a solo builder with about 6.5 hours who must explain every line (RULES sections 3 and 12). Part of it is shaped around persona A.
- **Inventive catalyst:** no Blocker. The log with a pure `rebuild()`, the per-request cap on model work, and the ids-only logs avoid false compromises. Four Major findings and two Nits.

## Prioritized Findings

### 🔴 Blocker

#### B1. Scope and complexity against the problem **[reverses an author decision]**
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** whole document; Technical Plan; Detailed Implementation Plan items 1 to 29
*   **Description:** The design proposes about 18 modules plus `tools/`, 11 test files and fixtures, a closed 19-relation list, an append-only statement log, a 7-rule `rebuild()`, 8 JSONL log types with an explain tool, a two-tier guard, and a plan/check/execute `/act` agent with 7 code checks. The hidden test is 175 messages, 46 questions and 23 jobs, and the whole history is about 37,000 tokens. Most of the points come from a current value per slot with an author, a search path, an honest "not mentioned", forget, and a good `/act` loop. Anything beyond that risks the 17:00 freeze. `/act` (40% of the score, and the main source of -0.25 outcomes) is step 5 of 6 in the build order, so time pressure falls on it first.
*   **Recommendation:** cut to a thin core: one `facts` table (subject key, slot text, value, author, source stream id, effective date, status, supersedes id), keep `raw_messages` with search, and keep the envelope-derived author, the `user_quote` check, modality, tombstone and guard as columns or small functions. Replace the log with "close the old row, insert the new row" unless the first build shows the rebuild is cheap. Forgetting by source id still works because each fact has one source. Reduce the 19 relations to about 6 to 8, or let the extractor emit a free-text slot plus a coarse kind. The reviewer notes this is close to Alternative A, and that the rejection argument for A is weak, since the columns A "needs anyway" are the same ones the graph needs.

#### B2. Ordering by `effective_from` can let a stale value win
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** `rebuild()` rule 1, Tables
*   **Description:** Statements are ordered by `effective_from`, then `recorded_at`. If a change moves an event earlier (Friday moved to Thursday), the new statement can sort before the stale one and lose. A stale value presented as current is scored as hallucinated (-0.25). For routines ("from next week", m017) `effective_from` is a future date, so a question asked before 9 November shows a mixed state.
*   **Recommendation:** order supersession by arrival order (`recorded_at`, the stream order), and use `effective_from` only to decide whether a value is current as of "now". Define that field's meaning separately from the event's own time value, or rename it.

### 🟡 Major

#### M1. Forgetting by whole message deletes unrelated facts **[reverses an author decision]**
*   **Reviewer lens:** `egm-inventive-catalyst`, `egm-zoom-out`
*   **Affected scope:** Forget flow step 4, Alternative O, Open Questions
*   **Description:** The design accepts whole-message deletion as the price of a complete forget. The hidden persona has many long, mixed messages, so this will happen more often there. The zoom-out reviewer also notes that the design's example is not a persona A test case: the forget target in persona A is m016, which holds only the job offer, and m014 is never a forget target. The risk is real for persona B, but the document presents it as a persona A result.
*   **Recommendation:** delete at statement level. Delete the statements whose subject, context node or terms match the picked topic, keep sibling statements, and mask the matched spans in the raw row. Keep whole-message deletion as the fallback when the model call fails. The post-delete scan and the guard stay mandatory, because a statement that mentions the topic only indirectly can survive. If the model call fails, prefer over-deleting: a miss is the dangerous direction.

#### M2. A broad forget rule can destroy data permanently **[reverses an author decision]**
*   **Reviewer lens:** `egm-inventive-catalyst`
*   **Affected scope:** Ingestion step 2, Forget flow step 3
*   **Description:** The rule fires on phrases such as "delete" and "remove that", which are ordinary chat ("delete the meeting"). A false positive deletes data for good. The design never says what happens when the rule matches and the model returns `is_forget` as false.
*   **Recommendation:** a rule match only quarantines the candidates (hidden from recall and the guard), and the model's confirmation triggers the purge. Release the quarantine if the model rejects the request. Keep the window to one request, and if both attempts fail, delete only on strict phrases ("forget", "don't keep").

#### M3. A failed extraction is permanent
*   **Reviewer lens:** `egm-inventive-catalyst`
*   **Affected scope:** Ingestion step 8, Alternative M, Performance requirement
*   **Description:** The harness never resends a failed message, and the design makes one call per message with the text capped, although each message may use two calls. A timeout, invalid JSON, or a capped long email loses its facts for good. A 20-second timeout also leaves no room for a second attempt.
*   **Recommendation:** use the second allowed call only when needed: retry once with a shorter prompt if the first fails, and split a long text into two chunks instead of truncating it. Shorten the first timeout to about 10 to 12 seconds. The brief's decision of one call per request would need to be reopened for this.

#### M4. Tombstone terms in plain text, and single-word guard terms
*   **Reviewer lens:** `egm-inventive-catalyst`, `egm-zoom-out`
*   **Affected scope:** Alternative K, Guard, Forget flow
*   **Description:** The design keeps readable terms and rejects hashes partly because "the reply can only repeat the user's wording", but the reply is a fixed sentence, so that reason does not hold. Separately, matching bare words such as "offer" as substrings in outgoing writes also blocks legitimate text ("offered to help").
*   **Recommendation:** store keyed hashes of normalised n-grams and names, expanded with the deleted statements' own keywords and aliases, and match n-grams and stems and not raw substrings. The author chose readable terms, so this is a question for the author. If readable terms stay, test the single-word guard on job-style requests.

#### M5. The "shared item" scope check is not implemented
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** `rebuild()` rule 3, Relations, Alternatives B, C and D
*   **Description:** The prose says shared items change by the people involved, but rule 3 only tests whether the author is the user. Any named author, for example someone in `#general`, can replace a shared `due`, `at_time` or `owner`. The only protection against a drive-by change to a deadline is the `user_quote` and author rule. Persona A already shows channel noise (m003, m005, m010, m013, m029).
*   **Recommendation:** define "involved" in code in its simplest form: accept a change to a shared item only if the author is already attached to that node (an earlier statement author, an attendee, the owner, or the user's stated manager). Otherwise store it as `said`. Add a test case.

#### M6. The relation list and extraction check are shaped around persona A and can fail silently
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** Relations table, Ingestion steps 6 and 7
*   **Description:** `progress` as "keep the highest" is the Northline case, and it breaks on a restart or a new season. `routine_exception`, `detail` and `trait` map to persona A cases, and RULES section 6 forbids special-casing the test data. A statement whose `user_quote` is not an exact substring is dropped whole when the model paraphrases, and the fact is then in raw text only, with no current-value logic.
*   **Recommendation:** allow a free-text slot key plus a small kind. Normalise whitespace and case before the substring test. Log the drop rate on persona A as a first-build metric.

#### M7. Recipient resolution depends on handle spelling
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** `/act` steps 3 and 5, CUJ 7, Merging
*   **Description:** Binding a bare first name to a handle depends on the first token of the handle (`@kavya` and `@kavya.m`). It would break for handles such as `@nk` or `@arjun.s`. In persona A, "Kavya" in m014 arrives before any handle exists, so it works by the ordering of the data.
*   **Recommendation:** give the plan call the candidate contacts plus the memory lines about each, and let the model choose. Keep the code check that the final recipient is in the candidate set and not a cancelled-plan attendee. Drop "bind once, never rebind".

#### M8. User identity inference is fragile
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** Ingestion step 1
*   **Description:** "Most frequent recipient of direct messages and mail" is a heuristic that is wrong when the first events are channel broadcasts. The author is the base of both hard rules, so a wrong user handle corrupts attribution.
*   **Recommendation:** use `source=user` events and the `to` of the first direct message or email with a single recipient. Fall back to treating chat turns as the user.

#### M9. Standing rules depend on extraction getting them right
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** CUJ 4, a-act08, `/act` step 5
*   **Description:** "Never message Nikhil after 9 pm" must become a structured `rules` row. If extraction misses it, the `/act` check never fires and the message is sent, which is a harmful action. The check also needs the "next allowed time" to land between 07:00 and 13:00 on 11 November.
*   **Recommendation:** also pass every standing-rule statement as plain text to the plan call, so an extraction miss does not become a harmful send. Verify the scheduled time lands in the expected window.

#### M10. What recall shows for hidden and cancelled items is undefined
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** `rebuild()` rule 6, Recall
*   **Description:** Dependents of a cancelled event are hidden, which a-q01 ("what's coming up") needs. But a-q05 and a-act04 need the cancellation itself shown, with a reason and who said it. The design does not say which edges recall can see.
*   **Recommendation:** state which edges recall sees and how a cancelled item is rendered ("cancelled, said by Rohan").

#### M11. Reuse and duplication
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** Implementation Plan items 3, 8, 16, 18, 20
*   **Description:** `harness/proxy.py` (`billable_text`, `_strip`, `_validate_chat`) already holds the gateway's token counting, so `mem/tokens.py` should mirror it exactly. `memory.py` already has an `llm()` helper, and a shorter timeout is a one-line change. `hello_world.py`, `scripts/smoke_test.py` and `world/loadtest.py` hold plain-HTTP tool call examples to follow for `worldclient.py`. The seven log kinds and the explain tool largely duplicate the gateway log and the harness run folder.
*   **Recommendation:** mirror the counting in one function, keep `llm()` with a wrapper, follow the existing HTTP pattern, and keep one ingest and decision log.

#### M12. Duplicated narrative and detail at the wrong altitude
*   **Reviewer lens:** `egm-zoom-out`
*   **Affected scope:** Non-Goals, Open Questions, Future Improvements, Detailed Implementation Plan
*   **Description:** Embeddings appear three times, Open Questions repeats Non-Goals, and the budgets are stated in three sections. The implementation list names chores (`.gitignore`, `requirements-dev.txt`, the prompt-history export, moving `design_draft.md`) and helpers (`estimate_messages`, `redact`) that are not architecture.
*   **Recommendation:** remove duplicates and move the chores to a checklist.

### 🟢 Nit

*   **`/answer` failure is passive** (`egm-inventive-catalyst`, Recall step 8). On a failed call, return the top rendered lines plus the code-computed values after the guard, with evidence from the same lines, instead of "could not be produced".
*   **The short-turn skip rule drops state changes** (both reviewers). "Dinner is cancelled" and "Skipped gym today" are under 6 words and can be skipped. Reuse the change-word list used for inbound events.
*   **Forget is not complete across sources.** The forgotten text was already sent to the model gateway, and the harness gateway log keeps it. The design's scan covers the data and log folders only, so do not claim completeness. Facts derived across messages are not linked back to their source.
*   **The tombstone check on `/answer` is a nicety, not a safeguard** (`egm-zoom-out`). A question worded without the topic phrase ("any new role?") skips the fixed reply and answers "not mentioned".
*   **The 14-day weekday table in every extraction prompt costs tokens.** Compute dates in code, and add the table only for messages with relative-date words.
*   **The `private` relation is declared and not used** in recall or the guard. Wire it in or drop it.
*   **Rollout** says "tag a commit after each step", but this checkout is not a git repository (`git init` is needed).
*   **The Alternatives section is long** (15 entries) and reads as justification. The reviewer suggests keeping A, E and G, and compressing the rest.
*   **CUJ 2 and `todo` scope.** State that Nikhil's m006 statement is a shared `owner` and `due`, and confirm that m021 (Kavya Menon's review request) reaches the model.

## What matters more than the design spends words on

*   **`/act` quality** is 40% of the memory score and carries the -0.25 outcomes. Make the memory brief a plain-text list of facts as well as structured edges.
*   **Usefulness points** (15% of each answer): the answer prompt should be told to flag importance, pending to-dos and what changed. Confirm it asks for them when the question has no entity.

## Traceability

| Finding | Source reviewer |
| --- | --- |
| B1, B2, M5 to M12, most Nits | `egm-zoom-out` |
| M1 to M4, `/answer` failure Nit | `egm-inventive-catalyst` |
| M1, M4, skip-rule Nit | both |
