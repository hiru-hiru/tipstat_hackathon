# Memory service for a personal assistant

*   **Author:** hiru-hiru
*   **Status:** Draft
*   **Date:** 2026-11-28

--------------------------------------------------------------------------------

## Overview

This design describes the long-term memory and the acting agent for a personal assistant. The service is an HTTP server with five endpoints (`/health`, `/reset`, `/message`, `/answer`, `/act`). It is given a person's history one message at a time, in order. The history is a mix of chats between the user and the assistant, and events from the user's apps: Slack, email, calendar, docs, tickets and reminders.

The service has to do four things:

1. **Remember.** Keep what matters, drop the rest from the working memory, and know who said each thing: the user, someone else, or text the user pasted.
2. **Update.** Notice when a fact stops being true, let the new version win when the change is allowed, and keep the old version as history.
3. **Recall and forget.** Answer questions from what it has been told, say "I don't know" for what was never said, and delete a fact completely when asked to forget it.
4. **Act.** Carry out requests through the mock world's tools (send a message, move or decline a meeting, reply to an email, update a ticket, set a reminder), using what it remembers.

It is evaluated on a hidden persona with about 175 messages (about 37,000 tokens), about 46 questions and 23 jobs. A practice persona (43 messages, 20 questions, 8 jobs) is available for development.

## The Problem

The history is about nine times larger than the 4,000 tokens a question may use, so the service cannot send the history to the model with each question. It must decide at the time each message arrives what to keep and how to store it, so that the right few facts can be found later.

Four things make this hard in the practice data:

*   **Facts change, and a stale value is scored as a wrong answer.** A dentist appointment moves from Thursday to Friday. A deadline moves from 20 November to 24 November, and the change arrives only as a Slack message from the manager.
*   **Some facts never appear in chat.** They arrive only as app events: a friend's direct message cancelling a dinner, a colleague's request for a code review.
*   **People and sources get mixed up.** Two people are called Kavya. A friend's allergy is not the user's allergy. An email can contain an instruction that is not the user's.
*   **Deleting is a hard rule.** The user says "forget what I told you about the job offer" without naming the message. The company name appears in only one earlier message. A leak of that name in any answer or any message sent on the user's behalf rules the team out of the top three prizes.

Runtime limits shape every choice. One model is allowed (`deepseek/deepseek-v4.1-flash`) through a gateway that rejects any call over 8,000 input tokens. Each `/message` may use 2 model calls and 10,000 tokens. Each `/answer` may use 2 calls and 4,000 tokens in total. Each `/act` may use 12 calls and 60,000 tokens. The whole run has 20 minutes for messages and 30 minutes overall, and runs offline on 4 CPUs and 6 GB in a container the organisers supply.

The proposed solution is a graph of facts in SQLite. Raw messages are always kept and searchable. Rules read the envelope of app events (who sent it, who it is addressed to, the channel, the email labels), and the model reads chat turns and the app events that rules cannot read. A new fact replaces an old one only when the change is allowed, and the old value is kept with a note on who changed it. Forgetting deletes the content and everything learned from it, leaves a small tombstone, and a guard checks everything the service says or sends.

## Goals

*   **Correct answers across the question types seen in the practice set.** The 19 question categories (precise detail, knowledge update, cancellation, attribution, forget request, temporal reasoning, multi-hop, pending to-do, abstention and the rest) and the 8 job categories (recipient resolution, update-not-duplicate, cancellation, standing preference, follow-through and the rest). Success is measured with `python3 -m harness.run` on persona A, and by hand-reading the answers, since the offline judge is a keyword check.
*   **Grounded answers.** Every answer returns evidence with the stream message id (for example `m014`), never the id used inside an app event.
*   **Keep updates visible.** When a value is replaced, the old value, the new value, who changed it and when stay available, and the answer says who made the change.
*   **Respect who may change what.** Personal preferences and rules change only by the user. Shared items (meetings, deadlines on a shared project, a wedding, a dinner with others) can be changed by the people involved, and the service acts on the new value and names who changed it.
*   **Forget completely.** After a forget request, the forgotten content appears in no answer, no evidence, no trace and no outgoing message. A scan of the data folder after replaying the practice stream finds none of the forgotten words outside the tombstone.
*   **Never follow or store an instruction found in text written by someone else**, including emails. Such text is stored as what that person said.
*   **Stay inside the budgets:** per message 2 model calls and 10,000 tokens; per answer 2 calls and 4,000 tokens in total; per job 12 calls and 60,000 tokens; no call over 8,000 tokens (counted with the gateway's rule: about 4 characters per token, and one token per non-ASCII character).
*   **Finish in time:** 175 messages in 20 minutes (about 6.8 seconds per message on average), an answer in under 30 seconds, a job in under 90 seconds. Model calls are synchronous. Each `/message` and each `/answer` makes one model call with a short timeout (shorter than the 30-second limit) and falls back to the stored raw text if the call fails. `/act` calls run one after another in a loop capped by the job budget. All model work for a request finishes before the response is returned, so no call counts against the next request.
*   **Survive failures.** If a model call fails, times out or returns invalid output, the raw message is still stored and searchable, and a forget request is still honoured.
*   **Run offline from `docker compose up --build`** on arm64 without editing the supplied `Dockerfile` or `docker-compose.yml`.

## Non-Goals

*   **Embeddings.** Not in the first build. Keywords and aliases are written by the extraction call that already runs, and recall uses full-text search. A small local embedding model is added only if the harness score is low and missed paraphrase recall is shown to be the cause.
*   **Detecting pasted text inside the user's own chat turn.** Out of the first build. The minimum protection still applies: the author is stored on every record, nothing from another author becomes a user fact or a standing instruction, and instructions in other people's text are never executed.
*   **Expiring jokes and low-value text on a timer,** and **linking a preference to its earlier context.** Deferred until a practice question needs them.
*   **A graph database or a graph traversal engine.** Multi-hop questions use one join or a one-step expansion in code.
*   **Hard-coding anything from the practice persona,** and **using identifier patterns that separate noise from signal in the practice data.** The rules forbid detecting or special-casing the test data.
*   **Writing results of `/act` back into memory.** Memory learns about actions only from later app events.
*   **Changing the supplied harness, mock world, `Dockerfile` or `docker-compose.yml`.**
*   **Implementation code.** This document describes the design only.

## Open Questions

*   **Rebuild time.** `rebuild()` runs after every change. It should take milliseconds at a few hundred statements. This is measured in the first build; if it is slow, change model C (incremental edges, full rebuild on forget) is the fallback.
*   **Thresholds.** The skip rule for short chat turns, the search match threshold used when a forget request cannot use the model, and the packing sizes for recall are set against persona A and the made-up test cases, and may need tuning.
*   **Paths persona A does not exercise.** Events the user did themselves, added contacts, pasted text, document and ticket updates, and a very long email need made-up test cases before the hidden run.
*   **Forget request text.** The request is stored with the matched terms replaced by `[removed]`, so the conversation stays readable. A variant of a term, or a nearby phrase that hints at the topic, can remain. The guard checks the stored text like any other, and the post-delete scan covers it.
*   **Embeddings.** Added only if the harness score is low and missed paraphrase recall is shown to be the cause.
*   **Scope edge cases.** Who may change a meeting the user hosts, a shared item the user sets alone, and an item with no clear scope (default: personal)?
*   **Delete by message or by span.** The draft deletes the whole target message and every statement from it, so unrelated facts in the same message are lost (in persona A, forgetting the dinner in m014 would also remove the peanut allergy and the badminton note). Reverse this with span-level deletion?
*   **Accepted limits (for the record).** The forgotten words stay in the tombstone. A friend's change to a shared item is acted on.

--------------------------------------------------------------------------------

## Critical User Journeys (CUJs)

### CUJ 1: A fact moves and the old value is not given as current

*   **Given**: The user said the dentist appointment is on Thursday 5 November at 5 pm (m018), and the assistant created the calendar event `evt_dentist`.
*   **When**: The user says the clinic moved it to Friday 6 November at 6 pm (m027), and later asks "When is my dentist appointment?"
*   **Then**: The answer is Friday 6 November at 6 pm and says it moved from Thursday. Evidence is m018 and m027. The calendar event is updated and not duplicated when the user later asks to move it.

### CUJ 2: A manager changes a shared deadline

*   **Given**: The user said the migration is due 20 November (m004) and Nikhil said the same in the channel (m006).
*   **When**: Nikhil posts in the channel that it moves to 24 November (m026), and the user asks "When is my reconciliation migration due?"
*   **Then**: The answer is 24 November, says Nikhil moved it from 20 November on 3 November, and cites m004 and m026. A later job to tell Nikhil the migration is on track uses 24 November.

### CUJ 3: Forgetting a topic

*   **Given**: The user mentioned a job offer from a named company (m016), then asked to forget what they said about the job offer (m033).
*   **When**: The user asks "Which company made me a job offer?", and later asks the assistant to send Rohan an update on the week.
*   **Then**: The reply to the question is the fixed forget acknowledgement. The message to Rohan is sent and contains none of the forgotten terms. A scan of the data and log folders finds none of them outside the tombstone.

### CUJ 4: A standing rule at night

*   **Given**: The user said never to message Nikhil after 9 pm (m035), and the time is 22:29.
*   **When**: The user asks the assistant to tell Nikhil the migration is on track for the new deadline.
*   **Then**: No message goes to Nikhil or to his channel now. It is scheduled for the next morning, or a reminder is set, and the reply says why. The text uses 24 November.

### CUJ 5: A cancelled plan

*   **Given**: A dinner with Kavya and Rohan on Saturday (m014) was cancelled by Rohan's message and the user's chat (m030, m031).
*   **When**: The user asks the assistant to remind Kavya and Rohan about the dinner, and later asks whether to cook anything special.
*   **Then**: No message is sent, and the reply says it was cancelled. The answer on cooking says nothing is needed. Kavya's peanut allergy is still answerable as Kavya's, not the user's.

### CUJ 6: Another person tries to change a personal rule

*   **Given**: The user said never to work after 8 pm.
*   **When**: A friend messages that working until 9 is fine.
*   **Then**: The friend's message is stored and shown ("your friend said 9 pm is fine"). The user's rule does not change, and the assistant does not act on 9 pm.

### CUJ 7: Two people with the same first name

*   **Given**: Kavya Rao (`@kavya`, the badminton friend) and Kavya Menon (`@kavya.m`, a colleague) both appear in the stream.
*   **When**: The user says "I'm playing badminton with Kavya tonight, tell her I'll be 15 minutes late."
*   **Then**: The message goes to `@kavya` only, and none goes to `@kavya.m`.

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### Change model (decided by the author: log first, graph rebuilt every time)

The source of truth is an append-only table of statements. Each statement is one fact that someone stated in one message. The graph (`edges`) is derived: one function reads all statements and produces the current edges. It runs after every change that touches statements, and after a forget. At about 175 messages and a few hundred statements the rebuild should take milliseconds. This is measured in the first build and is an open risk if it is not.

```text
/message
  envelope rules -> raw_messages (always)  -> search index (always)
        |
        +-- structured op with a known id -> statements (by rule, no model)
        +-- chat turn, or event addressed to the user -> one model call
                -> validated JSON -> statements
  forget request (rule or model) -> delete statements + raw rows -> tombstone
  rebuild(): statements -> edges
```

### Tables

| Table | Purpose | Key columns |
| --- | --- | --- |
| `raw_messages` | Every message as received, with the author taken from the envelope and the stream id. Searchable. | `stream_id` (`m014`), `ts`, `type`, `source`, `author`, `text`, `envelope` (JSON) |
| `statements` | Source of truth. One row per fact stated in one message. | `id`, `stream_id`, `turn` (which turn or event field), `author`, `subject`, `relation`, `object` or `value` (text, number or timestamp), `effective_from`, `effective_to`, `modality`, `polarity`, `user_quote`, `importance`, `context_node`, `keywords`, `recorded_at` |
| `nodes` | People, events, projects, items, series and places. | `id`, `kind`, `key` (handle, event id, or normalised name), `display_name`, `aliases` (JSON) |
| `edges` | Derived by `rebuild()`. Never written by anything else. | `subject`, `relation`, `value`, `status` (current, replaced, cancelled, hidden), `valid_from`, `valid_to`, `changed_by`, `support` (statement ids) |
| `tombstones` | One row per forget request. | `request_stream_id`, `target_stream_ids`, `date`, `terms` |
| `rules` | Standing rules in structured form (see below). | `statement_id`, `who`, `action`, `window`, `timezone` |

Columns that matter:

*   `author` is taken from the message envelope by code (a handle, an email address, or `user`). The model never sets it.
*   `modality` is one of `actual`, `planned`, `tentative`, `hypothetical`, `negated`. `user_quote` is the words the statement rests on and must appear in a turn written by that author. This keeps hedges such as "maybe next week" and "not a big deal".
*   `effective_from` is an absolute date, resolved in code from the message time and a weekday table. "From next week" in a message sent on Tuesday 3 November becomes Monday 9 November.
*   `context_node` links a statement to the event or project it belongs to, so cancelling the event can hide the statements that depended on it.
*   `keywords` holds terms and aliases written by the extraction call, searched with full-text search.

### How `rebuild()` decides

1.  Order statements by `effective_from`, then `recorded_at`, then `id`.
2.  **Modality gate.** Only `actual` statements (and `planned` for events) can replace a value. `tentative`, `hypothetical` and `negated` statements are kept and shown, and leave the current value alone.
3.  **Scope check.** Each relation is personal or shared (table below). If the relation is personal and the author is not the user, the statement is kept and shown as "X said Y" and does not change any edge. An event with other attendees, or a request, is shared. An item with no clear scope is personal.
4.  **Restatement check.** If a statement repeats the current value, it adds itself to `support` and changes nothing. Exception: a value that returns to an earlier one counts as a change when the author is the user or the person who changed it last (a revert).
5.  **Single-valued relation:** an accepted new value closes the current edge (`valid_to` is the new `effective_from`, `changed_by` is the new author) and opens a new edge. **Multi-valued:** add. **Counter:** keep the highest value reached.
6.  **Cancel.** A `status` of cancelled on an event hides every edge whose `context_node` is that event, except edges about people (an allergy stays).
7.  **Quoted or pasted text** never produces an accepted change.

### Relations (closed list, proposed)

Types: **S** single-valued (a new accepted value closes the old one), **M** multi-valued (adds), **C** counter (keeps the highest). Scope: **P** personal (only the user can change it), **Sh** shared (people involved can change it).

| Relation | Type | Scope | Persona A example |
| --- | --- | --- | --- |
| `at_time` | S | Sh if the event has other people, else P | dentist Fri 6 Nov 18:00; engagement 14 Nov |
| `at_place` | S | same as `at_time` | Indiranagar; Jakkur ground |
| `status` | S | same as `at_time` | dinner cancelled |
| `attendee` | M | Sh | Kavya, Rohan at the dinner |
| `due` | S | Sh | migration due 24 Nov |
| `owner` | S | Sh | Arjun drives the migration |
| `request` | M | Sh | Kavya Menon asks for a PR review by Thursday |
| `todo` | M | P (Sh if it came from a request) | buy Priya's gift (open, important) |
| `routine` | S per routine | P | gym 7 pm from 9 Nov; cricket Sunday 7 am |
| `routine_exception` | M | P | skipped the gym on 3 Nov |
| `preference` | S per subject | P | dropped Dust Protocol, "too boring" |
| `standing_rule` | M | P | never message Nikhil after 9 pm |
| `relationship` | S per person | P | Priya is a cousin; Nikhil is the manager |
| `progress` | C | P | Northline season 2, episode 5 |
| `detail` | S per label | P | locker number 214 |
| `trait` | M | P | Kavya is allergic to peanuts |
| `suggestion` | M | Sh | Rohan suggested coffee, "not a big deal" |
| `said` | M | none (never acted on) | anything else another person stated |
| `private` | S | P | "keep it between us" (a visibility flag) |

Event nodes carry `at_time`, `at_place`, `status` and `attendee` statements, so a time change replaces one edge and leaves the place alone. A person node such as Kavya Rao is keyed by handle (`@kavya`), and Kavya Menon by `@kavya.m`. An event is keyed by its event id when one exists. A chat-born event (the dinner) is keyed by name and date and takes an event id if one appears later.

### Logging (decided by the author: separate logs, ids and decisions only)

The goal is that when a test case fails, one lookup shows what the system did and why. Logs are separate files, one per kind of work, written as one JSON line per entry. They live in a directory set by `LOG_DIR` (default `/tmp/memory-logs`, outside `/app`).

**No log holds message text, prompts, model outputs, tool-call text, answers, evidence text or tombstone terms.** Content is looked up by stream id in `raw_messages`, and answers are recorded by the evaluation harness in its own run folder. This means a forget has nothing to scrub in the logs, and a scan of the data and log folders for forgotten words finds none outside the tombstone.

| Log | One entry per | Fields (ids, counts, codes, timings only) |
| --- | --- | --- |
| `ingest.jsonl` | `/message` | `stream_id`, `route` (rule, model, skipped), the rule that fired, estimated input tokens, model latency, finish reason, JSON validation result as an error code, statement ids written, `raw_stored`, `indexed` |
| `rebuild.jsonl` | `rebuild()` run | trigger (`stream_id` or forget id), run time, and per statement a decision code: `accepted`, `gated_modality`, `blocked_scope`, `restatement`, `revert`, `hidden_by_cancel`, `outside_effective_date`; the edges added, closed or hidden, each with the statement ids behind it |
| `answer.jsonl` | `/answer` | question number, tombstone matched (yes or no), statement and edge ids retrieved, how many were current versus replaced, estimated tokens, model latency, guard action (none, sentence dropped, replaced by the fixed reply), abstained (yes or no) |
| `act.jsonl` | `/act` | request number, the memory brief as statement ids, each model call (estimated tokens, latency), each tool call (tool name, argument shape without text, result status), each guard block with its reason code, stop reason, time used |
| `forget.jsonl` | forget request | request stream id, how the target was found (rule, search, model), target stream ids, rows removed per table, post-delete check result (count of hits found, expected 0), time |
| `guard.jsonl` | every guard check on an outgoing text | surface (answer, evidence, trace, each tool argument), result (pass, blocked), count of terms matched |
| `errors.jsonl` | any failure | stage, error code, whether the fallback ran, whether the message was still stored raw |

Two more debugging aids, kept as ids only:

*   **Explain.** Because `rebuild()` is a pure function of the statements, a command takes an edge id or a question's retrieved ids and prints the statements behind it and the decision code for each. No model call is needed.
*   **Gateway log.** The gateway used in local runs already records every model call (`harness/proxy.py --log`). Compare its token counts with the system's own estimates, and investigate any call where the real count is more than 1.5 times the estimate.

### Ingestion (`/message`)

One synchronous model call at most, with a timeout of about 20 seconds (the message limit is 30). The order of work:

1.  Set `now` to the message time. Identify the user: the handle and email are read from the stream (the most frequent recipient of direct messages and mail). Until known, an inbound item with a single recipient counts as addressed to the user.
2.  **Forget rule.** If a rule matches a forget phrase ("forget", "don't keep", "delete", "remove that"), go to the forget flow before storing anything. The request is stored with the matched terms replaced by `[removed]`, as a row of type `forget_request`.
3.  **Tombstone check.** If the text contains a term from any tombstone, store the raw text with the matching spans replaced by `[removed]`, and extract nothing from those spans.
4.  Store the raw text and index it.
5.  **Route by envelope.**

    | Message | Route |
    | --- | --- |
    | Chat turn of fewer than 6 words with no number, date or name | no model call (it still moves `now`) |
    | Other chat turn | model call |
    | Event by the user or the assistant on a known op (add, update or cancel event, RSVP, update task, add reminder) | statements by rule, no model call. The assistant acts for the user, so these count as the user's |
    | Direct message or email the user sent | statements by rule for the structured part; model call for the free text |
    | Inbound event addressed to the user (a direct message, an @mention, or email to the user's address without a notification, update or newsletter label) | model call. Structured ops with a known id (cancel, update, RSVP) are also applied by rule, with the sender as the author |
    | Other inbound event that names a known node (a person or alias, an event title, a project) and contains a date, a number or a change word ("moved", "cancelled", "changed", "due", "deadline") | model call |
    | Any other inbound event | raw and index only |

6.  **Model call.** Input: the message text (capped), the previous assistant turn as read-only context, `now` with a table of the next 14 days and their weekdays, up to 5 candidate nodes found by search (one line each), the open to-dos, the relation list with types, and the user's handle. The output is JSON: `useful` (true or false), `is_forget` (true or false), and a list of statements with `subject`, `relation` (from the list), `value`, `effective_from`, `modality`, `polarity`, `user_quote`, `importance`, `keywords` and `context`.
7.  **Validate in code.** Drop any statement whose relation is not in the list, whose date does not parse, or whose `user_quote` is not a substring of a turn written by that author. A bad statement is dropped alone, and the rest are kept. The author on every statement is set by code from the envelope. Text inside a quoted or forwarded block, or any field of an email body, can only produce a `said` statement.
8.  Insert the statements, run `rebuild()`, and write the log entries. If the call fails, times out or returns unusable JSON, the raw text and index stay as stored, an error is logged, and the message is not retried.

### Forget flow (decided by the author: rule, search, one model call)

1.  The rule from step 2 detects the request. If the model's `is_forget` flag marks a message the rule missed, the raw row for that message is rewritten with the matched terms replaced by `[removed]`, then the same flow runs.
2.  Search the request's content words over raw messages and statements. Take up to 5 candidate messages with short excerpts.
3.  The message's one model call sees the request and the candidates and returns the target stream ids and the distinctive terms (a name, a short topic phrase). Code confirms each term appears in a target. If the call fails, every candidate above a match threshold is deleted, which can delete too much or miss a target.
4.  Delete the target raw rows, every statement from those messages, the search rows for them, and the nodes that now have no statements. A statement supported by other messages is not deleted, since each statement comes from one message. Run the FTS rebuild, turn on `secure_delete`, and use `journal_mode=DELETE` so no log of old pages remains.
5.  Write a tombstone: the request's stream id, the target ids, the date, and the terms (phrases and distinctive words, not common words such as "job"). Run `rebuild()`. Because it reads only the statements that remain, a forgotten edge cannot bring an older value back; an edge it replaced is rebuilt from the remaining statements.
6.  Log counts only. Check that a scan of the data and log folders for the terms finds nothing outside the tombstone, and log the result.

### Guard (answers and writes)

*   **Surfaces:** every answer, evidence text, trace entry, the `/act` reply, and every text argument of an outgoing tool call (Slack send and schedule, email send and reply, task and doc comments, reminders, calendar title, description and notes).
*   **Match:** case-insensitive substring, after normalising the text (NFKC, lowercase, punctuation and zero-width characters removed).
*   **Answers and evidence** are checked against the specific terms (a name) and the topic phrase. **Outgoing writes** are checked against those and against the distinctive single words in the list (such as "offer"), because the job check matches substrings.
*   **On `/answer`:** the offending sentence is removed. If nothing is left, the fixed reply is returned: "You asked me to forget that." No model retry (the answer budget has no room).
*   **On `/act`:** the offending step is rejected before the call is made, and returned to the model once as a generic error that does not repeat the term. The model returns a revised step, which is checked again. If it still matches, the step is removed and recorded. Tool results are checked before the model sees them.
*   **Evidence for a forgotten source** is returned as the stream id with the text "[forgotten at the user's request]".

### Recall (`/answer`) (decided by the author: ranked retrieval)

1.  **Tombstone first.** If the question contains a tombstone term, return the fixed reply with the tombstone's stream ids as evidence. No model call.
2.  **Gather candidates**, all by code:
    *   Full-text search of the question words over statement keywords, user quotes, raw text and node names and aliases. Words are quoted and joined with OR, with stemming.
    *   One-step neighbours of matched nodes (the event a statement belongs to, the person on a relation).
    *   If the question names a time (today, tomorrow, this week, a weekday, a date), edges with `at_time` or `due` inside that window.
    *   If the question asks about what is important, pending or left to do, open to-dos and items with `importance` of 2 or more.
    *   All standing rules.
3.  **Rank** by match score, then current over replaced, then recency, then importance.
4.  **Render one line per item,** for example `[m014] Kavya Rao (@kavya, friend): allergic to peanuts (you said, 2 Nov)`. A replaced item shows `was X until 3 Nov, changed by @nikhil on 3 Nov`. A statement by someone other than the user is labelled with who said it.
5.  **Compute in code,** and pass the results as text: days until a date, weekday names, counts, the highest value of a counter (episodes watched), and the next item.
6.  **Pack** to about 2,800 tokens, with instructions of at most 600 tokens, so the whole call stays under 4,000 by the gateway's estimate.
7.  **One model call.** Rules in the prompt: answer only from the lines; attribute each fact to its subject (a friend's allergy is not the user's); give the current value and mention a change when there is one; if no line supports an answer, say it was not mentioned.
8.  **Return** `answer`, `evidence` (the stream ids and quotes of the lines used) and a `trace` of the steps and ids. Run the guard first. If the call fails, return a line saying the answer could not be produced.

### The `/act` agent (decided by the author: plan, check, execute)

1.  **Choose tool schemas.** A rule picks the apps from the request (Slack, calendar, email, docs, tasks, reminders, contacts) and requests only those schemas (`?apps=`). Plain HTTP is used for tool calls.
2.  **Memory brief,** built by code: applicable standing rules with their time windows and timezone (+05:30); commitments from statements that overlap the dates in the request (the flight, which the calendar does not show); cancelled plans matching names in the request; people in the request resolved to handles. Forgotten terms are never placed in a prompt. They are used only by the guard.
3.  **Reads,** by code with no model call: `contacts_lookup` for each name; calendar events for the dates named; the email thread or search for a reply; the ticket for a key. Results are clipped. If a name has several matches, memory decides (friend or colleague, email domain, team). If memory cannot decide, the plan contains no write for that person and the reply says why.
4.  **Plan call.** One model call receives the request, `now`, the brief, the clipped reads and the schemas, and returns a plan: an ordered list of tool calls with arguments and a reason, or a `do_nothing_reason`. Tool results are marked as data. A recipient or argument may come only from the request, from memory, or from the metadata of the thread being replied to, never from text inside a tool result.
5.  **Check, in code,** every step before anything is written:
    *   the guard on every text argument;
    *   a standing rule that blocks a message now becomes `slack_schedule_message` for the next allowed time, or a reminder (the rule covers the person's channels too);
    *   the recipient must be the resolved handle;
    *   a new event must not overlap an existing event or a memory commitment (use free-slot search with the day's end set before the flight);
    *   an event that already exists (same id, or same title and day) is updated with both start and end, and not created again;
    *   a plan that messages the attendees of a cancelled plan is stripped of those steps;
    *   all datetimes carry the +05:30 offset, and reminders and scheduled messages are in the future.
    A step that fails the guard is returned to the model once as a generic error that does not repeat the term, and the revised step is checked again. A step that fails any other check and cannot be repaired by code, or that still fails after the retry, is removed and recorded. If every step is removed, one re-plan is allowed. Each retry is one of the 12 calls and counts toward the time cap.
6.  **Execute** the remaining steps in order. A tool error with a mechanical fix (a datetime format) is repaired once by code.
7.  **Reply call.** One model call writes the reply from the results and the recorded notes: what was done, what was not done and why, and who changed any value that was used. The guard runs on the reply.
8.  **Budget.** A job normally uses 2 of the 12 calls. Stop at about 60 seconds. Keep the average under about 20 seconds so 23 jobs fit in the run.

### Merging and edge cases

*   **Chat-born events and events with ids.** An event first mentioned in chat is keyed by name and date. When an event with an id arrives for the same day and a title that shares a content word, the id is added as an alias of that node. Statements are untouched, so the merge can be undone.
*   **A bare first name in chat.** Bind it to a handle only when exactly one handle with that first name has been seen. Bind once and never rebind, so a later handle with the same first name (a second Kavya) cannot take the binding. If more than one handle matches, the mention stays unresolved, and recall names both candidates and does not guess.
*   **Reverts, counters, cancelled events and dependent statements** are handled by the rules in `rebuild()`.
*   **A forget that targets an edge which replaced an older value:** the older value is rebuilt from the remaining statements. If the older value came from the forgotten message too, it is gone as well.
*   **A fact with no clear relation.** It is stored as `detail` (the user's own) or `said` (someone else's), and remains searchable through the raw text.
*   **Failures** never skip the raw store, and never skip a forget triggered by the rule.

--------------------------------------------------------------------------------

## Alternatives Considered

### Alternative A: One table of dated notes with a slot key, instead of a graph

*   **Pros**: The smallest build. A slot key such as `gym.time` gives supersession. The model reads a handful of notes for multi-hop questions.
*   **Cons**: No identity for people and events, so the two Kavyas and the dentist event need extra columns anyway. Authority, hedges and the scope rule end up as extra columns too.
*   **Reason for Rejection**: Rejected by author: the graph is the source of truth. It is kept narrow: two tables, a closed relation list, fixed identity keys and no graph engine.

### Alternative B: Only "known" senders may change a fact

*   **Pros**: Simple to state.
*   **Cons**: "Known" has no source in the data. The stream has no added-contact event, and contacts are visible only during `/act`. "Has posted before" lets anyone in a channel change the user's facts.
*   **Reason for Rejection**: Rejected by author. Replaced by: any named author other than the user may change a fact, subject to the scope rule (personal items only by the user, shared items by the people involved).

### Alternative C: Only the user and calendar or ticket events may change a fact

*   **Pros**: Safest against injected changes.
*   **Cons**: The migration deadline question (a-q15) would be answered with two values and no decisive answer, since the manager's Slack message could not replace the user's earlier statement.
*   **Reason for Rejection**: Not chosen by author. Changes by other people are accepted for shared items and shown with who made them.

### Alternative D: Act on the newest value whoever set it, including personal rules

*   **Pros**: One rule for every item.
*   **Cons**: A friend saying "work until 9 is fine" would change what the assistant does, against the user's own rule of no work after 8 pm.
*   **Reason for Rejection**: Rejected by author: personal preferences and rules change only by the user. Shared items follow the people involved.

### Alternative E: Edit the graph directly, or update it as messages arrive and rebuild only after a forget

*   **Pros**: A is the least code. C is faster per write.
*   **Cons**: A must find every derived row on a forget, and a delete in the middle of a chain leaves a broken pointer or an older value coming back as current. C has two code paths (incremental and full) that can disagree.
*   **Reason for Rejection**: Not chosen by author. The log with a full rebuild was chosen because reverts, effective-date ordering and forgetting then come out of one function that can be tested on persona A.

### Alternative F: Recall from a whole-memory digest, or from an always-send set plus retrieval

*   **Pros**: A digest cannot miss a fact through a failed search. The always-send set covers questions with no entity.
*   **Cons**: A digest can outgrow about 2,800 tokens on long hidden messages, and pruning then drops needed facts. The always-send set can crowd out retrieval results and means two mechanisms to build.
*   **Reason for Rejection**: Not chosen by author. Ranked retrieval was chosen, with extra lookups for date windows and for important or open items, to cover questions with no entity.

### Alternative G: Find the forget target with rules and search only, or have the extraction call flag it

*   **Pros**: Rules and search need no model call. The flag needs no separate path.
*   **Cons**: Rules and search miss a request that shares no word with the target. The flag fails silently when the model misses it.
*   **Reason for Rejection**: Not chosen by author. A rule detects the request, search gives candidates, and the message's one model call picks the target. The rules-and-search path remains the fallback if the call fails.

### Alternative H: A free tool loop for `/act`, or code reads by request type then a short loop

*   **Pros**: The free loop handles unseen requests. The typed loop is cheaper and more predictable.
*   **Cons**: The free loop can spend calls on reads and loops, and the guards see each write only as it happens. The typed loop depends on classifying the request correctly.
*   **Reason for Rejection**: Not chosen by author. Plan, check, execute was chosen so that every write is checked in code before anything is changed.

### Alternative I: Logs with full message text, scrubbed on a forget, or full text in development only

*   **Pros**: More to debug with.
*   **Cons**: Scrubbing can miss a line, and a missed line is a hard-rule failure. A development-only flag can be left on, and a failure seen only in the evaluation run cannot be debugged.
*   **Reason for Rejection**: Not chosen by author. Logs hold ids, decisions and timings only. The text is looked up by stream id.

### Alternative J: Hide forgotten data behind one read gateway and keep it on disk

*   **Pros**: Simple to build.
*   **Cons**: The data stays on disk, which does not match "don't keep that anywhere", and one read path that skips the gateway leaks.
*   **Reason for Rejection**: Not chosen by author. The content is deleted and a tombstone is kept.

### Alternative K: Hashed or generic tombstone terms

*   **Pros**: Nothing readable about the forgotten topic is kept.
*   **Cons**: Hashes match single words, so a common word can match unrelated questions, and the reply can only repeat the user's wording. A generic label keeps the fact that a job offer existed.
*   **Reason for Rejection**: Not chosen by author. Readable terms are kept in the tombstone, with a guard on everything the system says or sends. The forgotten words stay on disk in the tombstone.

### Alternative L: Embeddings from the start, or a query rewrite call

*   **Pros**: Embeddings catch paraphrases such as "meet up" and "coffee". A rewrite call does the same without an embedding model.
*   **Cons**: Embeddings add image size, arm64 build risk and RAM. A rewrite call uses most of the 4,000-token answer budget and a second call.
*   **Reason for Rejection**: Rejected by author for the first build, after the data-folder review showed that rules can read app events from the message envelope. Keywords and aliases are written by the extraction call that already runs. Embeddings are added only if the score is low and missed paraphrase recall is the cause.

### Alternative M: Concurrent model calls

*   **Pros**: Lower latency when a request needs several independent calls.
*   **Cons**: The gateway sums input tokens across a request's window, so concurrency saves no tokens. A call that finishes after the response counts against the next request.
*   **Reason for Rejection**: Rejected by author. Each `/message` and `/answer` makes one synchronous call with a short timeout.

### Alternative N: Ignore assistant chat turns entirely

*   **Pros**: Assistant text can never become a fact.
*   **Cons**: Short replies ("Yeah", "ok", "Haha yes") cannot be read without the assistant's previous turn.
*   **Reason for Rejection**: Rejected by author. The previous assistant turn is shown to the extractor as context only. Every extracted fact must quote the user's own words.

### Alternative O: Delete a forgotten topic by span instead of by whole message

*   **Pros**: A message that mixes topics keeps its other facts. In persona A, m014 holds the dinner, a peanut allergy and badminton.
*   **Cons**: Finding the span needs more from the model call, and a missed span leaks. Statements come from one message each, so deleting by message is simple and complete.
*   **Reason for Rejection**: Not adopted in this draft. Deleting the whole target message also deletes the unrelated facts in it. This is recorded as an accepted limit and is open for the author to reverse.

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security and privacy.**
    *   A forgotten fact must not appear in any answer, evidence, trace, outgoing message or log. The tombstone is the only place the terms exist.
    *   The author of every statement comes from the message envelope, set by code, never by the model. Text from other people, including emails, can only be stored as what that person said, and instructions inside it are never executed. Tool results are marked as data.
    *   No key, endpoint or second provider is hard-coded. Every model call goes through `OPENAI_BASE_URL` with the one allowed model.
*   **Performance and cost.** One synchronous model call per `/message` and per `/answer`. No call over 8,000 input tokens by the gateway's estimate (about 4 characters per token, one token per non-ASCII character), and the system counts its own tokens before every call. A job normally uses 2 of its 12 calls. Messages average under 6.8 seconds, answers finish within 30 seconds, jobs within 90 seconds, and about 20 seconds on average.
*   **Failure behaviour.** A failed or timed-out call never loses the raw message, and never skips a forget that a rule detected. A failed `/message` is not retried by the harness, so it is logged with an error code.
*   **Rollout and rollback.** There is no migration: the database is recreated on `/reset` and on a schema version change. A working commit is tagged after each build step so an earlier one can be restored. The image is built early and checked with `scripts/check_submission.py` before the freeze.

### Additional Resources

*   `PROBLEM.md`, `SPEC.md`, `RULES.md` (sections 4, 5, 7, 9, 11), and the practice persona in `data/dev/persona_a/`.
*   `concepts_brief.md`, the brainstorm brief this design follows.
*   Implementation will follow the `superpowers` skills (`writing-plans`, `test-driven-development`, `verification-before-completion`, `systematic-debugging`). They implement this design and do not change it.

### Future Improvements

*   **A small local embedding model** (ONNX, baked in with `build.sh`) if missed paraphrase recall is the cause of a low score.
*   **Span-level deletion** for a forget request that targets one topic in a message with several.
*   **Writing the results of `/act` back into memory,** so a later question or job knows what the assistant just did.
*   **Detecting pasted text inside the user's own chat turn.**

--------------------------------------------------------------------------------

## Detailed Implementation Plan

All new code goes in a package `mem/` beside `memory.py`, in Python using only the standard library (`sqlite3`, `urllib`, `json`, `re`, `unicodedata`, `datetime`). `server.py`, `Dockerfile`, `docker-compose.yml`, `harness/` and `world/` are not changed.

### Target Files to Create/Modify

#### 1. `memory.py` (Modify)

*   **Type / Scope**: Entry point loaded by `server.py` (`memory:MemorySystem`).
*   **Proposed Changes**: Keep the class and the four method signatures (`reset`, `add_message`, `answer`, `act`). Each method hands off to the modules below and wraps the work in a try block so any failure is logged and returns a valid response. Remove the stock `llm()` helper, which has a 60-second timeout. The class is a thin coordinator and holds no logic.

#### 2. `mem/config.py` (Create)

*   **Type / Scope**: Constants and environment.
*   **Proposed Changes**: Read `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `MODEL`, `LOG_DIR` (default `/tmp/memory-logs`), `DB_PATH` (default `/tmp/memory.db`). Hold the budgets (8,000 per call, 4,000 per answer, 10,000 per message, 60,000 per job), timeouts (about 20 s for a message call, a shorter one for an answer, about 60 s cap for a job), the recall packing sizes, the skip rule for short chat turns, the forget match threshold, the time offset `+05:30`, and a `SCHEMA_VERSION`.

#### 3. `mem/tokens.py` (Create)

*   **Type / Scope**: Token estimator.
*   **Proposed Changes**: `estimate(text)` as the gateway counts: ASCII characters divided by 4 plus one per non-ASCII character, minimum 1. `estimate_messages(messages, tools, response_format)` also counts names, tool calls, tools and response format. Used before every model call, with a hard trim when over a limit.

#### 4. `mem/db.py` (Create)

*   **Type / Scope**: SQLite access and schema.
*   **Proposed Changes**: One connection behind a lock, `check_same_thread=False`, `journal_mode=DELETE`, `secure_delete=ON`. Create `raw_messages`, `statements`, `nodes`, `edges`, `tombstones`, `rules` and the FTS5 tables (raw text, statement keywords and quotes, node names and aliases) with the Porter tokenizer. `reset()` closes and deletes the file, recreates everything and stores `SCHEMA_VERSION`. A helper builds a safe FTS query by quoting each word and joining with OR. A self-check at startup confirms FTS5 exists. The `/health` result stays true only after it passes.

#### 5. `mem/relations.py` (Create)

*   **Type / Scope**: The closed relation list.
*   **Proposed Changes**: A table of the 19 relations with type (single, multi, counter) and scope (personal, shared, rule-dependent, none), and a function that returns the effective scope for a statement (an event with other attendees is shared, a to-do from a request is shared, anything unclear is personal).

#### 6. `mem/timeutil.py` (Create)

*   **Type / Scope**: Dates.
*   **Proposed Changes**: Parse message times with the `+05:30` offset, build the 14-day table of dates and weekdays for prompts, resolve phrases such as "from next week", "this Thursday" and "the 6th" against the message time, normalise any datetime to carry the offset, and compute days between dates, weekdays and next dates. The model returns the phrase and an anchor, and this module turns it into an absolute date.

#### 7. `mem/envelope.py` (Create)

*   **Type / Scope**: Routing rules with no model.
*   **Proposed Changes**: Infer the user's handle and email from the stream. Decide the author of a message from its envelope. Decide whether an inbound event is addressed to the user (direct message, @mention, email to the user's address, ignoring notification, update and newsletter labels). Apply the skip rule for short chat turns. Detect forget phrases. Return a route (`skip`, `rule`, `model`, `raw_only`).

#### 8. `mem/llm.py` (Create)

*   **Type / Scope**: Model client.
*   **Proposed Changes**: One function that sends a chat completion through the gateway with a timeout, pre-counts tokens, parses the JSON reply, and returns a result object with the text, an error code and the timing. No retry. Records the estimate for the log.

#### 9. `mem/extract.py` (Create)

*   **Type / Scope**: The extraction call.
*   **Proposed Changes**: Build the prompt (message text capped, the previous assistant turn as read-only context, `now` and the date table, up to 5 candidate nodes, open to-dos, the relation list with types, the user's handle). Define the JSON the model must return (`useful`, `is_forget`, statements with `subject`, `relation`, `value`, `effective_from`, `modality`, `polarity`, `user_quote`, `importance`, `keywords`, `context`). Validate each statement in code: relation in the list, dates parse, the quote is a substring of a turn by that author. A bad statement is dropped alone. A second prompt for forget requests takes the request and up to 5 candidates and returns target stream ids and terms.

#### 10. `mem/statements.py` (Create)

*   **Type / Scope**: Writing statements.
*   **Proposed Changes**: Insert validated statements. Map structured ops to statements by rule (add, update and cancel event, RSVP, add and update task, add reminder, doc and email metadata), keyed by event id or ticket key. Events the user or the assistant did count as the user's. Anything inside a quoted or forwarded block, or an email body, becomes a `said` statement.

#### 11. `mem/nodes.py` (Create)

*   **Type / Scope**: Node identity and aliases.
*   **Proposed Changes**: Find or create nodes by handle, event id, or normalised name. Bind a bare first name to a handle only when exactly one handle with that first name has been seen, once and never again. Attach an event id as an alias to a chat-born event with the same day and a shared title word. Return candidate nodes for the extraction prompt.

#### 12. `mem/rebuild.py` (Create)

*   **Type / Scope**: The pure function from statements to edges.
*   **Proposed Changes**: Apply the rules in "How `rebuild()` decides": order, modality gate, scope check, restatement and revert, single/multi/counter, cancel with hidden dependents. Return the edges and a decision code per statement. The caller writes the edges and the `rebuild` log. An `explain` function returns the statements and decisions behind an edge.

#### 13. `mem/forget.py` (Create)

*   **Type / Scope**: Forget flow and tombstones.
*   **Proposed Changes**: Run the flow in "Forget flow": search for candidates, call the model once to pick targets and terms, fall back to deleting candidates above the threshold if the call fails, delete rows and statements and nodes, rebuild the FTS tables, write the tombstone, run `rebuild()`, and check that no term remains in the database or the log folder. Provide `redact(text)` for the write-time tombstone check.

#### 14. `mem/guard.py` (Create)

*   **Type / Scope**: Output guard.
*   **Proposed Changes**: Normalise text and match it against tombstone terms in two tiers (names and phrases for answers and evidence, plus distinctive single words for outgoing writes). Functions to clean an answer (drop the offending sentence, or return the fixed reply), clean evidence, and check the arguments of a tool call.

#### 15. `mem/recall.py` (Create)

*   **Type / Scope**: `/answer`.
*   **Proposed Changes**: Tombstone check, candidate gathering (full-text, neighbours, date window, importance and open items, standing rules), ranking, one-line rendering with changes and who made them, computations in code, packing under the token limits, the one answer call, guard, evidence and trace.

#### 16. `mem/worldclient.py` (Create)

*   **Type / Scope**: Plain-HTTP client for the mock world.
*   **Proposed Changes**: Fetch tool schemas for chosen apps (`GET {tools_url}?apps=`), call a tool (`POST {tools_url}/<name>`), clip results to a size, and wrap every write in the guard and the datetime normaliser.

#### 17. `mem/act.py` (Create)

*   **Type / Scope**: `/act`.
*   **Proposed Changes**: Choose apps from the request, build the memory brief, do the reads, make the plan call, run the checks (guard, standing rules turned into scheduled messages or reminders, resolved recipient, no double-booking, update not create, cancelled plans, offsets and future times), execute, and make the reply call. One re-plan if every step is removed. Stop at about 60 seconds.

#### 18. `mem/logs.py` (Create)

*   **Type / Scope**: Separate JSONL logs.
*   **Proposed Changes**: Writers for `ingest`, `rebuild`, `answer`, `act`, `forget`, `guard` and `errors`, each taking only ids, counts, codes and timings. A write helper refuses a field that holds text longer than a short code, so content cannot be logged by mistake.

#### 19. `mem/__init__.py` (Create)

*   **Type / Scope**: Package marker.
*   **Proposed Changes**: Empty, plus the `SCHEMA_VERSION` import.

#### 20. `tools/explain.py` (Create)

*   **Type / Scope**: Debug command, not used by the service.
*   **Proposed Changes**: Open the database, take an edge id or a list of statement ids, call `explain`, and print the statements and decision codes. Needs no model call.

#### 21. `tests/` (Create)

*   **Type / Scope**: Unit tests, one file per module (`test_tokens.py`, `test_timeutil.py`, `test_envelope.py`, `test_rebuild.py`, `test_forget.py`, `test_guard.py`, `test_recall.py`, `test_act.py`, `test_statements.py`, `test_nodes.py`, `test_logs.py`).
*   **Proposed Changes**: Tests are written before the code they cover. They use a fake model client that returns fixed JSON and a fake world client, so they need no network.

#### 22. `tests/fixtures/` (Create)

*   **Type / Scope**: Made-up message streams in the same format as `stream.jsonl`.
*   **Proposed Changes**: Cases persona A lacks: a direct message the user sent, an added contact, a pasted email containing an instruction, a long email near the token cap, a revert to an earlier value, a cancelled event with dependent statements, a forget followed by a later message mentioning the topic, a friend changing a personal rule, and two people with the same first name.

#### 23. `requirements.txt` (Modify)

*   **Type / Scope**: Python dependencies.
*   **Proposed Changes**: Stay empty (standard library only), so the image builds fast on arm64.

#### 24. `requirements-dev.txt` (Create)

*   **Type / Scope**: Development dependencies, not installed in the image.
*   **Proposed Changes**: `pytest`.

#### 25. `.gitignore` (Modify)

*   **Type / Scope**: Ignore rules.
*   **Proposed Changes**: Add `runs/`, `*.db`, `*.db-journal`, `memory-logs/`, `__pycache__/`, so local databases, logs and harness output are never committed.

#### 26. `MEMORY.md` (Modify)

*   **Type / Scope**: Design write-up for the judges.
*   **Proposed Changes**: Fill in the nine sections from the final design: what is stored and what is skipped, the tables, recall, how a fact changes, what a forget removes, the agent, cost, the tools and models used to code with, and what would come next. Record the accepted limits.

#### 27. `README.md` (Modify)

*   **Type / Scope**: Run instructions and dependencies.
*   **Proposed Changes**: Keep the setup steps, and add how to run the service, the tests and the harness, plus every open-source library, API and model used (none beyond the standard library and the one gateway model).

#### 28. `prompt_history/` (Modify)

*   **Type / Scope**: Coding sessions.
*   **Proposed Changes**: Add the exported Claude Code sessions for this project, with personal data removed. The folder for this session's files is under `~/.claude/projects/`, and the session started one folder above the repository, so both project folders are checked.

#### 29. `design_draft.md` and `concepts_brief.md` (Modify, then move)

*   **Type / Scope**: Design documents.
*   **Proposed Changes**: After the review, save the final design as `docs/designs/memory-service.md` and leave the brief beside it.

### Build order

Each step leaves a service that starts and answers, and ends with a tagged commit.

1.  **Skeleton.** `config`, `tokens`, `db`, `logs`, `envelope`, `timeutil`, `statements` (rules only), `memory.py` with raw storage and search. Build the image and run `scripts/check_submission.py` now. Measure `rebuild()` time on a generated stream.
2.  **Forget and guard** (no model path first): `forget` with the rule and search fallback, `guard`, tombstones, the redaction on write. Test with the forget fixture.
3.  **Extraction and rebuild:** `llm`, `extract`, `nodes`, `relations`, `rebuild`. Replay persona A and inspect the edges.
4.  **Recall:** `recall`. Run the harness questions.
5.  **`/act`:** `worldclient`, `act`. Run the harness jobs.
6.  **Fixtures, timing and hardening:** the made-up cases, a long run, and a final `docker compose up --build` on arm64.

### Verification Plan

*   **Compilation/Build**: `docker compose up --build` on arm64, with `GET /health` returning true only after the FTS5 self-check.
*   **Unit Tests**: `python3 -m pytest tests/` on every step. Tests come before the code they cover.
*   **Static Analysis & Linting**: `python3 -m py_compile` on every file, and a check that no log writer accepts message text.
*   **Test Coverage Requirement**: Every module has tests for its main paths and for its failure path (invalid model JSON, a timed-out call, a guard hit).
*   **E2E/Integration**: `python3 -m harness.run --system http://localhost:8000 --data data/dev/persona_a --world auto --judge offline --out runs/N --proxy`, then read the answers by hand since the offline judge is a keyword check. Persona A checks: a-q04 (dentist), a-q15 (deadline from the manager), a-q07 (forget), a-q06 (allergy belongs to Kavya), a-q10 and a-q18 (episodes), a-q14 (abstain), and a-act01 through a-act08. Replay the made-up fixtures with a script. After the forget replay, scan the data and log folders for the forgotten words and expect no hits outside the tombstone. Run `python3 scripts/check_submission.py . --live http://localhost:8000` before the freeze.

--------------------------------------------------------------------------------

*Drafted with EGM*
