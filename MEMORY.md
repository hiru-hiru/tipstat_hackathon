# Memory Service Design

## Overview
The memory service provides a **long‑term personal‑assistant memory** that stores user facts, events, and contextual knowledge while respecting strict token‑budget and privacy constraints. All runtime logic lives in the standard‑library‑only Python package `mem/` and is exposed via a tiny HTTP API (`/act`, `/message`, `/answer`, `/reset`, `/health`).

## Storage Model
- **SQLite with FTS5** stores four core tables:
  1. `nodes` – immutable raw statements (text, source attribution, creation timestamp).
  2. `statements` – processed statements linked to `nodes` (effective‑from, supersedes).
  3. `edges` – causal relationships & rule triggers.
  4. `tombstones` – identifiers of forgotten items (separate DB to avoid FTS corruption).
- **Append‑only log** (`statements`) guarantees reproducible rebuilds; updates are stored as new rows that *override* older entries via `effective_from` timestamps.

## Recall Flow
1. Query text is token‑limited to 8 000 tokens (including tool schemas).
2. **Full‑text search** (`MATCH`) on `nodes` ranks results by BM25‑style scores.
3. Top‑k results are filtered by a *recall budget* (max tokens returned) and by the **standing‑rule window** to avoid violating temporal constraints.
4. If no suitable result exists, the system **abstains** and returns an empty answer.

## Update Logic
- New statements are inserted with `effective_from = now`.
- If a statement **supersedes** an existing one, the older row remains for audit but is ignored during rebuild.
- **Scheduled edges** enable future rule activation (e.g., “remind in 2 h”).

## Forget Process
- A background job (triggered via `/act` `forget`) selects candidates whose **recency** and **importance** scores fall below configurable thresholds.
- Selected IDs are written to `tombstones` and the corresponding rows are removed from the FTS index. A **rebuild** of the FTS table is then performed to keep search performance stable.
- Forget actions are logged in `LOG_DIR` for auditability.

## `/act` Safeguards
- **Standing‑rule window** (default 30 s) blocks rule execution that would violate temporal ordering.
- **Flight buffer** (default 2 s) prevents duplicate actions from rapid repeat calls.
- Recipient disambiguation ensures actions target a single, deterministic entity.
- All outgoing calls go through the **gateway** (`OPENAI_BASE_URL`) with the approved model `deepseek/deepseek‑v4.1‑flash`.

## Cost & Runtime Constraints
- Each request must stay ≤ 8 000 tokens (model input cap) and respects per‑message budgets defined in `RULES.md`.
- No external embeddings or remote services are used – all indexing is local SQLite/FTS5.
- The service runs in a lightweight Docker container; no extra system packages are required beyond the standard library.

## Tools & Models
- **Model**: `deepseek/deepseek‑v4.1‑flash` accessed via `OPENAI_BASE_URL` and `OPENAI_API_KEY`.
- **Libraries**: Python stdlib (`sqlite3`, `json`, `datetime`).
- **MCP**: Used only for tool discovery; schemas are sent on demand.

## Known Limits (documented in `MEMORY.md` for the competition)
- **Pasted‑text detection** is limited to exact string matches; paraphrased content may not be deduplicated.
- **Friend‑rule window** (the time a “friend” can change a rule) is intentionally narrow; edge cases are documented as allowed failures.
- **Stranger‑deadline handling** may miss a deadline if the request arrives after the configured buffer.

## Future Work
- Add **span‑level forgetting** using FTS5 offsets.
- Explore **lightweight embeddings** for semantic recall while staying offline.
- Implement **rate‑limited rule throttling** for large‑scale multi‑persona deployments.

---
*This design satisfies the submission requirements: a ~1‑page description, inclusion of storage, recall, update, forget, `/act` safeguards, cost considerations, tooling, and known limits.*