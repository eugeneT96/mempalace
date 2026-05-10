# Plan: Memory system v-next — goal-conditional, auto-capturing, multi-client

Branch: `claude/research-open-brain-YiBrY`. Companion to `docs/research-open-brain.md`.

## What we're building (one paragraph)

A two-layer memory system for a single user across multiple machines and AI
clients. Bottom layer is verbatim drawers (preserved from MemPalace). Top
layer is a deterministic, goal-conditional orientation view computed fresh
from the drawers + KG on every wake-up — never stored, so it can never
drift. Goals are first-class KG entities with minimal structured annotation
(needs/constrains/depends_on) so that decisions can be propagated against
them. The system writes itself: a `UserPromptSubmit` hook captures filtered
turns and pushes them to a single shared store via MCP. The store runs as a
server on the VPS so every client (laptop Claude, mobile, future tools)
hits the same memory.

## What we keep / borrow / build

**Keep (MemPalace):** verbatim contract, wings/rooms/drawers, KG with
temporal predicates, entity registry/detector, AAAK, L0/L2/L3, dedup.

**Borrow (OpenBrain posture, not its backend):** single shared store as
server-of-record, strict separation of raw vs derived state (everything
derived is recomputed on read), deliberate use of metadata as a forward-
compat surface.

**Build (new):** auto-capture hook, three filter gates, goal entity schema,
decision tagger + resource propagation, new L1, re-examinations block,
link layer.

## Invariants — non-negotiable across all phases

- Verbatim drawer text is never edited, only annotated.
- Derived state (orientation, importance, summaries) is computed at read
  time, never stored as a separate writable artifact.
- Goals change only by user ratification. The system proposes; the user
  disposes.
- Auto-capture is a network-cheap MCP call. Never `ssh` + file transport.
- Each phase ships standalone value and is reviewable on its own branch.

## Phase 0 — Multi-client infra (ChromaDB client-server on VPS)

**Goal.** Make the palace reachable from any machine over the network so
the auto-capture hook (Phase 1) has somewhere to write. Skip the Postgres
backend rewrite; use ChromaDB's existing server mode.

**Touches.** `mempalace/backends/chroma.py` (constructor accepts
host/port), `mempalace/config.py` (CHROMA_HOST / CHROMA_PORT), VPS systemd
unit for `chroma run`.

**Pause point.** After dry run from the laptop hits VPS Chroma and a known
drawer round-trips, confirm before moving on.

**Definition of done.** From the laptop, `mempalace search "..."` returns
the same results as from the VPS. MCP server unchanged in surface.

**Risks.** ChromaDB's HTTP server has had stability issues at scale; for
single-user volumes it's fine. Network hiccups must not corrupt writes —
verify the ingest path is idempotent.

## Phase 1 — Auto-capture hook

**Goal.** Every prompt submission is filtered through three gates and, if
it passes, written to the palace via the MCP server. No conversation
interruption. No tokens spent.

**Touches.** New `hooks/mempal_capture_hook.sh` (or .py) wired to
`UserPromptSubmit` in Claude Code settings. New
`mempalace/auto_capture.py` containing the gate logic. New MCP-client
helper for hook → server calls (or `curl` if MCP is HTTP/SSE).

**Gates.**
1. Heuristic — drop if all of: <30 chars, no proper nouns, no commitment
   verbs, no numbers/dates/`$`. Pure regex, ~0ms.
2. Entity — keep if turn names a registered wing or person from
   `entity_registry.py`. ~1ms.
3. Optional local LLM — qwen2.5:0.5b or llama3.2:1b on the VPS, called
   only on Gate-1 drops as a nightly cleanup pass. Off by default.

**Pause point.** Run hook in dry-run mode for 24 hours, write to
`incoming/kept.jsonl` and `incoming/dropped.jsonl` locally. Review the
drop pile together — tune the regex against real data — before enabling
writes to the live palace.

**Definition of done.** Living conversation, hooks running, drawers
appearing in the palace within seconds, zero noticeable latency on prompt
submit, drop rate visible and tunable.

**Risks.** False positives (saving noise) hurt index quality but are
recoverable. False negatives (dropping signal) are worse and harder to
notice. The 24h dry-run is the mitigation.

## Phase 2 — Goals as KG entities

**Goal.** Goals become first-class entities in the knowledge graph,
versioned with `valid_from`/`valid_to`, with a small structured
annotation that makes resource propagation possible.

**Touches.** `mempalace/knowledge_graph.py` (predicates: `needs_capital`,
`needs_time_per_week`, `needs_attention`, `constrains`, `depends_on`).
New `mempalace/goals.py` module. New MCP tools: `mempalace_goal_state`,
`mempalace_goal_supersede`, `mempalace_goals_list`.

**Schema.** A goal entity has:
- verbatim text (your exact words)
- `valid_from`, `valid_to` (temporal)
- `needs`: short structured tuple — capital range, hours/week, attention
- `constrains`: hours cap, risk tolerance, locations
- `depends_on`: list of other goal entity IDs

The verbatim text is authoritative. The annotation is metadata.

**Pause point.** After the schema lands and `mempalace_goal_state`
works, walk through stating your real current goals together. The
annotation slots get filled by short follow-up prompts (rough capital,
rough hours/week). You confirm each one before it's committed.

**Definition of done.** `mempalace_goals_list` returns your current
ratified goals, each with verbatim text + annotation + temporal bounds.
Supersession preserves history (the old goal stays in the KG, just with
`valid_to` set).

**Risks.** Asking too many follow-up questions when stating a goal turns
it into a chore. Keep follow-ups to two questions max, defaults
acceptable.

## Phase 3 — Decision tagging + resource propagation

**Goal.** When a captured drawer represents a decision touching a tracked
resource, the system tags it and walks the goal graph to flag affected
goals for re-examination.

**Touches.** New `mempalace/decision_tagger.py` (heuristic + decision-
class taxonomy + optional local LLM gate). New
`mempalace/propagation.py` (graph walk). KG predicate `affects_resource`
on drawers. MCP tool `mempalace_pending_reviews`.

**Decision-class taxonomy (initial).** open_location, hire, fundraise,
pivot, partnership, exit, sunset. Each maps to a resource fingerprint.
Small fixed list, hand-maintained, expanded as patterns emerge.

**Pause point.** Run the tagger over the existing palace in dry-run mode
and review what it flags — calibrate the decision-class fingerprints
against your actual drawers before the propagation engine starts firing
real flags at wake-up.

**Definition of done.** A drawer like *"thinking about a King St lease"*
gets tagged `decision_class: open_location, affects: capital + time +
scope`. Propagation walks goals declaring `needs: capital | needs: time`
and produces a pending-review entry. `mempalace_pending_reviews`
surfaces them.

**Risks.** Over-flagging trains you to ignore the system. Under-flagging
defeats the purpose. The dry-run calibration is the mitigation; expect
to iterate the taxonomy.

## Phase 4 — Wake-up rewrite

**Goal.** Replace `Layer1.generate()`'s static-importance ranking with a
goal-conditional view, and add a third block for pending re-examinations.

**Touches.** `mempalace/layers.py` — rewrite `Layer1`. New blocks:
- L1a — Active goals (verbatim text + temporal bounds)
- L1b — Heaviest drawers conditioned on active goals (centrality + goal
  match, not static importance)
- L1c — Pending re-examinations from Phase 3

**Pause point.** Side-by-side comparison: old wake-up text vs new wake-up
text on your real palace. We tune token budgets, formatting, ordering
against your actual usage before flipping the default.

**Definition of done.** Wake-up under 1000 tokens, deterministic
(same palace state → same text), shows current goals, drawers most
relevant to them, and pending flags. Old `Layer1` removed.

**Risks.** If centrality computation is slow on a large palace, wake-up
breaches the 100ms startup budget. Mitigation: cache centrality scores
keyed by drawer revision, recompute only on write.

## Phase 5 — Link layer (Zettelkasten)

**Goal.** Capture drawer-to-drawer references explicitly so structural
centrality becomes a real signal. This is the missing Luhmann-style
piece in MemPalace today.

**Touches.** New table or KG predicate `references` (drawer A references
drawer B). New MCP tool `mempalace_link_drawers`. Optional auto-linker
that detects in-text references ("as I said yesterday about the lease...")
via heuristic + entity match.

**Pause point.** Manual linking only at first; review whether you
actually use it before building the auto-linker.

**Definition of done.** Drawers can be linked. Centrality (in-degree)
contributes to L1b ranking. The auto-linker is optional and off by
default until proven useful.

**Risks.** Over-engineered if you don't link in practice. Hence the pause
point — don't build the auto-linker on speculation.

## Order is forced

Phase 0 is a prerequisite for Phase 1. Phase 1 is a prerequisite for
everything else (no captures = empty palace = empty everything). Phase 2
must precede Phase 3 (no goals = nothing to propagate against). Phase 3
must precede Phase 4 (no flags = nothing to surface). Phase 5 is last and
can slip without blocking the rest.

## What this is not

- Not a rewrite of MemPalace. Most code stays. The goal layer + decision
  tagger + new L1 + link layer are additive.
- Not a backend swap. ChromaDB stays; we just run it client-server.
- Not a fork of OpenBrain. We borrow posture (server of record, raw vs
  derived discipline) without taking on Postgres ops.
- Not "save everything raw." Filtered, gated, deduped.
- Not auto-summarizing or auto-updating goals. Verbatim everywhere; user
  ratifies every goal change.

## Working agreement

- One phase at a time. Each phase has explicit pause points where work
  stops for user review before continuing.
- Each phase ships on its own branch and gets reviewed before merge.
- Definition of done is binary; partial work stays open.
- If something breaks an invariant above, it doesn't ship.
