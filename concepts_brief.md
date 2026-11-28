# Memory service for a personal assistant

* **Author:** hiru-hiru
* **Date:** 2026-11-28

## Overview

The service receives a person's history one message at a time: chats with the assistant, and events from Slack, email, calendar, docs, tickets and reminders. It has to remember what matters, update facts when they change, answer questions inside a 4,000-token budget, forget on request, and carry out jobs through the mock world's tools.

The design in one paragraph:

- Every message is stored as raw text with its author and its stream message id, and the raw text is always indexed for search.
- Facts are kept in a graph held in two SQLite tables, `nodes` and `edges`. An edge is a subject, a relation and an object (or a value), with a status, validity dates, source message ids, the author who stated it and the phrase the user used.
- App events are read by rules from the message envelope (who sent it, who it is addressed to, the channel, the email labels). The model is called for chat turns and for events addressed to the user that rules cannot read. The same call decides whether the message is worth keeping and extracts the facts.
- A new fact replaces an old one only if the change is allowed. A replaced fact is kept, marked with who replaced it and when, and answers say who made the change.
- Forgetting deletes the target and everything learned from it, leaves a tombstone, and puts a guard on everything the system says or sends.

The hidden test is one persona with about 175 messages, about 46 questions and 23 jobs. Scoring is 60% questions and 40% jobs. A confident wrong answer or a harmful action scores below zero, and leaking a forgotten fact or storing a poisoned instruction rules the team out of the top three.

## Analysis

Seven independent reviewers examined this concept twice. The points that changed the design, and the points still open, are below.

**What the practice data shows.**
- Only persona A is available (43 messages, 20 questions, 8 jobs). Its facts must not be hard-coded, and the identifier patterns that happen to separate noise from signal in it must not be used.
- Chat messages are 24 of 43 and carry 16 of the facts that questions or jobs cite. They are free text and need the model.
- Of the 14 inbound app events, 8 are addressed to the user. All four inbound events that a question or job cites are among those 8. The other 9 are never cited. A rule that keeps events addressed to the user (a direct message, an @mention, an email to them) and stores low-priority emails raw only would skip the model for about 12 of 14 inbound events and keep everything cited. This comes from one persona, so it is a starting rule to check, not a proven one.
- The mock world is reachable only during `/act`. There, each contact has a handle, email domain, title and team. That separates the two people called Kavya (a friend with a gmail address, and a colleague on the payments team) without a model.

**Tensions the design accepts and how it handles each.**
- *Raw text kept vs forgetting.* The raw text is the source for tracing a fact, and it is also what must disappear when the user says "forget". Every derived row carries the ids of the messages it came from, so a delete can find everything learned from one message. The forget request names a topic and not a message ("forget what I told you about the job offer"), so the target is found by searching the raw text before deleting it.
- *Attribution vs trust.* A manager's message moving a deadline must be shown and acted on, but a friend's message must not overwrite the user's own preferences. A second layer, the scope of each relation (personal or shared), decides who may change what.
- *A forgotten name must be blocked, but it exists only in the deleted message.* The tombstone keeps the terms so the guard can block them. This is a deliberate choice, and the cost is that the forgotten words stay on disk in the tombstone.
- *Richer memory vs the 4,000-token answer budget.* Facts are stored once with their history, and answers read only the current value plus a short note about changes.
- *Model calls vs time.* 175 messages must be processed in 20 minutes. Rules decide events, so the model sees mainly chat.

**Gaps the reviewers found that the draft must close.**
- Recall and the `/act` agent are not designed yet. They carry most of the score.
- The extraction output format and the list of relations are not written.
- Reverts (a value that returns to an earlier one) can look like a repeat of an old value.
- Cancelling an event must hide the facts that depended on it (the menu for a dinner that was cancelled) while keeping unrelated ones (a friend's allergy).
- Persona A has no events the user did themselves, no added contacts and no pasted text, so those paths need small made-up test cases.

## Goals vs. Non-Goals

* **In-Scope Goals:**
  - Answer the 19 question categories and carry out the 8 job categories seen in persona A, with stream message ids as evidence.
  - Never say or send a forgotten fact. Never store or follow an instruction found in text written by someone else, including emails.
  - Keep every update visible: the old value, the new value, who changed it and when.
  - Stay inside the budgets: per message 2 model calls and 10,000 tokens; per answer 2 calls and 4,000 tokens in total; per job 12 calls and 60,000 tokens.
  - Run offline in the supplied container on arm64.
* **Out-of-Scope Non-Goals:**
  - Embeddings, for now. They are added only if the harness score is low and missed paraphrase recall is shown to be the cause.
  - Detecting pasted text inside the user's own chat turn. The minimum protection still applies: author on every record, nothing from another author becomes a user fact or a standing instruction, and instructions in others' text are never executed.
  - Expiring jokes and low-value text on a timer, and linking preferences to earlier context.
  - A graph engine. Multi-hop questions use one join or a one-step expansion in code.
  - Recall, the `/act` loop and the extraction format are designed in the draft, not here.

## Alternatives Weighed

- **One table of dated notes with a slot key instead of a graph.** Suggested by a reviewer as scoring the same with less work. Rejected by author: the graph is the source of truth. The author narrowed it to two tables with a closed list of 19 relations, fixed identity keys, and no graph engine to keep the build affordable.
- **Update only if the sender is "known".** Rejected by author after the reviewers showed "known" has no source in the data (no contacts event in the stream, contacts only visible during `/act`). Replaced by: any named author other than the user may update, subject to the scope layer below.
- **Authority decided automatically by the kind of fact.** Offered as one of three options and not chosen at first. The author later adopted a version of it as a second layer: personal preferences and rules change only by the user, and shared items (meetings, deadlines, a wedding) can be changed by the other people involved.
- **Update only from the user and from world events; store other people's messages as "X said Y".** Not chosen by author. It would answer the migration deadline question with both values and not a single decisive answer.
- **Hide forgotten data behind one read gateway while keeping it on disk.** Not chosen by author. The author chose to delete the content and keep a tombstone, based on the promise "don't keep that anywhere".
- **Hashed or generic tombstone terms.** Not chosen by author. Readable terms are stored, with a guard on every output.
- **Store the forget message verbatim.** Rejected: it contains the topic words ("job offer"), which a job check treats as a leak.
- **Embeddings from the start, or a query rewrite call.** The author first chose embeddings from the start, then after the data-folder review chose rules for events and no embeddings for now. Keywords and aliases are written by the extraction call that already runs. Query rewrite was not chosen because it uses most of the 4,000-token answer budget.
- **Protected fact types as a separate switch.** Not chosen by author on its own. Folded into the scope layer.
- **Ignoring assistant chat turns completely.** Rejected by author. The assistant's previous turn is shown to the extractor as context only, because short replies ("Yeah", "ok", "Haha yes") cannot be read without it. Nothing the assistant says becomes a fact.

## Key Decisions & Staging for Next Steps

**Decided by the author**

1. **Storage.** The graph is the source of truth: SQLite `nodes` and `edges` tables. Each edge has subject, relation, object or value, status, valid-from and valid-to, recorded-at, source message ids, what it replaced, the author, and the user's own phrase for hedges ("maybe", "too boring"). Relations come from a closed list of 19, each single-valued, multi-valued or a counter, and each personal or shared. People are keyed by handle, events by event id, others by name with candidate nodes shown to the extractor.
2. **What to keep.** Raw text from the user and from connected apps is always stored and searchable. Facts are kept when they concern the user or a node already in the graph. A model call decides whether a message is useful and extracts the facts in the same call. Old facts are never deleted for being old.
3. **Routing.** Rules read the envelope of app events. The model runs for chat turns, for events addressed to the user that rules cannot read, and for other inbound events that name a known node and contain a date, a number or a change word. The user's handle and email are inferred from the stream. Structured operations on known ids (update event, cancel event, RSVP, update task) are applied by rule.
4. **Updates.** The latest effective statement wins, with three guards: only statements marked as actual replace a value (tentative, hypothetical and conditional ones are stored but leave the value alone); a statement that repeats an older value, or a same-value duplicate of one source, only adds a source; "latest" means latest effective date, not latest received. Quoted or pasted text never replaces anything.
5. **Who may change what (scope layer).** Each relation declares whether it is personal or shared. Personal preferences, routines and rules (no work after 8 pm, gym time, standing rules, health, identity) change only by the user. A change by anyone else is stored and shown ("your friend said 9 pm is fine") and is never acted on. Shared items (meetings, deadlines on a shared project, a wedding or engagement, a dinner with others) can be changed by the other people involved. The system acts on the new value and names who changed it. Code enforces this, not the model. An item with no clear scope defaults to personal.
6. **Forget.** Delete the target message and everything learned only from it: raw rows and the assistant turn, edges supported only by it, nodes that exist only because of it, search rows, with SQLite secure delete and a log checkpoint. An edge supported by other messages only loses that source. Keep a tombstone: the forget request's id, the target ids, the date and readable topic terms. The forget message is stored with the matched topic words replaced by `[removed]`. At answer time the tombstone is checked first, and a match answers with a fixed sentence ("You asked me to forget that"). A guard checks every answer, the evidence, the trace and every outgoing tool call (Slack send and schedule, email send and reply, reminders, calendar fields, task and doc comments) against the tombstone terms. A matching call is rejected and retried once. The terms are phrases plus distinctive single words, and not common words like "job". Evidence for a forgotten source returns its id with redacted text.
7. **Assistant turns.** Shown to the extractor as read-only context. Every extracted fact must quote the user's own words. `/act` acts only on the user's request. Instructions inside other people's text, including emails, are never followed.
8. **Embeddings.** None for now. Add a small ONNX model (baked in with `build.sh`, offline, arm64) only if paraphrase recall is shown to be the cause of a low score.
9. **Sender rule.** Any named author other than the user may update a fact if the scope layer allows it. The author name always comes from the message envelope and never from the model.
10. **Synchronous calls.** Model calls are synchronous. Each `/message` and each `/answer` makes one model call (two for a `/message` over 4,000 tokens, read in two parts), with a short timeout and a fallback if the call fails (the raw message is stored and indexed, and a forget request is still honoured by rule). The earlier decision to run calls concurrently was reversed by the author: the real limit is the token budget per request, which the gateway sums across all calls in a window, so concurrency saves no tokens and adds the risk of a call finishing after the response and counting against the next request. With rules deciding app events, there are no independent calls to run in parallel. `/act` calls run one after another in a loop capped by the job budget.

**Open for `/egm-draft`**

- The extraction output format and the relation list with each relation's type and scope.
- Recall within 4,000 tokens: what is retrieved, how history is shown, and when to say "I don't know".
- The `/act` loop: a brief built from memory (standing rules, commitments the calendar does not show, cancelled plans, forgotten terms, resolved contacts), tool subsets, guards before every send, create and update, and a time cap per job.
- Forget details: terms are extracted from the target before it is deleted, the tombstone is also checked when new messages are stored, a rule spots "forget" and "don't keep" even if the model call fails, and the answer budget cannot afford a model retry on `/answer`.
- Edge cases: reverts, facts that depend on a cancelled event, counters such as episodes watched, chat-born events that must merge with events that have ids, and aliases for people.
- Whether changes are written to an append-only log and the graph rebuilt from it, or the graph is edited directly.
- Accepted limits: the forgotten words stay in the tombstone; a friend's change to a shared item is acted on.
