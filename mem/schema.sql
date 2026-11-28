CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE raw_messages (
  stream_id TEXT PRIMARY KEY,                      -- 'm014'
  seq INTEGER NOT NULL UNIQUE,                     -- arrival order
  ts TEXT NOT NULL,                                -- ISO 8601 with offset
  type TEXT NOT NULL CHECK (type IN ('chat','event','forget_request')),
  source TEXT,                                     -- inbound|user|assistant, NULL for chat
  author TEXT NOT NULL,
  text TEXT NOT NULL,
  envelope TEXT NOT NULL                           -- JSON of the message minus the text
);

CREATE TABLE nodes (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('person','event','project','item','series','place','user','todo')),
  key TEXT NOT NULL UNIQUE,                        -- see D5
  display_name TEXT NOT NULL,
  aliases TEXT NOT NULL DEFAULT '[]'               -- JSON array of strings
);

CREATE TABLE statements (
  id INTEGER PRIMARY KEY,
  stream_id TEXT NOT NULL REFERENCES raw_messages(stream_id) ON DELETE CASCADE,
  turn TEXT NOT NULL,
  author TEXT NOT NULL,
  subject_node INTEGER NOT NULL REFERENCES nodes(id),
  relation TEXT NOT NULL,
  value TEXT,
  effective_from TEXT NOT NULL,
  modality TEXT NOT NULL CHECK (modality IN ('actual','planned','tentative','hypothetical','negated')),
  polarity TEXT NOT NULL CHECK (polarity IN ('pos','neg')),
  user_quote TEXT,
  importance INTEGER NOT NULL DEFAULT 0 CHECK (importance BETWEEN 0 AND 3),
  context_node INTEGER REFERENCES nodes(id),
  keywords TEXT NOT NULL DEFAULT '',
  recorded_at TEXT NOT NULL,
  seq INTEGER NOT NULL
);
CREATE INDEX statements_by_node ON statements(subject_node);
CREATE INDEX statements_by_msg ON statements(stream_id);

CREATE TABLE edges (                               -- derived; written only by rebuild
  id INTEGER PRIMARY KEY,
  subject_node INTEGER NOT NULL REFERENCES nodes(id),
  relation TEXT NOT NULL,
  value TEXT,
  status TEXT NOT NULL CHECK (status IN ('current','replaced','cancelled','hidden','scheduled')),
  valid_from TEXT,
  valid_to TEXT,
  changed_by TEXT,
  support TEXT NOT NULL DEFAULT '[]'               -- JSON array of statement ids
);

CREATE TABLE rules (
  statement_id INTEGER PRIMARY KEY REFERENCES statements(id) ON DELETE CASCADE,
  who_node INTEGER REFERENCES nodes(id),
  action TEXT NOT NULL,                            -- 'message'
  window_start TEXT NOT NULL,                      -- 'HH:MM' local
  window_end TEXT NOT NULL,                        -- 'HH:MM' local, may be earlier (wraps midnight)
  tz_offset_min INTEGER NOT NULL
);

CREATE VIRTUAL TABLE fts_raw USING fts5(stream_id UNINDEXED, text, tokenize='porter unicode61');
CREATE VIRTUAL TABLE fts_stmt USING fts5(statement_id UNINDEXED, text, tokenize='porter unicode61');
CREATE VIRTUAL TABLE fts_node USING fts5(node_id UNINDEXED, text, tokenize='porter unicode61');
