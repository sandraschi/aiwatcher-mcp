# CONFIGURATION — aiwatcher-mcp

All settings live in `src/aiwatcher_mcp/config.py` (`Settings`, pydantic-settings,
`.env` file). Never scatter `os.getenv()` — add a `Field` with alias instead.
`.env.example` (201 lines) is the full template; copy to `.env` and fill secrets.
Never commit `.env`.

## Server

| Var | Default | Purpose |
|-----|---------|---------|
| `BACKEND_PORT` | 10946 | Starlette + FastMCP HTTP (`/mcp`), registry-pinned |
| `FRONTEND_PORT` | 10947 | Vite dev / preview, adjacent to backend |
| `LOG_LEVEL` | INFO | Python logging level |
| `AIWATCHER_API_KEY` | (empty = disabled) | REST auth: `X-AIWatcher-Key` or `Authorization: Bearer` on `/api/*` (`/health`, `/mcp` stay public) |
| `DB_PATH` | data/aiwatcher.db | SQLite (WAL). Stdio clients proxy the HTTP daemon — see AGENTS.md "HTTP Daemon + Stdio Proxy" |
| `AIWATCHER_API_URL` | http://127.0.0.1:{BACKEND_PORT}/mcp | Override for the stdio→daemon probe |
| `MCP_BRIDGE_URLS` | (empty) | Comma-separated extra MCP providers to bridge |
| `AIWATCHER_E2E` | false | E2E mode: skip live polling + model validation |

## Pipeline

| Var | Default | Purpose |
|-----|---------|---------|
| `FEED_POLL_INTERVAL_MINUTES` | 30 | RSS/Atom poll cadence (scheduler) |
| `MAX_ITEMS_PER_FEED` | 50 | Cap per poll per feed |
| `DIGEST_CACHE_TTL_MINUTES` | 60 | Reuse last digest body window (0 = always regenerate) |
| `ITEM_RETENTION_DAYS` | 90 | `expire_old_items` retention |
| `PORTFOLIO_WATCH_TERMS` / `PORTFOLIO_WATCH_URGENCY_BOOST` | (see .env.example) / 1.0 | Keyword urgency boost during distillation |
| `ALERT_THRESHOLD` | 8.5 | Urgency ≥ threshold fires robofang + TTS |
| `ALERT_MAX_AGE_HOURS` | 48 | Only items fetched within this window can trigger the daily alert |

## HF drop fast path

| Var | Default | Purpose |
|-----|---------|---------|
| `HF_DROP_ALERTS_ENABLED` | true | Push new watchlist base models to robofang without waiting for distillation |
| `HF_DROP_ALERT_URGENCY` | 9.0 | Urgency sent with `HF_MODEL_DROP` (robofang notifies at >= 8.0) |
| `HF_DROP_ALERT_MAX_AGE_HOURS` | 24 | Older models never fast-path (e.g. a newly added author's back catalogue) |
| `HF_QUANTER_AUTHORS` | unsloth,bartowski,mradermacher,Jackrong,lmstudio-community,TheBloke | Re-quant accounts, never fast-pathed |
| `GPU_VRAM_GB` | 24 | VRAM used for the Q4/Q8/FP16 fit estimate in the alert |

## Silence detector

| Var | Default | Purpose |
|-----|---------|---------|
| `SILENCE_ALERTS_ENABLED` | true | Liveness alerts + `silence_check` push job |
| `SILENCE_CHECK_INTERVAL_HOURS` | 6 | Push job cadence |
| `SILENCE_BASELINE_DAYS` | 28 | Window for each feed's normal item rate |
| `SILENCE_MIN_HOURS` | 72 | Floor before a busy feed counts as silent (arXiv weekend gap) |
| `SILENCE_GAP_FACTOR` | 4.0 | Silent when quiet longer than factor x mean gap |
| `SILENCE_MIN_BASELINE_ITEMS` | 5 | Below this, only the "nothing in the window" rule applies |
| `SILENCE_NEVER_PRODUCED_DAYS` | 3 | Grace period for new feeds with zero items |
| `SILENCE_IGNORE_FEEDS` | (empty) | Comma-separated feed names that may legitimately stay empty |
| `SILENCE_ALERT_URGENCY` | 8.0 | Urgency of the bundled `SOURCE_SILENT` push |

## LLM (local-first)

| Var | Default | Purpose |
|-----|---------|---------|
| `LLM_PROVIDER` | ollama | ollama \| lmstudio \| deepseek \| anthropic |
| `LLM_BASE_URL` | http://127.0.0.1:11434/v1 | Provider base URL |
| `DISTILLATION_MODEL` / `DISTILLATION_FLASH_MODEL` | muse-glimmer-131k:latest | Pro + flash models |
| `DISTILLATION_INTERVAL_HOURS` | 4 | Scoring cadence |
| `CLOUD_PROVIDERS_ALLOWED` | (empty = local-only) | `deepseek`, `deepseek,anthropic`, ... gates ALL cloud calls |
| `DEEPSEEK_API_KEY` / `ANTHROPIC_API_KEY` | (empty) | Cloud keys (only used when allow-listed) |

## Fleet integrations (all optional, fail-soft)

robofang :10871 (breaking alerts) · speech-mcp :10909 (TTS) · email-mcp :10813
(digest delivery) · calibre-mcp :10720 (archival) · arxiv-mcp :10770 (papers) ·
INTEL_REPORTS_HUB_URL (default :11027, iPad/Tailscale hub). See ARCHITECTURE.md.
