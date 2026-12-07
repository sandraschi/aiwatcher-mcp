# AGENTS.md — aiwatcher-mcp

Rules for AI coding agents (Claude, Cursor, Windsurf, Goose) working on this repo.

## Project Identity

- **Name**: aiwatcher-mcp
- **Purpose**: AI news ingestion, distillation, and alert system — FastMCP 3.4 fleet server
- **Owner**: Sandra Schipal, Vienna
- **Fleet role**: Central intelligence node — polls, scores, and alerts on AI news

## Architecture Quick Reference

```
FastMCP stdio server  <──>  Claude Desktop / MCP clients (python -m aiwatcher_mcp.server)
       │
Starlette :10946  <──>  React/Vite frontend :10947
  ├── REST /api/*
  └── MCP streamable HTTP at /mcp   (python -m aiwatcher_mcp.api)
       │
APScheduler (background jobs)
  ├── poll feeds every 30 min
  ├── distill items every 6h
  └── check alerts at 04:55 UTC
       │
SQLite (aiosqlite WAL)  ←  data/aiwatcher.db
       │
Fleet integrations (HTTP)
  ├── robofang  :10871  (breaking alerts)
  ├── speech-mcp :10909  (TTS wake-up; was "speechops :10895" - phantom)
  ├── email-mcp :10813  (digest delivery via /api/send, Basic auth)
  ├── discord-mcp :10756 (opt-in digest posting to DISCORD_DIGEST_CHANNEL_ID)
  └── calibre-mcp :10720 (archival)
```

## Fleet bundles

Curated interest bundles live in `src/aiwatcher_mcp/bundle_presets.py`. Applied idempotently on startup via `ensure_fleet_bundle_presets()`.

- **IDE Host Signal** — Reddit/HN/Cursor forum + peer IDE releases; host MCP UX and `changelog-gap` scoring. Runbook: `mcp-central-docs/patterns/AIWATCHER_IDE_HOST_SIGNAL.md`.
- Fleet catalog mirror: `mcp-central-docs/operations/bundles.json` (`ide-host-signal`).

Add new presets to `FLEET_BUNDLE_PRESETS` in `bundle_presets.py` — do not rely on LLM elicitation alone for fleet-critical watches.

## Code Rules

### Python

- **Python 3.11+** — use `from __future__ import annotations`, `match/case`, `datetime(..., tzinfo=UTC)`
- **Async-first**: all I/O must be `async`/`await` — no blocking calls on the event loop
- **Type annotations**: all public functions must have full type hints
- **pydantic-settings**: all config via `Settings` in `config.py` — never `os.getenv()` elsewhere
- **Line length**: 100 chars (ruff enforces)
- **No global state** except `_settings` singleton in `config.py`
- **Logging**: use `logging.getLogger(__name__)` — never `print()` in production code

### Database

- All DB access via helpers in `database.py` — never raw SQL outside that module
- Use `async with get_db() as db:` pattern
- Always `await db.commit()` after writes
- Schema changes go in `SCHEMA` constant — re-runnable `CREATE TABLE IF NOT EXISTS`

### Error Handling

- Catch specific exceptions; log with context (item id, feed name, etc.)
- Never silently swallow errors
- Fleet integrations (robofang, speechops) must fail gracefully — log warning, don't crash

### Testing

- All tests in `tests/`
- Use `pytest-asyncio` with `asyncio_mode = "auto"`
- Mock external HTTP with `respx`
- Mock DB with in-memory aiosqlite (`:memory:` path)
- Test file: `tests/test_<module_name>.py`

## Forbidden Actions

- **Never commit** `.env`, `*.db`, `*.bak`, secrets of any kind
- **Never use ports** 3000, 5000, 5173, 8000, 8080 — fleet-reserved
- **Never call** `os.getenv()` outside `config.py`
- **Never block** the event loop with synchronous I/O
- **Never** install packages globally — use `uv add` to add to `pyproject.toml`
- **Never** import `anthropic` at module top level — lazy-import inside functions

## Workflow

Follow the **Explore → Plan → Implement → Commit** loop from fleet standards:

1. **Explore**: read affected files before touching anything
2. **Plan**: write a `SPEC.md` or inline plan for non-trivial changes
3. **Implement**: make changes, run `just lint && just test`
4. **Commit**: conventional commit message, no `.bak` files included

## Key Files

| File | Purpose |
|------|---------|
| `src/aiwatcher_mcp/config.py` | All settings — start here |
| `src/aiwatcher_mcp/database.py` | Schema + CRUD — modify carefully |
| `src/aiwatcher_mcp/server.py` | MCP tool registrations |
| `src/aiwatcher_mcp/api.py` | Starlette REST routes |
| `src/aiwatcher_mcp/distillation.py` | Claude scoring logic — Sandra's persona |
| `src/aiwatcher_mcp/scrubber.py` | Spam filter (regex blocklist + URL blocklist) — Layer 1 defense |
| `src/aiwatcher_mcp/ingestion.py` | RSS/Atom feed polling — scrubber wired here |
| `src/aiwatcher_mcp/gmail_ingestion.py` | Alpha Signal email ingestion — scrubber wired |
| `src/aiwatcher_mcp/arxiv_ingestion.py` | ArXiv paper ingestion — scrubber wired |
| `src/aiwatcher_mcp/readly_ingestion.py` | Readly magazine ingestion \u2014 scrubber wired |
| `src/aiwatcher_mcp/currentai/` | Current AI Stack Gap Map integration -- fetcher, store, differ |
| `src/aiwatcher_mcp/data/spam_blocklist.txt` | User-editable spam domain blocklist |
| `justfile` | All dev commands |
| `.env.example` | All available env vars |

## Adding a New MCP Tool

1. Implement async function in appropriate module (`ingestion.py`, `alerting.py`, etc.)
2. Register in `server.py` with `@mcp.tool()` decorator
3. Add entry to `manifest.json` `tools` array
4. Add test in `tests/test_server.py`
5. Document in `docs/API.md`

## Adding a New Feed Source

Use the `add_feed` MCP tool or insert directly:
```python
await db.execute(
    "INSERT OR IGNORE INTO feeds(name, url, feed_type) VALUES (?,?,?)",
    ("Feed Name", "https://example.com/rss", "rss")
)
```

## HTTP Daemon + Stdio Proxy

This server owns persistent state (SQLite database with WAL mode). To prevent database contention when multiple stdio clients connect concurrently, use the HTTP Daemon + Stdio Proxy pattern:

1. Start the HTTP daemon (owns DB): `python -m aiwatcher_mcp.api`
2. Stdio clients (Claude Desktop, opencode, Cursor) probe `http://127.0.0.1:10946/mcp` on startup
3. If the daemon is alive, the stdio instance becomes a lightweight proxy via `create_proxy()` — zero DB initialization
4. If unreachable, starts normally as a standalone server

**Env var** to override the probe URL: `AIWATCHER_API_URL` (default: `http://127.0.0.1:10946/mcp`)
**Reference implementation:** `src/aiwatcher_mcp/server.py`

Install docs: follow mcp-central-docs/standards/AGENT_INSTALL_REFERENCE.md

## Repo Hygiene

- **Line endings: LF only**, in every file. `.gitattributes` normalizes the index,
  but write LF on disk too; CRLF/LF mismatches trip the commit hooks.
- **Single trunk**: work on `main`. No long-lived agent branches or leftover WIP
  branches; merge or delete a branch in the same session that created it.

## Ingestion Invariants (2026-12-06)

- Only the failure threshold may set `feeds.auto_disabled_at`. Feeds with that
  stamp are retried every `FEED_AUTO_RETRY_HOURS`; feeds with it NULL and
  `enabled=0` were disabled by the user and must never be re-enabled by code.
- HF watchlist changes go through `persist_hf_watchlist()` (writes `.env`), never
  `set_runtime_hf_watchlist()` alone.
- HF model list requests use `expand[]` (`_MODEL_EXPAND`), not `full=true`: the
  latter omits file sizes and cardData and makes the weight gate reject everything.
- Group regex alternations in scrubber patterns: `\b(?:a|b)\b`, never `\ba|b\b`.

- Robofang events go through `build_robofang_payload()`: robofang's `FleetEvent`
  rejects null strings and urgency outside 0..10 (every alert 422'd until 2026-12-07).
- The silence detector judges feeds by *output* (items), not by poll success. Keep
  any new ingestion source writing items through `upsert_item` so it stays covered;
  pushes are bundled into one robofang message per run.
- HF fast path fires only for `guid_prefix == "watchlist"` and non-quanter authors
  (`HF_QUANTER_AUTHORS`); keep quant/re-upload accounts in that list.

## Webapp E2E (2026-12-07)

- `webapp/e2e-start-all.ps1` force-kills whatever listens on 10946/10947, including the live NSSM service. On Goliath run `Stop-Service aiwatcher-mcp` first and `Start-Service aiwatcher-mcp` after, or let CI run it.
- Select UI in specs by `data-testid`, not visible text: text changes with state.
  The pipeline card lives on `/status` (not the Dashboard) and exposes
  `data-testid="pipeline-health-card"` plus `data-state`
  (`loading|offline|ok|degraded`); wait for `ok|degraded`.
- Fleet-standard controls (e.g. `chat-export`) must always be rendered; disable
  them when unusable instead of hiding them.
