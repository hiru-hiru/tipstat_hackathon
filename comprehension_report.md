# Comprehension Report (Stage 6)

**Target:** `docs/designs/memory-service.md`
**Feature design:** lines 1 to 421. **Detailed implementation plan:** lines 422 to the end.
**Reviewer:** `egm-comprehension`, status: completed. It read the document alone, with no background files and no document standard.

## What this proposes

Build a memory service for a personal assistant, run as an HTTP server (/health, /reset, /message, /answer, /act). Every incoming message is stored raw and searchable. Each message is also turned into "statements", one stated fact each, kept in an append-only log. A pure function, `rebuild()`, regenerates a graph of current "edges" from all statements after every change. It applies rules for modality, personal versus shared scope, restatements, reverts and cancellations. Questions are answered by ranked full-text retrieval plus one model call. Requests to act are handled by a plan, check, execute loop with a code-built "memory brief". A "forget" request deletes the target messages and everything derived from them and leaves a tombstone of the forgotten terms. A guard checks every outgoing text against the tombstone terms. Logs hold ids and codes only. The work is built in six steps, with persona A as the practice test.

## How the existing system works, per this document

The document describes a starting point that is mostly outside the document: a stock `memory.py` with a `MemorySystem` class (methods `reset`, `add_message`, `answer`, `act`) and a stock `llm()` helper with a 60-second timeout. A `server.py`, a harness (`python3 -m harness.run`, `harness/proxy.py`), a mock world with tool endpoints, and a gateway that caps model calls at 8,000 input tokens are also mentioned. The messages arrive as a stream with ids like `m014` and an envelope. The envelope has author, recipients, channel, labels and structured app-event ops such as add, update or cancel event. The document never shows the envelope or event format. Nothing is said about what the stock `memory.py` does beyond those two details. The document does not explain how the harness scores or calls the service. It also does not explain how `/act` receives its request or reaches the mock world, or how `now` is supplied.

The paraphrase matches the intended design. The gaps it reports are in how much of the surrounding system the document explains.

## Prioritized Findings

### 🔴 Blocker

#### B1. The input format is never defined
*   **Affected scope:** Overview; Technical Plan (routing table, author rules, statements by rule)
*   **Gap:** The envelope, the "stream", the app events and "structured ops with a known id" are used throughout, but the document never shows a chat message, an app event, or the JSON that `/message`, `/answer` and `/act` receive and return. It points to `SPEC.md` and `stream.jsonl` only in passing.
*   **Needed:** One sample chat message and one sample app event with their field names, and the request and response shape of the three main endpoints, inlined or linked.

#### B2. The existing system is not described
*   **Affected scope:** Detailed Implementation Plan (`memory.py`, `mem/*`)
*   **Gap:** The plan refers to a stock `memory.py`, `server.py`, `harness/`, `world/`, `scripts/check_submission.py` and `build.sh` without saying what they do. "Keep the four method signatures" gives no signatures. The five endpoints are listed but only four methods, and the document does not say where `/health` lives.
*   **Needed:** A short description of the starting files and the four method signatures, and where each endpoint is served.

#### B3. The `/act` tool surface is not described
*   **Affected scope:** Technical Plan, `/act` agent
*   **Gap:** `contacts_lookup`, `slack_schedule_message`, free-slot search and the `?apps=` schema fetch are named with no tool list, argument shapes, `tools_url` or result formats. A reader cannot tell how a plan becomes a write.
*   **Needed:** A short tool catalogue, or a link to it.

### 🟡 Major

#### M1. Scope values are defined in two ways
*   **Affected scope:** Relations table; Implementation item 5 (`mem/relations.py`)
*   **Gap:** The table uses personal (P) and shared (Sh), with "Sh if the event has other people, else P" and "P (Sh if it came from a request)". The implementation item adds a value "rule-dependent" and a value "none" that the table does not define.
*   **Needed:** One definition of the scope values.
*   **Elephant note:** The relation count is consistent: 19 rows in the table and "19 relations" in the plan. The reviewer's count concern comes from the unrelated figure "19 question categories".

#### M2. How many model calls a forget request uses
*   **Affected scope:** Ingestion; Forget flow; `mem/extract.py`
*   **Gap:** A `/message` may use 2 calls, and ingestion says "one model call at most". The forget flow says "the message's one model call" picks the targets, but item 9 lists "a second prompt for forget requests". It is unclear whether this is one call with a different prompt or two calls. The 20-second timeout against the 6.8-second average is also not explained.
*   **Needed:** State that a forget request uses one call with the forget prompt in place of the extraction prompt, and why 20 seconds is a ceiling and not the average.

#### M3. The order of redaction in the forget rule
*   **Affected scope:** Ingestion step 2; Forget flow step 1
*   **Gap:** Step 2 stores the request with "the matched terms" replaced by `[removed]` before anything else is stored. The terms are known only after the search and the model call, so at step 2 there is nothing to match. The document does not say how the request is redacted before the model sees it, or when the stored copy is rewritten.
*   **Needed:** The order of events: the model sees the request, the terms are found, then the stored copy is rewritten.

#### M4. "Structured" and free text parts of the user's own messages
*   **Affected scope:** Ingestion routing table; step 7
*   **Gap:** For direct messages and email the user sent, "statements by rule for the structured part; model call for the free text". The structured part of an email (subject, labels, recipients) is not defined. "Any field of an email body can only produce a `said` statement" conflicts with treating the user's own emails as the user's.
*   **Needed:** Which fields are structured, and whether an email the user wrote produces user statements.

#### M5. User identification
*   **Affected scope:** Ingestion step 1
*   **Gap:** The user's handle is inferred as the most frequent recipient of direct messages and mail. Author and scope rules rely on it. The document does not say how chat turns are identified as the user's, or what happens if the guess is wrong.
*   **Needed:** How chat turns are attributed, and what happens on a wrong inference.

#### M6. `rebuild()` rules are hard to follow
*   **Affected scope:** How `rebuild()` decides, rules 1, 4 and 5
*   **Gap:** The revert exception ("the author is the user or the person who changed it last") is unclear and seems to conflict with the personal-scope rule in rule 3. "Counter" is explained only by an example. `effective_to` and `recorded_at` are not used in the decisions, and the end of validity for a cancelled status is not described. Ordering by `effective_from` means a late message with an earlier effective date can sort before a newer fact, and the effect is not stated.
*   **Needed:** A precise statement of each rule and of the ordering.
*   **Elephant note:** The ordering concern is the same as zoom-out blocker B2.

#### M7. Terms used without definition
*   **Affected scope:** Whole document
*   **Gap:** "Persona A", "hidden persona", "jobs", "mock world", "harness", "gateway", "judge", "freeze", "top three prizes", the ids a-q04, a-q15 and a-act01, "the job check matches substrings", "the 19 question categories" and "8 job categories" (only some are named), "data-folder review", and "change model C" (Open Questions refers to option C of Alternative E, whose options are not labelled in its heading).
*   **Needed:** A short glossary, and labels for the options in Alternative E.

#### M8. Forget flow step 4: statements and edges are mixed
*   **Affected scope:** Forget flow step 4
*   **Gap:** "A statement supported by other messages is not deleted, since each statement comes from one message." The two clauses contradict each other: a statement has exactly one source, so "supported by other messages" can only mean an edge's `support` list. The text also deletes "nodes that now have no statements" and says nothing about nodes referenced by edges or tombstones, or `rules` rows.
*   **Needed:** Separate statements from edges, and state what happens to nodes and `rules` rows.

#### M9. How the two guard tiers are chosen
*   **Affected scope:** Guard; Forget flow step 3
*   **Gap:** The specific terms and the distinctive single words come from the model and are confirmed by code only for presence in the target. The rule that puts a single word in the stricter tier ("offer" is an example, "job" is excluded) is not specified. The statement "the tombstone is the only place the terms exist" is not reconciled with `forget.jsonl`, and the scope of the leak scan (`/tmp/memory-logs` is outside `/app`) is not stated.
*   **Needed:** The selection rule, and the exact folders the scan covers.

#### M10. Recall: importance and open to-dos
*   **Affected scope:** Recall step 2
*   **Gap:** "Importance of 2 or more" depends on a scale that is not defined, and "open to-dos" are not tied to a status field in `statements`.
*   **Needed:** The importance scale and where a to-do's open or done status is stored.

#### M11. The explain command after a forget
*   **Affected scope:** Logging; Explain
*   **Gap:** The explain command prints statements. After a forget the forgotten statements are deleted, so it does not leak them, but the document does not state it.
*   **Needed:** One sentence stating that explain reads only the statements that remain.

### 🟢 Nit

*   **Open Questions** repeats Embeddings from Non-Goals and mixes questions with recorded decisions ("Accepted limits", "Forget request text", "Delete by message or by span", which Alternative O also covers).
*   **Header and authorship.** The status is "In Review", while alternatives repeatedly say "Rejected by author". CUJ 6 has no message ids, and the other CUJs do.
*   **Implementation items 28 and 29.** "The session started one folder above the repository, so both project folders are checked" is unclear without context. `design_draft.md` appears as a file to move, but the design is already saved as `memory-service.md`.
*   **Timing.** "Under about 20 seconds on average" for jobs sits beside "within 90 seconds" and "stop at about 60 seconds", and the 90 seconds is not explained against the 60-second cap.
*   **CUJ 4.** The time "22:29" has no date or timezone, and "never after 9 pm" has no stated end of the window (the `window` column suggests one).
*   **Paths.** `LOG_DIR` and `DB_PATH` default to `/tmp`, and Rollout says the database is recreated on `/reset`. It is not stated whether the database survives a container restart.
*   **"No clear scope defaults to personal"** appears in several places, and the Open Questions raise scope edge cases again. Keep one statement.
