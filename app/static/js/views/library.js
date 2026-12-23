/** Library: overview stats, status filters, project cards, search, import legacy works, export & share. */
import { api } from "../api.js";
import { el, toast, emptyState, errorState, skeletonCards, fmtWords, fmtTime,
         statusTag, confirmDialog, modal } from "../ui.js";
import { navigate } from "../app.js";
import { waitForTask } from "./creator.js";

const STATUS_FILTERS = [
  ["", "全部"], ["draft", "草稿"], ["planning", "规划中"],
  ["writing", "写作中"], ["done", "已完成"],
];

export async function renderLibrary(view, appState) {
  const head = el("div", { class: "page-head" }, [
    el("div", { class: "row", style: { justifyContent: "space-between", alignItems: "flex-end" } }, [
      el("div", {}, [
        el("h1", { class: "page-head__title", text: "作品库" }),
        el("p", { class: "page-head__sub", text: "所有作品都存在本地数据库；旧版 works_library 可以一键导入，继续阅读与导出。" }),
      ]),
      el("div", { class: "row" }, [
        el("button", { class: "btn", text: "导入旧版作品", onclick: openImport }),
        el("button", { class: "btn btn--primary", text: "新建作品", onclick: () => navigate("creator") }),
      ]),
    ]),
  ]);

  const statsBox = el("div", { class: "stat-grid" });
  const search = el("input", {
    class: "input", placeholder: "搜索标题…（按 / 聚焦）", style: { maxWidth: "320px" },
    "aria-label": "搜索作品标题",
  });
  const filterBox = el("div", { class: "chip-list mt-4", "aria-label": "按状态筛选" });
  const grid = el("div", { class: "projects mt-5" });
  const body = el("div", { class: "page-body" }, [
    statsBox,
    el("div", { class: "row mt-5" }, [search]),
    filterBox,
    grid,
  ]);
  view.append(head, body);

  let cache = [];
  let activeStatus = "";

  function paintStats() {
    const total = cache.length;
    const words = cache.reduce((sum, item) => sum + (item.word_count || 0), 0);
    const done = cache.filter((item) => item.status === "done").length;
    const writing = cache.filter((item) => item.status === "writing").length;
    statsBox.innerHTML = "";
    statsBox.append(
      statCell("作品", String(total), total ? "本地数据库" : "还没有作品"),
      statCell("累计字数", fmtWords(words), "当前版本正文字数合计"),
      statCell("已完稿", String(done), done ? "全部章节已写完" : "暂无完稿作品"),
      statCell("写作中", String(writing), writing ? "有章节在写" : "暂无进行中"),
    );
  }

  function paintFilters() {
    filterBox.innerHTML = "";
    STATUS_FILTERS.forEach(([value, label]) => {
      const count = value ? cache.filter((item) => item.status === value).length : cache.length;
      filterBox.append(el("button", {
        class: "chip" + (value === activeStatus ? " is-active" : ""),
        text: label + (count ? "  " + count : ""),
        onclick: () => { activeStatus = value; paintFilters(); paint(); },
      }));
    });
  }

  const paint = () => {
    const keyword = search.value.trim().toLowerCase();
    const items = cache
      .filter((project) => !keyword || (project.title || "").toLowerCase().includes(keyword))
      .filter((project) => !activeStatus || project.status === activeStatus)
      .sort((a, b) => new Date(b.updated_at || 0) - new Date(a.updated_at || 0));
    grid.innerHTML = "";
    if (!items.length) {
      const filtered = cache.length > 0;
      grid.append(emptyState({
        icon: "📖", title: filtered ? "没有匹配的作品" : "还没有作品",
        hint: filtered ? "换个关键词，或切回「全部」状态筛选。" : "从一个题材开始，让 AI 写出第一稿；也可以导入旧版 works_library。",
        action: filtered
          ? { label: "查看全部作品", onClick: () => { search.value = ""; activeStatus = ""; paintFilters(); paint(); } }
          : { label: "新建作品", onClick: () => navigate("creator") },
      }));
      return;
    }
    items.forEach((project) => grid.append(card(project)));
  };

  search.addEventListener("input", paint);
  grid.append(skeletonCards(6));

  async function load() {
    try {
      const payload = await api.listProjects({ page_size: 100 });
      cache = payload.items || [];
      paintStats();
      paintFilters();
      paint();
    } catch (error) {
      grid.innerHTML = "";
      grid.append(errorState(error, load));
    }
  }

  function card(project) {
    const total = project.chapter_count || project.target_chapters || 0;
    const written = project.written_count || 0;
    const percent = total ? Math.round((written / total) * 100) : 0;
    return el("article", { class: "project-card", title: project.title, onclick: () => navigate("studio", { id: project.id }) }, [
      el("div", { class: "row", style: { justifyContent: "space-between" } }, [
        el("h3", { class: "project-card__title", text: project.title }),
        statusTag(project.status),
      ]),
      el("p", { class: "project-card__topic", text: project.topic || project.synopsis || "暂无简介" }),
      el("div", { class: "project-card__bar" }, [el("i", { style: { width: percent + "%" } })]),
      el("div", { class: "project-card__meta" }, [
        el("span", { text: written + "/" + total + " 章" }),
        el("span", { text: fmtWords(project.word_count || 0) }),
        el("span", { text: fmtTime(project.updated_at) }),
      ]),
      el("div", { class: "row", style: { gap: "6px" }, onclick: (event) => event.stopPropagation() }, [
        el("button", { class: "btn btn--sm", text: "继续写作", onclick: () => navigate("studio", { id: project.id }) }),
        el("button", { class: "btn btn--sm btn--ghost", text: "导出", onclick: () => exportProject(project) }),
        el("button", { class: "btn btn--sm btn--ghost", text: "分享", onclick: () => shareProject(project) }),
        el("button", {
          class: "btn btn--sm btn--ghost", text: "删除", style: { color: "var(--danger)" },
          onclick: () => removeProject(project),
        }),
      ]),
    ]);
  }

  async function exportProject(project) {
    try {
      const task = await api.startExport(project.id);
      toast("正在打包…", "info");
      await waitForTask(task.task_id);
      window.location.href = api.exportDownloadUrl(task.task_id);
    } catch (error) {
      toast("导出失败：" + error.message, "error");
    }
  }

  async function shareProject(project) {
    try {
      const link = await api.createShare(project.id);
      const input = el("input", { class: "input", value: link.url, readonly: true });
      modal({
        title: "分享只读链接",
        body: el("div", {}, [
          el("p", { class: "small muted", text: "任何拿到链接的人都可以只读浏览已完成章节。链接默认 7 天有效。" }),
          input,
        ]),
        actions: [
          { label: "复制链接", variant: "primary", onClick: () => { input.select(); navigator.clipboard?.writeText(link.url); toast("已复制", "ok"); return false; } },
          { label: "关闭", variant: "ghost" },
        ],
      });
    } catch (error) {
      toast("创建分享链接失败：" + error.message, "error");
    }
  }

  async function removeProject(project) {
    if (!(await confirmDialog("删除作品", "将软删除《" + project.title + "》，数据仍保留在数据库中，可联系管理员恢复。", "删除"))) return;
    try {
      await api.deleteProject(project.id);
      toast("已删除", "ok");
      load();
    } catch (error) {
      toast(error.message, "error");
    }
  }

  async function openImport() {
    const panel = el("div", {}, [el("p", { class: "small muted", text: "扫描 works_library/ 目录中的旧版 Markdown 作品。" })]);
    const result = el("div", { class: "mt-3" });
    const dialog = modal({
      title: "导入旧版作品",
      body: el("div", {}, [panel, result]),
      actions: [
        { label: "取消", variant: "ghost" },
        { label: "开始导入", variant: "primary", onClick: async () => {
          try {
            const report = await api.runImport(null);
            toast("已导入 " + ((report.report.projects || []).length) + " 部作品", "ok");
            load();
          } catch (error) { toast("导入失败：" + error.message, "error"); return false; }
        } },
      ],
      wide: true,
    });
    try {
      const plan = await api.scanImports(null);
      result.innerHTML = "";
      if (!plan.projects.length) {
        result.append(el("div", { class: "banner banner--warn" }, [
          el("div", { text: "没有发现可导入的作品。可在 works_library/novel/<作品名>/ 下放置 Markdown 章节后重试。" }),
        ]));
        return dialog;
      }
      result.append(el("div", { class: "small muted", text: "发现 " + plan.projects.length + " 部作品：" }));
      plan.projects.forEach((item) => result.append(el("div", { class: "task" }, [
        el("div", { class: "task__body" }, [
          el("div", { class: "task__title", text: item.name }),
          el("div", { class: "small muted", text: item.kind + " · " + item.chapters + " 章" +
            (item.imported_project_id ? " · 已导入" : "") }),
        ]),
        statusTag(item.imported_project_id ? "done" : "planned"),
      ])));
    } catch (error) {
      result.innerHTML = "";
      result.append(errorState(error));
    }
    return dialog;
  }

  function onLibraryKey(event) {
    const tagName = (event.target.tagName || "").toLowerCase();
    if (tagName === "input" || tagName === "textarea" || event.target.isContentEditable) return;
    if (event.key === "/") {
      event.preventDefault();
      search.focus();
      search.select();
    }
  }
  document.addEventListener("keydown", onLibraryKey);

  await load();
  return () => { document.removeEventListener("keydown", onLibraryKey); };
}

function statCell(label, value, hint) {
  return el("div", { class: "stat" }, [
    el("div", { class: "stat__label", text: label }),
    el("div", { class: "stat__value", text: value }),
    el("div", { class: "stat__hint", text: hint }),
  ]);
}
