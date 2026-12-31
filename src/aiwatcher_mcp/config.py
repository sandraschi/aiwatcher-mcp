"""
Settings - pydantic-settings with .env support.
All config lives here; never scatter os.getenv calls.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from aiwatcher_mcp.app_data import app_root

# Relative paths resolve against the repo root, never the CWD: Claude Desktop
# spawns stdio servers with cwd=C:\Windows\System32 (BUG-063).
# The installed app uses its folder in %LOCALAPPDATA% instead.
_REPO_ROOT = app_root()
# The .env both read here and written by the settings API routes. Module-level so
# get_settings() and tests see the same (patchable) location.
ENV_FILE = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Server identity ---
    server_name: str = "aiwatcher-mcp"
    server_version: str = "0.1.7"
    backend_port: int = Field(default=10946, alias="BACKEND_PORT")
    frontend_port: int = Field(default=10947, alias="FRONTEND_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    # When set, REST routes require X-AIWatcher-Key or Authorization: Bearer (health + /mcp exempt)
    api_key: str = Field(default="", alias="AIWATCHER_API_KEY")
    # Stdio bridge targets + HTTP probe override (never os.getenv outside this module)
    mcp_bridge_urls: str = Field(default="", alias="MCP_BRIDGE_URLS")
    api_url_override: str = Field(default="", alias="AIWATCHER_API_URL")
    # E2E/test mode: skip live RSS polling + model validation (never os.environ elsewhere)
    e2e_mode: bool = Field(default=False, alias="AIWATCHER_E2E")
    # Bundle/CI probe port: when set (pack launch check uses 39812), the HTTP
    # entry binds this instead of backend_port. None = backend_port (dev default).
    mcp_port: int | None = Field(default=None, alias="MCP_PORT")
    # Bind address for the HTTP entry. Loopback by default (fleet SEC-BIND-001);
    # set AIWATCHER_HOST=0.0.0.0 only for a deliberate LAN/container exposure.
    bind_host: str = Field(default="127.0.0.1", alias="AIWATCHER_HOST")

    # --- Database ---
    db_path: str = Field(default="data/aiwatcher.db", alias="DB_PATH")

    # --- Inbox (opencode-elicited news analysis) ---
    inbox_path: str = Field(default="data/inbox", alias="INBOX_PATH")
    intel_hub_url: str = Field(default="http://127.0.0.1:11027", alias="INTEL_HUB_URL")

    @field_validator("db_path", "inbox_path")
    @classmethod
    def _anchor_to_repo_root(cls, v: str) -> str:
        return v if Path(v).is_absolute() else str(_REPO_ROOT / v)

    # --- Feed polling ---
    feed_poll_interval_minutes: int = Field(default=30, alias="FEED_POLL_INTERVAL_MINUTES")
    max_items_per_feed: int = Field(default=50, alias="MAX_ITEMS_PER_FEED")

    # --- Web search (OpenSERP) ---
    openserp_url: str = Field(default="http://127.0.0.1:7000", alias="OPENSERP_URL")

    # --- LLM Provider (lmstudio | ollama | deepseek | anthropic) ---
    # Local-first: lmstudio and ollama are always allowed (no API key needed).
    # Cloud providers (deepseek, anthropic) require CLOUD_PROVIDERS_ALLOWED + API key.
    llm_provider: str = Field(default="lmstudio", alias="LLM_PROVIDER")
    llm_base_url: str = Field(default="", alias="LLM_BASE_URL")  # e.g. http://localhost:11434/v1

    # --- Cloud provider allow-matrix ---
    # Comma-separated list of cloud providers allowed for distillation.
    # Empty = local-only (ollama/lmstudio). Set to "deepseek" or "deepseek,anthropic"
    # to enable cloud API calls. This gates ALL cloud usage - if a provider isn't
    # listed here, its API key is ignored and calls fall back to local.
    cloud_providers_allowed: str = Field(default="", alias="CLOUD_PROVIDERS_ALLOWED")

    # --- DeepSeek (V4 Flash $0.14/M in, $0.28/M out - cheapest cloud option) ---
    deepseek_api_key: str = Field(default="", alias="DEEPSEEK_API_KEY")
    deepseek_base_url: str = Field(default="https://api.deepseek.com", alias="DEEPSEEK_BASE_URL")

    # --- Anthropic (Claude - expensive, quality-critical only) ---
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    distillation_model: str = Field(default="deepseek-flash", alias="DISTILLATION_MODEL")
    distillation_interval_hours: int = Field(default=6, alias="DISTILLATION_INTERVAL_HOURS")
    digest_cache_ttl_minutes: int = Field(default=60, alias="DIGEST_CACHE_TTL_MINUTES")
    feed_decay_days: int = Field(default=30, alias="FEED_DECAY_DAYS")
    feed_decay_min_items: int = Field(default=5, alias="FEED_DECAY_MIN_ITEMS")
    feed_decay_urgency_threshold: float = Field(default=2.0, alias="FEED_DECAY_URGENCY_THRESHOLD")
    portfolio_watch_terms: str = Field(
        default="fastmcp,anthropic,openai,cursor,mcp fleet,windsurf,zed,auto-review,mcp approval,memops,changelog",
        alias="PORTFOLIO_WATCH_TERMS",
    )
    portfolio_watch_urgency_boost: float = Field(default=1.0, alias="PORTFOLIO_WATCH_URGENCY_BOOST")
    digest_tone_sandra: str = Field(
        default="Technical depth: MCP fleet, tooling, Vienna ops.",
        alias="DIGEST_TONE_SANDRA",
    )
    digest_tone_steve: str = Field(
        default="Accessible summary for a retired bank IT reader.",
        alias="DIGEST_TONE_STEVE",
    )

    # --- LLM Watchdog & Fallback (auto-recovery when primary is down) ---
    llm_fallback_provider: str = Field(default="ollama", alias="LLM_FALLBACK_PROVIDER")
    llm_fallback_model: str = Field(
        default="pdurugyan/qwen3.5-9b-deepseek-v4-flash-Q4_K_M-v_2",
        alias="LLM_FALLBACK_MODEL",
    )
    llm_fallback_base_url: str = Field(
        default="http://localhost:11434/v1", alias="LLM_FALLBACK_BASE_URL"
    )
    llm_watchdog_enabled: bool = Field(default=True, alias="LLM_WATCHDOG_ENABLED")
    llm_recovery_attempts: int = Field(default=2, alias="LLM_RECOVERY_ATTEMPTS")
    llm_recovery_cooldown_seconds: int = Field(default=5, alias="LLM_RECOVERY_COOLDOWN_SECONDS")

    # --- Job-level hard ceilings (belt-and-suspenders on top of per-call retries/
    # timeouts in distillation.py). A 2026-09-07 incident: a stuck _job_distill run
    # held APScheduler's max_instances=1 lock for 28+ hours, silently skipping every
    # subsequent scheduled run, while itself looping against Ollama indefinitely.
    # Per-call timeouts (httpx timeout=300, max 4 retries, 1 fallback level) bound
    # each individual attempt but not the total run across a whole batch - these
    # wrap the entire job so a pathological run is guaranteed to terminate.
    distillation_job_timeout_seconds: int = Field(
        default=1200,
        alias="DISTILLATION_JOB_TIMEOUT_SECONDS",  # 20 min
    )
    digest_job_timeout_seconds: int = Field(
        default=600,
        alias="DIGEST_JOB_TIMEOUT_SECONDS",  # 10 min - single LLM call
    )

    # --- Tiered distillation (flash-first for cost efficiency) ---
    # When enabled: all items scored by cheap flash model first.
    # Only borderline items (relevance 4-7) get re-scored by the pro model.
    distillation_flash_enabled: bool = Field(default=False, alias="DISTILLATION_FLASH_ENABLED")
    distillation_flash_provider: str = Field(
        default="lmstudio", alias="DISTILLATION_FLASH_PROVIDER"
    )
    distillation_flash_model: str = Field(default="gemma-3-1b-it", alias="DISTILLATION_FLASH_MODEL")
    distillation_flash_base_url: str = Field(default="", alias="DISTILLATION_FLASH_BASE_URL")
    # Borderline range: items with relevance in [min, max] get re-scored by pro model
    distillation_borderline_min: float = Field(default=4.0, alias="DISTILLATION_BORDERLINE_MIN")
    distillation_borderline_max: float = Field(default=7.0, alias="DISTILLATION_BORDERLINE_MAX")

    @property
    def allowed_cloud_providers(self) -> set[str]:
        """Parsed set of allowed cloud providers."""
        if not self.cloud_providers_allowed.strip():
            return set()
        return {p.strip().lower() for p in self.cloud_providers_allowed.split(",") if p.strip()}

    def is_cloud_allowed(self, provider: str) -> bool:
        """Check if a cloud provider is in the allow-matrix."""
        return provider.lower() in self.allowed_cloud_providers

    # --- Alert thresholds ---
    # Score 0-10; items >= this wake Sandra up
    alert_threshold: float = Field(default=8.5, alias="ALERT_THRESHOLD")
    alert_hour_utc: int = Field(default=4, alias="ALERT_HOUR_UTC")  # 4 UTC = 5am Vienna
    alert_minute_utc: int = Field(default=55, alias="ALERT_MINUTE_UTC")

    # --- Surge mode (P3): high-urgency items -> hub inbox immediately ---
    surge_enabled: bool = Field(default=True, alias="SURGE_ENABLED")
    surge_threshold: float = Field(default=8.5, alias="SURGE_THRESHOLD")
    surge_hub_url: str = Field(default="http://127.0.0.1:10857", alias="SURGE_HUB_URL")
    surge_hub_token: str = Field(default="", alias="SURGE_HUB_TOKEN")
    surge_to_entity: str = Field(default="fritz", alias="SURGE_TO_ENTITY")
    # Fleet events of importance can also go to a Discord alerts
    # channel. Empty: no Discord post. Set the channel ID in .env.
    surge_discord_channel_id: str = Field(default="", alias="SURGE_DISCORD_CHANNEL_ID")

    # --- Speechops integration ---
    speechops_backend_url: str = Field(
        default="http://localhost:10895", alias="SPEECHOPS_BACKEND_URL"
    )
    # Direct HTTP to speechops server (separate port, fleet convention)
    speechops_http_url: str = Field(default="http://localhost:10895", alias="SPEECHOPS_HTTP_URL")

    # --- Robofang integration ---
    robofang_backend_url: str = Field(
        default="http://localhost:10871", alias="ROBOFANG_BACKEND_URL"
    )
    robofang_enabled: bool = Field(default=False, alias="ROBOFANG_ENABLED")
    # Only items fetched this recently can trigger the daily BREAKING alert. Without it,
    # fixing delivery would page every stale test item still marked unsent.
    alert_max_age_hours: int = Field(default=48, alias="ALERT_MAX_AGE_HOURS")

    # --- Silence detector: sources that stopped producing ---
    silence_alerts_enabled: bool = Field(default=True, alias="SILENCE_ALERTS_ENABLED")
    silence_check_interval_hours: int = Field(default=6, alias="SILENCE_CHECK_INTERVAL_HOURS")
    silence_baseline_days: int = Field(default=28, alias="SILENCE_BASELINE_DAYS")
    # Floor covers arXiv's weekend gap (no mailings Fri/Sat nights).
    silence_min_hours: int = Field(default=72, alias="SILENCE_MIN_HOURS")
    silence_gap_factor: float = Field(default=4.0, alias="SILENCE_GAP_FACTOR")
    silence_min_baseline_items: int = Field(default=5, alias="SILENCE_MIN_BASELINE_ITEMS")
    silence_never_produced_days: int = Field(default=3, alias="SILENCE_NEVER_PRODUCED_DAYS")
    silence_ignore_feeds: str = Field(
        default="",
        alias="SILENCE_IGNORE_FEEDS",
        description="Comma-separated feed names exempt from silence alerts",
    )
    silence_alert_urgency: float = Field(default=8.0, alias="SILENCE_ALERT_URGENCY")

    # --- HF fast path: lab model drops pushed immediately, not after distillation ---
    hf_drop_alerts_enabled: bool = Field(default=True, alias="HF_DROP_ALERTS_ENABLED")
    hf_drop_alert_urgency: float = Field(default=9.0, alias="HF_DROP_ALERT_URGENCY")
    hf_drop_alert_max_age_hours: int = Field(default=24, alias="HF_DROP_ALERT_MAX_AGE_HOURS")
    hf_quanter_authors: str = Field(
        default="unsloth,bartowski,mradermacher,Jackrong,lmstudio-community,TheBloke",
        alias="HF_QUANTER_AUTHORS",
        description="Watchlist authors that re-quantize others' models; never fast-path",
    )
    gpu_vram_gb: float = Field(default=24.0, alias="GPU_VRAM_GB")

    # --- Email delivery (via email-mcp or SMTP) ---
    email_enabled: bool = Field(default=False, alias="EMAIL_ENABLED")
    email_recipients: str = Field(default="", alias="EMAIL_RECIPIENTS")
    email_subject_prefix: str = Field(default="[AIWatcher]", alias="EMAIL_SUBJECT_PREFIX")
    # email-mcp backend URL (optional; falls back to SMTP)
    email_mcp_url: str = Field(default="", alias="EMAIL_MCP_URL")
    # email-mcp web API HTTP Basic auth (no defaults: set both in .env)
    email_mcp_user: str = Field(default="", alias="EMAIL_MCP_USER")
    email_mcp_password: str = Field(default="", alias="EMAIL_MCP_PASSWORD")

    # --- Discord digest posting (via discord-mcp REST) ---
    discord_mcp_url: str = Field(default="", alias="DISCORD_MCP_URL")
    discord_digest_channel_id: str = Field(default="", alias="DISCORD_DIGEST_CHANNEL_ID")

    # --- Intel Reports Hub publish (11027; requires Basic auth) ---
    intel_hub_url: str = Field(default="http://127.0.0.1:11027", alias="INTEL_REPORTS_HUB_URL")
    intel_hub_user: str = Field(default="fleet", alias="INTEL_REPORTS_HUB_USER")
    intel_hub_pass: str = Field(default="intel", alias="INTEL_REPORTS_HUB_PASS")

    smtp_host: str = Field(default="", alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_user: str = Field(default="", alias="SMTP_USER")
    smtp_password: str = Field(default="", alias="SMTP_PASSWORD")
    smtp_from: str = Field(default="", alias="SMTP_FROM")

    # --- Calibre-mcp integration ---
    calibre_enabled: bool = Field(default=False, alias="CALIBRE_ENABLED")
    calibre_mcp_url: str = Field(default="http://localhost:10720", alias="CALIBRE_MCP_URL")
    calibre_library: str = Field(default="AI News", alias="CALIBRE_LIBRARY")

    # --- Gmail / IMAP for Alpha Signal ---
    gmail_enabled: bool = Field(default=False, alias="GMAIL_ENABLED")
    # Name of the mail service in email-mcp (EMAIL_MCP_URL) that receives the newsletters
    newsletter_mail_service: str = Field(default="gmail", alias="NEWSLETTER_MAIL_SERVICE")
    # Filter label/sender for Alpha Signal emails
    alphasignal_sender: str = Field(default="newsletter@alphasignal.ai", alias="ALPHASIGNAL_SENDER")

    # --- ArXiv integration ---
    arxiv_enabled: bool = Field(default=False, alias="ARXIV_ENABLED")
    arxiv_mcp_url: str = Field(default="http://localhost:10770", alias="ARXIV_MCP_URL")
    arxiv_categories: str = Field(default="cs.AI,cs.LG,cs.RO,cs.SD", alias="ARXIV_CATEGORIES")

    # --- VLA robotics bridge ---
    vla_mcp_enabled: bool = Field(default=False, alias="VLA_MCP_ENABLED")
    vla_mcp_url: str = Field(default="http://localhost:11024", alias="VLA_MCP_URL")

    # --- Hugging Face ingestion ---
    huggingface_enabled: bool = Field(default=True, alias="HUGGINGFACE_ENABLED")
    hf_token: str = Field(default="", alias="HF_TOKEN")
    hf_poll_interval_minutes: int = Field(default=60, alias="HF_POLL_INTERVAL_MINUTES")
    hf_include_papers: bool = Field(default=True, alias="HF_INCLUDE_PAPERS")
    hf_include_models: bool = Field(default=False, alias="HF_INCLUDE_MODELS")
    hf_include_modified: bool = Field(default=False, alias="HF_INCLUDE_MODIFIED")
    hf_include_trending: bool = Field(default=False, alias="HF_INCLUDE_TRENDING")
    hf_watchlist: str = Field(
        default="",
        alias="HF_WATCHLIST",
        description="Comma-separated HF usernames to poll by createdAt (upstream model drops)",
    )
    hf_poll_max_per_author: int = Field(default=20, alias="HF_POLL_MAX_PER_AUTHOR")
    hf_min_weight_bytes: int = Field(
        default=1_000_000,
        alias="HF_MIN_WEIGHT_BYTES",
        description="Min safetensors/gguf file size before alerting (avoids empty placeholders)",
    )
    hf_discovery_enabled: bool = Field(default=False, alias="HF_DISCOVERY_ENABLED")
    hf_discovery_limit: int = Field(default=15, alias="HF_DISCOVERY_LIMIT")
    hf_discovery_max_age_days: int = Field(default=7, alias="HF_DISCOVERY_MAX_AGE_DAYS")

    # --- Wikipedia ingestion ---
    wikipedia_enabled: bool = Field(default=True, alias="WIKIPEDIA_ENABLED")
    wikipedia_poll_interval_minutes: int = Field(
        default=60, alias="WIKIPEDIA_POLL_INTERVAL_MINUTES"
    )
    wikipedia_include_featured: bool = Field(default=True, alias="WIKIPEDIA_INCLUDE_FEATURED")
    wikipedia_include_random: bool = Field(default=True, alias="WIKIPEDIA_INCLUDE_RANDOM")
    wikipedia_include_recent_changes: bool = Field(
        default=True, alias="WIKIPEDIA_INCLUDE_RECENT_CHANGES"
    )
    wikipedia_random_count: int = Field(default=3, alias="WIKIPEDIA_RANDOM_COUNT")

    # --- Readly-mcp integration ---
    readly_enabled: bool = Field(default=False, alias="READLY_ENABLED")
    readly_mcp_url: str = Field(default="http://localhost:10863", alias="READLY_MCP_URL")
    readly_watchlist: str = Field(
        default="",
        alias="READLY_WATCHLIST",
        description="Comma-separated magazine names for readly-mcp watchlist polling",
    )
    readly_poll_max_articles: int = Field(default=10, alias="READLY_POLL_MAX_ARTICLES")
    readly_poll_interval_hours: int = Field(default=6, alias="READLY_POLL_INTERVAL_HOURS")

    # --- HN front-page + watchlist ingestion (issue #11) ---
    hn_enabled: bool = Field(default=True, alias="HN_ENABLED")
    hn_poll_interval_minutes: int = Field(default=30, alias="HN_POLL_INTERVAL_MINUTES")
    hn_watchlist: str = Field(
        default="local LLM,open weights,GGUF,Ollama,vLLM,MCP,Qwen,GLM",
        alias="HN_WATCHLIST",
        description="Comma-separated terms for hn.algolia.com search_by_date (story) polling",
    )
    hn_min_points: int = Field(
        default=100,
        alias="HN_MIN_POINTS",
        description="Front-page points gate (watchlist hits and star-velocity spikes bypass it)",
    )
    hn_min_star_velocity: float = Field(
        default=200.0,
        alias="HN_MIN_STAR_VELOCITY",
        description="GitHub stars/day gate for linked repos (Strata-class release detection)",
    )

    # --- Memops / Advanced Memory integration ---
    memops_url: str = Field(default="", alias="MEMOPS_URL")

    def parsed_readly_watchlist(self) -> list[str]:
        if not self.readly_watchlist.strip():
            return []
        return [part.strip() for part in self.readly_watchlist.split(",") if part.strip()]

    def parsed_silence_ignore_feeds(self) -> set[str]:
        return {p.strip() for p in self.silence_ignore_feeds.split(",") if p.strip()}

    def parsed_hf_quanter_authors(self) -> set[str]:
        return {p.strip().lower() for p in self.hf_quanter_authors.split(",") if p.strip()}

    def parsed_hf_watchlist(self) -> list[str]:
        if not self.hf_watchlist.strip():
            return []
        return [part.strip() for part in self.hf_watchlist.split(",") if part.strip()]

    def parsed_hn_watchlist(self) -> list[str]:
        if not self.hn_watchlist.strip():
            return []
        return [part.strip() for part in self.hn_watchlist.split(",") if part.strip()]

    # --- Retention ---
    item_retention_days: int = Field(default=90, alias="ITEM_RETENTION_DAYS")

    # --- Current AI Map ---
    memops_url: str = Field(default="", alias="AIWATCHER_MEMOPS_URL")

    # --- Prefab UI ---
    aiwatcher_prefab_apps: bool = Field(default=True, alias="AIWATCHER_PREFAB_APPS")

    # --- Central Docs Registry ---
    central_docs_path: str = Field(
        default="D:/Dev/repos/mcp-central-docs", alias="CENTRAL_DOCS_PATH"
    )
    interests_json_path: str = Field(default="interests.json", alias="INTERESTS_JSON_PATH")

    def resolved_interests_path(self) -> Path:
        """Repo-root interests.json when path is relative (avoids CWD drift in scheduler)."""
        raw = Path(self.interests_json_path)
        if raw.is_absolute():
            return raw
        for candidate in (_REPO_ROOT / raw, Path.cwd() / raw):
            if candidate.exists():
                return candidate
        return _REPO_ROOT / raw


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings(_env_file=ENV_FILE)  # pyright: ignore[reportCallIssue]
    return _settings
