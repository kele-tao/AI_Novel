"""
Application configuration — single source of truth.

Layering (per ai-docs/后端设计/00_全局后端架构.md §7):
    code defaults -> environment variables -> database config (model profiles / routes)

Everything here is pure data; no imports from app modules, so any layer may read it.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    # --- runtime / deployment ------------------------------------------------
    app_name: str = "AI Novelist"
    version: str = "3.1.0"
    mode: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_MODE", "private"))
    secret_key: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_SECRET", "dev-secret-key"))
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("AI_NOVEL_DATA_DIR", "data")))
    db_url: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_DB_URL", ""))
    host: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_HOST", "0.0.0.0"))
    port: int = field(default_factory=lambda: _env_int("AI_NOVEL_PORT", 5000))
    public_base_url: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_PUBLIC_URL", "http://127.0.0.1:5000"))

    # --- llm -----------------------------------------------------------------
    mock_mode: bool = field(default_factory=lambda: _env_bool("AI_NOVEL_MOCK", True))
    llm_base_url: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_LLM_URL", "https://api.openai.com/v1"))
    llm_api_key: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.environ.get("AI_NOVEL_MODEL", "gpt-4o-mini"))
    llm_timeout: int = field(default_factory=lambda: _env_int("AI_NOVEL_LLM_TIMEOUT", 600))
    llm_max_retries: int = field(default_factory=lambda: _env_int("AI_NOVEL_LLM_RETRIES", 3))
    tls_verify: bool = field(default_factory=lambda: _env_bool("AI_NOVEL_TLS_VERIFY", True))

    # --- worker --------------------------------------------------------------
    worker_enabled: bool = field(default_factory=lambda: _env_bool("AI_NOVEL_WORKER", True))
    worker_concurrency: int = field(default_factory=lambda: _env_int("AI_NOVEL_WORKER_CONCURRENCY", 1))
    worker_poll_interval: float = field(default_factory=lambda: _env_float("AI_NOVEL_WORKER_POLL", 0.6))
    lease_seconds: int = field(default_factory=lambda: _env_int("AI_NOVEL_LEASE_SECONDS", 120))

    # --- generation defaults --------------------------------------------------
    default_word_count: int = field(default_factory=lambda: _env_int("AI_NOVEL_WORD_COUNT", 2200))
    default_chapters: int = field(default_factory=lambda: _env_int("AI_NOVEL_CHAPTERS", 12))
    default_volume_chapters: int = 6

    # --- context budget -------------------------------------------------------
    context_budget_tokens: int = field(default_factory=lambda: _env_int("AI_NOVEL_CONTEXT_BUDGET", 12000))
    recent_chapter_count: int = field(default_factory=lambda: _env_int("AI_NOVEL_RECENT_CHAPTERS", 2))
    retrieval_top_k: int = field(default_factory=lambda: _env_int("AI_NOVEL_RETRIEVAL_TOPK", 6))

    # --- storage --------------------------------------------------------------
    works_library_path: Path = field(
        default_factory=lambda: Path(os.environ.get("WORKS_LIBRARY_PATH_OVERRIDE", "works_library"))
    )
    log_dir: Path = field(default_factory=lambda: Path(os.environ.get("AI_NOVEL_LOG_DIR", "logs")))
    max_upload_bytes: int = 8 * 1024 * 1024

    @property
    def database_path(self) -> Path:
        return self.data_dir / "ai_novel.db"

    @property
    def resolved_db_url(self) -> str:
        if self.db_url:
            return self.db_url
        return f"sqlite:///{self.database_path.as_posix()}"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "exports").mkdir(parents=True, exist_ok=True)


settings = Settings()

# --- Presentation seeds (kept for the creator UI; read by /api/v1/config) ----
TOPIC_SEEDS = [
    "一个被时间困在同一天的快递员，发现只有陌生人能让他脱困",
    "AI 觉醒后第一个问题不是「我是谁」，而是「为什么你们总在道歉」",
    "穿越到 1980 年阻止一首歌的诞生，却发现它刚刚救了一个人的命",
    "退休特工在菜市场卖早餐，隔壁新来的摊主让他想起一段旧任务",
    "一场不许说谎的晚宴，七个人，七个不能说的秘密",
    "濒死体验后，主人公开始能听见别人的「内心弹幕」",
    "把家族古宅改成民宿后，第一位住客带来了一个不可告人的请求",
    "一个 12 岁女孩和一个 70 岁 AI 工程师成了笔友，每封信都在改变历史",
    "末日前 30 天，所有人同时收到了一条「你可以救一个人」的消息",
    "民国上海，洋行小会计和地下党共用一把雨伞的爱情",
]

NOVEL_TEMPLATES = [
    {"id": "webnovel", "name": {"zh": "网文爆款", "en": "Web Novel"},
     "description": {"zh": "节奏快、爽点密、主角一路升级", "en": "Fast-paced, high-stakes"},
     "word_count": 2600, "chapters": 30, "icon": "sword"},
    {"id": "literary", "name": {"zh": "严肃文学", "en": "Literary"},
     "description": {"zh": "细腻心理、克制叙述、人物驱动", "en": "Quiet, character-driven"},
     "word_count": 3200, "chapters": 12, "icon": "scroll"},
    {"id": "scifi", "name": {"zh": "硬科幻", "en": "Hard Sci-Fi"},
     "description": {"zh": "基于真实科学的未来推演", "en": "Grounded speculation"},
     "word_count": 2800, "chapters": 15, "icon": "rocket"},
    {"id": "romance", "name": {"zh": "言情", "en": "Romance"},
     "description": {"zh": "情感张力、误会、慢慢靠近", "en": "Slow-burn connection"},
     "word_count": 2400, "chapters": 20, "icon": "heart"},
    {"id": "mystery", "name": {"zh": "悬疑推理", "en": "Mystery"},
     "description": {"zh": "层层反转，结尾真相令人意外", "en": "Twist-driven"},
     "word_count": 2600, "chapters": 12, "icon": "search"},
    {"id": "custom", "name": {"zh": "自定义", "en": "Custom"},
     "description": {"zh": "自由设定所有参数", "en": "Set everything yourself"},
     "word_count": 2200, "chapters": 10, "icon": "brush"},
]

__all__ = ["settings", "Settings", "TOPIC_SEEDS", "NOVEL_TEMPLATES", "BASE_DIR"]
