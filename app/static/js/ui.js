/**
 * Small UI kit: DOM helpers, toasts, modals, and the four required states
 * (empty / loading / error / content). No framework, no build step.
 */

export function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([key, value]) => {
    if (value === null || value === undefined || value === false) return;
    if (key === "class") node.className = value;
    else if (key === "html") node.innerHTML = value;
    else if (key === "text") node.textContent = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === "style" && typeof value === "object") Object.assign(node.style, value);
    else node.setAttribute(key, value === true ? "" : value);
  });
  (Array.isArray(children) ? children : [children]).forEach((child) => {
    if (child === null || child === undefined || child === false) return;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  });
  return node;
}

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));
}

export function fmtNumber(value) {
  const num = Number(value || 0);
  if (num >= 1000000) return (num / 1000000).toFixed(1) + "M";
  if (num >= 10000) return (num / 1000).toFixed(1) + "k";
  return num.toLocaleString("zh-CN");
}

export function fmtWords(value) {
  const num = Number(value || 0);
  if (num >= 10000) return (num / 10000).toFixed(1) + " 万字";
  return num.toLocaleString("zh-CN") + " 字";
}

export function fmtTime(iso) {
  if (!iso) return "—";
  const date = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  if (Number.isNaN(date.getTime())) return "—";
  const diff = (Date.now() - date.getTime()) / 1000;
  if (diff < 60) return "刚刚";
  if (diff < 3600) return Math.floor(diff / 60) + " 分钟前";
  if (diff < 86400) return Math.floor(diff / 3600) + " 小时前";
  return date.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
}

// ------------------------------------------------------------------ toasts
let toastHost = null;
export function toast(message, kind = "info", timeout = 3600) {
  if (!toastHost) {
    toastHost = el("div", { class: "toast-host", role: "status", "aria-live": "polite" });
    document.body.append(toastHost);
  }
  const node = el("div", { class: "toast" + (kind === "info" ? "" : " toast--" + kind) }, [
    el("span", { text: message }),
  ]);
  toastHost.append(node);
  setTimeout(() => {
    node.style.opacity = "0";
    node.style.transform = "translateY(6px)";
    node.style.transition = "opacity 180ms ease, transform 180ms ease";
    setTimeout(() => node.remove(), 220);
  }, timeout);
}

// ------------------------------------------------------------------ modal
export function modal({ title, body, actions = [], wide = false }) {
  const backdrop = el("div", { class: "modal-backdrop is-open", role: "dialog", "aria-modal": "true" });
  const close = () => {
    backdrop.remove();
    document.removeEventListener("keydown", onKey);
  };
  const onKey = (event) => { if (event.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  const footer = el("div", { class: "modal__actions" });
  actions.forEach((action) => {
    footer.append(el("button", {
      class: "btn " + (action.variant ? "btn--" + action.variant : "btn--ghost"),
      text: action.label,
      onclick: async () => {
        if (action.onClick) {
          const keep = await action.onClick();
          if (keep === false) return;
        }
        close();
      },
    }));
  });
  const panel = el("div", { class: "modal" + (wide ? " modal--wide" : "") }, [
    el("h3", { class: "modal__title", text: title }),
    el("div", { class: "modal__body" }, [typeof body === "string" ? el("p", { text: body }) : body]),
    footer,
  ]);
  backdrop.append(panel);
  backdrop.addEventListener("mousedown", (event) => { if (event.target === backdrop) close(); });
  document.body.append(backdrop);
  const focusable = panel.querySelector("input, textarea, select, button");
  if (focusable) setTimeout(() => focusable.focus(), 30);
  return { close, panel };
}

export function confirmDialog(title, body, confirmLabel = "确定") {
  return new Promise((resolve) => {
    modal({
      title,
      body,
      actions: [
        { label: "取消", variant: "ghost", onClick: () => resolve(false) },
        { label: confirmLabel, variant: "primary", onClick: () => resolve(true) },
      ],
    });
  });
}

export function promptDialog({ title, label, value = "", placeholder = "", multiline = false, confirmLabel = "保存" }) {
  return new Promise((resolve) => {
    const input = multiline
      ? el("textarea", { class: "textarea", placeholder, rows: 5 })
      : el("input", { class: "input", placeholder });
    input.value = value;
    const field = el("div", { class: "field" }, [el("label", { class: "label", text: label }), input]);
    modal({
      title,
      body: field,
      actions: [
        { label: "取消", variant: "ghost", onClick: () => resolve(null) },
        { label: confirmLabel, variant: "primary", onClick: () => resolve(input.value.trim()) },
      ],
    });
    setTimeout(() => input.focus(), 40);
  });
}

// ------------------------------------------------------------------ states
export function skeletonCards(count = 6) {
  const wrap = el("div", { class: "projects" });
  for (let i = 0; i < count; i += 1) wrap.append(el("div", { class: "skeleton sk-card" }));
  return wrap;
}

export function skeletonLines(count = 5) {
  const wrap = el("div", { style: { padding: "8px 0" } });
  for (let i = 0; i < count; i += 1) {
    wrap.append(el("div", {
      class: "skeleton sk-line",
      style: { width: (100 - i * 9) + "%" },
    }));
  }
  return wrap;
}

export function emptyState({ icon = "◌", title, hint, action }) {
  const node = el("div", { class: "empty" }, [
    el("div", { class: "empty__icon", text: icon }),
    el("div", { class: "empty__title", text: title }),
    hint ? el("p", { class: "empty__hint", text: hint }) : null,
  ]);
  if (action) {
    node.append(el("button", {
      class: "btn btn--primary",
      text: action.label,
      onclick: action.onClick,
    }));
  }
  return node;
}

export function errorState(error, retry) {
  const node = el("div", { class: "banner banner--error" }, [
    el("div", { style: { flex: "1" } }, [
      el("strong", { text: "出错了 · " + (error.code || "ERROR") }),
      el("div", { class: "small", text: error.message || String(error) }),
    ]),
  ]);
  if (retry) node.append(el("button", { class: "btn btn--sm", text: "重试", onclick: retry }));
  return node;
}

export function tag(text, kind) {
  return el("span", { class: "tag" + (kind ? " tag--" + kind : ""), text });
}

export function statusTag(status) {
  const map = {
    draft: ["草稿", ""], planning: ["规划中", "accent"], writing: ["写作中", "warn"],
    done: ["已完成", "ok"], failed: ["失败", "danger"], queued: ["排队中", ""],
    running: ["执行中", "warn"], paused: ["已暂停", ""], cancelled: ["已取消", ""],
    planned: ["待写", ""], ready: ["已成稿", "ok"], reviewed: ["已审校", "ok"],
    applied: ["已应用", "ok"], pending: ["待裁决", "warn"], conflict: ["有冲突", "danger"],
    rejected: ["已拒绝", ""], paid_off: ["已回收", "ok"], planted: ["已埋设", "warn"],
    reinforced: ["已强化", "accent"], abandoned: ["已放弃", ""], reserved: ["续作预留", ""],
    deleted: ["已删除", ""],
  };
  const [label, kind] = map[status] || [status || "—", ""];
  return tag(label, kind);
}

export function progressBar(done, total) {
  const percent = total ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return el("div", { class: "progress", role: "progressbar", "aria-valuenow": percent,
    "aria-valuemin": "0", "aria-valuemax": "100" }, [
    el("i", { style: { width: percent + "%" } }),
  ]);
}
