/** Task console: durable queue, per-task steps, live event feed, controls. */
import { api } from "../api.js";
import { el, toast, emptyState, errorState, skeletonLines, tag, statusTag,
         progressBar, fmtTime } from "../ui.js";
import { navigate, subscribe } from "../app.js";

const TYPE_LABEL = {
  outline: "生成总纲", write: "连续写作", chapter: "单章生成",
  rewrite: "局部重写", review: "审校", export: "导出", import: "导入",
};
const STEP_LABEL = {
  outline_book: "生成全书总纲", chapter_generate: "生成章节正文",
  chapter_rewrite: "局部重写", chapter_review: "审校章节",
  export_package: "打包导出", import_library: "导入旧版作品",
};
const STATUS_LABEL = {
  queued: "排队中", running: "执行中", paused: "已暂停", done: "已完成",
  failed: "失败", cancelled: "已取消",
};
const TASK_FILTERS = [
  ["", "全部"], ["active", "进行中"], ["done", "已完成"], ["failed", "失败"],
];

export async function renderConsole(view, appState) {
  const head = el("div", { class: "page-head" }, [
    el("h1", { class: "page-head__title", text: "任务控制台" }),
    el("p", { class: "page-head__sub",
      text: "任务持久化在数据库中：进程重启后可恢复续跑，已完成的步骤不会重复执行。" }),
  ]);
  const filters = el("div", { class: "chip-list mt-4", "aria-label": "按任务状态筛选" });
  const listBox = el("div", { class: "mt-3" });
  const detailBox = el("div", { class: "card mt-4" });
  const logBox = el("div", { class: "logfeed", "aria-live": "polite" });
  let selectedTaskId = Number((appState.route.params || {}).id || 0) || null;
  let taskCache = [];
  let activeFilter = "";
  let projectNames = {};
  let seenEvents = (appState.events || []).length;

  const grid = el("div", { class: "console-grid" }, [
    el("div", {}, [el("div", { class: "label", text: "任务队列" }), filters, listBox]),
    el("div", {}, [
      el("div", { class: "label", text: "任务详情" }), detailBox,
      el("div", { class: "label mt-4", text: "实时事件" }), logBox,
    ]),
  ]);
  view.append(el("div", { class: "page-body" }, [head, grid]));

  function logLine(text, kind = "", iso = null) {
    const line = el("div", { class: "logfeed__line" + (kind ? " logfeed__line--" + kind : "") }, [
      el("span", { class: "logfeed__ts", text: timeOf(iso) }),
      el("span", { text }),
    ]);
    logBox.append(line);
    while (logBox.childElementCount > 200) logBox.firstElementChild.remove();
    logBox.scrollTop = logBox.scrollHeight;
  }

  function projectLabel(projectId) {
    if (!projectId) return "—";
    return projectNames[projectId] ? "《" + projectNames[projectId] + "》" : "作品 #" + projectId;
  }

  function paintFilters() {
    filters.innerHTML = "";
    TASK_FILTERS.forEach(([value, label]) => {
      const count = taskCache.filter((task) => matchesFilter(task, value)).length;
      filters.append(el("button", {
        class: "chip" + (value === activeFilter ? " is-active" : ""),
        text: label + (count ? "  " + count : ""),
        onclick: () => { activeFilter = value; paintFilters(); paintList(); },
      }));
    });
  }

  function matchesFilter(task, value) {
    if (!value) return true;
    if (value === "active") return ["queued", "running", "paused"].includes(task.status);
    if (value === "failed") return ["failed", "cancelled"].includes(task.status);
    return task.status === value;
  }

  function paintList() {
    listBox.innerHTML = "";
    const items = taskCache.filter((task) => matchesFilter(task, activeFilter));
    if (!taskCache.length) {
      listBox.append(emptyState({ icon: "🗂", title: "队列是空的",
        hint: "在写作台发起生成后，任务会出现在这里。",
        action: { label: "去写作台", onClick: () => navigate("library") } }));
      detailBox.innerHTML = "";
      detailBox.append(el("p", { class: "muted small", text: "选择一个任务查看步骤与错误详情。" }));
      return;
    }
    if (!items.length) {
      listBox.append(emptyState({ icon: "🗂", title: "该状态下暂无任务", hint: "切回「全部」查看其他任务。" }));
      return;
    }
    items.forEach((task) => listBox.append(taskRow(task)));
  }

  async function load() {
    if (!taskCache.length) listBox.append(skeletonLines(5));
    try {
      const payload = await api.listTasks({ page_size: 50 });
      taskCache = payload.items || [];
      if (!selectedTaskId && taskCache.length) selectedTaskId = taskCache[0].id;
      paintFilters();
      paintList();
      if (selectedTaskId) await loadDetail();
    } catch (error) {
      listBox.innerHTML = "";
      listBox.append(errorState(error, load));
    }
  }

  function taskRow(task) {
    const done = task.progress?.done || 0;
    const total = task.progress?.total || (task.steps || []).length || 0;
    return el("div", {
      class: "task" + (task.id === selectedTaskId ? " is-active" : ""),
      style: { cursor: "pointer" },
      onclick: () => { selectedTaskId = task.id; paintList(); loadDetail(); },
    }, [
      el("div", { class: "task__id", text: "#" + task.id }),
      el("div", { class: "task__body" }, [
        el("div", { class: "row" }, [
          el("span", { class: "task__title", text: TYPE_LABEL[task.task_type] || task.task_type }),
          statusTag(task.status),
          task.error_code ? tag(task.error_code, "danger") : null,
        ]),
        el("div", { class: "small muted", text: projectLabel(task.project_id) + " · " +
          (task.progress?.message || STATUS_LABEL[task.status] || "") + " · " + fmtTime(task.created_at) }),
        progressBar(done, total || 1),
      ]),
      el("div", { class: "small muted mono", text: done + "/" + total }),
    ]);
  }

  async function loadDetail() {
    if (!selectedTaskId) return;
    try {
      const task = await api.getTask(selectedTaskId);
      detailBox.innerHTML = "";
      detailBox.append(
        el("div", { class: "row", style: { justifyContent: "space-between", alignItems: "flex-start" } }, [
          el("div", {}, [
            el("div", { class: "card__title", style: { margin: "0" },
              text: "#" + task.id + " " + (TYPE_LABEL[task.task_type] || task.task_type) }),
            el("div", { class: "hint", text: projectLabel(task.project_id) + " · 尝试 " +
              task.attempt + "/" + task.max_attempts + " · " + fmtTime(task.created_at) }),
          ]),
          el("button", { class: "btn btn--sm btn--ghost", text: "打开作品",
            onclick: () => navigate("studio", { id: task.project_id }) }),
        ]),
        el("div", { class: "mt-3" }, [
          progressBar(task.progress?.done || 0,
            task.progress?.total || (task.steps || []).length || 1),
        ]),
        el("div", { class: "row mt-3" }, [
          el("button", { class: "btn btn--sm", text: "暂停", disabled: !["queued", "running"].includes(task.status),
            onclick: () => control("pause") }),
          el("button", { class: "btn btn--sm", text: "继续", disabled: task.status !== "paused",
            onclick: () => control("resume") }),
          el("button", { class: "btn btn--sm btn--ghost", text: "重试",
            disabled: !["failed", "cancelled"].includes(task.status), onclick: () => control("retry") }),
          el("button", { class: "btn btn--sm btn--danger", text: "取消",
            disabled: ["done", "cancelled", "failed"].includes(task.status), onclick: () => control("cancel") }),
        ]),
      );
      if (task.error_message) {
        detailBox.append(el("div", { class: "banner banner--error mt-3" }, [
          el("div", {}, [
            el("strong", { text: task.error_code || "ERROR" }),
            el("div", { class: "small", text: task.error_message }),
          ]),
        ]));
      }
      const steps = el("div", { class: "mt-3" });
      (task.steps || []).forEach((step) => {
        steps.append(el("div", { class: "task" }, [
          el("div", { class: "task__id", text: "S" + step.seq }),
          el("div", { class: "task__body" }, [
            el("div", { class: "task__title", text: STEP_LABEL[step.step_type] || step.step_type }),
            step.error_message ? el("div", { class: "small", style: { color: "var(--danger)" },
              text: step.error_message }) : null,
          ]),
          statusTag(step.status === "done" ? "done" : step.status === "failed" ? "failed" :
            step.status === "running" ? "running" : "planned"),
        ]));
      });
      detailBox.append(steps);
    } catch (error) {
      detailBox.innerHTML = "";
      detailBox.append(errorState(error, loadDetail));
    }
  }

  async function control(action) {
    try {
      await api.taskControl(selectedTaskId, action);
      toast("已提交：" + action, "ok");
      await load();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  function appendLive(state) {
    const events = state.events || [];
    const fresh = events.slice(seenEvents);
    seenEvents = events.length;
    fresh.forEach((item) => {
      const event = normalizeEvent({ ...(item.payload || {}), type: item.type });
      logLine(describeEvent(event), eventKind(event.type), event.created_at ||
        new Date(item.at || Date.now()).toISOString());
    });
  }

  let reloadTimer = null;
  function scheduleReload() {
    clearTimeout(reloadTimer);
    reloadTimer = setTimeout(() => load(), 400);
  }

  const unsubscribe = subscribe((reason, state) => {
    if (reason === "event" || reason === "task") {
      appendLive(state);
      scheduleReload();
    }
  });

  const poll = setInterval(load, 8000);

  // Seed the feed with the persisted history so the panel is never a blank box.
  try {
    const [history, projects] = await Promise.all([
      api.eventHistory({ limit: 40 }),
      api.listProjects({ page_size: 100 }),
    ]);
    (projects.items || []).forEach((project) => { projectNames[project.id] = project.title; });
    const items = (history.items || []).slice().reverse();
    if (items.length) {
      items.forEach((raw) => {
        const event = normalizeEvent(raw);
        logLine(describeEvent(event), eventKind(event.type), event.created_at);
      });
    } else {
      logLine("还没有任务事件；发起一次生成即可在这里看到实时流水。");
    }
  } catch { /* history is a convenience; the queue still works without it */ }

  await load();

  return () => { clearInterval(poll); clearTimeout(reloadTimer); unsubscribe(); };
}

// ------------------------------------------------------------------ helpers
function normalizeEvent(raw) {
  const base = { type: raw.type, project_id: raw.project_id, task_id: raw.task_id,
                 created_at: raw.created_at };
  const payload = raw.payload && typeof raw.payload === "object" ? raw.payload : raw;
  return { ...payload, ...base };
}

function eventKind(type) {
  if (type === "task_failed") return "error";
  if (["task_done", "review_done", "bible_patch_applied"].includes(type)) return "ok";
  if (["task_paused", "task_cancelled", "task_cancel_requested", "task_recovered"].includes(type)) return "warn";
  return "";
}

function describeEvent(event) {
  const task = event.task_id ? "任务 #" + event.task_id : "任务";
  switch (event.type) {
    case "task_queued":
      return task + " 已排队（" + (TYPE_LABEL[event.task_type] || event.task_type || "任务") + "）";
    case "task_started": return task + " 开始执行";
    case "task_progress":
      return task + " 进度 " + (event.done ?? "?") + "/" + (event.total ?? "?");
    case "step_done": return task + " 第 " + (event.step ?? "?") + " 步完成";
    case "task_done": return task + " 完成" + (event.chapters ? "（" + event.chapters + " 章）" : "");
    case "task_failed":
      return task + " 失败：" + (event.code || "ERROR") + (event.message ? " " + event.message : "");
    case "task_paused": return task + " 已暂停";
    case "task_resumed": return task + " 已恢复";
    case "task_cancelled": return task + " 已取消";
    case "task_retried": return task + " 重新入队";
    case "task_recovered": return task + " 崩溃恢复续跑（" + (event.reason || "lease_expired") + "）";
    case "plan_ready": return "章节规划就绪" + (event.beats ? " · " + event.beats + " 个节拍" : "");
    case "context_ready":
      return "上下文装配完成 · " + (event.total_tokens ?? "?") + " tokens";
    case "prose_ready": return "正文生成完成 · " + (event.chars ?? "?") + " 字";
    case "version_committed": return "版本已提交 · v" + (event.version_no ?? "?");
    case "review_done": return "审校完成";
    case "bible_patch_ready":
      return "圣经补丁 #" + (event.patch_id ?? "?") + (event.status === "applied" ? " 已自动应用" : " 待裁决");
    case "bible_patch_applied":
      return "圣经补丁已应用 · 新增 " + (event.created || []).length + " · 冲突 " + (event.conflicts ?? 0);
    default: return event.type || "事件";
  }
}

function timeOf(iso) {
  if (!iso) return new Date().toLocaleTimeString("zh-CN", { hour12: false });
  const date = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleTimeString("zh-CN", { hour12: false });
}
