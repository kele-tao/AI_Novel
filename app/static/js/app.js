/**
 * App shell: state, hash router, sidebar, theme, live event stream.
 * Views are ES modules under ./views — no bundler, no CDN.
 */
import { api, connectEvents, ApiError } from "./api.js";
import { $, $$, el, toast, modal } from "./ui.js";
import { renderCreator } from "./views/creator.js";
import { renderLibrary } from "./views/library.js";
import { renderStudio } from "./views/studio.js";
import { renderConsole } from "./views/console.js";
import { renderStats } from "./views/stats.js";

export const state = {
  config: null,
  health: null,
  projects: [],
  currentProject: null,
  currentChapterId: null,
  tasks: [],
  events: [],
  route: { name: "library", params: {} },
  listeners: new Set(),
};

export function subscribe(fn) {
  state.listeners.add(fn);
  return () => state.listeners.delete(fn);
}

export function notify(reason = "update") {
  state.listeners.forEach((fn) => {
    try { fn(reason, state); } catch (error) { console.error(error); }
  });
}

export function navigate(name, params = {}) {
  const query = new URLSearchParams(params).toString();
  const hash = "#/" + name + (query ? "?" + query : "");
  if (location.hash === hash) {
    handleRoute();
  } else {
    location.hash = hash;
  }
}

function parseHash() {
  const raw = (location.hash || "#/library").replace(new RegExp("^#/?"), "");
  const [path, query] = raw.split("?");
  const params = {};
  new URLSearchParams(query || "").forEach((value, key) => { params[key] = value; });
  const [name, ...rest] = path.split("/").filter(Boolean);
  if (rest.length) params.id = rest[0];
  return { name: name || "library", params };
}

const ROUTES = {
  creator: renderCreator,
  library: renderLibrary,
  studio: renderStudio,
  console: renderConsole,
  stats: renderStats,
};

const NAV = [
  { section: "创作" },
  { name: "creator", label: "新建作品", icon: "plus" },
  { name: "library", label: "作品库", icon: "book" },
  { section: "工作台" },
  { name: "studio", label: "写作台", icon: "pen" },
  { name: "console", label: "任务控制台", icon: "terminal" },
  { name: "stats", label: "用量与设置", icon: "chart" },
];

const ICONS = {
  plus: '<path d="M12 5v14M5 12h14"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
  pen: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
  terminal: '<path d="M3 5h18v14H3z"/><path d="M7 9l3 3-3 3M13 15h4"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 14l4-4 4 4 5-7"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19"/>',
  moon: '<path d="M21 12.8A8.5 8.5 0 1 1 11.2 3a6.6 6.6 0 0 0 9.8 9.8z"/>',
};

function icon(name) {
  return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICONS[name] || "") + "</svg>";
}

// ------------------------------------------------------------------- chrome
function buildShell() {
  const nav = el("nav", { class: "nav" });
  NAV.forEach((item) => {
    if (item.section) {
      nav.append(el("div", { class: "nav__section", text: item.section }));
      return;
    }
    const button = el("button", {
      class: "nav__item",
      dataset: { nav: item.name },
      title: item.label,
      "aria-label": item.label,
      html: icon(item.icon) + '<span class="nav__label">' + item.label + "</span>",
      onclick: () => navigate(item.name),
    });
    nav.append(button);
  });

  const sidebar = el("aside", { class: "sidebar", "aria-label": "主导航" }, [
    el("div", { class: "brand" }, [
      el("div", { class: "brand__seal", text: "墨" }),
      el("div", { class: "brand__text" }, [
        el("div", { class: "brand__name", text: "AI Novelist" }),
        el("div", { class: "brand__sub", text: "Writer's Atelier" }),
      ]),
    ]),
    nav,
    el("div", { class: "sidebar__foot" }, [
      el("div", { class: "sidebar__meta", id: "status-line" }, [
        el("span", { class: "dot", id: "status-dot" }),
        el("span", { id: "status-text", text: "正在连接…" }),
      ]),
      el("button", {
        class: "nav__item", id: "theme-toggle",
        html: icon("moon") + '<span class="nav__label" id="theme-label">深色模式</span>',
        onclick: toggleTheme,
      }),
    ]),
  ]);

  const topbar = el("header", { class: "topbar" }, [
    el("div", { class: "topbar__crumb", id: "crumb", text: "" }),
    el("div", { class: "topbar__spacer" }),
    el("button", {
      class: "btn btn--sm btn--ghost", text: "快捷键 ?",
      onclick: showShortcuts, title: "查看键盘快捷键",
    }),
  ]);

  const main = el("main", { class: "main", id: "main" }, [topbar, el("div", { class: "view", id: "view" })]);
  const shell = el("div", { class: "shell" }, [sidebar, main]);
  document.body.innerHTML = "";
  document.body.append(shell);
}

function showShortcuts() {
  modal({
    title: "键盘快捷键",
    body: el("div", { style: { lineHeight: "2" }, html:
      "<div><kbd>g</kbd> <kbd>l</kbd> 作品库 · <kbd>g</kbd> <kbd>c</kbd> 新建 · <kbd>g</kbd> <kbd>s</kbd> 写作台 · <kbd>g</kbd> <kbd>t</kbd> 任务</div>" +
      "<div><kbd>?</kbd> 快捷键 · <kbd>Esc</kbd> 关闭弹窗 · <kbd>d</kbd> 切换深浅色</div>" +
      "<div><kbd>[</kbd> / <kbd>]</kbd> 写作台上一章 / 下一章 · <kbd>/</kbd> 聚焦作品搜索</div>" +
      "<div><kbd>Ctrl</kbd>+<kbd>Enter</kbd> 提交表单</div>" }),
    actions: [{ label: "知道了", variant: "primary" }],
  });
}

function toggleTheme() {
  const current = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = current;
  localStorage.setItem("ai-novel-theme", current);
  const label = $("#theme-label");
  if (label) label.textContent = current === "dark" ? "浅色模式" : "深色模式";
}

function updateChrome() {
  $$(".nav__item[data-nav]").forEach((node) => {
    node.classList.toggle("is-active", node.dataset.nav === state.route.name);
  });
  const crumb = $("#crumb");
  if (crumb) {
    const map = {
      creator: "创作 / 新建作品", library: "创作 / 作品库",
      studio: "工作台 / 写作台", console: "工作台 / 任务控制台",
      stats: "工作台 / 用量与设置",
    };
    let label = map[state.route.name] || "";
    if (state.route.name === "studio" && state.currentProject?.title) {
      label += " / 《" + state.currentProject.title + "》";
    }
    crumb.textContent = label;
  }
  const text = $("#status-text");
  const dot = $("#status-dot");
  if (text && state.health) {
    const running = state.health.worker && state.health.worker.running;
    const depth = (state.health.queue || {}).depth || 0;
    text.textContent = (state.health.mock_mode ? "本地模拟模型" : "真实模型") +
      (running ? " · worker 运行中" : " · worker 未运行") + (depth ? " · 队列 " + depth : "");
    if (dot) dot.className = "dot " + (running ? (depth ? "dot--busy" : "dot--ok") : "");
  }
}

// ------------------------------------------------------------------- router
let cleanup = null;
async function handleRoute() {
  state.route = parseHash();
  if (!ROUTES[state.route.name]) state.route.name = "library";
  const view = $("#view");
  if (!view) return;
  if (typeof cleanup === "function") { try { cleanup(); } catch { /* ignore */ } cleanup = null; }
  view.className = "view" + (state.route.name === "studio" ? " view--flush" : "");
  view.innerHTML = "";
  const render = ROUTES[state.route.name];
  try {
    const result = await render(view, state);
    if (typeof result === "function") cleanup = result;
  } catch (error) {
    console.error(error);
    view.append(el("div", { class: "banner banner--error" }, [
      el("div", { text: "页面加载失败：" + (error.message || error) }),
    ]));
  }
  updateChrome();
  window.scrollTo({ top: 0 });
}

// ------------------------------------------------------------------- events
function wireEvents() {
  connectEvents((type, payload) => {
    // Keep a bounded ring buffer so views (task console) can render the real feed.
    state.events.push({ type, payload: payload || {}, at: Date.now() });
    if (state.events.length > 200) state.events.splice(0, state.events.length - 200);
    if (type === "task_done" || type === "task_failed") {
      refreshHealth();
      notify("task");
      if (type === "task_done") toast("任务完成", "ok");
      if (type === "task_failed") toast("任务失败：" + (payload.message || ""), "error", 6000);
    } else if (type.startsWith("task_")) {
      refreshHealth();
      notify("task");
    } else {
      notify("event");
    }
  });
  setInterval(refreshHealth, 15000);
}

async function refreshHealth() {
  try {
    state.health = await api.health();
    updateChrome();
  } catch { /* offline is fine, UI stays put */ }
}

function wireKeyboard() {
  let pending = null;
  document.addEventListener("keydown", (event) => {
    const tag = (event.target.tagName || "").toLowerCase();
    const typing = tag === "input" || tag === "textarea" || event.target.isContentEditable;
    if (typing) return;
    if (event.key === "?") { event.preventDefault(); showShortcuts(); return; }
    if (event.key === "d") { toggleTheme(); return; }
    if (pending === "g") {
      pending = null;
      const map = { l: "library", c: "creator", t: "console", s: "studio" };
      if (map[event.key]) navigate(map[event.key]);
      return;
    }
    if (event.key === "g") pending = "g";
  });
}

// ------------------------------------------------------------------- boot
export async function boot() {
  const saved = localStorage.getItem("ai-novel-theme");
  if (saved) document.documentElement.dataset.theme = saved;
  if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches && !saved) {
    document.documentElement.dataset.theme = "dark";
  }
  buildShell();
  const label = $("#theme-label");
  if (label) label.textContent = document.documentElement.dataset.theme === "dark" ? "浅色模式" : "深色模式";
  try {
    state.config = await api.config();
  } catch (error) {
    console.error(error);
    toast("无法读取配置：" + error.message, "error", 6000);
  }
  await refreshHealth();
  window.addEventListener("hashchange", handleRoute);
  wireKeyboard();
  wireEvents();
  await handleRoute();
}

window.addEventListener("error", (event) => {
  if (event.error instanceof ApiError) toast(event.error.message, "error");
});

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  if (reason instanceof ApiError) {
    toast(reason.message + (reason.code ? "（" + reason.code + "）" : ""), "error", 5000);
    event.preventDefault();
  }
});

boot();
