# AI Novelist · AI 长篇小说创作工作台

**给一个题材，它会规划整本书，并把人物与伏笔记住。**

早期版本用「提示词拼接 + 摘要滑窗」，写到几十章就人设漂移、伏笔丢失、剧情走偏。
v3 把生成引擎重做成结构化的长篇写作流水线：故事圣经 → 分层规划 → 上下文组装 →
带审校与版本管理的逐章生成。

## 界面截图

以下截图来自本地真实运行（mock 模式，`img/v3-*.png`，1440×900）。

| 作品库 · 概览统计与状态筛选 | 写作台 · 正文阅读 |
|---|---|
| ![作品库](img/v3-library.png) | ![写作台](img/v3-studio.png) |
| **分层规划** | **故事圣经与伏笔账本** |
| ![规划](img/v3-plan.png) | ![故事圣经](img/v3-bible.png) |
| **审校 · 评分与问题清单** | **任务控制台 · 队列与实时事件流** |
| ![审校](img/v3-review.png) | ![任务控制台](img/v3-console.png) |
| **新建作品 · 题材模板** | **深色主题** |
| ![新建作品](img/v3-creator.png) | ![深色](img/v3-dark.png) |

---

## 快速开始（无需 API Key）

```bash
python -m pip install -r requirements.txt
python main.py            # 打开 http://127.0.0.1:5000
```

默认以 **本地模拟模型** 运行：大纲、分层规划、正文、审校、圣经抽取全部由内置确定性
模型产出，**完全离线也能把整条链路演示完整**。

接入真实模型（OpenAI 兼容协议，DeepSeek / OpenAI / 智谱 / 通义 / Ollama / vLLM 均可）：

```bash
AI_NOVEL_MOCK=0 \
AI_NOVEL_LLM_URL=https://api.deepseek.com/v1 \
AI_NOVEL_MODEL=deepseek-chat \
AI_NOVEL_API_KEY=sk-... \
python main.py
```

模型档案与「按任务类型路由 + 失败降级」可在 **用量与设置** 页配置。

## 核心能力

| 能力 | 说明 |
|---|---|
| 故事圣经 | 人物 / 地点 / 物品 / 组织 / 世界规则 / 关系 / 时间线 / **伏笔账本** 结构化存 SQLite；每章生成后增量更新，支持锁定字段与冲突上报 |
| 分层规划 | 全书总纲 → 卷规划 → 章节大纲 → 4-6 个节拍；每章记录写作时对应的规划修订号，上层规划改动会把受影响章节标记为「过期」 |
| 上下文组装 | 规划链 + 相关性切片圣经 + **最近章节全文** + FTS 关键片段检索，各段有独立 token 预算；不再做世界观头尾截断 |
| 结构化输出 | JSON mode + pydantic 严格校验 + 有限次修复重试；已删除正则抓 JSON |
| 生成后审校 | 规则校验（节拍是否落地、字数、伏笔状态）+ 模型一致性/文风审校，产出可定位、可引用的问题清单与评分 |
| 章节版本 | 每次生成 / 重写 / 手工保存都是不可变版本，支持 diff 与回滚；**失败不写占位内容** |
| 持久任务队列 | 任务与步骤落库，带租约、心跳、重启恢复；崩溃后从第一个未完成步骤续跑 |
| 实时事件流 | 落库的每个任务事件（排队、步骤、规划/上下文/正文/版本/审校/圣经）都会经 SSE 推送；任务控制台先回放事件历史，再实时追加新事件，无需刷新页面 |
| 工作台界面 | 作品库带概览统计、状态筛选与 `/` 搜索；写作台阅读器支持上一章/下一章、`[` `]` 快捷键与持久化字号；规划、故事圣经、版本、审校、上下文五个面板；任务可暂停/继续/重试/取消 |
| 作品状态流转 | `草稿 → 规划中 → 写作中 → 已完成` 按实际已写章节数自动推进；已完稿作品新增章节后回到「写作中」 |
| 导出与分享 | 单章 md / txt / docx、整包 zip、只读分享链接 |
| 存量兼容 | `works_library/` 里的旧版 Markdown 作品可导入，继续阅读、编辑、导出 |

## v3 相对旧版的改动

* **分层架构**：`api / application / domain / infrastructure / workers` 五层；删除
  `routes.py`（715 行）与 `services/*`。
* **不再截断世界观**：旧 `_truncate_worldview` 取头 2000 + 尾 2000 字，中段（正是人物档案所在）
  被直接丢弃；改为按相关性打分切片，并显式记录被淘汰的条目与原因。
* **不再用正则猜 JSON**：改为 schema 校验 + 修复重试。
* **不再写「内容生成失败」占位文件**：失败章节让任务失败并记录错误码，章节内容保持原样。
* **前端离线化**：移除 marked / chart.js / Google Fonts 等外网依赖，按职责拆成 ES 模块，
  浅色 + 深色主题，1440 / 768 / 390 三档无横向滚动。

## 目录结构

```
main.py                  web 入口（私有化形态下同时承载 worker 线程）
worker.py                独立 worker 进程（SaaS 形态）
app/
  api/                   /api/v1 蓝图：projects chapters plans bible tasks events ...
  application/           用例编排：项目、规划、生成、圣经、任务、导入导出
  domain/                纯业务规则：bible/ planning/ context/ review/ generation/
  infrastructure/        数据库、模型网关与适配器、用量、可观测
  models/                SQLAlchemy 实体（对齐 ai-docs 数据模型）
  prompts/               提示词注册表（含 schema 版本）
  workers/               runner、步骤协议、恢复
  static/js/             ES 模块：api / ui / 壳层 / views/*
  static/css/app.css     设计系统（纸感配色 + 衬线标题）
img/                    README 截图（本地真实运行产物）
tests/                  pytest：接口契约、生成流水线、队列、圣经、规划
```

## 关键环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `AI_NOVEL_MOCK` | `1` | 使用内置本地模型（无 Key、可离线） |
| `AI_NOVEL_LLM_URL` | `https://api.openai.com/v1` | OpenAI 兼容 base_url |
| `AI_NOVEL_MODEL` | `gpt-4o-mini` | 模型名 |
| `AI_NOVEL_API_KEY` | — | 密钥，只在网关处解析，不写日志 |
| `AI_NOVEL_DATA_DIR` | `data` | SQLite 库与导出产物目录 |
| `AI_NOVEL_DB_URL` | — | 直接指定 SQLAlchemy URL（PostgreSQL） |
| `AI_NOVEL_CONTEXT_BUDGET` | `12000` | 单章上下文 token 预算 |
| `AI_NOVEL_WORKER` | `1` | 是否在同进程运行 worker |
| `WORKS_LIBRARY_PATH_OVERRIDE` | `works_library` | 旧版作品导入来源 |

备份 = 拷贝 `data/ai_novel.db`（以及 `data/exports/`）。旧 `works_library/`
现在只作为导入来源，运行时不再写入。

## 测试

```bash
python -m pytest -q
```

37 个用例覆盖：v1 接口契约、修订/版本冲突、完整生成流水线（规划→正文→审校→版本→圣经补丁）、
上下文预算、空改写拒绝、失败不写占位内容、持久队列（项目互斥、暂停/恢复/取消、重试规则、
重启恢复、幂等键）、圣经合并锁定与相关性切片、规划编辑、作品状态流转
（规划中→写作中→已完成）以及把任务事件镜像给 SSE 订阅者的事件桥。

## 已知限制

* SaaS 形态（账号、租户、额度计费）只留了 `tenant_id`、`AuthProvider` 接缝与用量表，
  **鉴权与计费尚未实现**。
* 未内置内容审核策略；上游拦截以错误码透传。
* 检索目前是 SQLite FTS5 关键词，尚未接入向量索引。
* 未实现 PDF 导出（仅 md / txt / docx / zip）。
* 模拟模型能产出可读的中文正文，但只是演示替身，真实质量取决于接入的模型。

## 许可证

MIT，见 [LICENSE](LICENSE)。
