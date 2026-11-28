---
name: remind-context-50-percent
description: "User wants a reminder when the model's context window usage reaches 50%"
metadata:
  node_type: memory
  type: feedback
  originSessionId: 4786da0b-8d8a-4343-9bff-e3702c4a08d9
  modified: 2026-11-28T05:00:30.882Z
---

When context usage reaches about 50% of the window, tell the user plainly at the start of the reply.

**Why:** The user asked for this on 2026-11-28 during the Tipstat hackathon, so they can export the session to `prompt_history/` or compact before context is lost.

**How to apply:** Context usage is only visible when the user runs `/context` (no automatic readout). Check the percentage each time a `/context` result appears in the conversation. At 50% or more, lead with a short reminder.
