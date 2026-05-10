# Research: OpenBrain comparison + auto-capture architecture

Working notes on branch `claude/research-open-brain-YiBrY`. Two threads:
1. How should automatic memory capture work for a laptop+VPS MemPalace setup?
2. How does OpenBrain's storage compare to MemPalace's, and what should we borrow?

## Context

User runs MemPalace as a global MCP server. Palace data lives on a VPS at
`/root/.mempalace/palace`. Wings: `ludas`, `ludas-store`, `wing_claude`. Rooms
include `tech`, `operations`, `marketing`, `dtc`, `general`, `diary`. Manual
write tools (`mempalace_add_drawer`, `mempalace_diary_write`) work, but the
user reports the core pain as "it just doesn't happen automatically."

## Auto-capture: what the hook should look like

The only Claude Code hook that fires mid-conversation is `UserPromptSubmit`.
`Stop` only fires at end-of-turn. Use `UserPromptSubmit`.

### Filter gates (apply in the hook, before any write)

1. **Heuristic gate** (~0ms). Drop if all of: prompt under ~30 chars, no
   proper nouns, no first-person commitment verbs (`I'll`, `I want`,
   `decided`, `let's`, `actually`, `instead`, `ship`, `revert`), no
   numbers/dates/`$`. Kills 60-70% of trivia.
2. **Entity gate** (~1ms). Use existing `entity_registry.py` /
   `entity_detector.py`. If the turn names a registered wing or person,
   keep regardless of Gate 1.
3. **Local LLM gate** (~200ms, optional). Tiny local model
   (qwen2.5:0.5b / llama3.2:1b via ollama) decides yes/no on borderline
   cases. Still zero-API. Use as nightly cleanup pass over Gate-1 drops to
   recover false negatives, not as a blocker on every prompt.

Backstops already in MemPalace: `dedup.py` for repeats, AAAK index designed
to scale to thousands of entries.

### Transport: MCP, not ssh

First instinct was to ssh transcripts to the VPS and run `mempalace mine` on
a cron. **This is wrong.** The MCP server *is* the write API. The hook should
be an MCP client — same path Claude itself takes. Calls
`mempalace_add_drawer` directly.

Requirements to verify:
- mempalace MCP transport (stdio vs SSE/HTTP). If SSE/HTTP and reachable
  from the laptop, hook can `curl` it. If stdio-only, need a thin local
  client (`mcp-cli`).
- `~/.claude.json` `mcpServers.mempalace` config tells us which.

## OpenBrain summary

Sources: mindstudio.ai writeups, github.com/NateBJones-Projects/OB1,
Schwartzer's Medium walkthrough.

- Postgres + pgvector, single `thoughts` table.
- HNSW index for vectors, GIN for metadata `jsonb`.
- Raw text and embeddings in separate columns — rebuild HNSW when models
  change without touching source.
- Same wings/rooms/drawers metaphor as MemPalace.
- MCP server in front of Postgres; any AI client connects equally.
- Self-host on Supabase or use Supabase cloud.

## Storage comparison axes (open question)

| Axis | MemPalace | OpenBrain |
|---|---|---|
| Verbatim | core principle, drawers raw | raw column separate from embedding |
| Local-first | filesystem + embedded Chroma + SQLite | needs Postgres service |
| Ops complexity | `pip install`, runs on a laptop | Postgres + pgvector + Supabase |
| Multi-client / sync | embedded; sync needs work | Postgres is server by default |
| Schema flexibility | bespoke API | SQL + jsonb |
| Index reproducibility | AAAK rebuildable; pluggable backend | rebuild HNSW via SQL |
| Crash safety | engineered manually | Postgres ACID/WAL for free |
| Entity-first | explicit; KG; disambiguation | auto-classifies but lighter |
| Performance (single user, single box) | embedded → fastest | network round-trip |
| Performance (multi-machine) | sync overhead | native |

### Provisional read

These aren't competitors at the same layer. MemPalace is the higher-level
abstraction (verbatim contract + entity rigor + AAAK index + pluggable
backend). OpenBrain is closer to a backend choice (Postgres + pgvector).
The interesting move is a Postgres backend under
`mempalace/backends/postgres.py` that gives the user OpenBrain's
multi-machine + ACID benefits while keeping MemPalace's structure on top.

Open question for next session: is the Postgres backend worth the ops cost
for this user, or does ChromaDB in client-server mode get them most of the
way there?
