"""
Application configuration.

All env-var overridable so the same code runs locally and on a server
without edits.
"""
import os

# --- LLM API ---
LLM_API_URL = os.environ.get(
    "AI_NOVEL_LLM_URL",
    "http://localhost:8000/v1/chat/completions",
)
SERVED_MODEL_IDENTIFIER = os.environ.get("AI_NOVEL_MODEL", "models")
# Authorization header is automatically added if AI_NOVEL_API_KEY is set.
# This is the standard way to use OpenAI / DeepSeek / Zhipu / Aliyun / etc.
API_HEADERS = {"Content-Type": "application/json"}
_api_key = os.environ.get("AI_NOVEL_API_KEY", "").strip()
if _api_key:
    API_HEADERS["Authorization"] = f"Bearer {_api_key}"

# --- Library / Storage ---
WORKS_LIBRARY_PATH = os.environ.get("WORKS_LIBRARY_PATH_OVERRIDE", "works_library")
WORLDVIEW_DIR_NAME = "_worldview"
WORLDVIEW_FILE_NAME = "worldview.md"
MIND_LIBRARY_DIR_NAME = "_mind_library"
MIND_LIBRARY_FILE_NAME = "mind_library.json"
TOKEN_STATS_FILE = "token_stats.json"

# --- Generation defaults ---
DEFAULT_MAX_TOKENS = 8192
DEFAULT_TEMPERATURE = 0.75
DEFAULT_WORD_COUNT = 2500
DEFAULT_CHAPTERS = 10
DEFAULT_SECTIONS = 4

# --- Context-window management (the chapter-bomb fix) ---
RECENT_SUMMARY_WINDOW = 3
WORLDVIEW_CONTEXT_MAX_CHARS = 4000
WORLDVIEW_TAIL_CHARS = 4000

# --- Pricing (for cost estimate) ---
# Configure via env: AI_NOVEL_PRICE_PROMPT, AI_NOVEL_PRICE_COMPLETION, AI_NOVEL_CURRENCY
PRICING = {
    "prompt_per_1k": float(os.environ.get("AI_NOVEL_PRICE_PROMPT", "0.0")),
    "completion_per_1k": float(os.environ.get("AI_NOVEL_PRICE_COMPLETION", "0.0")),
    "currency": os.environ.get("AI_NOVEL_CURRENCY", "¥"),
}

# --- Rate limiting ---
# Max LLM-bound requests per IP per minute (per-route, in-memory).
RATE_LIMIT_PER_MINUTE = int(os.environ.get("AI_NOVEL_RATE_LIMIT", "30"))

# --- LLM HTTP timeout (seconds) ---
LLM_HTTP_TIMEOUT = int(os.environ.get("AI_NOVEL_LLM_TIMEOUT", "600"))

# --- Watchdog ---
# If a task hasn't seen any new chapter for this many seconds, give up.
STALL_TIMEOUT_SECONDS = int(os.environ.get("AI_NOVEL_STALL_TIMEOUT", "900"))

# --- TLS ---
# Set AI_NOVEL_TLS_VERIFY=0 to skip certificate verification (self-signed
# internal proxies, dev environments). Defaults to secure.
TLS_VERIFY = os.environ.get("AI_NOVEL_TLS_VERIFY", "1") not in ("0", "false", "False", "no", "NO")

# --- Sharing ---
# Public base URL used when generating share links for the showcase.
PUBLIC_BASE_URL = os.environ.get("AI_NOVEL_PUBLIC_URL", "http://127.0.0.1:5000")

# --- Topic seeds shown in the creator when the user doesn't know what to write ---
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

# --- Built-in novel templates (the "template market" seed) ---
# Each entry is selectable in the creator; users can also build custom ones.
NOVEL_TEMPLATES = [
    {
        "id": "webnovel",
        "name": {"zh": "网文爆款", "en": "Web Novel"},
        "description": {
            "zh": "节奏快、爽点密、主角一路升级打脸",
            "en": "Fast-paced, high-stakes, satisfying power-up moments",
        },
        "word_count": 3000,
        "chapters": 30,
        "icon": "sword",  # /static/img/icon-sword.png
    },
    {
        "id": "literary",
        "name": {"zh": "严肃文学", "en": "Literary"},
        "description": {
            "zh": "细腻心理、克制叙述、人物驱动",
            "en": "Quiet, character-driven, psychologically rich",
        },
        "word_count": 4500,
        "chapters": 12,
        "icon": "scroll",
    },
    {
        "id": "scifi",
        "name": {"zh": "硬科幻", "en": "Hard Sci-Fi"},
        "description": {
            "zh": "基于真实科学的未来推演",
            "en": "Speculative but grounded in real science",
        },
        "word_count": 3500,
        "chapters": 15,
        "icon": "rocket",
    },
    {
        "id": "romance",
        "name": {"zh": "言情", "en": "Romance"},
        "description": {
            "zh": "情感张力、误会、慢慢靠近",
            "en": "Emotional tension, slow-burn connection",
        },
        "word_count": 2500,
        "chapters": 20,
        "icon": "heart",
    },
    {
        "id": "mystery",
        "name": {"zh": "悬疑推理", "en": "Mystery"},
        "description": {
            "zh": "层层反转，结尾真相令人意外",
            "en": "Twist-driven, payoff-focused",
        },
        "word_count": 3000,
        "chapters": 12,
        "icon": "search",
    },
    {
        "id": "custom",
        "name": {"zh": "自定义", "en": "Custom"},
        "description": {
            "zh": "自由设定所有参数",
            "en": "Set everything yourself",
        },
        "word_count": 2500,
        "chapters": 10,
        "icon": "brush",
    },
]
