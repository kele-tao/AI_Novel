# AI 小说家

> 一个和 LLM 协作写小说/课程的工作台。带"指挥台"实时看着 AI 落笔，能暂停、重写单章、中途改世界观。

![Python](https://img.shields.io/badge/python-3.8%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

AI 小说家是一个基于任意 **OpenAI 兼容 API** 的智能内容生成工作台，提供：

- **6 套开箱即用的写作模板**（网文爆款 / 严肃文学 / 硬科幻 / 言情 / 悬疑推理 / 自定义）
- **流式指挥台**——AI 写的时候你实时看，写到一半可以暂停 / 改世界观 / 重写单章
- **滑动窗口上下文管理**——小说写到第 50 章也不会因为上下文过长崩掉
- **思维库 + 动态世界观**——每章生成前自动写剧本，生成后自动更新世界观
- **断点续传**——服务重启 / 网络断了，已生成的章节不会丢
- **多格式导出**——项目 ZIP、单章 MD / TXT / DOCX
- **公开秀场链接**——一键分享你的作品给朋友，7 天后自动过期
- **成本统计**——配价格自动算花了多少钱
- **中英双语**——所有界面文案都有

## 截图

![创建项目](img/1.png)
![大纲预览](img/2.png)
![世界观](img/3.png)
![作品库](img/4.png)
![任务队列](img/5.png)
![AI 写作秀场](img/6.png)
![Token 统计](img/7.png)
![指挥台](img/8.png)

## 快速开始

### 1. 准备 LLM 后端

AI 小说家接任何 **OpenAI 兼容的 `/v1/chat/completions` 端点**。下面三种最常见：

#### A. 用 vLLM 本地跑模型

```bash
# 推荐：显存 16G+ 能跑 7B 模型，32G+ 能跑 14B
vllm serve meta-llama/Llama-3-8B-Instruct --port 8000
```

#### B. 用云端 API（OpenAI / DeepSeek / 智谱 / 通义千问）

| 服务 | `AI_NOVEL_LLM_URL` | `AI_NOVEL_MODEL` |
|---|---|---|
| OpenAI | `https://api.openai.com/v1/chat/completions` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1/chat/completions` | `deepseek-chat` |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4/chat/completions` | `glm-4-plus` |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions` | `qwen-plus` |

#### C. 用 Ollama 本地

Ollama 默认 11434 端口，但它的 chat endpoint 跟 OpenAI 不完全兼容。**推荐用 vLLM 或 LM Studio**（这两个原生 OpenAI 兼容）。

### 2. 安装

```bash
git clone https://github.com/你的用户名/AI_Novel.git
cd AI_Novel
pip install -r requirements.txt
```

要求 **Python 3.8 或更高**。

### 3. 配置

所有配置通过**环境变量**传入，**不要改代码**。下面是最小集：

```bash
# 必填
export AI_NOVEL_LLM_URL="http://localhost:8000/v1/chat/completions"
export AI_NOVEL_MODEL="meta-llama/Llama-3-8B-Instruct"

# 如果用云端 API
export AI_NOVEL_API_KEY="sk-xxxxxxxxxxxx"

# 强烈推荐：填上价格，Token 统计页能算成本
export AI_NOVEL_PRICE_PROMPT="0.0001"      # 输入价格 / 1K tokens（美元）
export AI_NOVEL_PRICE_COMPLETION="0.0002"  # 输出价格 / 1K tokens
export AI_NOVEL_CURRENCY="$"
```

> Windows PowerShell 把 `export` 换成 `$env:AI_NOVEL_LLM_URL = "..."`。

### 4. 启动

```bash
python main.py
```

启动后：

```
============================================================
 AI 小说家 v2.0 (refactored) — Writer's Atelier
 Open http://127.0.0.1:5000 in your browser.
============================================================
```

打开浏览器访问 `http://127.0.0.1:5000`。

### 5. 第一次写小说

1. **创建项目**：填写主题（比如"一个关于时间旅行侦探的故事"）→ 选模板（推荐网文爆款）→ 点 **生成大纲**
2. **确认大纲**：可以编辑大纲。**第一章的标题**决定最终小说名（`书名：xxx`）
3. 点 **确认并开始生成** → 自动跳到 **指挥台**
4. 在指挥台看 AI 实时落笔。可以：
   - 暂停 / 继续
   - 编辑世界观（侧栏的"编辑"按钮）
   - 点章节目录的 `↻` 重写某章
5. 去 **作品库** 看生成的内容，点开任何章节可编辑
6. 顶部 **↓ ZIP** 一键下载

## 完整配置

所有环境变量（**不填就用默认值**）：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `AI_NOVEL_LLM_URL` | `http://localhost:8000/v1/chat/completions` | LLM 端点 |
| `AI_NOVEL_MODEL` | `models` | 模型名 |
| `AI_NOVEL_API_KEY` | （空）| Bearer token，云端 API 必填 |
| `AI_NOVEL_PRICE_PROMPT` | `0.0` | 输入价格（每 1K tokens）|
| `AI_NOVEL_PRICE_COMPLETION` | `0.0` | 输出价格（每 1K tokens）|
| `AI_NOVEL_CURRENCY` | `¥` | 成本显示用的币种符号 |
| `AI_NOVEL_HOST` | `0.0.0.0` | 监听地址 |
| `AI_NOVEL_PORT` | `5000` | 监听端口 |
| `AI_NOVEL_LLM_TIMEOUT` | `600` | 单次 LLM 请求超时（秒）|
| `AI_NOVEL_STALL_TIMEOUT` | `900` | 任务最长空闲时间（秒），超过自动失败 |
| `AI_NOVEL_RATE_LIMIT` | `30` | 每 IP 每分钟限速（次）|
| `AI_NOVEL_PUBLIC_URL` | `http://127.0.0.1:5000` | 分享链接的 base URL |
| `AI_NOVEL_TLS_VERIFY` | `1` | `0` 表示跳过证书校验（内网代理 / 自签证书）|
| `WORKS_LIBRARY_PATH_OVERRIDE` | `works_library` | 内容存储目录（备份 = 拷这个目录）|

## 核心功能详解

### 指挥台（最值得用的功能）

跑生成后，**实时看 AI 落笔**。不是看 spinner 干等，是看文字一个 token 一个 token 流出来。
可以边等边：

- **暂停任务**——下班了挂起，明早继续
- **改世界观**——AI 把主角名字写错了，立刻改回来，下一章立刻用新设定
- **看思维库**——AI 给当前章节规划的剧情大纲
- **番茄钟**——写作专注计时（25/5 经典）

### 滑动窗口上下文

写到第 10、20、50 章的时候，prompt 会越来越长。大多数 LLM 在 4K-32K token 处会出问题。

AI 小说家自动管理：
- **最近 3 章**的摘要完整保留
- **更早的章节**自动压缩成 200 字的"远期弧线"
- **世界观**超过 4000 字自动截断头尾
- **结果**：第 50 章的 prompt 跟第 5 章差不多大，**质量不下降**

### 6 套模板

| 模板 | 字数 | 章节 | 风格 |
|---|---|---|---|
| 网文爆款 | 3000 | 30 | 节奏快、爽点密、章末留钩子 |
| 严肃文学 | 4500 | 12 | 细腻心理、克制叙述、留白 |
| 硬科幻 | 3500 | 15 | 基于真实科学的推演 |
| 言情 | 2500 | 20 | 情感张力、慢热、误会 |
| 悬疑推理 | 3000 | 12 | 公平竞争、层层反转 |
| 自定义 | 自己填 | 自己填 | 自由 |

### 断点续传

- 服务中途崩了？重启后**自动跳过已生成的章节**继续
- 网络断了一会儿？**只重试失败的章节**，已生成的不重跑
- 想重写某章？目录里点 `↻` 按钮，**只重跑那一章**

### 公开秀场链接

写完了想分享给朋友：

1. 作品库 → 选小说 → 顶部 **🔗 分享**
2. 链接自动复制
3. 朋友点开看到的是**纯阅读模式**（没有侧栏、没有工具）
4. **7 天后自动过期**（可改 `AI_NOVEL_LLM_TIMEOUT` 不可，这里是 `_SHARE_TOKEN_TTL`）

### Token 成本

填了 `AI_NOVEL_PRICE_PROMPT` 和 `AI_NOVEL_PRICE_COMPLETION` 之后，**Token 统计页**会显示：

- 当日 / 总计 输入 + 输出 tokens
- **预估成本**（按你配的价格算）

跑一晚上花多少钱，一目了然。

## 项目结构

```
AI_Novel/
├── main.py                     # 入口（13 行）
├── requirements.txt            # 依赖
├── README.md                   # 英文文档
├── README_ZH.md                # 本文件
├── LICENSE                     # MIT
├── img/                        # README 截图
└── app/
    ├── config.py               # 所有配置（环境变量）
    ├── routes.py               # HTTP 路由
    ├── exceptions.py           # 自定义异常
    ├── utils.py                # 文件 IO / markdown 处理
    ├── prompts/
    │   └── templates.py        # 所有 prompt 模板（提示词）
    ├── services/
    │   ├── llm.py              # OpenAI 兼容 LLM 客户端
    │   ├── generator.py        # 业务生成（带上下文管理）
    │   ├── task.py             # 任务调度
    │   ├── token_tracker.py    # 用量统计
    │   └── events.py           # SSE 事件总线
    ├── static/
    │   ├── css/app.css         # 样式
    │   ├── js/                 # 前端逻辑
    │   └── img/                # UI 资源
    └── templates/               # Jinja2 模板
```

要改提示词？编辑 `app/prompts/templates.py`，重启服务生效。

## 常见问题

### Q: 启动后浏览器打开 127.0.0.1:5000 一直转圈？

A: 八成是 LLM 端点没起来或 URL 配错。**看终端日志**或浏览器开发者工具 Network 选项卡。

### Q: 生成的内容质量不好？

A: 三个常见原因：
1. 模型太弱——7B 模型适合练手，14B+ 才有"网文级"质量
2. 提示词没匹配——选"网文爆款"模板时 prompt 会被强化
3. 单章字数太少——建议 ≥ 2000 字

### Q: 写完了可以改 prompt 再重跑吗？

A: 可以。打开 `app/prompts/templates.py` → 改 → 重启服务 → 在作品库点目录里 `↻`。

### Q: 我的内容会被上传到第三方吗？

A: **不会**。内容只走你配的 LLM 端点。所有文件存本地 `works_library/`。

### Q: 怎么备份？

A: 拷 `works_library/` 整个目录就行。**纯静态 markdown 文件**，版本管理友好。

### Q: 我在 Nginx / Caddy 反向代理后面，端口冲突怎么办？

A: 设 `AI_NOVEL_PORT=8080` 改端口。Nginx 配置示例：

```nginx
location / {
    proxy_pass http://127.0.0.1:5000;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_buffering off;  # SSE 必须关
    proxy_http_version 1.1;
}
```

### Q: 公司内网代理需要跳过证书校验？

A: 设 `AI_NOVEL_TLS_VERIFY=0`。

### Q: 我想给小说取个更具体的标题？

A: 大纲第一行写成 `书名：xxx`，AI 会用这个做最终小说名。

### Q: 跑着跑着卡死了怎么办？

A: 默认 15 分钟没新章节就自动标失败（可调 `AI_NOVEL_STALL_TIMEOUT`）。失败后去任务队列可以重跑。

## 注意事项

- 本项目仅供**学习和个人创作**使用
- 商用请遵守你所用 LLM 的服务条款
- 生成内容版权请遵守当地法规
- 不要用来生成违反法律法规的内容

## License

MIT
