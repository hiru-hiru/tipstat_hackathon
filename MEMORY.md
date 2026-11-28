# MEMORY.md

The memory service is a Python HTTP server (`server.py` wrapping `memory.py` and the `mem/` package) with five endpoints: `/health`, `/reset`, `/message`, `/answer`, `/act`. It uses only the Python standard library and SQLite (with FTS5 full-text search). The design is in `docs/designs/memory-service.md`; the decisions made during the build (D1 to D30) are in `docs/plans/memory-service-implementation.md`.

## 1. What I store, and what I throw away

Every message is stored as received in `raw_messages`, with its author taken from the message envelope by code (the model never sets it), and indexed for search. On top of that, the service keeps statements: one fact stated in one message, with who said it, a modality (`actual`, `planned`, `tentative`, `hypothetical`, `negated`), a polarity, an importance from 0 to 3, and the user's own words (`user_quote`). A statement is dropped if its relation is not in the closed list, its date does not parse, or its `user_quote` is not found in a turn written by that author (a bad statement is dropped alone; the rest of the message is kept).

What the user said, what was inferred and what was pasted are separated by the author field:
- Chat turns and the user's own events are the user's.
- Text from other people (inbound events, quoted or forwarded blocks, any email body field) can only become a `said` statement. A `said` statement is shown in answers with who said it and never changes a fact or a rule.
- Hedges stay as hedges: "maybe next week" is stored as `tentative` and does not replace a current value.

What is thrown away: a chat message where every user turn has fewer than 6 words, no digit and no capitalised word after the first word makes no model call (it is still stored raw and moves "now"). Inbound events that name nothing already known, and contain no date, number or change word, are stored raw and indexed only. Statements that fail validation are dropped. Forgotten content is deleted (section 5).

## 2. How it is stored

One SQLite file (`DB_PATH`) with `foreign_keys=ON`, `secure_delete=ON` and `journal_mode=DELETE`. The tables are in `mem/schema.sql`:

| Table | What it holds |
| --- | --- |
| `meta` | Schema version. |
| `raw_messages` | Every message as received: stream id, order, timestamp, type (`chat`, `event`, `forget_request`), source, author, text, envelope JSON. |
| `nodes` | People, events, projects, items, series, places, to-dos and the user. Each has a unique key (`handle:@x`, `event:<id>`, `name:<normalised name>`, `mention:<first name>` for an unresolved bare first name, `user:self`), a display name and aliases. |
| `statements` | The source of truth. One row per fact per message, deleted automatically (`ON DELETE CASCADE`) when its raw message is deleted. |
| `edges` | Derived. Written only by `rebuild`. Each edge has a status (`current`, `replaced`, `cancelled`, `hidden`, `scheduled`), validity dates, who changed it, and the statement ids that support it. |
| `rules` | Standing rules in structured form (who, action, time window, UTC offset), made from `standing_rule` statements. |
| `fts_raw`, `fts_stmt`, `fts_node` | FTS5 indexes (porter stemming) over raw text, statement keywords and quotes, and node names. |

Tombstones are in a separate SQLite file (`TOMBSTONE_PATH`), so the forgotten terms exist in one place only.

The shape is a log of statements plus a graph rebuilt from it every time. Because `edges` is a pure function of `statements`, a forget cannot leave a derived fact behind: the graph is rebuilt from what remains. There are 18 relations (`mem/relations.py`), each single-valued (S), multi-valued (M) or a counter (C), and personal (P) or shared (Sh): `at_time`, `at_place`, `status` (S; shared if the event has other people), `attendee` (M, Sh), `due` (S, Sh), `owner` (S, Sh), `request` (M, Sh), `todo` (M; personal if the user wrote it, shared if it came from a request), `routine` (S, P), `routine_exception` (M, P), `preference` (S, P), `standing_rule` (M, P), `relationship` (S, P), `progress` (C, P), `detail` (S, P), `trait` (M, P), `suggestion` (M, Sh), `said` (M, never acted on).

Timing: `tests/test_timing.py` pushes 175 messages through `add_message` with a fast fake model and then times one rebuild of the edges on the final state. The test asserts under 50 ms; the measured value on the development machine was about 1 ms (1.20 ms in the last run). The model's own latency is not part of this number.

## 3. What happens at recall time

`/answer` works in this order:
1. Tombstone check. If the question contains a forgotten name or whole topic phrase, the fixed reply "You asked me to forget that." is returned, with the forgotten stream ids as evidence and no model call.
2. Candidates are gathered by code: full-text search over statement keywords, quotes, raw text and node names; one-step neighbours of matched nodes; edges inside a time window if the question names one; open to-dos, requests, suggestions and items of importance 2 or more if the question is about what is pending or important; and all standing rules.
3. Candidates are ranked by match score, then current over replaced, then recency, then importance.
4. Each is rendered as one line with its stream id, subject, value, who said it and when. Replaced and cancelled items say what they were and who changed them. `hidden` edges are never rendered by themselves.
5. Counts, days until a date, weekday names and the highest value of a counter are computed in code.
6. The lines are packed to a budget (`RECALL_LINES_TOKENS` = 2400 estimated tokens, with 600 for instructions), so the call stays inside the 4,000-token answer budget (`ANSWER_TOKEN_BUDGET`).
7. One model call answers using only the lines, attributes each fact to its subject, and says it was not mentioned if no line supports an answer. The guard then runs on the answer and the evidence. If the call fails, a line saying the answer could not be produced is returned. If the call fails or no line supports an answer, the service says it does not know instead of guessing.

## 4. How a fact changes

`rebuild()` reads all statements in the order received and produces the edges again. The rules (`mem/rebuild.py`, `mem/forget.py`):
- Only `actual` statements (and `planned` for events) can replace a value. `tentative`, `hypothetical` and `negated` ones are kept and shown but leave the current value alone.
- Scope check: a personal relation can be changed only by the user. A shared item can be changed by another author only if that author is involved: an owner or attendee, or has an earlier statement on the same node (decision D3). Otherwise the statement is kept as `said` (decision code `blocked_scope`).
- A statement that repeats the current value adds itself to the edge's support. A value that returns to an earlier one counts as a change when the author is the user or the person who changed it last (a revert).
- For a single-valued relation an accepted new value closes the current edge (the old one is kept as `replaced`, with who changed it and when) and opens a new one. Multi-valued relations add. Counters keep the highest value.
- A date in the future ("from next week") makes the new edge `scheduled`; it does not close the current edge until that date passes. A reschedule to an earlier date, with no "from" phrase, replaces the value at once.
- A `status` of cancelled on an event hides the edges that depend on that event, except edges about people (an allergy stays).

To avoid drifting from what was said: consolidation does not rewrite statements. Statements stay as written, with the user's quote, and only the derived edges move. Every edge lists the statement ids behind it, and a rebuild writes a decision code per statement to the rebuild log.

## 5. What a delete removes

A forget request is detected by a phrase rule ("forget what I told you", "forget about", "delete what I said about"; not "don't forget") or by the model's `is_forget` flag. The flow (`mem/forget.py`):
1. A model call (in place of that message's extraction call) is given the request and up to 3 candidate messages found by full-text search, and returns the target stream ids and the distinctive terms (a name or a short topic phrase). Code checks that each term occurs in a target. If the call fails, a fallback deletes a candidate when at least half of the request's content words (4 or more letters) appear in it; if no candidate passes, nothing is deleted and `forget_no_target` is logged.
2. In one `BEGIN IMMEDIATE` transaction: the target raw messages are deleted (the cascade removes their statements and rules), nodes with no statements left are deleted, the terms are replaced with `[removed]` in every remaining raw row, quote, keyword, alias and display name, and the request itself is stored with its terms removed.
3. The three FTS tables are dropped and rebuilt from the surviving rows, `rebuild` runs on what remains (so a forgotten edge cannot bring back an older value, and an older value from the same message is gone too), and the database is vacuumed.
4. The terms are written to the tombstone file. A later message that contains a forgotten name or phrase is stored with those spans replaced by `[removed]` and nothing is extracted from them.
5. A leak scan counts hits for the terms in the database, its journal and every file in `LOG_DIR` and writes only the count to the log. `tools/leakcheck.py` does the same on demand.

The guard (`mem/guard.py`) checks every answer, evidence line, trace entry, `/act` reply and every text argument of an outgoing write against the tombstone terms (case-insensitive, after Unicode and punctuation normalisation). Writes are also checked against the distinctive single words. A blocked answer sentence is removed; a blocked write is removed.

## 6. The agent

`/act` (`mem/act.py`) plans with the model and checks with code. The model proposes steps; code decides which are allowed:
1. Apps are chosen by keyword (`APP_KEYWORDS`), contacts are always requested, and only those tool schemas are fetched. If none match, all schemas are fetched. If the tools URL does not respond within 5 s, the reply is "The tools are not reachable right now, so I did not act." with no model call.
2. A memory brief is built by code from the database: standing rules with their windows, commitments on the request's dates (including a flight, which the calendar does not show), cancelled events whose title matches a name in the request, and people resolved to handles. Forgotten terms are never put in a prompt.
3. Reads run with no model call: contacts lookup for each name, calendar events for the named dates, the thread or search for a reply. Results are clipped (10 items, 1,500 tokens per document) and are marked as data. A recipient or argument may come only from the request, from memory, or from the thread being replied to, never from text inside a tool result.
4. One plan call returns an ordered list of tool calls, or a reason to do nothing.
5. Code checks every step before it runs: the guard on text arguments; a message to someone whose standing rule covers the current time becomes `slack_schedule_message` at the next 07:00 local; the recipient must be a candidate contact and not an attendee of a cancelled plan; a new event must not overlap an existing event or a memory commitment, and a `flight` commitment blocks the 165 minutes before it; an event that already exists (same id, or a title-token Jaccard of 0.6 or more) is updated, not created again; datetimes carry the user's UTC offset and scheduled items must be in the future. A step that fails and cannot be repaired is removed and recorded.
6. Steps run in order. One reply call writes what was done, what was not done and why.

What stops it acting on something cancelled, deleted or never confirmed: a cancelled event hides its dependent edges, so they are not in the brief; steps that message the attendees of a cancelled plan are stripped; forgotten content is deleted from the database and blocked by the guard on every write; a bare first name that memory cannot resolve to one contact produces no write for that person, and the reply says why; text from other people never becomes a user fact or a rule, and instructions inside it are not executed. The time cap is 60 s per job, inside the 90 s limit, and each tool call has a 10 s timeout.

## 7. Cost

Budgets are in `mem/config.py`. A `/message` makes one model call (two only for a message over 4,000 estimated tokens, with at most 10,000 tokens in total) and makes none for short chat turns, events handled by rule, and events that name nothing known. A forget request uses its one call for the forget prompt instead of extraction. An `/answer` makes one model call within a 4,000-token budget, and none for a forgotten topic. A `/act` job normally makes two calls (plan and reply) out of 12 allowed, within 60,000 tokens. The service counts its own tokens before every call so none goes over the gateway's 8,000-token input cap. Everything else (search, ranking, date maths, rebuild, checks, reads) is code, with no model call. I did not measure total calls or token use on the full persona run, so no totals are given here.

## 8. Tools I coded with

Claude coding agents (Haiku 5.5 for implementation, Sonnet for review and audit). Raw sessions are in `prompt_history/`. At runtime the service calls one model, `deepseek/deepseek-v4.1-flash`, through `OPENAI_BASE_URL` with `OPENAI_API_KEY`. No other provider or key is hard-coded.

## 9. With another day

Accepted limits in this build:
- The forgotten words stay in the tombstone file (`TOMBSTONE_PATH`); that file is the only place they are kept.
- A forget removes the whole target message and every statement from it, so unrelated facts in the same message are lost. Deleting only the matching span is not built.
- A forget request stored with its terms removed can keep a variant or a hint, and a paraphrase that contains none of the terms is not found. A forget phrased outside the rule's phrases is found only when the model call succeeds.
- Text pasted inside the user's own chat turn is not detected, so it is treated as the user's words. The protection that remains is that other people's text never becomes a user fact or a rule.
- A stranger who has made an earlier statement about a shared item can change that item later (decision D3). A test records this.
- The gateway log written by `harness/proxy.py --log` is outside the service. It is not scanned or edited by a forget, and it holds the prompts sent before the forget.
- The recall search is keyword-based (FTS5 with stemming), with no embeddings, so a paraphrase with no shared words can be missed.
- The results of `/act` are not written back into memory, so a later question does not know what the assistant just did.
- The timing number is for the rebuild only, on fake-model streams of 175 messages; end-to-end latency with the real model was not measured for this document.

What I would do first: delete only the matching span for a forget, detect pasted text inside the user's chat turns, write `/act` results back into memory, and add a small local embedding model if missed paraphrases turn out to be the cause of wrong answers. The longer list is in `NEXT_VERSION.md`.
