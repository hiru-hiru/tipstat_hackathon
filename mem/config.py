"""Constants for the memory service. Env overrides where noted."""
import os

SCHEMA_VERSION = 1
MAX_CALL_TOKENS = 8000
MSG_CALL_BUDGET = 2
MSG_TOKEN_BUDGET = 10000
ANSWER_CALL_BUDGET = 2
ANSWER_TOKEN_BUDGET = 4000
ACT_CALL_BUDGET = 12
ACT_TOKEN_BUDGET = 60000
EXTRACT_TEXT_CAP = 4000
SPLIT_PART_CAP = 3000
MAX_READ_TOKENS = 6000
SHORT_TURN_WORDS = 6
FORGET_OVERLAP_MIN = 0.5
FORGET_CANDIDATES = 3
RECALL_LINES_TOKENS = 2400
RECALL_INSTR_TOKENS = 600
RECALL_CANDIDATES_MAX = 40
FLIGHT_BUFFER_MIN = 165
RULE_NEXT_MORNING = "07:00"
JACCARD_MATCH_MIN = 0.6
ACT_CAP_S = 60
TOOL_TIMEOUT_S = 10
TOOLS_REACHABLE_TIMEOUT_S = 5

DB_PATH = os.environ.get("DB_PATH", "/tmp/memory.db")
TOMBSTONE_PATH = os.environ.get("TOMBSTONE_PATH", "/tmp/memory-tombstones.db")
LOG_DIR = os.environ.get("LOG_DIR", "/tmp/memory-logs")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
MODEL = os.environ.get("MODEL", "deepseek/deepseek-v4.1-flash")
# APP_KEYWORDS is added in Task 12.
APP_KEYWORDS = {
    "slack": ["slack", "dm", "message", "tell", "ping", "send", "channel", "let", "know", "remind them"],
    "calendar": ["meeting", "1:1", "dinner", "dentist", "event", "calendar", "move", "reschedule", "decline",
                 "free", "schedule", "appointment", "flight", "call", "lunch", "tonight", "tomorrow"],
    "email": ["email", "mail", "reply", "inbox", "thread"],
    "docs": ["doc", "document", "comment", "notes"],
    "tasks": ["ticket", "task", "issue", "jira", "key"],
    "reminders": ["remind", "reminder"],
    "contacts": ["always"],
}
