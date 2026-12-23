"""Runtime configuration read from environment variables.

Only variable names live in the repository; values come from the deployment.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlparse


def _split(value: str | None, sep: str = ",") -> list[str]:
    return [part.strip() for part in (value or "").split(sep) if part.strip()]


def _parse_links(value: str | None) -> dict[str, str]:
    """Parse ``email=chesscomUser;email=chesscomUser`` into a lowercase-email map."""
    links: dict[str, str] = {}
    for pair in _split(value, ";"):
        email, _, username = pair.partition("=")
        if email.strip() and username.strip():
            links[email.strip().lower()] = username.strip()
    return links


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    google_client_id: str = ""
    allowed_emails: frozenset[str] = frozenset()
    frontend_origin: str = "http://localhost:5173"
    session_secret: str = ""
    public_api_url: str = ""
    cosmos_endpoint: str = ""
    cosmos_database: str = "tomchess"
    cosmos_container: str = "items"
    storage_account_url: str = ""
    analysis_queue: str = "analysis"
    azure_openai_endpoint: str = ""
    azure_openai_deployment: str = "gpt-6.2-sol"
    azure_openai_fast_deployment: str = ""
    azure_openai_deep_deployment: str = ""
    azure_openai_review_deployment: str = ""
    azure_openai_ask_deployment: str = ""
    azure_openai_ask_effort: str = "low"
    chesscom_links: dict[str, str] = field(default_factory=dict)
    public_source_url: str = "https://github.com/tkubica12/tomchess"
    source_revision: str = ""
    local_data_file: str = ""
    stockfish_path: str = "stockfish"
    maia_checkpoint: str = ""
    engine_mode: str = "real"
    bot_min_think_ms: int = 600
    bot_max_think_ms: int = 2500
    llm_daily_limit: int = 200
    session_max_age_s: int = 30 * 24 * 3600
    analysis_depth: int = 16
    analysis_max_time_s: float = 2.0
    analysis_threads: int = 0
    analysis_hash_mb: int = 256
    worker_max_runtime_s: int = 1500
    tablebase_url: str = "https://tablebase.lichess.ovh/standard"

    @property
    def is_local(self) -> bool:
        host = urlparse(self.frontend_origin).hostname or ""
        return host in {"localhost", "127.0.0.1"}

    @property
    def secure_cookies(self) -> bool:
        return urlparse(self.frontend_origin).scheme == "https"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.azure_openai_endpoint)

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        e = os.environ if env is None else env
        return cls(
            google_client_id=e.get("GOOGLE_CLIENT_ID", ""),
            allowed_emails=frozenset(x.lower() for x in _split(e.get("ALLOWED_EMAILS"))),
            frontend_origin=e.get("FRONTEND_ORIGIN", "http://localhost:5173").rstrip("/"),
            session_secret=e.get("SESSION_SECRET", ""),
            public_api_url=e.get("PUBLIC_API_URL", "").rstrip("/"),
            cosmos_endpoint=e.get("COSMOS_ENDPOINT", ""),
            cosmos_database=e.get("COSMOS_DATABASE", "tomchess"),
            cosmos_container=e.get("COSMOS_CONTAINER", "items"),
            storage_account_url=e.get("STORAGE_ACCOUNT_URL", ""),
            analysis_queue=e.get("ANALYSIS_QUEUE", "analysis"),
            azure_openai_endpoint=e.get("AZURE_OPENAI_ENDPOINT", ""),
            azure_openai_deployment=e.get("AZURE_OPENAI_DEPLOYMENT", "gpt-6.2-sol"),
            azure_openai_fast_deployment=e.get("AZURE_OPENAI_FAST_DEPLOYMENT", ""),
            azure_openai_deep_deployment=e.get("AZURE_OPENAI_DEEP_DEPLOYMENT", ""),
            azure_openai_review_deployment=e.get("AZURE_OPENAI_REVIEW_DEPLOYMENT", ""),
            azure_openai_ask_deployment=e.get("AZURE_OPENAI_ASK_DEPLOYMENT", ""),
            azure_openai_ask_effort=e.get("AZURE_OPENAI_ASK_EFFORT", "low"),
            chesscom_links=_parse_links(e.get("CHESSCOM_LINKS")),
            public_source_url=e.get("PUBLIC_SOURCE_URL", "https://github.com/tkubica12/tomchess"),
            source_revision=e.get("SOURCE_REVISION", ""),
            local_data_file=e.get("LOCAL_DATA_FILE", ""),
            stockfish_path=e.get("STOCKFISH_PATH", "stockfish"),
            maia_checkpoint=e.get("MAIA_CHECKPOINT", ""),
            engine_mode=e.get("ENGINE_MODE", "real"),
            bot_min_think_ms=int(e.get("BOT_MIN_THINK_MS", "600")),
            bot_max_think_ms=int(e.get("BOT_MAX_THINK_MS", "2500")),
            llm_daily_limit=int(e.get("LLM_DAILY_LIMIT", "200")),
            analysis_depth=int(e.get("ANALYSIS_DEPTH", "16")),
            analysis_max_time_s=float(e.get("ANALYSIS_MAX_TIME_S", "2.0")),
            analysis_threads=int(e.get("ANALYSIS_THREADS", "0")),
            analysis_hash_mb=int(e.get("ANALYSIS_HASH_MB", "256")),
            worker_max_runtime_s=int(e.get("WORKER_MAX_RUNTIME_S", "1500")),
            tablebase_url=e.get("TABLEBASE_URL", "https://tablebase.lichess.ovh/standard"),
        )

    def validate_for_api(self) -> None:
        """Fail fast on misconfiguration that would weaken security."""
        if len(self.session_secret) < 32:
            raise RuntimeError("SESSION_SECRET must be set to at least 32 characters")
        if not self.google_client_id:
            raise RuntimeError("GOOGLE_CLIENT_ID must be set")
        if not self.is_local and not self.secure_cookies:
            raise RuntimeError("FRONTEND_ORIGIN must use https outside localhost")
