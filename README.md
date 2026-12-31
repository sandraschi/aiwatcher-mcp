# aiwatcher-mcp

<p align="center">
  <a href="https://github.com/casey/just"><img src="https://img.shields.io/badge/just-ready_to_go-7c5cfc?style=flat-square&logo=just&logoColor=white" alt="Just"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json" alt="Ruff"></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"></a>
  <a href="https://biomejs.dev"><img src="https://img.shields.io/badge/Linted_with-Biome-60a5fa?style=flat-square&logo=biome&logoColor=white" alt="Biome"></a>
  <a href="https://github.com/PrefectHQ/fastmcp"><img src="https://img.shields.io/badge/FastMCP-3.4-7c5cfc?style=flat-square" alt="FastMCP"></a>
</p>


> 📖 **[Installation Guide](INSTALL.md)** — quick start, manual setup, and troubleshooting

## Install

**Desktop app (Windows):** download `aiwatcher-mcp-0.1.7-setup.exe` from the [latest release](https://github.com/sandraschi/aiwatcher-mcp/releases/latest) and run it.
The installer is not signed, so Windows SmartScreen warns about it: choose **More info > Run anyway**. The app brings its
own backend (port 11340), so Python is not needed. Scoring and digests need a language model: Ollama or LM Studio on your
PC, or an API key for a cloud provider. The database of an installed 0.1.0 is taken over.

### Claude Desktop

One-liner — downloads and installs the latest `.mcpb` bundle + `install.ps1`
from the [latest release](https://github.com/sandraschi/aiwatcher-mcp/releases/latest):

```powershell
irm https://github.com/sandraschi/aiwatcher-mcp/releases/latest/download/install.ps1 | iex
```

Then quit Claude Desktop from the tray and relaunch. Manual alternative:
download `aiwatcher-mcp.mcpb` from the release and double-click it
(Desktop → Settings → Extensions → Install). Other MCP clients (Cursor,
Claude Code, opencode): run from a checkout — `uv run python -m aiwatcher_mcp.server`
(stdio; proxies the `:10946` HTTP daemon when it is up).

**AI news ingestion, distillation, and alert system — your self-hosted AI newsroom.**

The `aiwatcher-mcp` is a FastMCP 3.4-compliant fleet server that acts as a central intelligence node. It polls AI news sources (RSS/Atom, HN front page, Gmail, ArXiv, Hugging Face, Wikipedia, Readly magazines), scores every item with an LLM using a customized "Sandra" persona (local Ollama by default, cloud gated), generates HTML digests for daily consumption, and fires cross-fleet alerts for breaking events. Use it from Claude Desktop / Cursor as an MCP server, or from the built-in React dashboard.

## Preview

HN front-page discovery with GitHub star-velocity — the story that proved the
pipeline (keyword RSS missed it; the front-page gate caught it at 800 pts,
12k stars, 1222/day):

![HN Front Page - Strata story with star-velocity badge](./docs/screenshots/hn-strata-hero.png)

Full page (`/hn` route — config strip, term watchlist, story cards):

![HN Front Page - full view](./docs/screenshots/hn-frontpage-strata.png)

## Features

- **Multi-Source Ingestion**: RSS/Atom feeds, HN front page + term watchlist (Algolia, GitHub star-velocity enrichment), Gmail newsletters (Alpha Signal), ArXiv papers, Hugging Face model drops, Wikipedia, Readly magazines
- **Interest Bundles**: Per-topic distillation (e.g. "Sandra's AI Research", "Robotics", "Vienna") with custom system prompts
- **Claude Distillation**: Every item scored for Relevance (0-10) and Urgency (0-10) with multi-provider support (Anthropic, Ollama, LM Studio)
- **Feed Discovery**: LLM-elicited feed URLs are probed and verified before use; broken feeds auto-heal via fallback URL probing
- **Cross-Feed Dedup**: Title + summary fuzzy match (`difflib`, 85%, 48h)
- **Feed Quality Decay**: Flags low-signal feeds (30d avg urgency)
- **Silence Detector**: Flags sources that never produced an item or went quiet relative to their own baseline; shown on `/status`, pushed to robofang as one bundled message
- **HF Drop Fast Path**: New base models from lab watchlist authors are pushed to robofang immediately with parameter count, license and a Q4/Q8/FP16 VRAM fit estimate
- **Feed Auto-Retry**: Feeds auto-disabled after 5 consecutive failures are retried every 24h and re-enabled on success; feeds you disable yourself stay off
- **Fleet Event Journal**: `ingest_fleet_event` for PRs, missions, fleet activity
- **Tag Trends**: `get_tag_trends` / `GET /api/trends`
- **Portfolio Watch**: Keyword list boosts urgency during distillation
- **Digest Cache**: TTL avoids repeat LLM calls (`DIGEST_CACHE_TTL_MINUTES`)
- **Prometheus**: `GET /metrics` for fleet monitoring
- **Fritz Integration**: Office Day Prep pulls `get_top_items` from aiwatcher
- **Bundle Health**: Per-bundle metrics — items scored, avg urgency, top tags, feed contributions
- **OPML Import**: Import curated feeds from Feedly, Inoreader, etc.
- **Cross-Fleet Alerting**: `robofang` (Council bridge) + `speechops` (TTS wake-up) for items exceeding urgency threshold
- **Email & Calibre Archival**: Daily HTML digest via `email-mcp`, archived to Calibre via `calibre-mcp`
- **Current AI Stack Gap Map**: `currentai` portmanteau tool — fetch product openness/maturity data from currentai-org/os-ai-map, store versioned snapshots, diff changes, flag fleet-dependency concentration risk
- **Intel Reports Hub**: Daily digest HTML published to shared fleet hub (`INTEL_REPORTS_HUB_URL`, port **11027**) for iPad/Tailscale reading
- **Web App & Prefab UI**: Standalone React/Vite dashboard + FastMCP Prefab UI card

## Fleet Crossconnects (Companions)

`aiwatcher-mcp` works completely standalone. You can optionally connect it with companion servers in the `sandraschi` fleet to unlock extended features:

| Companion Server | Feature Unlocked | Status | Setup |
|---|---|---|---|
| [`email-mcp`](https://github.com/sandraschi/email-mcp) | digest-delivery, urgent-alerts | Optional | [Install Guide](https://github.com/sandraschi/email-mcp#quick-install) |
| [`speech-mcp`](https://github.com/sandraschi/speech-mcp) | voice-alerts, prosody-readout | Optional | [Install Guide](https://github.com/sandraschi/speech-mcp#quick-install) |
| [`calibre-mcp`](https://github.com/sandraschi/calibre-mcp) | digest-archival, longform-reading | Optional | [Install Guide](https://github.com/sandraschi/calibre-mcp#quick-install) |
| [`arxiv-mcp`](https://github.com/sandraschi/arxiv-mcp) | paper-ingestion-stream | Optional | [Install Guide](https://github.com/sandraschi/arxiv-mcp#quick-install) |

> **Self-Contained Companions**: Fleet companions operate independently. Installing companions does not trigger transitive dependency chains.

## Documentation

**Index:** [docs/DOCUMENTATION.md](docs/DOCUMENTATION.md) — start here (webapp pages, bundles, CI, staleness watchlist).

- [ARCHITECTURE.md](docs/ARCHITECTURE.md): Deep dive into system flows, pipelines, and the SQLite schema.
- [CONFIGURATION.md](docs/CONFIGURATION.md): Every env var (server, pipeline, LLM, fleet integrations).
- [DEVELOPMENT.md](docs/DEVELOPMENT.md): Setup, gates, layout, conventions.
- [TOOLS.md](docs/TOOLS.md): All 39 MCP tools + prompts + resources.
- [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md): Port zombies, CORS browser-path, DB locks, NSSM, pack.
- [ONBOARDING.md](docs/ONBOARDING.md): 5-minute start, first-run checklist, sanity check.
- [API.md](docs/API.md): MCP tools / prompts / resources + HTTP REST index (`/api/capabilities`, `/api/scheduler`).
- [IDE_HOST_SIGNAL_BUNDLE.md](docs/IDE_HOST_SIGNAL_BUNDLE.md): Fleet preset — Reddit/HN/forum host IDE buzz.
- [PRD.md](docs/PRD.md): Product requirements and roadmap.
- [ASSESSMENT.md](ASSESSMENT.md): Code assessment (refresh periodically)
- [TODO.md](TODO.md): Action items and progress tracking

## Webapp (operator UI)

| Route | Purpose |
|-------|---------|
| `/` | Dashboard — KPIs, manual Poll / Distill / Alerts |
| `/news` | News feed — latest distilled items |
| `/bundles` | Interest bundles + **health panel** + feed linking |
| `/feeds` | Source list and feed health |
| `/huggingface` | HF model drops, quant clusters, author watchlist |
| `/hn` | HN front-page stories, star-velocity badges, term watchlist |
| `/chat` | Chat with the local/cloud LLM lane |
| `/status` | **Scheduled runs** + fleet pipeline liveness |
| `/digest` | Digest preview + history |
| `/morning-news` | Morning news page (stable URL) |
| `/tools` | MCP tool explorer |
| `/settings` | Settings incl. per-source config |
| `/tests` | Test panel |
| `/logs` | Backend log ring buffer |

## Interest bundles

Fleet-maintained presets live in `src/aiwatcher_mcp/bundle_presets.py` (applied on startup). Key bundle:

- **IDE Host Signal** — Cursor/Zed/Windsurf MCP host UX, `changelog-gap` tagging ([runbook](https://github.com/sandraschi/mcp-central-docs/blob/main/patterns/AIWATCHER_IDE_HOST_SIGNAL.md))

Create ad-hoc bundles via webapp wizard or MCP `create_bundle_from_topic`; use **presets** for critical fleet watches.

## Quick Start

1. Install the desktop app as described in [Install](#install) and start **AIWatcher MCP**.
2. Open **Settings** and choose the language model provider.
3. Press **Poll** on the Dashboard, or wait for the next scheduled poll (every 30 minutes).

### Manual Setup

To run from a checkout instead, see [Run from source](docs/DEVELOPMENT.md#run-from-source).

### Startup Options (`start.ps1`)

- **`-Headless`** — re-launch in a hidden window (see script header).
- **`-BackendOnly`** — Python API only (no Vite); skips frontend `npm install`.
- **`-NoBrowser`** — do not open the browser when the frontend is ready.
- **`SKIP_SYNC=1`** - skip the dependency install (useful when another process holds the venv).

`start.ps1` uses **`uv`** for Python deps and resolves **`npm.cmd`** next to **`node.exe`** so installs work with nvm/scoop-style shims.

## Fleet Configuration (Claude Desktop)

```json
{
  "mcpServers": {
    "aiwatcher-mcp": {
      "command": "uv",
      "args": ["run", "python", "-m", "aiwatcher_mcp.server"],
      "cwd": "C:\\path\\to\\aiwatcher-mcp"
    }
  }
}
```

## Key Environment Variables (`.env`)

| Variable | Default | Notes |
|---|---|---|
| ANTHROPIC_API_KEY | - | Optional cloud scoring (gated by CLOUD_PROVIDERS_ALLOWED) |
| LLM_PROVIDER | ollama | ollama, lmstudio, anthropic, or deepseek (cloud gated by CLOUD_PROVIDERS_ALLOWED) |
| LLM_BASE_URL | http://127.0.0.1:11434/v1 | Ollama OpenAI-compat; native /api/chat + think:false used for ollama (thinking models) |
| DISTILLATION_MODEL | deepseek-v4-flash | Pro-pass scorer (code default; live runs may override via .env) |
| DISTILLATION_FLASH_MODEL | gemma-3-1b-it | Flash-pass scorer, used only when DISTILLATION_FLASH_ENABLED=true (default false) |
| DISTILLATION_INTERVAL_HOURS | 6 | Hours between distill jobs |
| ALERT_THRESHOLD | 8.5 | Urgency score threshold for TTS wake-up |
| ALERT_HOUR_UTC | 4 | Time (UTC) to trigger the morning alert |
| ALERT_MAX_AGE_HOURS | 48 | Only items fetched this recently can trigger the morning alert |
| HF_DROP_ALERTS_ENABLED | true | Push new lab base models to robofang immediately (params, license, VRAM fit) |
| HF_QUANTER_AUTHORS | unsloth,bartowski,... | Watchlist authors that re-quantize; never fast-pathed |
| SILENCE_ALERTS_ENABLED | true | Flag sources that stopped producing; `/status` + bundled robofang push |
| SILENCE_IGNORE_FEEDS | (empty) | Feed names exempt from silence alerts |
| ROBOFANG_ENABLED | true | Push breaking alerts to robofang |
| EMAIL_ENABLED | false | Send digest to recipients via email-mcp |
| EMAIL_RECIPIENTS | (empty) | Comma-separated digest recipients; empty sends no email |
| EMAIL_MCP_URL | http://127.0.0.1:10813 | email-mcp backend REST (/api/send, Basic auth EMAIL_MCP_USER/EMAIL_MCP_PASSWORD) |
| DISCORD_MCP_URL / DISCORD_DIGEST_CHANNEL_ID | - | Opt-in: post digest summary to a Discord channel via discord-mcp REST |
| INTEL_REPORTS_HUB_URL / _USER / _PASS | http://127.0.0.1:11027 / fleet / intel | Publish digest to Intel Reports Hub (Basic auth) |
| CALIBRE_ENABLED | false | Archive digests to calibre-mcp |
| GMAIL_ENABLED | false | Import links from newsletters (ALPHASIGNAL_SENDER) through email-mcp; uses the EMAIL_MCP_* settings and never marks mail as read |
| NEWSLETTER_MAIL_SERVICE | gmail | Name of the mail service in email-mcp that receives the newsletters |
| ARXIV_ENABLED | false | Ingest latest papers (ARXIV_MCP_URL default **10770**) |
| READLY_ENABLED | false | Readly (blocked on upstream MCP tool) |
| AIWATCHER_API_KEY | - | Optional REST auth on /api/* (exempt: health, /mcp). When set, mirror on ARXIV_MCP_AIWATCHER_API_KEY and VLA_AIWATCHER_API_KEY |
| VLA_MCP_ENABLED | true | Probe vla-mcp pipeline liveness (VLA_MCP_URL default **11024**) |
| DIGEST_CACHE_TTL_MINUTES | 60 | Reuse recent digest without LLM |
| just seed-feeds | - | Baseline RSS if feeds table empty |
## Fleet Integrations & Ports

| Service | Port | Description |
|---|---|---|
| **aiwatcher Backend** | `10946` | Starlette REST + MCP HTTP at **`/mcp`** (`python -m aiwatcher_mcp.api`) |
| **aiwatcher Frontend** | `10947` | Vite/React Web App |
| **robofang** | `10871` | Breaking event POSTs to Council bridge |
| **speechops** | `10895` | TTS wake-up HTTP API |
| **email-mcp** | `10813` | Digest delivery mechanism (`/api/send`, Basic auth) |
| **calibre-mcp** | `10720` | Digest archival to eBook library |
| **arxiv-mcp** | `10770` | ArXiv paper ingestion + code-hunt fleet push |
| **vla-mcp** | `11024` | VLA robotics pipeline fleet push + liveness probe |
| **fleet-agent-mcp** | `10996` | Fritz — calls aiwatcher in Day Prep |
| **readly-mcp** | `10863` | Magazine article ingestion (optional) |

## Testing

```powershell
just test          # pytest (unit/integration)
just install       # deps + pre-commit hooks (run once per clone)
# NOTE: just e2e kills listeners on 10946/10947 (incl. the live service)
just e2e           # Playwright — starts backend :10946 + Vite :10947, runs webapp/e2e
```

Test layout: `tests/conftest.py` (session temp SQLite), `tests/test_bundle_presets.py` (fleet presets), `tests/test_api.py` (REST). Mark slow tests with `@pytest.mark.slow` (excluded from CI).

First-time e2e setup: see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#first-time-e2e-setup).

Fleet-wide UI audit (optional, `mcp-central-docs` script): `just e2e-fleet-audit`.

## MCP Tools

Authoritative tool names and counts come from the running server (**`GET /api/capabilities`** → `tool_surface.atomic_tools`). Typical built-ins include:

| Tool | Category |
|------|----------|
| `poll_feeds` | Ingestion |
| `distill_pending` | Distillation |
| `check_alerts` | Alerting |
| `generate_digest` / `send_digest_now` | Delivery |
| `get_top_items` / `search_items` | Discovery |
| `get_feeds_list` / `add_feed` / `get_feed_health` | Feeds |
| `get_bundles_list` / `create_bundle_from_topic` / `link_feed_to_bundle` | Bundles |
| `list_fleet_bundles` / `update_fleet_bundle` | Fleet bundles |
| `get_bundle_health` / `find_feeds_for_topic` | Bundles + discovery |
| `import_opml` | Import |
| `ingest_fleet_event` / `get_tag_trends` | Fleet journal + trends |
| `poll_huggingface` / `hf_watchlist` | HF drops + author watchlist |
| `poll_hn` / `hn_watchlist` | HN front page + term watchlist |
| `poll_readly` / `readly_watchlist` | Readly magazines + watchlist |
| `currentai` | Stack openness gap map (refresh/diff/query) |
| `get_digest_history` / `expire_old_items` | Maintenance |
| `scrubber_reload` | Spam / scrubber |
| `show_dashboard_card` | Prefab UI (when enabled) |

Extra tools may appear when **`MCP_BRIDGE_URLS`** is set (proxied remote tools).

---

*Fleet server - Sandra Schipal · **aiwatcher-mcp** `0.1.7` (see `pyproject.toml` / `_version.py`)*
