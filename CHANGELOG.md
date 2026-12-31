
# Changelog

All notable changes to aiwatcher-mcp are documented here.

## [Unreleased]

### Added
- Items have a `truncated` flag when the feed supplied only a headline, a blurb or a cut-off text (RSS/Atom feeds and
  Hacker News link stories). The model is told to use only what the text states, and summaries and digests mark these
  items with `[teaser only]`. MCP item lists and the REST API return the flag. Items stored before this change are not
  flagged.

### Fixed
- When a feed's summary is a teaser but the feed also carries the full article (MIT Technology Review), scoring and
  digests now use the full article.
- One long item could fill the digest prompt, so the model did not see the others. Each item now gets at most
  500 characters.
- Bundle views (webapp, REST, `get_top_items` with a bundle, briefings) showed no score and no summary, although both were
  stored.
- Digests, morning news, the news lists, search and the MCP item lists ignored the scores the model had computed, so
  digests were built from unscored raw feed text. They now use them. An item scored by several bundles shows the
  score and summary of the enabled bundle with the highest urgency; a score set by the sender (fleet events, inbox)
  competes on equal terms and wins ties.
- The critical-items count and the feed quality flags include bundle scores. Retention now keeps items that a bundle
  scored 8.5 or higher, as documented.
- The `breaking_news_brief` prompt failed when an item had no score.
- The newsletter import failed on every poll with `UNIQUE constraint failed: feeds.url`, because it looked for its feed
  under another name than the one the database setup creates. With several senders, all newsletters went to the first
  one's feed. A failed poll is now recorded on the sender's feed and does not stop the other senders.

- The newsletter import called `/api/v1/messages`, which email-mcp does not have. It now reads the inbox through
  email-mcp's `/api/inbox` with the `EMAIL_MCP_URL`, `EMAIL_MCP_USER` and `EMAIL_MCP_PASSWORD` settings. The new setting
  `NEWSLETTER_MAIL_SERVICE` (default `gmail`) names the mail service; `GMAIL_MCP_URL` is no longer used. The import no
  longer marks mail as read. It needs the email-mcp version that reads mail without marking it as read.

The morning alert job still looks only at scores set by the sender, so this change sends no alerts for older items.

## [0.1.7] - 2026-12-26

This release also contains the changes in the sections 2026-07-29 to 2026-12-07 below. The June sections named
0.1.7 and 0.1.8 were already part of the v0.1.6 release.

### Added
- `GET /api/v1/request-log`: method, path and status of recent requests, used by the installer test.

### Fixed
- The Chat page showed LM Studio as reachable before it had checked.
- A PC without a local language model no longer gets a series of errors in the log at every start, only warnings. A
  scheduled digest or distillation that is skipped because of it is still logged as an error.
- Removed the author's email address, email-mcp login and Discord channel as built-in defaults. Set `EMAIL_RECIPIENTS`,
  `EMAIL_MCP_USER`, `EMAIL_MCP_PASSWORD` and `SURGE_DISCORD_CHANNEL_ID` in `.env` if you use them.
- The desktop app did not start on a PC without the Microsoft Visual C++ runtime. The runtime is now built in.
- The database and settings of the desktop app are now in
  `%LOCALAPPDATA%\com.sandraschi.aiwatcher-mcp`, and the database of an installed 0.1.0 is copied there on the
  first start.
- The desktop app uses its own port 11340 instead of 10946. It used to show the data of a development server or service
  on that port.
- In the desktop app the model lists in Chat and Settings, the preview on the Tools page and the HTML digest link did
  not reach the backend.
- The packaged backend can run over stdio, and it has the help texts and the Prefab card files.
- The server answers right after the start. It used to wait for the language model check, which can include a model
  download of up to five minutes.
- Claude Desktop no longer insists on an Anthropic API key when you install the bundle; it is only needed for Claude.
- Speech and model download helpers no longer open a console window.

### Fixed on 2026-12-25
- Closing the desktop app left its backend server running, and the next start used that old server, also after
  an update (fleet BUG-136). The app now stops the whole backend on exit, and at startup removes a server that an
  earlier run left behind. Dev servers and services on the port are not touched.
- **Service hung on every feed poll (BUG-132)**: the cross-feed duplicate check ran
  `difflib.SequenceMatcher` on the event loop, comparing each feed entry with the full
  summary of every item from the last 48 hours. With summaries up to 148,000 characters
  the loop froze for seconds at a time, `/api/health` timed out, and the watchdog
  restarted the service before a poll could finish. Entries that are already stored are
  now skipped before the comparison, pairs that cannot reach the threshold are ruled out
  with two cheap upper bounds, and the rest runs in a worker thread. Which items count as
  duplicates is unchanged. Feed requests also share one TLS context, because building one
  per feed blocked the loop for about 0.4 s each.

## [0.1.7] - 2026-12-07 (silence detector, HF drop fast path, robofang fix)

### Added
- **Silence detector** (`silence.py`): per-feed output check. `SOURCE_NEVER_PRODUCED`
  for feeds with zero items after `SILENCE_NEVER_PRODUCED_DAYS`; `SOURCE_SILENT` when
  a feed with history has nothing in the baseline window, or when a busy feed is
  overdue by `max(SILENCE_MIN_HOURS, SILENCE_GAP_FACTOR * mean gap)`. Alerts appear in
  `/api/pipeline/liveness` and on the `/status` card; the `silence_check` job (every
  `SILENCE_CHECK_INTERVAL_HOURS`) pushes newly silent sources to robofang as one
  bundled message, deduped until a source recovers. User-disabled feeds are skipped;
  `SILENCE_IGNORE_FEEDS` exempts feeds that may legitimately stay empty.
- **HF drop fast path**: a new watchlist cluster whose primary is a base model (or a
  same-author variant) from a non-quanter author, created within
  `HF_DROP_ALERT_MAX_AGE_HOURS`, is pushed to robofang right away as `HF_MODEL_DROP`
  with parameter count, license, task and a Q4/Q8/FP16 fit estimate for
  `GPU_VRAM_GB`, then marked sent so the distillation alert does not repeat it.

### Fixed
- **Robofang alerts never delivered**: robofang's `FleetEvent` rejects null strings;
  inbox and fleet-event items have `url=None`, so every alert returned 422.
  `build_robofang_payload()` now coerces strings, clamps urgency to 0..10 and keeps
  only scalar tags.
- **Stale alert flood**: `get_alert_candidates` only returns items fetched within
  `ALERT_MAX_AGE_HOURS` (48h), so repairing delivery does not page months-old test
  items at the next 04:55Z run.


### Fixed
- **Auto-disabled feeds stayed off forever**: a transient local `Errno 2` on
  2026-08-03 auto-disabled ~20 RSS feeds in one minute and nothing ever retried
  them, so ingestion ran on HN + arXiv alone for four months. New
  `feeds.auto_disabled_at` (set only by the failure threshold; migration backfills
  existing failure-disabled feeds). `poll_all_feeds` retries those feeds once per
  `FEED_AUTO_RETRY_HOURS` (24h); `record_feed_success` re-enables them. Feeds a
  user disabled (`auto_disabled_at` NULL) are never touched.
- **HF watchlist lost on restart**: `hf_watchlist` tool and
  `/api/huggingface/watchlist` only changed an in-memory list. Both now call
  `persist_hf_watchlist()`, which writes `HF_WATCHLIST` to `.env`.
  `poll_huggingface` warns when the watchlist is empty.
- **HF weight gate rejected every model**: `/api/models?full=true` returns
  siblings without sizes and no cardData, so the author watchlist, discovery and
  new-model polls never ingested anything. Requests now use `expand[]`
  (siblings, cardData, safetensors, gguf, ...); safetensors/gguf parameter
  metadata or a weight file of unknown size counts as real weights.
- **HF list-valued `base_model`** crashed the watchlist batch
  (`unhashable type: 'list'`); normalized by `_base_model()`.
- **HF discovery** sorted by all-time likes and then kept only models under
  `HF_DISCOVERY_MAX_AGE_DAYS`, so it never found candidates. Sorts by
  `trendingScore` now.
- **HF daily papers** read a flat `paper_id` that does not exist (the API nests
  it under `paper`), so every paper shared one empty URL/guid and only one was
  ever stored. Reads the nested object, flat keys kept as fallback.
- **Scrubber regex precedence**: `\bViagra|Cialis|cialis\b` matched `cialis`
  inside `specialist` and blocked a real arXiv paper every poll; same bug in the
  IRS pattern. Both alternations are grouped now.
- **Webapp e2e drift (CI red since at least 2026-12-05)**: `pipeline-health.spec`
  looked for the pipeline card on the Dashboard, but it moved to `/status` in
  23c021a. Tests now open `/status` and wait on
  `data-testid="pipeline-health-card"` with `data-state` `ok|degraded`; the card
  sets `data-state` on all four branches (`loading`, `offline`, `ok`,
  `degraded`). The fleet-standard audit expected `chat-export` on an empty chat,
  but the button only rendered once messages existed; it is now always rendered
  and disabled (tooltip "Nothing to export yet") while the chat is empty.


## [0.1.7] - 2026-10-07

### Fixed (assfix pass, SOTA audit 2026-10-07)
- **Packed-bundle manifest was uninstallable** (`mcpb/manifest.json`): replaced
  `${PWD}` (never expanded by Claude Desktop) with `${__dirname}`, and pointed the
  Desktop entry at the stdio server (`python -m aiwatcher_mcp.server`) instead of the
  uvicorn HTTP sidecar (`run_server.py`). Added `user_config` block.
- **Webapp browser-path**: `api.ts` now uses same-origin relative `/api` (vite proxy)
  everywhere except inside the Tauri WebView (absolute URL behind `__TAURI__` gate);
  Apps manifest fetch routed through `apiFetch`. Non-localhost tabs (LAN/Tailscale)
  were dead on CORS before.
- **Stale registry lists**: `glama.json`, root `manifest.json` now list all 39 tools
  (were 24/29; missing hn/hf/readly/inbox/help/web_search); `mcpb/manifest.json`
  gained `poll_hn` + `hn_watchlist`.
- **Skill stale ports**: `aiwatcher-expert` SKILL.md now points at speech-mcp :10909
  and email-mcp :10813 (was phantom speechops :10895 / :10812).
- **Config centralization**: `MCP_BRIDGE_URLS`, `AIWATCHER_API_URL`, `AIWATCHER_E2E`
  moved into `Settings` (repo rule: never `os.getenv()` outside `config.py`).

### Added
- Fleet-standard docs: `docs/CONFIGURATION.md`, `DEVELOPMENT.md`, `TOOLS.md`,
  `TROUBLESHOOTING.md`, `ONBOARDING.md`.
- Session-context injection: `.claude-plugin/` (Claude Code), `## Session Context`
  in `.cursorrules`, `.windsurfrules`, `.github/copilot-instructions.md`,
  `.agents/skills/` (Antigravity).
- `just serve` + `just gates-green` recipes; `just pack` now runs the fleet
  `scripts/mcpb-pack.ps1` shim (canonical pipeline, stable `.mcpb` + `install.ps1`).
- Coverage gate: pytest-cov, `--cov-fail-under=50` (measured 51%); ruff T20
  print-ban enforced (`per-file-ignores` for tests/scripts).

### Deferred (open, scored)
- 37-tool docstring rewrite (`## Return Format`/`## Examples`, no `Args:` blocks),
  Inbox + Skills webapp pages, font/contrast sweep, `GET /api/llm/onboarding`,
  NSIS `mcp-clients.nsh` registration page, bun migration. See
  `docs/assess-reports/2026-10-07.md`.

## [0.1.7] - 2026-08-24

### Added
- **Obscura Stealth Rendering Fallback**: `_fetch_feed_content()` now catches HTTP 403, 429, and 503 status blocks during RSS/Atom feed polling and automatically retries using Obscura's Chrome 145 TLS stealth engine (`_fetch_with_obscura`).

## [0.1.7] - 2026-08-15

### Fixed
- **Daily digest email delivery** - digest was generated daily but never delivered (`sent_at` null on every row):
  - `email_delivery.py` posted to the wrong path (`/api/v1/send`; endpoint is `/api/send`) with wrong body keys (`html_body`/`text_body`; endpoint expects `body`/`html`) - both fixed, plus HTTP Basic auth against email-mcp (`EMAIL_MCP_USER` / `EMAIL_MCP_PASSWORD`, defaults `sandra`/`vienna2026`).
  - `EMAIL_MCP_URL` now points at the backend (`127.0.0.1:10813`), not the Vite frontend port.
- **Intel Reports Hub publish 401** - `intel_hub_client.py` sent no auth; hub requires Basic (`INTEL_REPORTS_HUB_USER` / `INTEL_REPORTS_HUB_PASS`, defaults `fleet`/`intel`). Hub now receives the daily digest.
- **Ollama native LLM branch** - `_get_llm_response` for `ollama` now uses the native `/api/chat` with `think: false` (thinking models routed all output to `message.thinking`, leaving `content` empty and killing generation). Also fixed missing return in the branch (returned `None` -> fallback digest) and added empty-response retries.
- **Digest `item_count`** - cached digests lost `item_count`; fresh digests never set it. Both paths now record the real count.

### Added
- **Discord digest posting** - digest summary posted to a configured channel via discord-mcp REST (`DISCORD_MCP_URL` + `DISCORD_DIGEST_CHANNEL_ID`, opt-in).
- `EMAIL_MCP_USER` / `EMAIL_MCP_PASSWORD`, `INTEL_REPORTS_HUB_URL` / `INTEL_REPORTS_HUB_USER` / `INTEL_REPORTS_HUB_PASS` config fields.

### Changed
- **Local LLM stack**: llama.cpp lane (`:11435` -> `:11439`) retired; Ollama (`11434`) is the single engine. `LLM_PROVIDER=ollama`, `LLM_BASE_URL=http://127.0.0.1:11434/v1`, `DISTILLATION_MODEL=muse-glimmer-131k:latest` (multimodal 30B, vision projector, 131K ctx).
- `DISTILLATION_INTERVAL_HOURS` default 2 -> 4 (muse 30B flash pass is heavier).
- Default recipients set to two personal addresses (removed again in the 0.1.7 release of 2026-12-26).
- Ollama model store migrated to `N:\AI\ollama\models` (`OLLAMA_MODELS`).

## [0.1.7] - 2026-07-29

### Added
- `web_search` tool — search web via OpenSERP for live context during distillation
- `OPENSERP_URL` config (default `http://127.0.0.1:7000`)

## [0.1.6] - 2026-07-05

### Added
- **Current AI Stack Gap Map integration** — `currentai` portmanteau tool
  - `src/aiwatcher_mcp/currentai/` module: fetcher, store, differ, watchlist
  - `currentai(operation="refresh")` — fetch upstream YAML, store versioned snapshots
  - `currentai(operation="diff")` — compare snapshots, detect added/removed/reclassified/changed
  - `currentai(operation="query")` — lookup products by name or stack layer
  - `currentai(operation="gap_report")` — per-layer openness class breakdown
  - `currentai(operation="check_dependency")` — fleet watchlist concentration risk
  - Watchlist: `data/currentai/watchlist.json` with 11 fleet-critical entries
  - Snapshot storage: `data/currentai/snapshots/{date}_{commit}.json` + `latest.json`
  - Reconnaissance doc: `docs/CURRENTAI_RECON.md`
  - Tests: 17 unit tests covering differ, store, watchlist, gap report
### Added (pre-existing)
- Tauri 2.0 native wrapper with `bundle.resources` + `std::process::Command`
- PyInstaller frozen backend embedded in NSIS installer
- CUA-NSIS smoke test (`scripts/cua-smoke.py`, `scripts/cua-nsis-config.json`)
- `just cua-nsis-test` recipe
- Tauri CORS: `tauri://localhost` origins for WebView API access
- `GET /api/v1/diagnostics` endpoint for CUA verification
# Changelog

All notable changes to **aiwatcher-mcp** are documented here.

## [0.1.8] — 2026-06-07

### Added
- **Intel Reports Hub client** — `intel_hub_client.py` publishes daily digest HTML to fleet hub (`:11027`)
- **`scripts/ensure-intel-hub.ps1`** — start hub if down before digest send
- **Digest → hub** — scheduler `daily_digest` and `POST /api/digest/send` include `intel_hub` publish result

### Integration
- [fleet-agent-mcp](https://github.com/sandraschi/fleet-agent-mcp) — Fritz auto-ingests Pulse/Day Prep via `POST /api/fleet/ingest`
- MCD: [patterns/intel-reports-hub](https://github.com/sandraschi/mcp-central-docs/blob/main/patterns/intel-reports-hub.md)

### Documentation
- README, API.md, PRD, help_content, HelpPage — Intel Hub publish path documented

---

## [0.1.7] — 2026-06-05

### Added
- **Pipeline liveness** (`pipeline_liveness.py`, `GET /api/pipeline/liveness`) — detects stale arXiv pull loops, wrong `ARXIV_MCP_URL` port (**10719** vs fleet **10770**), and upstream arxiv-mcp health.
- **Webapp `PipelineHealthCard`** — dashboard surface for pipeline probes (arxiv / fleet ingest).
- **`docs/FLEET_PIPELINE.md`** — producer contract for `POST /api/fleet/ingest`, API-key matrix, interest bundles, readly poll path.

### Fleet integration (P5 / P2 gap closure)
- **WF-001 `morning_brief`** — `fleet-agent-mcp` workflow step calls `get_top_items` (glance → aiwatcher → vienna-life → memops).
- **`mcp-test-suite` golden tier** — `aiwatcher-mcp` in `core` smoke list (health + registry trust layer).
- **`fleet-registry.json`** — active entry on **10946** / **10947** after 2026-06-05 merge (143-ship catalog).
- **Readly longform routing** — Fritz `intel_briefing` uses relevance threshold for `feed_type=readly` items (pairs with readly-mcp + arxiv code-hunt media lane).

### Documentation
- Cross-links to `mcp-central-docs/operations/planning/` (fleet gap roadmap, FLEET_NAMING ViLife vs vla-robotics).

---

## [0.1.6] — 2026-06-03

### Added
- **Fritz / fleet integration**: `aiwatcher` in `fleet-agent-mcp` `FLEET_SERVERS`; Office Day Prep calls `get_top_items` and creates pulse tasks for urgency ≥ 8.0.
- **Federation hub**: `aiwatcher-mcp` entry in `mcp-federation-hub/federation-config.json` (ports **10946** / **10947**).
- **Baseline feeds**: `scripts/seed_feeds.py` + `just seed-feeds`.
- **Digest cache**: `DIGEST_CACHE_TTL_MINUTES` skips repeat LLM digest generation when a recent digest exists.
- **SQLite pooling**: shared `aiosqlite` connection with `close_db_pool()` for tests.
- **Scheduler**: daily `sync_interests` job (02:00 UTC, `INTERESTS_JSON_PATH`).
- **Prometheus**: `GET /metrics` text exposition (`aiwatcher_*` gauges).
- **Feed quality decay**: `quality_flag` on `/api/feeds/health` and `get_feed_health` (`healthy` / `low_signal` / `insufficient_data`).
- **Semantic-lite dedup**: cross-feed match uses title **and** title+summary (`difflib`, 85%, 48h).
- **Fleet events**: MCP `ingest_fleet_event` + `fleet://` feed for bidirectional fleet journal items.
- **Trends**: MCP `get_tag_trends` + `GET /api/trends`.
- **Portfolio watch**: `PORTFOLIO_WATCH_TERMS` boosts urgency on keyword hits during distillation.
- **Per-recipient digest tone**: `DIGEST_TONE_SANDRA` / `DIGEST_TONE_STEVE` in digest LLM prompt.
- **Tests**: arxiv, calibre, bundles, email, fleet, logging, digest cache, P4 feature tests (**100+** pytest targets).
- **Playwright e2e**: `webapp/playwright.config.ts`, `webapp/e2e/*.spec.ts`, `just e2e` (ports **10946**/**10947**); fleet audit moved to `just e2e-fleet-audit`.

### Changed
- **Health contract**: `/health` and `/api/health` include `items_total`, `items_last_24h`, `last_poll_at`, `scheduler_running`.
- **`/api/env`**: non-loopback access requires `AIWATCHER_API_KEY` (loopback still allowed without a key).
- **Calibre ingest**: `POST {CALIBRE_MCP_URL}/api/books/` with temp `.html` (matches calibre-mcp webapp).
- **`sent_calibre`**: set on digest items after successful Calibre ingest.
- **`start.ps1`**: fails if Vite is not healthy within 60s (no longer warn-only).
- **Default `ARXIV_MCP_URL`**: **10770** (arxiv-mcp backend).
- **Package version**: **0.1.6** (`pyproject.toml`, `_version.py`, `server_version`).

### Documentation
- **PRD**, **API.md**, **ARCHITECTURE.md**, **README.md**, **ASSESSMENT.md**, **TODO.md** aligned with shipped behavior and v0.3/v0.4 roadmap.

### Deferred (documented in PRD)
- **readly-mcp** article pipeline (blocked on upstream `list_current_issue_articles`).
- **Calibre RAG** over archived digests (v0.4).
- Full embedding-based semantic dedup (current: fuzzy title+summary).

---

## [0.1.5] — 2026-05-24

### Added
- **Optional REST auth**: set `AIWATCHER_API_KEY`; middleware accepts `X-AIWatcher-Key` or `Authorization: Bearer` on `/api/*` (`/health`, `/mcp` exempt).
- **`/api/items` pagination**: `offset`, `limit` (max 200), and `has_more` in the JSON response.
- **Shared OPML import**: `aiwatcher_mcp.opml.import_feeds_from_opml` used by MCP tool and REST.
- **`start.ps1`**: polls Vite on the frontend port before declaring the stack ready.

### Changed
- **MCP HTTP lifespan** nested under Starlette again; **`init_db()`** is idempotent to avoid WAL double-init hangs.
- **CI**: `pytest -m "not slow"`; **`test_backend_only_startup`** marked `@pytest.mark.slow` and Windows-only.

### Fixed
- **`api_auth`**: compare provided key to settings value (not a missing `self.api_key`).
- **`server.import_opml`**: delegates to shared OPML helper; scrubber docstring no longer hardcodes a machine path.

---

## [0.1.4] — 2026-05-24

### Security
- **`GET /api/env`**: responses are passed through **`redact_env_dict()`** so typical secret env names and `sk-` / `Bearer ` values are returned as **`***REDACTED***`**, not cleartext.

### Changed
- **`/api/capabilities`**: `tool_surface` is built from **`await mcp.list_tools()`** so tool names and counts stay accurate as the server grows (including optional bridge tools when configured).
- **`/api/health`**: **`version`** comes from **`cfg.server_version`** instead of a hard-coded string.
- **`Settings.speechops_backend_url`**: default now **`http://localhost:10895`** (speechops), not this service’s own backend port.
- **`justfile`**: **`REPO := justfile_directory()`**, **`UV := env_var_or_default("UV_EXE", "uv")`**, sibling path for the Playwright audit script; **`poll` / `distill` / `alerts` / `scrubber-reload` / `stats`** use **`Invoke-RestMethod`** with correct HTTP methods and routes (PowerShell shell).

### Documentation
- **`README.md`**, **`INSTALL.md`**, **`ASSESSMENT.md`**, **`examples/README.md`**, **`manifest.json`**, **`glama.json`**: refreshed for current commands, ports, and tool surface.

### Fixed
- **`tests/test_startup.py`**: use **`Process.net_connections()`** instead of deprecated **`connections()`** (removes thousands of `DeprecationWarning`s on Windows).

---

## [0.1.3] — 2026-04-27

### Added
- **Interest Bundles**:
    - Custom AI "Personas" that filter global news feeds through specific niche lenses (e.g. "Dogs", "Yachts", "Travel").
    - Bundle-specific scoring for Relevance and Urgency.
    - Dedicated "Bundles" page in the UI for managing personas and viewing filtered insights.
- **AI-Driven Source Elicitation**:
    - "Bundle Wizard" that takes a simple topic and generates a comprehensive Persona (System Prompt).
    - AI-suggested high-quality RSS/Atom feeds and blogs for new topics.
    - One-click adding and linking of suggested sources to the new bundle.
- **Bundle Feed Management**:
    - Ability to link/unlink global feeds to specific bundles.
    - Visual indicators for source connectivity.

## [0.1.2] — 2026-04-26

### Added
- **Industrialized `start.ps1`**:
    - `-Headless`: Re-launches the script in a hidden window using `Start-Process pwsh -WindowStyle Hidden`.
    - `-BackendOnly`: Starts the Python backend without the Vite frontend (essential for integration testing).
    - `-NoBrowser`: Prevents the script from automatically opening the browser.
- **`SKIP_SYNC` Environment Variable**: Support for bypassing `uv sync` to avoid file-lock errors during automated testing.
- **Integration Tests**: Added `tests/test_startup.py` to verify backend/frontend port availability and headless behavior.

## [0.1.1] — 2026-04-25

### Fixed

**Backend startup hang (health-check timeout race)**
- Root cause: `api.py` lifespan nested `async with http_app.router.lifespan_context(http_app)`,
  which ran FastMCP's `_mcp_db_lifespan` (calling `init_db()`), then the Starlette lifespan
  immediately called `init_db()` a second time. The competing aiosqlite WAL locks caused the
  lifespan to never yield — uvicorn bound the port (causing `test_port` to return reachable)
  but Starlette kept returning 503 on all routes. Health-check polled for 90 s then bailed.
- Fix: removed the nested FastMCP lifespan context from `api.py`. FastMCP manages its own
  internals; Starlette lifespan now owns DB init + scheduler start/stop only, once.

**Frontend never started**
- Root cause: `start.ps1` used `cmd.exe /c "$npmForCmd"` with a hand-rolled double-quote
  escape. `cmd.exe /c "path\npm.cmd" run dev` interprets the quoted first token as a window
  title and discards the remaining args — npm process exited immediately, port 10947 never
  opened, browser poller spun indefinitely.
- Fix: replaced with `Start-Process -FilePath $npmCmd -ArgumentList "run", "dev"`.

**Health-check timeout too tight**
- `Invoke-WebRequest -TimeoutSec 2` on a local uvicorn that takes ~2.4 s to respond caused
  every poll to throw a timeout exception. The loop ran all 90 iterations and reported
  "backend did not start" even though it had.
- Fix: bumped health-check timeout to 5 s.

**Startup error visibility**
- Backend errors were invisible (spawned in a detached window, no log).
- Fix: `start.ps1` now redirects backend stdout+stderr to `backend.log`; on health-check
  timeout it tails the last 30 lines before exiting.

---

## [0.1.0] — 2026-04-24 (initial)

- FastMCP 3.2 server: `poll_feeds`, `distill_pending`, `check_alerts`, `generate_digest`,
  `send_digest_now`, `get_top_items`, `get_feeds_list`, `add_feed`, `show_dashboard_card`
- Starlette REST backend on :10946, Vite/React frontend on :10947, MCP HTTP at /mcp
- APScheduler: poll every 30 min, distill every 6 h, alert check at 04:55 UTC, daily digest
- 10 default AI news feeds seeded on first run
- Fleet integrations: robofang (:10871), speechops (:10895), email-mcp (:10812),
  calibre-mcp (:10720), Gmail MCP
- `start.bat` / `start.ps1`: zero-dependency launcher (winget installs uv + Node if absent)
