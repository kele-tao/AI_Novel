# AI Novelist

> A workbench for co-writing novels and courseware with any LLM. Live "console" lets you watch AI write token by token, pause, rewrite individual chapters, edit the worldview mid-stream.

![Python](https://img.shields.io/badge/python-3.8%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

AI Novelist is a content-generation workbench for any **OpenAI-compatible API**. Features:

- **6 ready-to-use templates** (Web Novel / Literary / Hard Sci-Fi / Romance / Mystery / Custom)
- **Live Console** — watch the AI write in real time. Pause, edit the worldview, rewrite a single chapter
- **Sliding-window context** — prompt size stays constant as your novel grows
- **Mind Library + dynamic Worldview** — AI writes a per-chapter plan, then auto-updates the lore
- **Resume from interruption** — restart the server / recover from network blips, finished chapters stay
- **Multi-format export** — project ZIP, per-chapter MD / TXT / DOCX
- **Public share link** — 7-day auto-expiring URLs
- **Token cost tracking** — set prices, see how much you spent
- **Bilingual UI** — Chinese and English

## Screenshots

![Creator](img/1.png) ![Outline Preview](img/2.png)
![Worldview](img/3.png) ![Library](img/4.png)
![Task Queue](img/5.png) ![AI Showcase](img/6.png)
![Token Stats](img/7.png) ![Console](img/8.png)

## Quick Start

### 1. Pick a backend

AI Novelist speaks **any OpenAI-compatible `/v1/chat/completions` endpoint**. The three most common paths:

#### A. Local vLLM (recommended for privacy)

```bash
# 16 GB VRAM fits 7B models, 32 GB+ fits 14B
vllm serve meta-llama/Llama-3-8B-Instruct --port 8000
```

#### B. Cloud APIs

| Service | `AI_NOVEL_LLM_URL` | `AI_NOVEL_MODEL` |
|---|---|---|
| OpenAI | `https://api.openai.com/v1/chat/completions` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1/chat/completions` | `deepseek-chat` |
| Zhipu GLM | `https://open.bigmodel.cn/api/paas/v4/chat/completions` | `glm-4-plus` |
| Alibaba Qwen | `https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions` | `qwen-plus` |

#### C. Ollama

Ollama's chat endpoint is not 100% OpenAI-compatible. **Use vLLM or LM Studio instead** — both are OpenAI-native.

### 2. Install

```bash
git clone https://github.com/yourname/AI_Novel.git
cd AI_Novel
pip install -r requirements.txt
```

Requires **Python 3.8+**.

### 3. Configure

All config goes through **environment variables**. Never edit code. Minimal set:

```bash
# Required
export AI_NOVEL_LLM_URL="http://localhost:8000/v1/chat/completions"
export AI_NOVEL_MODEL="meta-llama/Llama-3-8B-Instruct"

# If using a cloud API
export AI_NOVEL_API_KEY="sk-xxxxxxxxxxxx"

# Strongly recommended: enable cost tracking
export AI_NOVEL_PRICE_PROMPT="0.0001"      # USD per 1K prompt tokens
export AI_NOVEL_PRICE_COMPLETION="0.0002"  # USD per 1K completion tokens
export AI_NOVEL_CURRENCY="$"
```

> On Windows PowerShell, use `$env:AI_NOVEL_LLM_URL = "..."`.

### 4. Run

```bash
python main.py
```

Then open `http://127.0.0.1:5000`.

### 5. Write your first novel

1. **Create project** — enter topic ("a time-traveling detective"), pick a template, click **Generate outline**
2. **Confirm outline** — first line `书名：xxx` becomes your book's title
3. Click **Confirm and start** — auto-jumps to the **Console**
4. Watch the AI write in real time. You can:
   - Pause / resume
   - Edit the worldview (sidebar)
   - Click `↻` next to any chapter to regenerate just that one
5. Go to **Library** to read or edit chapters
6. Hit **↓ ZIP** to download everything

## Full configuration

All env vars (defaults shown):

| Variable | Default | Description |
|---|---|---|
| `AI_NOVEL_LLM_URL` | `http://localhost:8000/v1/chat/completions` | LLM endpoint |
| `AI_NOVEL_MODEL` | `models` | Model name |
| `AI_NOVEL_API_KEY` | _(empty)_ | Bearer token, required for cloud APIs |
| `AI_NOVEL_PRICE_PROMPT` | `0.0` | USD per 1K prompt tokens |
| `AI_NOVEL_PRICE_COMPLETION` | `0.0` | USD per 1K completion tokens |
| `AI_NOVEL_CURRENCY` | `¥` | Currency symbol for cost display |
| `AI_NOVEL_HOST` | `0.0.0.0` | Listen address |
| `AI_NOVEL_PORT` | `5000` | Listen port |
| `AI_NOVEL_LLM_TIMEOUT` | `600` | LLM HTTP timeout (seconds) |
| `AI_NOVEL_STALL_TIMEOUT` | `900` | Max idle time before task is marked failed (seconds) |
| `AI_NOVEL_RATE_LIMIT` | `30` | Per-IP rate limit (requests / minute) |
| `AI_NOVEL_PUBLIC_URL` | `http://127.0.0.1:5000` | Base URL for share links |
| `AI_NOVEL_TLS_VERIFY` | `1` | Set to `0` to skip cert verification (self-signed) |
| `WORKS_LIBRARY_PATH_OVERRIDE` | `works_library` | Where generated content lives. **To back up, just copy this folder.** |

## Core concepts

### Console (the killer feature)

While a task is running, the Console shows **the AI's live token stream**. Not a spinner — actual prose, character by character. You can:

- **Pause** the task and resume later
- **Edit the worldview** — if the AI misnames the protagonist, fix it once and all subsequent chapters use the new version
- **Read the mind library** — see the per-chapter plan the AI wrote for itself
- **Pomodoro timer** — 25/5 focus blocks built in

### Sliding-window context

By chapter 50, naive prompts balloon past the LLM's context window. AI Novelist manages this automatically:

- **Most recent 3 chapters** kept as full summaries
- **Earlier chapters** compressed into a ~200-word "distant arc"
- **Worldview** truncated head + tail at 4000 chars
- Result: **chapter 50's prompt is the same size as chapter 5's**

### The 6 templates

| Template | Words/ch | Chapters | Style |
|---|---|---|---|
| Web Novel | 3000 | 30 | Fast-paced, satisfying payoffs, cliff-hanger endings |
| Literary | 4500 | 12 | Quiet, character-driven, restrained |
| Hard Sci-Fi | 3500 | 15 | Grounded in real science, parametric detail |
| Romance | 2500 | 20 | Slow-burn, emotional tension, layered dialogue |
| Mystery | 3000 | 12 | Fair-play clues, twist-driven payoff |
| Custom | (you set) | (you set) | Free |

### Resume from interruption

- Server crashed mid-task? On restart, **finished chapters are skipped automatically**.
- Network blip? **Only the failed chapter retries**; everything before stays.
- Don't like chapter 7? Click `↻` in the file tree — only that one regenerates.

### Public share links

1. Library → select novel → top bar **🔗 Share**
2. Link auto-copies to your clipboard
3. Friends see a **read-only view** (no sidebar, no tools)
4. **Auto-expires in 7 days**

### Token cost

Fill in `AI_NOVEL_PRICE_PROMPT` and `AI_NOVEL_PRICE_COMPLETION` and the **Stats** page shows:

- Daily + total tokens (input / output)
- **Estimated cost** in your chosen currency

## Project structure

```
AI_Novel/
├── main.py                     # 13-line entry point
├── requirements.txt            # dependencies
├── README.md                   # this file
├── README_ZH.md                # Chinese version
├── LICENSE                     # MIT
├── img/                        # README screenshots
└── app/
    ├── config.py               # all env-var configuration
    ├── routes.py               # HTTP routes
    ├── exceptions.py           # typed exceptions
    ├── utils.py                # file IO / markdown helpers
    ├── prompts/
    │   └── templates.py        # all prompt templates
    ├── services/
    │   ├── llm.py              # OpenAI-compatible client
    │   ├── generator.py        # business logic + context mgmt
    │   ├── task.py             # task scheduling
    │   ├── token_tracker.py    # usage counter
    │   └── events.py           # SSE event bus
    ├── static/                 # CSS / JS / images
    └── templates/               # Jinja2
```

Want to tweak the prompts? Edit `app/prompts/templates.py`, restart the server.

## FAQ

### The page just spins on first load.

Check the terminal. 99% of the time the LLM endpoint is unreachable. Look at the log panel on the left.

### The output is low quality.

Three things to try, in order:
1. Use a bigger model — 7B is fine for outlines, 14B+ for novel-grade prose
2. Pick a template — `webnovel` and `literary` add strong style instructions
3. Use ≥ 2000 words per chapter

### Can I edit prompts and rerun?

Yes. Edit `app/prompts/templates.py`, restart, then in the library click `↻` next to any chapter.

### Is my data uploaded anywhere besides my LLM?

**No.** All generated content stays in `works_library/` on your machine. Only the LLM endpoint sees it.

### How do I back up?

Copy the `works_library/` directory. It's plain markdown.

### How do I put this behind a reverse proxy?

Nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:5000;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_buffering off;  # required for SSE
    proxy_http_version 1.1;
}
```

Or set `AI_NOVEL_PORT=8080` to change the port.

### My company proxy uses a self-signed cert.

`AI_NOVEL_TLS_VERIFY=0`.

### How do I rename the novel?

Make the first line of the outline `书名：xxx`. That's picked up as the final book name.

### A task hangs forever.

Default watchdog: 15 minutes of no progress → task is marked failed. Adjust with `AI_NOVEL_STALL_TIMEOUT`. Failed tasks can be retried from the queue.

## Caveats

- For learning and personal creative use
- Commercial use must comply with your LLM provider's terms
- Generated content is **yours** under your local laws; respect copyright
- Don't generate content that violates applicable law

## License

MIT
