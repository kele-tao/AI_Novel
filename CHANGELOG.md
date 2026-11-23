# Changelog

## v3.0.0 — 生成引擎重构

### 架构
- 代码重排为 `api / application / domain / infrastructure / workers` 五层，依赖单向向下。
- 删除 `app/routes.py`（715 行）、`app/services/*`（5 个模块）、`app/exceptions.py`、`app/prompts/templates.py` 与 `app/static/js/i18n.js`。
- 配置集中到 `app/config.py::Settings`（dataclass，环境变量覆盖）。
- 统一错误码与异常基类 `app/domain/errors.py`（`AppError` + `ErrorCode`）。
- 结构化 JSON 日志 `app/infrastructure/observability/logging.py`（含 task/project/purpose/latency/error_code 字段与文件轮转）。

### 生成质量（P0）
- 故事圣经：`bible_entity`、`bible_entity_state`、`bible_relation`、`bible_timeline_event`、`bible_foreshadow`、`bible_patch` 全部落库；生成后自动抽取并增量合并，锁定字段不被覆盖，冲突进入 conflict 待裁决。
- 分层规划：全书总纲 → 卷 → 章节大纲 → 节拍，全部可编辑并带 revision；章节记录 `plan_book_rev / plan_volume_rev / plan_chapter_rev`，上层改动可识别受影响章节。
- 上下文组装：四段式（plan / bible / recent / recall），按 token 预算裁剪并记录淘汰项；移除 `RECENT_SUMMARY_WINDOW` 摘要滑窗与 `_truncate_worldview` 头尾截断。
- 结构化输出：`StructuredParser`（JSON mode + pydantic + 括号平衡修复 + 有限重试），删除正则抓 JSON。
- 审校：规则检查 + 模型审校，产出评分与可引用问题清单（`review_run` / `review_issue`）。
- 版本：`chapter_version` + `chapter_segment`，diff、回滚、按版本导出；生成失败只让任务失败，不写占位内容。

### 稳定性与可运营（P1）
- 持久任务队列 `generation_task` / `task_step` / `task_event`：租约 + 心跳 + 过期恢复 + 幂等键 + 项目级互斥；`worker.py` 可独立进程运行。
- 模型网关：`model_profile` + `model_route`，按用途（plan/write/review/summary/bible/rewrite）排序降级；内置 mock provider，无 Key 可离线跑通。
- 用量：`llm_call_log` + `usage_daily`，成本按档案单价计算，CSV 导出。
- SSE 事件流 `/api/v1/events` + 事件历史，支持 `project_id` 过滤。

### 前端
- 单页 53KB `app.js` 拆成 ES 模块：`api.js`、`ui.js`、`app.js`、`views/{creator,library,studio,studio-bible,studio-context,console,stats}.js`。
- 新设计系统：纸感暖灰配色、衬线标题、统一圆角/阴影/间距/字号阶梯、深浅主题、1440/768/390 三档响应式、可见焦点环、`prefers-reduced-motion` 降级。
- 移除 marked / chart.js / Google Fonts，完全离线可用。
- 四态齐全：空态、加载骨架屏、错误态（带错误码与重试）、内容态。
- 写作台含正文 / 规划 / 故事圣经 / 版本 / 审校 / 上下文六个面板。

### 兼容
- 旧 `works_library/` Markdown 作品可导入为项目与章节版本，继续阅读、编辑、导出。
- 旧文件系统数据不再作为运行时存储，仅作为导入来源（数据库为唯一事实源）。

### 测试
- 新增 pytest 套件：接口契约、版本冲突、生成流水线、上下文预算、失败不写占位、任务队列（互斥/暂停/恢复/取消/重试/恢复/幂等）、圣经合并与切片、规划编辑。