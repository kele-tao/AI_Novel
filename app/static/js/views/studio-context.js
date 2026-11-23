/**
 * Context inspector: shows exactly what the model saw for one chapter
 * (section token budgets, dropped items, raw section text).
 */
import { el, emptyState } from "../ui.js";
import { api } from "../api.js";

function sectionLabel(name) {
  return { plan: "分层规划", bible: "故事圣经切片", recent: "近期全文",
           recall: "关键片段检索" }[name] || name;
}

export function createContextPanel(ctx) {
  // --------------------------------------------------------------- context
  async function paintContext() {
    ctx.panel.innerHTML = "";
    if (!ctx.chapterId) { ctx.panel.append(emptyState({ icon: "⌘", title: "请选择章节" })); return; }
    const payload = await api.chapterContext(ctx.chapterId);
    const sections = payload.stats.sections || {};
    ctx.panel.append(el("div", { class: "banner" }, [
      el("div", { text: "上下文总 tokens：" + payload.stats.total_tokens + " / 预算 " +
        payload.stats.budget + "。区段优先级：规划 → 圣经 → 近期全文 → 关键片段检索。" }),
    ]));
    ctx.panel.append(el("div", { class: "bars mt-4" }, Object.entries(sections).map(([name, meta]) =>
      el("div", { class: "bar-row" }, [
        el("div", { class: "small", text: sectionLabel(name) }),
        el("div", { class: "bar-track" }, [el("i", { style: {
          width: Math.min(100, Math.round(((meta.tokens || 0) / Math.max(payload.stats.budget, 1)) * 100)) + "%" } })]),
        el("div", { class: "small muted mono", text: (meta.tokens || 0) + " tk" }),
      ]))));
    if ((payload.stats.dropped || []).length) {
      ctx.panel.append(el("div", { class: "banner banner--warn mt-4" }, [
        el("div", { text: "因预算被淘汰：" + payload.stats.dropped.map((item) =>
          (item.name || item.section) + "(" + (item.reason || "") + ")").join("、") }),
      ]));
    }
    Object.entries(payload.sections || {}).forEach(([name, text]) => {
      const pre = el("pre", { class: "mono", style: {
        whiteSpace: "pre-wrap", background: "var(--paper-2)", padding: "12px",
        borderRadius: "var(--radius-sm)", maxHeight: "240px", overflow: "auto" } });
      pre.textContent = text || "（空）";
      ctx.panel.append(el("div", { class: "mt-4" }, [
        el("div", { class: "label", text: sectionLabel(name) }), pre,
      ]));
    });
  }

  return paintContext;
}
