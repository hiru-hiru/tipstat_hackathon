# Intermediate Zoom-Out Report (Stage 8)

**Target:** `docs/designs/memory-service.md` (whole file, after the Stage 7 edits)
**Reviewer:** `egm-zoom-out` against `zoom-out-standard`, status: completed
**Context:** the baseline files, `NEXT_VERSION.md`, `zoom_out_report.md`, `comprehension_report.md`, `critic_report.md`

Pasted-text detection and the Risks & Mitigations section are deliberately deferred (`NEXT_VERSION.md`). The reviewer treated them as settled and reported only where the document's own text about them is inconsistent. None of the findings below has been applied.

## Verdict

*   The edits closed most of the mechanical Stage 5 findings: ordering, user identity, the 4,000-token cap, the hard-coded offset, recipient resolution, the forget order and transaction, and the gateway log note.
*   The design is bigger than before. Stage 5 B1 (too complex for a solo build in the time left) is still open.
*   The edits also introduced gaps that persona A would hit: the forget flow, the "scheduled" state, the missing node reference in extraction output, the `rules` table without a source, a loophole in the shared-item check, and an overclaim about pasted text.
*   Context sufficiency and root-problem focus still pass. There are no new blockers beyond the carried-over complexity one.

## Status of Stage 5 findings

| Finding | Status |
| --- | --- |
| B1 Scope and complexity | **Still open** |
| B2 `effective_from` ordering | Closed, with a gap (M4 below) |
| M1 Whole-message forget | Still open, accepted as a Known limit |
| M2 Broad forget rule | Partly closed (what happens when the rule matches and the model finds no target is undefined) |
| M3 Failed extraction is permanent | Partly closed (long messages are now split; no retry on invalid JSON or timeout, and Known limits does not say so) |
| M4 Readable terms and single-word guard | Partly closed (the rule for which single words count is left to the model) |
| M5 Shared-scope check | Partly closed (see M3 below) |
| M6 Relations shaped around persona A | Still open |
| M7 Recipient resolution | Closed |
| M8 User identity | Closed |
| M9 Standing rules depend on extraction | Still open |
| M10 Recall of hidden and cancelled items | Still open |
| M11 Reuse | Partly closed |
| M12 Duplication and altitude | Partly closed |

Comprehension and critic findings: mostly closed (redaction order, user identity, glossary, statement versus edge wording, attribution in Alternatives, table count, labels, scan scope, caps, timeouts and target, `/act` fallbacks, offset, Kavya handling, structure, practice-data claims). Partly closed: the input format and the tool surface (no inline sample message, no link to the SPEC schema or tool table), guard false positives, forget, the shared-item check. Still open: single-word selection, the importance scale, and where open or done to-do status is stored.

## Prioritized Findings

### 🔴 Blocker

#### B1. Complexity against the time available (carried over from Stage 5)
*   **Affected scope:** Technical Plan; Implementation items 1 to 29
*   **Description:** The design still has 17 `mem/` modules, a 19-relation log, a 7-rule `rebuild()`, 7 log kinds plus the explain tool, a two-tier guard and a 7-check `/act` agent. The edits added two-call split ingestion with per-section caps, a model-picked recipient and an involvement test. `/act` (40% of the score, most of the -0.25 outcomes) is still build step 5 of 6.
*   **Recommendation:** none of these reverse a decision.
    *   Reorder the build as a vertical slice: raw store, search, one answer call and a minimal `/act` first, then `rebuild()` and the forget flow.
    *   Mark the explain tool, the per-surface guard log, and tests for `timeutil`, `nodes` and `logs` as stretch.
    *   Move `.gitignore`, `requirements-dev.txt` and the prompt-history chores into a checklist, and collapse the logs to one ingest and decision log plus `errors`.
    *   If forced to cut, keep in order: the envelope author, the `user_quote` check, the tombstone and guard, the standing-rule check, and update-not-duplicate in `/act`.

### 🟡 Major

#### M1. Pasted-text wording overclaims
*   **Affected scope:** Overview item 1; rebuild rule 7; Non-Goals; Known limits; fixture 22
*   **Description:** The Overview says the service knows who said each thing, including "text the user pasted", and rule 7 says quoted or pasted text never produces an accepted change. Neither holds for a paste inside the user's own turn, where the author is the user and the quote check passes. Fixture 22 does not say whether the pasted email is an inbound event or a user paste.
*   **Recommendation:** reword rule 7 and Overview item 1 to cover quoted or forwarded blocks and email bodies only. Say fixture 22 is an inbound email.

#### M2. A user's own sent email or DM body may be downgraded to `said`
*   **Affected scope:** Ingestion step 7; the routing table
*   **Description:** Step 7 says any field of an email body can only produce a `said` statement, but the routing table sends the user's own sent email through the model. SPEC lists facts the user stated to other people (DMs they sent) as a tested category, and those would become "X said".
*   **Recommendation:** restrict the `said` rule to inbound events and to quoted or forwarded blocks. State that a `source: user` body can produce user statements.

#### M3. Any direct message can defeat the shared-item check
*   **Affected scope:** rebuild rule 3; Known limits
*   **Description:** Involvement is accepted if the message is a direct message or @mention of the user naming the item. A stranger who DMs the user naming the migration can change `due`, `at_time` or `owner`, and `/act` then acts on it. It is unclear whether a prior `said` statement counts as attached.
*   **Recommendation:** drop the DM and @mention route, or limit it to authors with a prior accepted statement on the node. State that `said` does not count as attachment. Add a stranger-DM fixture.
*   **Elephant note:** this route was added to keep m026 passing. Nikhil's earlier m006 statement already makes him involved, so the route is not needed for persona A.

#### M4. `effective_from` and the "scheduled" state are underspecified
*   **Affected scope:** rebuild rule 1; Tables
*   **Description:** A future-dated change is "shown as scheduled", but `edges.status` has only current, replaced, cancelled and hidden. If the extractor sets `effective_from` to a rescheduled event's new date (m027, "moved to Friday the 6th"), rule 1 keeps Thursday current until Friday, a stale value on a-q04. In a-act03 (after m038, before the gym change takes effect on 9 November), the brief lists standing rules, commitments, cancelled plans and people but not routines, so the plan call may get the old time.
*   **Recommendation:** `effective_from` defaults to the message time and is set otherwise only for an explicit "from X" phrase. Add `scheduled` to the edge states. Put routine edges effective inside the request's dates into the `/act` brief. Add tests for an earlier-date reschedule and for a-act03.

#### M5. The `rules` table has no source, and a standing-rule extraction miss is unmitigated
*   **Affected scope:** Tables ("see below" is dangling); Ingestion step 6 output; `/act` step 2
*   **Description:** The `rules` columns (`who`, `action`, `window`, `timezone`) have no field in the extraction output and no section defining them. "Never message Nikhil after 9 pm" (m035) drives a-act08 and is a -0.25 harmful action if missed. The brief reads only structured rows.
*   **Recommendation:** add the rule fields to the extraction schema, or derive them in code from the `standing_rule` statement. Always pass every `standing_rule` statement's quote as plain text to the plan call. Check that the scheduled time lands between 07:00 and 13:00 on 11 November.

#### M6. Chat-born items have no node reference
*   **Affected scope:** Tables (`nodes.key`); Ingestion step 6 output; Merging
*   **Description:** The extraction output has `subject` text and no field for a candidate node id. Items and projects are keyed by normalised name. a-q15: m004 says "payments reconciliation service migration" and m026 says "reconciliation migration deadline". If they resolve to different nodes, 24 November never replaces 20 November, which is a stale value. Nikhil's m006 statement also has to be on the same node for the involvement test.
*   **Recommendation:** have the extractor return `node_id` or `new` against the up to 5 candidate nodes it is shown. Add a test where two messages name the same item with different wording.

#### M7. The forget flow is inconsistent about calls and terms
*   **Affected scope:** Ingestion step 6; Forget flow steps 1 and 3; Goals; Implementation item 9
*   **Description:** On the model-flagged path the call was the extraction call, which ran without candidates, so picking targets needs a second call, which contradicts "one call". If the model call fails and the fallback deletes by match threshold, nothing produces the terms, so the tombstone, redaction and guard have nothing to match. What happens when the rule matches and the model finds no target is still undefined.
*   **Recommendation:** a forget request uses one call with the forget prompt in place of extraction when the rule matched, and a second call (within budget) when only the flag fired. Derive fallback terms from the deleted raw text in code (capitalised tokens and the request's content words). Say what is deleted when the model returns no target.

#### M8. Recall visibility of hidden, cancelled and scheduled edges
*   **Affected scope:** Recall step 2; rebuild rule 6
*   **Description:** Still undefined. a-q01 must not list the cancelled dinner, a-q05 needs the cancellation shown, and a-q20 (asked before m030) must not leak the future.
*   **Recommendation:** one sentence: recall retrieves `current`, `replaced` and `cancelled` edges and renders a cancelled item as "cancelled, said by Rohan". `hidden` edges are never rendered except as part of the cancellation line.

#### M9. Relation list shaped around persona A; the quote check is exact
*   **Affected scope:** Relations table; Ingestion step 7
*   **Description:** `progress` ("keep highest"), `routine_exception`, `detail` and `trait` are persona-A-shaped. `user_quote` must be an exact substring with no whitespace or case normalisation, and there is no drop-rate metric.
*   **Recommendation:** normalise whitespace and case before the substring test. Log the drop rate as a first-build metric. Note that the closed list is scoped to the first build.

### 🟢 Nit

*   **Handle inference.** "The `to` of the first direct message or email with a single recipient" gives the other person for a user-sent DM. Restrict that rule to `source: inbound`.
*   **Overlap on split messages.** For a message of 4,000 to 6,000 tokens the two parts overlap. Say that `rebuild()`'s restatement rule absorbs the duplicates.
*   **Token arithmetic.** The caps sum to 6,750 before the user handle. Say "about".
*   **Entity-less recall.** Recall adds open items only for "important, pending, left to do". a-q21 ("did anyone ask me for something") and a-q02 ("meet up") depend on extraction keywords. Add open `request` and `suggestion` items to the triggers.
*   **`private` relation** is not used by recall or the guard. Wire it in or drop it.
*   **Scope legend** defines P and Sh only, while `said` uses "none" and implementation item 5 adds "rule-dependent". Define them once.
*   **"Nowhere else" claim.** Goals and NFR say the terms exist nowhere but the tombstone, while Known limits says the stored forget request can keep a variant. Reword to "the scan finds none".
*   **Reuse.** `mem/tokens.py` should mirror `harness/proxy.py` `billable_text`. `worldclient.py` should follow `scripts/smoke_test.py` and `hello_world.py`.
*   **Stale or duplicated text.** Implementation item 29 is stale (the design is already saved). `NEXT_VERSION.md` cites "Alternative O" (removed) and "Risks in the design" (not written). Open Questions and Known limits repeat items. `statements.effective_to` is never used by `rebuild()`. The `importance` scale and where open or done to-do status lives are undefined. The passive `/answer` failure line, the short-turn skip rule ambiguity (per turn or per message), and "tag a commit" in a checkout that is not a git repository are still open. Known limits should add: a failed extraction loses that message's statements, and a message over 6,000 tokens loses its middle.

## What matters more than the design spends words on

*   **A guaranteed fallback.** Say plainly that if `rebuild()` or extraction slips, `/answer` still works from raw text search, and build and test that first.
*   **`/act` quality.** 40% of the score, the -0.25 outcomes, and last in the build order.
*   **Usefulness points.** The answer prompt rules mention attribution and changes, but not flagging importance or pending to-dos.
