/** Task console: durable queue, per-task steps, live event feed, controls. */
import { api } from "../api.js";
import { el, toast, emptyState, errorState, skeletonLines, tag, statusTag,
         progressBar, fmtTime } from "../ui.js";
import { navigate, subscribe } from "../app.js";

const TYPE_LABEL = {
  outline: "生成总纲", write: "连续写作", chapter: "单章生成",
  rewrite: "局部重写", review: "审校", export: "导出", import: "导入",
};
const STATUS_LABEL = {
  queued: "排队中", running: "执行中", paused: "已暂停", done: "已完成",
  failed: "失败", cancelled: "已取消",
};

export async function renderConsole(view, appState) {
  const head = el("div", { class: "page-head" }, [
    el("h1", { class: "page-head__title", text: "任务控制台" }),
    el("p", { class: "page-head__sub",
      text: "任务持久化在数据库中：进程重启后可恢复续跑，已完成的步骤不会重复执行。" }),
  ]);
  const listBox = el("div", { class: "mt-4" });
  const detailBox = el("div", { class: "card mt-4" });
  const logBox = el("div", { class: "logfeed" });
  let selectedTaskId = Number((appState.route.params || {}).id || 0) || null;

  const grid = el("div", { class: "console-grid" }, [
    el("div", {}, [el("div", { class: "label", text: "任务队列" }), listBox]),
    el("div", {}, [
      el("div", { class: "label", text: "任务详情" }), detailBox,
      el("div", { class: "label mt-4", text: "实时事件" }), logBox,
    ]),
  ]);
  view.append(el("div", { class: "page-body" }, [head, grid]));

  function logLine(text, kind = "") {
    const line = el("div", { class: "logfeed__line" + (kind ? " logfeed__line--" + kind : "") }, [
      el("span", { class: "logfeed__ts", text: new Date().toLocaleTimeString("zh-CN", { hour12: false }) }),
      el("span", { text }),
    ]);
    logBox.append(line);
    while (logBox.childElementCount > 200) logBox.firstElementChild.remove();
    logBox.scrollTop = logBox.scrollHeight;
  }

  async function load() {
    listBox.innerHTML = "";
    listBox.append(skeletonLines(5));
    try {
      const payload = await api.listTasks({ page_size: 50 });
      listBox.innerHTML = "";
      if (!payload.items.length) {
        listBox.append(emptyState({ icon: "🗂", title: "队列是空的",
          hint: "在写作台发起生成后，任务会出现在这里。",
          action: { label: "去写作台", onClick: () => navigate("library") } }));
        detailBox.innerHTML = "";
        detailBox.append(el("p", { class: "muted small", text: "选择一个任务查看步骤与错误详情。" }));
        return;
      }
      if (!selectedTaskId) selectedTaskId = payload.items[0].id;
      payload.items.forEach((task) => listBox.append(taskRow(task)));
      await loadDetail();
    } catch (error) {
      listBox.innerHTML = "";
      listBox.append(errorState(error, load));
    }
  }

  function taskRow(task) {
    const done = task.progress?.done || 0;
    const total = task.progress?.total || (task.steps || []).length || 0;
    const row = el("div", {
      class: "task", style: { cursor: "pointer",
        borderColor: task.id === selectedTaskId ? "var(--accent)" : "" },
      onclick: () => { selectedTaskId = task.id; load(); },
    }, [
      el("div", { class: "task__id", text: "#" + task.id }),
      el("div", { class: "task__body" }, [
        el("div", { class: "row" }, [
          el("span", { class: "task__title", text: TYPE_LABEL[task.task_type] || task.task_type }),
          statusTag(task.status),
          task.error_code ? tag(task.error_code, "danger") : null,
        ]),
        el("div", { class: "small muted", text: (task.progress?.message || STATUS_LABEL[task.status] || "") +
          " · " + fmtTime(task.created_at) }),
        progressBar(done, total || 1),
      ]),
      el("div", { class: "small muted mono", text: done + "/" + total }),
    ]);
    return row;
  }

  async function loadDetail() {
    if (!selectedTaskId) return;
    try {
      const task = await api.getTask(selectedTaskId);
      detailBox.innerHTML = "";
      detailBox.append(
        el("div", { class: "row", style: { justifyContent: "space-between" } }, [
          el("div", {}, [
            el("div", { class: "card__title", style: { margin: "0" },
              text: "#" + task.id + " " + (TYPE_LABEL[task.task_type] || task.task_type) }),
            el("div", { class: "hint", text: "作品 #" + task.project_id + " · 尝试 " +
              task.attempt + "/" + task.max_attempts + " · " + fmtTime(task.created_at) }),
          ]),
          el("div", { class: "row" }, [
            el("button", { class: "btn btn--sm", text: "暂停", disabled: !["queued", "running"].includes(task.status),
              onclick: () => control("pause") }),
            el("button", { class: "btn btn--sm", text: "继续", disabled: task.status !== "paused",
              onclick: () => control("resume") }),
            el("button", { class: "btn btn--sm btn--ghost", text: "重试",
              disabled: !["failed", "cancelled"].includes(task.status), onclick: () => control("retry") }),
            el("button", { class: "btn btn--sm btn--danger", text: "取消",
              disabled: ["done", "cancelled", "failed"].includes(task.status), onclick: () => control("cancel") }),
          ]),
        ]),
        progressBar(task.progress?.done || 0, task.progress?.total || (task.steps || []).length || 1),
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
            el("div", { class: "task__title", text: step.step_type }),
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

  const unsubscribe = subscribe((reason, state) => {
    if (reason === "task" || reason === "event") load();
  });

  const poll = setInterval(load, 5000);
  logLine("已连接事件流（SSE），任务事件会实时推送。");
  await load();

  return () => { clearInterval(poll); unsubscribe(); };
}
