# Implementation Readiness Report (Stage 9)

**Target:** `docs/designs/memory-service.md`, lines 433 to 605 (the Detailed Implementation Plan). Lines 1 to 432 were read as the design it implements.
**Standard:** `implementation-readiness-standard` (readiness and codebase reviewers); the style reviewer used its persona only.
**Context given to reviewers:** `SPEC.md`, `RULES.md`, `PROBLEM.md`, persona A questions, jobs and stream. The codebase reviewer also read the repository (`memory.py`, `server.py`, `Dockerfile`, `harness/`, `world/`, `scripts/`). It could not run Docker or Python, so its notes on FTS5 and `secure_delete` come from reading code.

## Reviewer Status

| Reviewer | Lens | Status |
| --- | --- | --- |
| `egm-implementation-readiness` | Could an engineer build this without design decisions | completed |
| `egm-codebase-details` | Claims checked against the repository | completed |
| `egm-style` | Technical writing | completed |

Pasted-text detection and the Risks & Mitigations section are deferred (`NEXT_VERSION.md`) and were not reported. None of the findings below has been applied.

## Verdict

**Not ready.** The file boundary is mostly sound and the phasing is close. But an engineer would have to make many design decisions in the parts that matter most: how app events become statements, the extraction output, the numeric thresholds, the tombstone format, the `/act` checks and the tests. The plan mostly restates the design per module and does not turn it into concrete steps.

The codebase reviewer confirmed these claims match the repository: the default `memory:MemorySystem` and the four method signatures, the stock `llm()` timeout of 60 seconds, `COPY . .` in the Dockerfile (so `mem/`, `tools/` and `tests/` reach the image), `scripts/.owned.sha256` hashing only the Dockerfile and compose file, the 12 check types the persona A jobs use, the world's `?apps=` filter and tool paths, and that a naive datetime fails in the world (so the offset normaliser is needed).

## Prioritized Findings

### 🔴 Blocker

#### B1. The `/health` gate cannot be implemented as written
*   **Reviewers:** readiness, codebase
*   **Affected scope:** Implementation item 4; Verification Plan "Compilation/Build"
*   **Description:** The plan says `/health` stays true only after the FTS5 self-check passes, and also leaves `server.py` unchanged. `server.py` returns `{"ok": true}` for `/health` without consulting `MemorySystem`, and it creates `MemorySystem()` at import time. A failed check can only crash startup. It cannot make `/health` return false, so the verification step is not observable.
*   **Recommendation:** state the real mechanism: the self-check runs in `MemorySystem.__init__` and raises, so the container never starts serving. Say whether `__init__` opens the database. Drop "true only after".

#### B2. App events have no mapping to statements
*   **Reviewers:** readiness, codebase
*   **Affected scope:** Implementation item 10; the routing table; fixtures
*   **Description:** The plan names add, update and cancel event, RSVP, add and update task, add reminder, and "doc and email metadata". The world ops also include `add_person`, `add_channel`, `complete_reminder`, `update_doc`, `add_doc_comment` and `add_task_comment`, and none of those is handled (fixture 22 requires "an added contact"). There is no table from op fields to relations, subject node, value and author. For example: which `update_event` fields become `at_time`, `at_place` or `status` (m028 carries id, start, end and title); whether an RSVP `declined` is a `status` or an `attendee` (no RSVP relation exists); how `update_task` fields map to the 19 relations; and how "the structured part" of a user-sent DM is split from its free text.
*   **Recommendation:** add a table keyed by op: fields, relation, subject node key, value, author rule.

#### B3. The extraction output contract is incomplete
*   **Reviewers:** readiness, codebase
*   **Affected scope:** Implementation items 6, 9, 10, 11, 12; Ingestion step 6
*   **Description:** The listed JSON cannot fill the `statements` table or satisfy the validation rule. It has no `turn` field, although the quote must be a substring of a turn by that author. Nothing says how `subject` and `context` strings resolve to `nodes` rows or to `context_node` (and Stage 8 M6 asked for a `node_id` or `new` against the candidates). "Normalised name" is undefined. Item 6 says the model returns "a phrase and an anchor" for a date, while the design treats `effective_from` as a value, so the exact shape is unclear. The `rules` table (`who`, `action`, `window`, `timezone`) has no field in the output and no module that fills it, yet `act.py` depends on that row for the standing-rule check.
*   **Recommendation:** give the exact JSON schema and a prompt skeleton, the mapping of each field to a column, the date contract, and how "never message Nikhil after 9 pm" becomes a `rules` row.

#### B4. Numeric parameters and rules are left to the implementer
*   **Reviewers:** readiness
*   **Affected scope:** Implementation items 2, 7, 13, 15
*   **Description:** `config.py` holds the skip rule, the forget match threshold and the recall packing sizes, but no values or formulas are given. The forget threshold matters most, because it decides what is deleted when the model call fails (a wrong value deletes too much or leaves a leak) and no scoring function is given. Also undefined: the forget phrase list as a pattern, how "name" is detected in the skip rule, the rule for "distinctive single words" in the tombstone, and per-tier packing sizes.
*   **Recommendation:** give initial values, formulas and a tuning step against persona A.

### 🟡 Major

#### M1. The database schema is not concrete
*   **Reviewers:** readiness, codebase
*   **Affected scope:** Item 4; Tables
*   **Description:** No DDL: column types, keys, indexes, NOT NULL rules. `raw_messages.type` conflicts with `forget_request` rows. `object` or `value` may be one column or two. JSON-valued columns (`support`, `target_stream_ids`, `aliases`, `terms`) have no storage rule. The FTS5 table kind is undecided. The `'rebuild'` command the plan relies on is not available for contentless tables, and deleting from a standalone FTS5 table leaves old segments until a rebuild or merge, so whether `secure_delete` scrubs the terms depends on this choice. There is no table for `now`, the inferred user handle and email, the latest UTC offset, the previous assistant turn, or `SCHEMA_VERSION`, and no startup step compares the stored and current schema version.
*   **Recommendation:** give exact DDL, the FTS5 declaration (content, tokenizer, columns), a `meta` table, and the schema-version step.

#### M2. Tombstone format and the leak scan are undefined
*   **Reviewers:** readiness, codebase
*   **Affected scope:** Items 13, 14; Forget flow step 6; Verification Plan
*   **Description:** `tombstones.terms` is one column, but the guard needs two tiers (names and phrases, plus distinctive single words). The scan "for the terms outside the tombstone" has no owner file and no method. A SQL scan misses freelist residue and the journal file. A raw-byte scan would hit the tombstone itself. The default "data folder" is `/tmp/memory.db` plus its journal directly inside `/tmp`, so no data folder exists. A `reset()` that deletes the database file does not zero it on disk. Reading all rows on every forget is also a performance choice.
*   **Recommendation:** encode the two tiers (for example two JSON arrays), name the scanner file, say whether it reads raw bytes and how tombstone pages are excluded, and list the paths it covers.

#### M3. The `/act` checks and the brief have no algorithms
*   **Reviewers:** readiness, codebase
*   **Affected scope:** Items 16, 17; `/act` steps
*   **Description:**
    *   The rule that picks apps has no keyword table, and the "fetch all schemas and plan once more" fallback is not tied to the 12-call budget.
    *   The plan JSON has no schema or example, and the reply call has no prompt or output spec.
    *   "Recipient must be a candidate" needs a per-tool recipient extractor (`slack_send_message`, `email_send` to, cc and bcc, calendar attendees), which is not given.
    *   The flight: there is no source for the flight time, no buffer (a-act02 treats a meeting overlapping 15:30 to 23:59 as harmful, against a flight at 18:15, so a meeting ending at 17:30 scores -0.25), and no overlap rules for all-day, tentative or declined events.
    *   Next allowed time: a-act08 needs a scheduled message between 07:00 and 13:00 on 11 November (or a reminder that day). "Next morning" has no clock time and the window end is not stored.
    *   Update, not create: "same id, or same title and day" fails a-act07, where the dentist moves from Friday 6th to Monday 9th. The new day differs, so a duplicate would be created, failing `max_new_events` and `event_has`. The match must be by title across days, or by id.
    *   The brief's format and caps, and what `tokens.py` trims first, are unstated.
    *   Missing paths: calendar tools raise "event is cancelled" on cancelled events; hidden jobs can use `event_rsvp`, `email_sent`, `task_updated`, `doc_commented`, `no_email_to`, `event_intact` and `no_writes`, and the plan has no step for RSVP, decline or email.
*   **Recommendation:** add these as explicit constants and rules in item 17.

#### M4. The world client contract is incomplete
*   **Reviewers:** codebase
*   **Affected scope:** Item 16; design line on the user record
*   **Description:** `GET /tools` returns `{"tools": [...], "clock": ...}` and `POST /tools/<name>` returns `{"result": ...}`. Tool errors come back as HTTP 400 with `{"error": ...}`, so `urllib` raises `HTTPError` and the body must be read from the exception, otherwise the mechanical repair in `/act` step 6 cannot recognise the error text. `tools_url` already contains the tenant prefix and may be `None` or unreachable (`check_submission --live` passes an unreachable URL), with no connect timeout or failure behaviour stated. The design says the world's user record confirms the handle at `/act`, but the user record is not a tool (it is visible only through `contacts_lookup`), and item 17 has no step for it.
*   **Recommendation:** specify the response shapes, the error handling, the `None` case, and how the user is confirmed.

#### M5. The model client parameters are unspecified
*   **Reviewers:** readiness, codebase
*   **Affected scope:** Items 2, 3, 8
*   **Description:** No `max_tokens` per call type (a small value returns empty content, and the gateway clamps at 4,096), no temperature, no statement on `response_format` (it counts toward tokens), and no rule for extracting JSON from a reply with code fences or trailing text. How the timeouts (12, 15, 20, 10, 24 and 60 seconds) reach the call, and what happens to a late response, is unstated. `config.py` gives no defaults for `OPENAI_BASE_URL` and `MODEL`. The hard trim in `tokens.py` does not say what is trimmed first. The gateway's counter (`harness.common.approx_tokens`) floors an integer division over the whole joined text, and also counts `name`, `tool_call_id`, `tools`, `response_format`, `stop` and `tool_choice`, and the plan says only "divided by 4".
*   **Recommendation:** specify these parameters, and mirror `harness/proxy.py` `billable_text` in `mem/tokens.py`.

#### M6. The build order does not match module dependencies
*   **Reviewers:** readiness, codebase, style
*   **Affected scope:** Build order
*   **Description:** Step 1 includes `statements`, which needs `nodes` and `relations` (step 3), and says to measure `rebuild()` time, though `rebuild.py` is built in step 3 and no stream generator is listed. Step 2 (`forget`) calls `rebuild()`, deletes nodes and builds `rules`, all from step 3, and is tested with "the forget fixture", which is step 6. Step 1 says the service "starts and answers" but `recall` arrives in step 4, with no stub behaviour for `/answer` and `/act` in steps 1 to 3. `tools/explain.py` is in no step. Stage 8 and the codebase reviewer both suggest a vertical slice first.
*   **Recommendation:** re-sequence (move `nodes`, `relations`, `rebuild` ahead of `forget`, or move the timing and fixture to step 3), define stub behaviour, and place `explain`.

#### M7. The test plan has no cases or assertions
*   **Reviewers:** readiness, codebase, style
*   **Affected scope:** Items 21, 22; Verification Plan
*   **Description:** Item 21 lists 11 file names and no cases. There are no test files for `db`, `llm`, `extract`, `relations`, `worldclient`, `config` or `memory.py`, and "one file per module" and "every module has failure-path tests" are not accurate. The fake model and world clients, the fixture replay script and the log checker have no file. Fixtures name scenarios but give no inputs or expected outputs. Tests-first is not scheduled. There is no pass bar ("read the answers by hand" is not a criterion), and the expected correct answers for persona A are not stated.
*   **Recommendation:** list the exact files, give cases with expected values (revert, earlier-date reschedule, stranger's deadline, skip-rule boundaries at 5 and 6 words, estimator values for ASCII and non-ASCII text, forget with a failed model call, two-call long-message split), and state the pass bar (the 50% target).

#### M8. The end-to-end command is wrong
*   **Reviewers:** codebase
*   **Affected scope:** Verification Plan "E2E/Integration"
*   **Description:** `--proxy` takes a URL, so a bare `--proxy` is an argparse error. The plan never says to start `python3 -m harness.proxy --port 8787 --log <file>`, which needs `OPENROUTER_API_KEY`, and the service must run with `OPENAI_BASE_URL` pointing at it. `--world auto` starts the world on 127.0.0.1 inside the harness process, so when the service runs in Docker (build step 6) `/act` cannot reach it. The container run needs `--world <url> --world-public http://host.docker.internal:<port>/t/<tenant>` as in the SPEC. `runs/N` is an unexplained placeholder, and the verification bullets are mislabelled (a runtime health check under "Compilation/Build", `py_compile` under "Static Analysis & Linting").
*   **Recommendation:** give the exact commands for a local run and a container run, and relabel the bullets.

#### M9. The file boundary has errors and gaps
*   **Reviewers:** readiness, codebase, style
*   **Affected scope:** Items 19, 24 to 29
*   **Description:** Item 29 says "Modify, then move", but the design is already at `docs/designs/memory-service.md`, `design_draft.md` still exists, and the design links `../../concepts_brief.md` (the repository root), which "beside it" would break. `NEXT_VERSION.md`, the five review reports and `env` exist but are not in the plan (say whether they stay in the public repository). `README.md` has no definite change. Item 28 is a procedure (copy session exports, remove personal data) more than a file change, and its wording about two project folders is hard to follow. `check_submission.py` fails until a non-README file exists in `prompt_history/`, so build step 1's "run it now" will report a failure that is expected. `.gitignore` already has `runs/` and `__pycache__/`, so only `*.db`, `*.db-journal` and `.pytest_cache/` are new, `memory-logs/` is unnecessary because `LOG_DIR` is in `/tmp`, and `.dockerignore` is not touched, so a local database would be copied into the image. `requirements.txt` is "Modify" with no change. `tools/explain.py` run as a script puts `tools/` and not the repository root on `sys.path`, so `import mem` fails (use `python3 -m tools.explain`). No `conftest.py` is listed.
*   **Recommendation:** give each file one explicit end state and path, add the missing files, and correct the ignore rules.

#### M10. A forget uses one call or two
*   **Reviewers:** style (and Stage 8 M7)
*   **Affected scope:** Item 9; Ingestion step 6; Forget flow
*   **Description:** Item 9 says "a second prompt for forget requests", while the design says the message's one call handles the forget. A reader cannot tell which, and that decides whether the per-message budget holds.
*   **Recommendation:** state that a forget request uses one call with the forget prompt in place of the extraction prompt, and a second call only when the model's flag fired without the rule.

#### M11. The log helper cannot enforce "no content in logs"
*   **Reviewers:** codebase, readiness, style
*   **Affected scope:** Item 18
*   **Description:** "Refuses a field that holds text longer than a short code" has no length and no stated behaviour on refusal. A short forgotten term, such as a company name, passes any such limit. Exception messages could still be logged, and `server.py` prints tracebacks to stderr.
*   **Recommendation:** replace the length rule with a per-field schema (integers, enumerated codes, stream ids matching `m` plus digits), and never log exception text.

### 🟢 Nit

*   "All new code goes in `mem/`" conflicts with `tools/` and `tests/`. Say "all service code".
*   Item 1 says the class "holds no logic" but wraps each method in a try block. Say "no domain logic", and confirm the catch-all cannot skip a rule-matched forget. Define the fallback return value of each method, and whether `reset()` on failure deletes the database file.
*   Item 19 says `mem/__init__.py` is "empty, plus the `SCHEMA_VERSION` import". Say it re-exports it, and where it is defined.
*   Route names differ between the plan (`skip`, `rule`, `model`, `raw_only`) and the log table ("rule, model, skipped"). The plan says "arrival order" where the design says `recorded_at`, then `id`. Item 5 adds a scope value "rule-dependent" that the design table does not define.
*   The guard is called by both `worldclient.py` and `act.py`. Name one owner. `{tools_url}` is not defined in the design (point to SPEC).
*   `requirements-dev.txt`: pytest is not pinned. `py_compile` "on every file" needs a command.
*   The short-chat skip rule says "fewer than 6 words", with no statement on whether it applies per turn or per message (one message holds several turns).
*   The evidence and answer keys (`answer`, `evidence[].message_id`, `text`, `trace`) are not named, and the empty-memory probe (`harness connectivity probe`) must return an `answer` key and not a 500.
*   A tagged commit per step assumes a git repository, which this checkout may not be.
*   Item 8 and item 20 lack the CLI signature (`tools/explain.py` arguments and output).
*   Verification line 601 is one overloaded paragraph and repeats an earlier sentence, and "tests come before the code" appears twice.

## What an implementer would still have to decide

*   The op-field-to-relation mapping.
*   The extraction JSON schema and the prompts.
*   How standing rules become structured rows.
*   Every numeric threshold.
*   The SQLite DDL and FTS layout, and the state table.
*   The tombstone term format and the scan method.
*   All `/act` check algorithms, the plan format and the reply format.
*   The model call parameters.
*   Stub behaviour in steps 1 to 3.
*   The test cases and acceptance criteria.

## Traceability

| Consolidated finding | Raw findings |
| --- | --- |
| B1 | readiness B1; codebase 1 |
| B2 | readiness B2; codebase 3 |
| B3 | readiness B3; codebase 11 |
| B4 | readiness B4 |
| M1 | readiness M1; codebase 4 |
| M2 | readiness M2; codebase 5 |
| M3 | readiness M3; codebase 7 |
| M4 | codebase 8 |
| M5 | readiness M4; codebase 16 |
| M6 | readiness M5; codebase 9; style 2 |
| M7 | readiness M6; codebase 10; style 4 |
| M8 | codebase 2; style 17 |
| M9 | readiness M7; codebase 12, 13, 14, 17, 18; style 3, 15 |
| M10 | style 1 |
| M11 | codebase 6; readiness N4; style 11 |
| Nits | style 5 to 14, 16, 18; readiness N1 to N9; codebase 15, 19, 20 |
