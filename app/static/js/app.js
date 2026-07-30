/* ============================================================
 *  AI Novelist v3 — front-end controller
 *
 *  v3 highlights:
 *    * SSE-driven live "Console" view — watch AI write in real time
 *    * Per-chapter retry / regenerate (right in the file tree)
 *    * Live outline editing mid-run
 *    * Live worldview editor (consoel side panel)
 *    * Pomodoro timer
 *    * Topic seeds + template picker in the creator
 *    * Library search
 *    * Single-chapter export (md / txt / docx)
 *    * Cost estimate on the stats page
 *    * Public share link
 *    * Showcase paragraph rewrite
 *    * Keyboard shortcuts
 *    * Theme follows system by default, manual override persisted
 * ============================================================ */

let currentLang = localStorage.getItem("ai-novel-lang") || "zh";
let isShowcaseRunning = false;
let typewriterTimeout = null;
let tokenChart = null;
let lastCompletedCount = 0;
let currentPreview = null;   // {type, project, currentFile}
let currentConfig = null;    // /api/config payload
let activeConsoleTask = null;
let consoleChapterBuffer = "";

// EventBus subscriber id, used so the SSE stream is tied to this client.
const SSE_SUB_ID = (crypto.randomUUID && crypto.randomUUID()) || String(Math.random());

// ---------- API helper ----------
async function api(path, opts = {}) {
    try {
        const res = await fetch(path, opts);
        if (!res.ok) {
            const err = await res.json().catch(() => ({ error: res.statusText }));
            throw new Error(err.error || res.statusText);
        }
        return await res.json();
    } catch (e) {
        toast(e.message, "error");
        hideLoader();
        return null;
    }
}

// ---------- Toast / Modal / Loader / Prompt ----------
function toast(msg, kind = "info") {
    const host = document.getElementById("toast-host");
    const el = document.createElement("div");
    el.className = "toast" + (kind === "success" ? " is-success" : kind === "error" ? " is-error" : " is-info");
    el.textContent = msg;
    host.appendChild(el);
    setTimeout(() => el.remove(), 4000);
}

function showLoader(text) {
    document.getElementById("loader-text").textContent = text;
    document.getElementById("loader").classList.add("is-open");
}
function hideLoader() { document.getElementById("loader").classList.remove("is-open"); }

function confirmDialog(title, body) {
    return new Promise((resolve) => {
        const m = document.getElementById("modal");
        document.getElementById("modal-title").textContent = title;
        document.getElementById("modal-body").textContent = body;
        const ok = document.getElementById("modal-confirm");
        const cancel = document.getElementById("modal-cancel");
        const cleanup = (val) => {
            m.classList.remove("is-open");
            ok.removeEventListener("click", okFn);
            cancel.removeEventListener("click", cancelFn);
            resolve(val);
        };
        const okFn = () => cleanup(true);
        const cancelFn = () => cleanup(false);
        ok.addEventListener("click", okFn);
        cancel.addEventListener("click", cancelFn);
        m.classList.add("is-open");
    });
}

function promptDialog(title, fields) {
    // fields = [{ name, label, type, value }]
    return new Promise((resolve) => {
        const m = document.getElementById("prompt-modal");
        document.getElementById("prompt-title").textContent = title;
        const body = document.getElementById("prompt-body");
        body.innerHTML = "";
        const inputs = {};
        fields.forEach((f) => {
            const wrap = document.createElement("div");
            wrap.style.marginBottom = "12px";
            const label = document.createElement("label");
            label.className = "label";
            label.textContent = f.label;
            wrap.appendChild(label);
            let el;
            if (f.type === "textarea") {
                el = document.createElement("textarea");
                el.className = "textarea";
                el.style.minHeight = "300px";
            } else {
                el = document.createElement("input");
                el.className = "input";
                el.type = f.type || "text";
            }
            el.value = f.value || "";
            wrap.appendChild(el);
            body.appendChild(wrap);
            inputs[f.name] = el;
        });
        const ok = document.getElementById("prompt-confirm");
        const cancel = document.getElementById("prompt-cancel");
        const cleanup = (val) => {
            m.classList.remove("is-open");
            ok.removeEventListener("click", okFn);
            cancel.removeEventListener("click", cancelFn);
            resolve(val);
        };
        const okFn = () => {
            const out = {};
            for (const k in inputs) out[k] = inputs[k].value;
            cleanup(out);
        };
        const cancelFn = () => cleanup(null);
        ok.addEventListener("click", okFn);
        cancel.addEventListener("click", cancelFn);
        m.classList.add("is-open");
    });
}

// ---------- View routing ----------
function switchView(name) {
    document.querySelectorAll(".view-panel").forEach((p) => p.classList.remove("is-active"));
    document.querySelectorAll(".nav__item").forEach((n) => n.classList.remove("is-active"));
    const panel = document.getElementById("view-" + name);
    if (panel) panel.classList.add("is-active");
    const nav = document.querySelector(`.nav__item[data-view="${name}"]`);
    if (nav) nav.classList.add("is-active");
    if (name !== "showcase") stopShowcase();
    if (name === "library") loadLibrary();
    if (name === "worldview") loadWorldviewProjects();
    if (name === "mind_library") loadMindLibraryProjects();
    if (name === "queue") loadTaskQueue();
    if (name === "showcase") loadShowcaseProjects();
    if (name === "stats") loadTokenStats();
    if (name === "console") refreshConsolePicker();
}
document.querySelectorAll(".nav__item").forEach((n) =>
    n.addEventListener("click", (e) => { e.preventDefault(); switchView(n.dataset.view); })
);

// ---------- Creator ----------
let currentTemplate = null;

function renderTemplateGrid(templates) {
    const host = document.getElementById("template-grid");
    host.innerHTML = "";
    templates.forEach((tpl) => {
        const card = document.createElement("div");
        card.className = "template-card" + (currentTemplate?.id === tpl.id ? " is-selected" : "");
        card.dataset.id = tpl.id;
        const iconHtml = tpl.icon
            ? `<img class="template-card__icon" src="/static/img/icon-${escapeHtml(tpl.icon)}.png" alt="" loading="lazy">`
            : `<div class="template-card__icon">✦</div>`;
        card.innerHTML = `
            ${iconHtml}
            <div class="template-card__name">${escapeHtml(tpl.name[currentLang] || tpl.name.zh)}</div>
            <div class="template-card__desc">${escapeHtml(tpl.description[currentLang] || tpl.description.zh)}</div>
        `;
        card.addEventListener("click", () => {
            currentTemplate = tpl;
            document.getElementById("chapters").value = tpl.chapters;
            document.getElementById("word_count").value = tpl.word_count;
            renderTemplateGrid(templates);
        });
        host.appendChild(card);
    });
}

function renderSeedList(seeds) {
    const host = document.getElementById("seed-list");
    host.innerHTML = "";
    seeds.forEach((s) => {
        const chip = document.createElement("span");
        chip.className = "seed-chip";
        chip.textContent = s.length > 28 ? s.slice(0, 28) + "…" : s;
        chip.title = s;
        chip.addEventListener("click", () => {
            document.getElementById("topic").value = s;
            document.getElementById("topic").focus();
        });
        host.appendChild(chip);
    });
    const random = document.createElement("span");
    random.className = "seed-chip";
    random.style.background = "var(--vermilion-100)";
    random.style.color = "var(--vermilion-500)";
    random.textContent = "🎲 随机";
    random.addEventListener("click", () => {
        const s = seeds[Math.floor(Math.random() * seeds.length)];
        document.getElementById("topic").value = s;
    });
    host.appendChild(random);
}

function toggleCreatorOptions() {
    const type = document.getElementById("outline_type").value;
    document.getElementById("novel-options").style.display = type === "novel" ? "" : "none";
    document.getElementById("sections-container").style.display = type === "course" ? "" : "none";
}
document.getElementById("outline_type").addEventListener("change", toggleCreatorOptions);

document.getElementById("generate-outline-btn").addEventListener("click", async () => {
    const topic = document.getElementById("topic").value.trim();
    if (!topic) { toast(t("alert_enter_topic"), "error"); return; }
    showLoader(t("loader_generating_outline"));
    const data = {
        topic,
        outline_type: document.getElementById("outline_type").value,
        chapters: +document.getElementById("chapters").value,
        sections: +document.getElementById("sections").value,
        word_count: +document.getElementById("word_count").value,
    };
    const result = await api("/generate-outline", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
    });
    hideLoader();
    if (result?.outline) {
        document.getElementById("outline-preview").textContent = result.outline;
        document.getElementById("outline-edit").value = result.outline;
        document.getElementById("outline-preview-container").classList.remove("hide");
    }
});

document.getElementById("edit-outline-btn").addEventListener("click", () => {
    const preview = document.getElementById("outline-preview");
    const edit = document.getElementById("outline-edit");
    const editing = edit.classList.toggle("hide");
    preview.classList.toggle("hide", !editing);
    if (!editing) edit.value = preview.textContent;
});

document.getElementById("start-generation-btn").addEventListener("click", async () => {
    const preview = document.getElementById("outline-preview");
    const edit = document.getElementById("outline-edit");
    if (!edit.classList.contains("hide")) preview.textContent = edit.value;

    const task = {
        original_topic: document.getElementById("topic").value.trim(),
        outline: preview.textContent,
        outline_type: document.getElementById("outline_type").value,
        word_count: +document.getElementById("word_count").value,
        template_id: currentTemplate?.id || null,
    };
    showLoader(t("loader_adding_task"));
    const result = await api("/start-task", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(task),
    });
    hideLoader();
    if (result?.status === "success") {
        if (result.warning) {
            toast(t("alert_task_duplicate"), "info");
        } else {
            toast(t("alert_task_added"), "success");
        }
        document.getElementById("topic").value = "";
        document.getElementById("outline-preview-container").classList.add("hide");
        activeConsoleTask = result.task_id;
        switchView("console");
    } else if (result?.error) {
        toast(t("alert_task_creation_failed") + "：" + result.error, "error");
    }
});

// ---------- Library ----------
async function loadLibrary() {
    const data = await api("/library");
    renderLibrary(data);
}

function renderLibrary(data) {
    const grid = document.getElementById("library-grid");
    const empty = document.getElementById("library-empty");
    const search = (document.getElementById("library-search")?.value || "").toLowerCase().trim();
    grid.innerHTML = "";
    const items = [];
    (data?.course || []).forEach((p) => items.push({ name: p, kind: "course" }));
    (data?.novel || []).forEach((p) => items.push({ name: p, kind: "novel" }));
    const filtered = search ? items.filter((it) => it.name.toLowerCase().includes(search)) : items;
    if (filtered.length === 0) {
        empty.classList.remove("hide");
        grid.appendChild(empty);
        return;
    }
    empty.classList.add("hide");
    filtered.forEach(({ name, kind }) => {
        const card = document.createElement("div");
        card.className = "project-card card--hover";
        const safeName = escapeHtml(name);
        card.innerHTML = `
            <div class="project-card__type">${kind === "course" ? t("option_course") : t("option_novel")}</div>
            <div class="project-card__name" title="${safeName}">${safeName}</div>
            <div class="project-card__meta">${kind === "novel" ? "📖" : "🎓"}</div>
        `;
        card.addEventListener("click", () => openProject(kind, name));
        grid.appendChild(card);
    });
}

document.getElementById("library-search")?.addEventListener("input", () => {
    api("/library").then(renderLibrary);
});

async function openProject(type, project) {
    showLoader(t("loader_loading_project"));
    const data = await api(`/library/${type}/${project}`);
    hideLoader();
    if (!data) return;
    currentPreview = { type, project };
    document.getElementById("preview-title").textContent = (type === "novel" ? "📖 " : "🎓 ") + data.name;
    document.getElementById("download-zip-btn").href = `/download/zip/${type}/${data.name}`;
    document.getElementById("share-link-btn").classList.toggle("hide", type !== "novel");

    const tree = document.getElementById("preview-file-tree");
    tree.innerHTML = "";
    if (type === "novel") {
        data.tree.forEach((f, i) => addTreeItem(f, f, i));
    } else {
        for (const [chap, files] of Object.entries(data.tree)) {
            const h = document.createElement("div");
            h.style.cssText = "font-weight:600; color:var(--ink-700); padding:6px 10px; margin-top:8px;";
            h.textContent = "📁 " + chap;
            tree.appendChild(h);
            files.forEach((f) => addTreeItem(f, `${chap}/${f}`));
        }
    }
    document.getElementById("preview-content").innerHTML = `<span class="muted">${t("preview_select_file")}</span>`;
    switchView("preview");
}

function addTreeItem(label, path, index) {
    const a = document.createElement("div");
    a.className = "tree-item";
    a.dataset.path = path;
    a.dataset.index = index ?? "";
    a.innerHTML = `<span class="tree-item__title">${escapeHtml(label.replace(/\.md$/, ""))}</span><span class="tree-item__actions">
        <button class="tree-item__action" data-act="retry" title="${t("preview_retry_btn")}">↻</button>
        <button class="tree-item__action" data-act="export" title="↓">↓</button>
    </span><span class="tree-item__status failed hide">⚠</span>`;
    a.addEventListener("click", (e) => {
        const act = e.target.dataset?.act;
        if (act === "retry") {
            e.stopPropagation();
            retryChapterByPath(path, index);
        } else if (act === "export") {
            e.stopPropagation();
            window.open(`/library/export/${currentPreview.type}/${currentPreview.project}/${encodeURI(path)}?format=md`, "_blank");
        } else {
            loadFile(path, a);
        }
    });
    document.getElementById("preview-file-tree").appendChild(a);
}

async function retryChapterByPath(path, index) {
    if (!currentPreview) return;
    // Find the task id by matching the project.
    const tasks = await api("/tasks");
    const t2 = (tasks || []).find((tk) => tk.topic === currentPreview.project);
    if (!t2) { toast("未找到对应任务", "error"); return; }
    const data = await promptDialog("重写章节", [
        { name: "title", label: "新章节标题（留空 = 仅重跑当前标题）", type: "text", value: path.replace(/^第\d+章-/, "").replace(/\.md$/, "") },
    ]);
    if (!data) return;
    showLoader("正在排队重试…");
    const result = await api(`/tasks/${t2.id}/retry/${index}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: data.title }),
    });
    hideLoader();
    if (result?.message) { toast(t("alert_retry_success"), "success"); activeConsoleTask = t2.id; switchView("console"); }
}

async function loadFile(path, linkEl) {
    if (!currentPreview) return;
    document.querySelectorAll(".tree-item.is-active").forEach((n) => n.classList.remove("is-active"));
    if (linkEl) linkEl.classList.add("is-active");
    currentPreview.currentFile = path;
    const data = await api(`/library/content/${currentPreview.type}/${currentPreview.project}/${encodeURI(path)}`);
    if (data?.content) {
        const prose = document.getElementById("preview-content");
        // Stash the raw markdown so save can preserve formatting.
        prose.dataset.rawContent = data.content;
        prose.innerHTML = formatProse(data.content, path);
        document.getElementById("preview-edit-btn").classList.remove("hide");
        document.getElementById("preview-save-btn").classList.add("hide");
        document.getElementById("preview-cancel-btn").classList.add("hide");
        prose.setAttribute("contenteditable", "false");
        if (data.content.includes("内容生成失败")) {
            linkEl.querySelector(".tree-item__status.failed").classList.remove("hide");
        } else {
            linkEl.querySelector(".tree-item__status.failed").classList.add("hide");
        }
    }
}

function formatProse(md, path) {
    const body = md.replace(/^#.*\n/, "").replace(/^##\s*(.*)$/m, "");
    const meta = `
        <div class="preview-prose__meta">
            <span>${escapeHtml(path.replace(/\.md$/, ""))}</span>
            <span>${body.length} 字</span>
            <span>≈ ${Math.max(1, Math.round(body.length / 300))} 分钟阅读</span>
        </div>
    `;
    return meta + marked.parse(body);
}

document.getElementById("back-to-library-btn").addEventListener("click", () => switchView("library"));

// Preview edit
document.getElementById("preview-edit-btn").addEventListener("click", () => {
    const prose = document.getElementById("preview-content");
    prose.setAttribute("contenteditable", "true");
    prose.focus();
    document.getElementById("preview-edit-btn").classList.add("hide");
    document.getElementById("preview-save-btn").classList.remove("hide");
    document.getElementById("preview-cancel-btn").classList.remove("hide");
});
document.getElementById("preview-cancel-btn").addEventListener("click", () => {
    if (!currentPreview?.currentFile) return;
    loadFile(currentPreview.currentFile, document.querySelector(`.tree-item[data-path="${CSS.escape(currentPreview.currentFile)}"]`));
});
document.getElementById("preview-save-btn").addEventListener("click", async () => {
    if (!currentPreview?.currentFile) return;
    const prose = document.getElementById("preview-content");
    // Build the new content from the displayed (rendered) text but preserve
    // the leading "# Title / ## Chapter" structure so the file stays a valid
    // markdown document on disk. We re-extract those from the raw stash.
    const raw = prose.dataset.rawContent || "";
    const headerMatch = raw.match(/^#.*\n+##[^\n]*\n+/);
    const header = headerMatch ? headerMatch[0] : ("# " + currentPreview.project + "\n\n## " + currentPreview.currentFile.replace(/\.md$/, "") + "\n\n");
    // Get the text content the user actually edited (without the meta block).
    const clone = prose.cloneNode(true);
    clone.querySelectorAll(".preview-prose__meta, .preview-prose__toolbar").forEach((n) => n.remove());
    const body = clone.innerText.trim();
    const content = header + body;
    const result = await api(`/library/content/${currentPreview.type}/${currentPreview.project}/${encodeURI(currentPreview.currentFile)}`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content }),
    });
    if (result?.ok) {
        toast(t("alert_save_success"), "success");
        prose.dataset.rawContent = content;
        prose.innerHTML = formatProse(content, currentPreview.currentFile);
    }
    document.getElementById("preview-edit-btn").classList.remove("hide");
    document.getElementById("preview-save-btn").classList.add("hide");
    document.getElementById("preview-cancel-btn").classList.add("hide");
    prose.setAttribute("contenteditable", "false");
});

// Single-chapter export
document.getElementById("export-md").addEventListener("click", () => exportCurrent("md"));
document.getElementById("export-txt").addEventListener("click", () => exportCurrent("txt"));
document.getElementById("export-docx").addEventListener("click", () => exportCurrent("docx"));
function exportCurrent(fmt) {
    if (!currentPreview?.currentFile) return;
    window.open(`/library/export/${currentPreview.type}/${currentPreview.project}/${encodeURI(currentPreview.currentFile)}?format=${fmt}`, "_blank");
}

// Share link
document.getElementById("share-link-btn").addEventListener("click", async () => {
    if (!currentPreview || currentPreview.type !== "novel") return;
    const result = await api(`/api/share/${encodeURIComponent(currentPreview.project)}`, { method: "POST" });
    if (result?.url) {
        try {
            await navigator.clipboard.writeText(result.url);
            toast(t("alert_share_copied"), "success");
        } catch {
            promptDialog("分享链接", [{ name: "url", label: "复制这个 URL", type: "text", value: result.url }]);
        }
    }
});

// ---------- Worldview ----------
async function loadWorldviewProjects() {
    const sel = document.getElementById("worldview-project-select");
    sel.innerHTML = `<option value="">---</option>`;
    const data = await api("/library");
    (data?.novel || []).forEach((p) => sel.add(new Option(p, p)));
    document.getElementById("worldview-display-container").classList.add("hide");
    document.getElementById("worldview-edit-container").classList.add("hide");
}
document.getElementById("worldview-project-select").addEventListener("change", async (e) => {
    const project = e.target.value;
    const wrap = document.getElementById("worldview-display-container");
    const target = document.getElementById("worldview-content");
    if (!project) { wrap.classList.add("hide"); return; }
    const data = await api(`/api/worldview/${encodeURIComponent(project)}`);
    if (!data?.content) {
        target.innerHTML = `<div class="empty">${t("worldview_empty")}</div>`;
    } else {
        target.innerHTML = renderWorldview(data.content);
    }
    wrap.classList.remove("hide");
    document.getElementById("worldview-edit-container").classList.add("hide");
});

document.getElementById("worldview-edit-btn").addEventListener("click", async () => {
    const project = document.getElementById("worldview-project-select").value;
    if (!project) return;
    const data = await api(`/api/worldview/${encodeURIComponent(project)}`);
    document.getElementById("worldview-edit-textarea").value = data?.content || "";
    document.getElementById("worldview-display-container").classList.add("hide");
    document.getElementById("worldview-edit-container").classList.remove("hide");
});

document.getElementById("worldview-cancel-btn").addEventListener("click", () => {
    document.getElementById("worldview-edit-container").classList.add("hide");
    document.getElementById("worldview-display-container").classList.remove("hide");
});

document.getElementById("worldview-save-btn").addEventListener("click", async () => {
    const project = document.getElementById("worldview-project-select").value;
    const content = document.getElementById("worldview-edit-textarea").value;
    const result = await api(`/api/worldview/${encodeURIComponent(project)}`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content }),
    });
    if (result?.ok) {
        toast(t("alert_save_success"), "success");
        document.getElementById("worldview-edit-container").classList.add("hide");
        document.getElementById("worldview-display-container").classList.remove("hide");
        const data = await api(`/api/worldview/${encodeURIComponent(project)}`);
        document.getElementById("worldview-content").innerHTML = renderWorldview(data.content);
    }
});

function renderWorldview(md) {
    const sections = md.split(/^### /m).slice(1);
    let html = "";
    let characters = [];
    sections.forEach((sec) => {
        const newline = sec.indexOf("\n");
        const title = sec.slice(0, newline).trim();
        const body = sec.slice(newline + 1).trim();
        if (title.includes("主要人物") || title.toLowerCase().includes("character")) {
            characters = body.split("---").map(parseCharacter).filter(Boolean);
        } else {
            html += `<div class="card mb-4">
                <h3 style="font-family: var(--font-serif); margin: 0 0 12px;">${escapeHtml(title)}</h3>
                <div class="muted">${marked.parse(body)}</div>
            </div>`;
        }
    });
    if (characters.length) {
        const charHtml = `<div class="card mb-4">
            <h3 style="font-family: var(--font-serif); margin: 0 0 16px;">主要人物</h3>
            <div style="display:grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 16px;">
                ${characters.map((c) => `
                    <div class="character-card">
                        <div class="character-avatar">${escapeHtml((c["姓名"] || "?").slice(0, 1))}</div>
                        <div class="character-card__name">${escapeHtml(c["姓名"] || "—")}</div>
                        <div class="character-card__role">${escapeHtml(c["身份/背景"] || "")}</div>
                        <div class="character-card__meta">${escapeHtml(c["性格特点"] || "")}</div>
                    </div>
                `).join("")}
            </div>
        </div>`;
        html = charHtml + html;
    }
    return html;
}

function parseCharacter(block) {
    const c = {};
    block.split("\n").forEach((line) => {
        const m = line.match(/^\s*-\s*\*\*(.+?)\*\*\s*[:：]\s*(.+?)\s*$/);
        if (m) c[m[1]] = m[2];
    });
    return c["姓名"] ? c : null;
}

// ---------- Mind Library ----------
async function loadMindLibraryProjects() {
    const sel = document.getElementById("mind-library-project-select");
    sel.innerHTML = `<option value="">---</option>`;
    const data = await api("/library");
    (data?.novel || []).forEach((p) => sel.add(new Option(p, p)));
    document.getElementById("mind-library-display-container").classList.add("hide");
}
document.getElementById("mind-library-project-select").addEventListener("change", async (e) => {
    const project = e.target.value;
    const wrap = document.getElementById("mind-library-display-container");
    const list = document.getElementById("mind-library-list");
    if (!project) { wrap.classList.add("hide"); return; }
    const data = await api(`/api/mind-library/${encodeURIComponent(project)}`);
    if (!data?.library?.length) {
        list.innerHTML = `<div class="empty">${t("mind_library_empty")}</div>`;
    } else {
        list.innerHTML = data.library.map((item, i) => {
            const cls = item.status === "completed" ? "is-done" : (item.status === "current" ? "is-current" : "");
            return `<div class="mind-item ${cls}">
                <div class="mind-item__title">${i + 1}. ${escapeHtml(item.chapter_title || "—")}</div>
                <div class="mind-item__summary">${escapeHtml(item.summary || "")}</div>
            </div>`;
        }).join("");
    }
    wrap.classList.remove("hide");
});

// ---------- Console (live writing room) ----------
async function refreshConsolePicker() {
    const tasks = await api("/tasks");
    const list = document.getElementById("console-picker-list");
    const running = (tasks || []).filter((tk) => tk.status === "running" || tk.status === "paused");
    if (running.length === 0) {
        list.innerHTML = `<span class="muted">没有正在运行的任务。去 <a href="#" onclick="document.querySelector('[data-view=creator]').click(); return false;">创建</a> 一个吧。</span>`;
        document.getElementById("console-stage").classList.add("hide");
        return;
    }
    list.innerHTML = running.map((tk) => `
        <button class="btn ${activeConsoleTask === tk.id ? "btn--primary" : "btn--ghost"}" data-id="${tk.id}">
            ${tk.is_paused ? "⏸" : "▶"} ${escapeHtml(tk.topic)} (${tk.completed_chapters}/${tk.total_chapters})
        </button>
    `).join("");
    list.querySelectorAll("button").forEach((b) => {
        b.addEventListener("click", () => {
            activeConsoleTask = b.dataset.id;
            refreshConsolePicker();
            enterConsole(b.dataset.id);
        });
    });
    if (activeConsoleTask && running.find((tk) => tk.id === activeConsoleTask)) {
        enterConsole(activeConsoleTask);
    } else if (running[0]) {
        activeConsoleTask = running[0].id;
        enterConsole(activeConsoleTask);
    }
}

async function enterConsole(taskId) {
    const stage = document.getElementById("console-stage");
    stage.classList.remove("hide");
    document.getElementById("console-picker").classList.add("hide");

    // Reset the streaming buffer so we don't show stale text from a previous session.
    consoleChapterBuffer = "";

    const tasks = await api("/tasks");
    const task = (tasks || []).find((tk) => tk.id === taskId);
    if (!task) return;
    document.getElementById("console-title").textContent = `《${task.topic}》`;
    document.getElementById("console-stream").innerHTML = `<span class="placeholder">${t("console_waiting")}</span>`;
    document.getElementById("console-mind-status").textContent = task.current_chapter_title || "—";
    document.getElementById("console-worldview-status").textContent = "加载中…";
    const wv = await api(`/api/worldview/${encodeURIComponent(task.topic)}`);
    document.getElementById("console-worldview-status").textContent = wv?.content ? `${wv.content.length} 字` : "暂无";
    document.getElementById("console-pause-btn").disabled = task.is_paused;
    document.getElementById("console-resume-btn").disabled = !task.is_paused;
}

document.getElementById("console-pause-btn").addEventListener("click", async () => {
    if (!activeConsoleTask) return;
    await api(`/tasks/${activeConsoleTask}/pause`, { method: "POST" });
    toast(t("alert_pause_success"), "info");
});
document.getElementById("console-resume-btn").addEventListener("click", async () => {
    if (!activeConsoleTask) return;
    await api(`/tasks/${activeConsoleTask}/resume`, { method: "POST" });
    toast(t("alert_resume_success"), "info");
});
document.getElementById("console-cancel-btn").addEventListener("click", async () => {
    if (!activeConsoleTask) return;
    const ok = await confirmDialog(t("action_cancel"), t("alert_cancel_confirm"));
    if (!ok) return;
    await api(`/tasks/${activeConsoleTask}/cancel`, { method: "POST" });
    toast(t("alert_cancel_success"), "info");
});
document.getElementById("console-edit-wv-btn").addEventListener("click", async () => {
    if (!activeConsoleTask) return;
    const tasks = await api("/tasks");
    const task = (tasks || []).find((tk) => tk.id === activeConsoleTask);
    if (!task) return;
    document.getElementById("worldview-project-select").value = task.topic;
    document.getElementById("worldview-project-select").dispatchEvent(new Event("change"));
    switchView("worldview");
    setTimeout(() => document.getElementById("worldview-edit-btn").click(), 200);
});

// ---------- Task Queue ----------
async function loadTaskQueue() {
    const data = await api("/tasks");
    const list = document.getElementById("task-list");
    const empty = document.getElementById("queue-empty");
    list.innerHTML = "";
    if (!data || data.length === 0) {
        empty.classList.remove("hide"); list.appendChild(empty); return;
    }
    empty.classList.add("hide");
    data.forEach((task) => {
        const card = document.createElement("div");
        card.className = "task-card";
        const pct = task.total_chapters ? Math.round((task.completed_chapters / task.total_chapters) * 100) : 0;
        const showProgress = ["running", "paused", "completed"].includes(task.status);
        const progress = showProgress ? `<div class="task-card__progress"><div class="task-card__progress-bar" style="width:${pct}%;"></div></div>` : "";
        const status = task.is_paused ? "paused" : task.status;
        card.innerHTML = `
            <div class="task-card__main">
                <div class="task-card__title">${escapeHtml(task.topic)}</div>
                <div class="task-card__meta">
                    <span class="status-pill status-${status}">${t("status_" + status)}</span>
                    ${task.current_chapter_title ? `<span>·</span><span>${escapeHtml(task.current_chapter_title)}</span>` : ""}
                    ${task.total_chapters ? `<span>·</span><span>${task.completed_chapters}/${task.total_chapters}</span>` : ""}
                    ${task.retry_queue?.length ? `<span class="text-vermilion">· 重试 ${task.retry_queue.length} 章</span>` : ""}
                    ${task.error_message ? `<span class="muted">· ${escapeHtml(task.error_message)}</span>` : ""}
                </div>
                ${progress}
            </div>
            <div class="task-card__actions">
                ${task.status === "running" ? `<button class="btn btn--ghost btn--sm" data-act="console"><span data-i18n="nav_console">指挥台</span></button>` : ""}
                ${task.status === "running" || task.status === "paused" ? `<button class="btn btn--ghost btn--sm" data-act="pause">${task.is_paused ? t("action_resume") : t("action_pause")}</button>` : ""}
                ${task.status === "queued" || task.status === "running" || task.status === "paused" ? `<button class="btn btn--danger btn--sm" data-act="cancel">${t("action_cancel")}</button>` : ""}
            </div>
        `;
        card.querySelectorAll("button").forEach((b) => {
            b.addEventListener("click", () => {
                if (b.dataset.act === "console") { activeConsoleTask = task.id; switchView("console"); }
                if (b.dataset.act === "pause") {
                    api(`/tasks/${task.id}/${task.is_paused ? "resume" : "pause"}`, { method: "POST" });
                }
                if (b.dataset.act === "cancel") cancelTask(task.id);
            });
        });
        list.appendChild(card);
    });
}

async function cancelTask(id) {
    const ok = await confirmDialog(t("action_cancel"), t("alert_cancel_confirm"));
    if (!ok) return;
    showLoader(t("loader_cancelling_task"));
    await api(`/tasks/cancel/${id}`, { method: "POST" });
    hideLoader();
    toast(t("alert_cancel_success"), "info");
    loadTaskQueue();
}

// ---------- Showcase ----------
async function loadShowcaseProjects() {
    const projSel = document.getElementById("showcase-project-select");
    const sectSel = document.getElementById("showcase-section-select");
    const startBtn = document.getElementById("start-showcase-btn");
    projSel.innerHTML = `<option value="">---</option>`;
    sectSel.innerHTML = `<option value="">---</option>`;
    sectSel.disabled = true;
    startBtn.disabled = true;
    document.getElementById("showcase-output").innerHTML = `<span class="muted">${t("showcase_ready")}</span>`;
    const data = await api("/library");
    (data?.novel || []).forEach((p) => projSel.add(new Option(p, p)));
}
document.getElementById("showcase-project-select").addEventListener("change", async (e) => {
    const project = e.target.value;
    const sectSel = document.getElementById("showcase-section-select");
    const startBtn = document.getElementById("start-showcase-btn");
    sectSel.innerHTML = `<option value="">---</option>`;
    sectSel.disabled = true;
    startBtn.disabled = true;
    if (!project) return;
    const data = await api(`/library/novel/${encodeURIComponent(project)}`);
    (data?.tree || []).forEach((f) => sectSel.add(new Option(f.replace(/\.md$/, ""), f)));
    sectSel.disabled = false;
});
document.getElementById("showcase-section-select").addEventListener("change", (e) => {
    document.getElementById("start-showcase-btn").disabled = !e.target.value;
});

document.getElementById("start-showcase-btn").addEventListener("click", async () => {
    const project = document.getElementById("showcase-project-select").value;
    const section = document.getElementById("showcase-section-select").value;
    if (!project || !section) return;
    isShowcaseRunning = true;
    document.getElementById("start-showcase-btn").classList.add("hide");
    document.getElementById("stop-showcase-btn").classList.remove("hide");
    document.getElementById("showcase-output").innerHTML = `<span class="muted">${t("showcase_loading")}</span>`;
    const data = await api(`/api/showcase-sequence/${encodeURIComponent(project)}/${encodeURIComponent(section)}`);
    if (data?.sections) runShowcaseQueue(data.sections);
    else stopShowcase();
});
document.getElementById("stop-showcase-btn").addEventListener("click", stopShowcase);

function stopShowcase() {
    isShowcaseRunning = false;
    clearTimeout(typewriterTimeout);
    document.getElementById("start-showcase-btn").classList.remove("hide");
    document.getElementById("stop-showcase-btn").classList.add("hide");
}

function typeWriter(element, text, onDone, idx = 0) {
    if (!isShowcaseRunning) { element.innerHTML = formatProseHTML(text); return; }
    if (idx < text.length) {
        element.innerHTML = formatProseHTML(text.slice(0, idx + 1));
        element.scrollTop = element.scrollHeight;
        const ch = text[idx];
        const delay = (ch === "，" || ch === "。" || ch === "\n") ? 90 : 18;
        typewriterTimeout = setTimeout(() => typeWriter(element, text, onDone, idx + 1), delay);
    } else if (onDone) onDone();
}

function formatProseHTML(text) {
    return text.split("\n").filter((l) => l.trim()).map((l) => `<p>${escapeHtml(l)}</p>`).join("");
}

async function runShowcaseQueue(sections) {
    if (!isShowcaseRunning || sections.length === 0) {
        stopShowcase();
        const out = document.getElementById("showcase-output");
        out.innerHTML += `<p style="text-align:center; font-family:var(--font-serif); margin-top: 24px; color: var(--vermilion-500);">— ${t("showcase_finished")} —</p>`;
        return;
    }
    const next = sections.shift();
    typeWriter(document.getElementById("showcase-output"), next.content, () => {
        setTimeout(() => runShowcaseQueue(sections), 1500);
    });
}

// Showcase rewrite
document.getElementById("rewrite-btn").addEventListener("click", async () => {
    const out = document.getElementById("showcase-output");
    const instr = document.getElementById("rewrite-instruction").value.trim();
    if (!instr) return;
    // Grab the currently selected text (if any) or last paragraph.
    const sel = window.getSelection();
    let text = sel ? sel.toString().trim() : "";
    let targetRange = null;
    if (text && sel && sel.rangeCount) {
        targetRange = sel.getRangeAt(0).cloneRange();
    }
    if (!text) {
        const paras = out.querySelectorAll("p");
        text = paras.length ? paras[paras.length - 1].innerText : "";
    }
    if (!text) { toast("请先选中要重写的段落", "error"); return; }
    document.getElementById("rewrite-btn").disabled = true;
    document.getElementById("rewrite-btn").textContent = t("showcase_rewrite_working");
    const result = await api("/api/rewrite", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, instruction: instr }),
    });
    document.getElementById("rewrite-btn").disabled = false;
    document.getElementById("rewrite-btn").innerHTML = `<span>✎</span><span>${t("showcase_rewrite_btn")}</span>`;
    if (result?.text) {
        if (targetRange) {
            // Re-resolve the selection in case the DOM changed.
            targetRange.deleteContents();
            targetRange.insertNode(document.createTextNode(result.text));
        } else {
            out.innerHTML = formatProseHTML(result.text);
        }
        toast(t("alert_save_success"), "success");
    }
});

// ---------- Token Stats ----------
async function loadTokenStats() {
    const data = await api("/api/token-stats");
    if (!data) return;
    document.getElementById("total-prompt-tokens").textContent = (data.total_prompt_tokens || 0).toLocaleString();
    document.getElementById("total-completion-tokens").textContent = (data.total_completion_tokens || 0).toLocaleString();
    document.getElementById("total-tokens").textContent = ((data.total_prompt_tokens || 0) + (data.total_completion_tokens || 0)).toLocaleString();
    const cost = data.estimated_cost || 0;
    document.getElementById("total-cost").textContent = cost > 0 ? `${data.currency || "¥"}${cost.toFixed(2)}` : "—";
    const daily = data.daily_stats || {};
    const dates = Object.keys(daily).sort();
    const ctx = document.getElementById("token-chart").getContext("2d");
    if (tokenChart) tokenChart.destroy();
    tokenChart = new Chart(ctx, {
        type: "bar",
        data: {
            labels: dates,
            datasets: [
                { label: t("stats_total_prompt"), data: dates.map((d) => daily[d].prompt_tokens), backgroundColor: "rgba(192, 57, 43, 0.75)", borderColor: "rgba(192, 57, 43, 1)", borderWidth: 1 },
                { label: t("stats_total_completion"), data: dates.map((d) => daily[d].completion_tokens), backgroundColor: "rgba(184, 137, 59, 0.75)", borderColor: "rgba(184, 137, 59, 1)", borderWidth: 1 },
            ],
        },
        options: { scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } }, plugins: { legend: { position: "bottom" } }, responsive: true },
    });
}

// ---------- SSE: live event stream ----------
let eventSource = null;

function connectSSE() {
    if (eventSource) { try { eventSource.close(); } catch {} }
    let backoff = 1000;
    function open() {
        eventSource = new EventSource("/events/stream");
        eventSource.addEventListener("hello", () => {
            document.getElementById("log-status").textContent = t("logs_live");
            backoff = 1000;  // reset backoff on successful connect
        });
        eventSource.addEventListener("log", (e) => {
            try { appendLog(JSON.parse(e.data)); } catch {}
        });
        eventSource.onmessage = (e) => {
            let ev;
            try { ev = JSON.parse(e.data); } catch { return; }
            handleLiveEvent(ev);
        };
        eventSource.onerror = () => {
            document.getElementById("log-status").textContent = "○ 重连中…";
            try { eventSource.close(); } catch {}
            // Exponential backoff reconnect; cap at 30s.
            setTimeout(open, backoff);
            backoff = Math.min(backoff * 2, 30000);
        };
    }
    open();
}

function handleLiveEvent(ev) {
    const kind = ev.kind;
    // chapter:token → stream into the console view
    if (kind === "chapter:token") {
        if (ev.task_id !== activeConsoleTask) return;
        consoleChapterBuffer += ev.text || "";
        const stream = document.getElementById("console-stream");
        stream.innerHTML = marked.parse(consoleChapterBuffer) + '<span class="streaming-cursor"></span>';
        stream.scrollTop = stream.scrollHeight;
        return;
    }
    if (kind === "chapter:started") {
        consoleChapterBuffer = "";
        if (ev.task_id === activeConsoleTask) {
            const stream = document.getElementById("console-stream");
            stream.innerHTML = `<span class="placeholder">${t("console_thinking")}</span>`;
            document.getElementById("console-mind-status").textContent = ev.title;
        }
    }
    if (kind === "chapter:done") {
        if (ev.task_id === activeConsoleTask) {
            const stream = document.getElementById("console-stream");
            stream.innerHTML = marked.parse(consoleChapterBuffer) + `<p class="placeholder">— ${t("console_complete")} —</p>`;
        }
    }
    if (kind === "chapter:failed") {
        if (ev.task_id === activeConsoleTask) {
            const stream = document.getElementById("console-stream");
            stream.innerHTML = `<p class="text-vermilion">⚠ ${escapeHtml(ev.title || "章节")} 生成失败：${escapeHtml(ev.error || "")}</p>`;
        }
    }
    if (kind === "task:started") {
        const dot = document.getElementById("console-dot");
        dot.classList.remove("hide");
        activeConsoleTask = ev.task_id;
        enterConsole(ev.task_id);
    }
    if (kind === "task:done" || kind === "task:failed" || kind === "task:cancelled") {
        document.getElementById("console-dot").classList.add("hide");
    }
    // Update task list / library if visible
    if (kind && kind.startsWith("task:") || kind && kind.startsWith("chapter:")) {
        // Debounce by reloading next tick.
        setTimeout(() => {
            const q = document.getElementById("view-queue");
            if (q.classList.contains("is-active")) loadTaskQueue();
            const lib = document.getElementById("view-library");
            if (lib.classList.contains("is-active")) loadLibrary();
            const ml = document.getElementById("view-mind-library");
            if (ml.classList.contains("is-active")) {
                const sel = document.getElementById("mind-library-project-select").value;
                if (sel) document.getElementById("mind-library-project-select").dispatchEvent(new Event("change"));
            }
        }, 200);
    }
}

// ---------- Logs panel (legacy fallback) ----------
function appendLog(entry) {
    // Drop framework noise (werkzeug, urllib3) — the sidebar is for app events only.
    const noisy = ["werkzeug", "urllib3", "requests.packages.urllib3"];
    if (entry.logger && noisy.includes(entry.logger)) return;
    const panel = document.getElementById("log-panel");
    const titleRow = panel.querySelector(".log-panel__title");
    const line = document.createElement("div");
    line.className = "log-panel__line lvl-" + (entry.level || "INFO");
    const ts = new Date(entry.timestamp * 1000).toLocaleTimeString([], { hour12: false });
    line.innerHTML = `<span class="ts">${ts}</span>${escapeHtml(entry.message)}`;
    titleRow.insertAdjacentElement("afterend", line);
    while (panel.children.length > 201) panel.removeChild(panel.children[1]);
    panel.scrollTop = panel.scrollHeight;
}

// ---------- Pomodoro ----------
let pomoInterval = null;
let pomoRemaining = 25 * 60;
let pomoMode = "work"; // "work" | "break"

function fmtTime(s) { return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }
function updatePomo() {
    document.getElementById("pomodoro-time").textContent = fmtTime(pomoRemaining);
}
function startPomo() {
    if (pomoInterval) return;
    pomoInterval = setInterval(() => {
        pomoRemaining -= 1;
        if (pomoRemaining <= 0) {
            pomoMode = pomoMode === "work" ? "break" : "work";
            pomoRemaining = pomoMode === "work" ? 25 * 60 : 5 * 60;
            document.getElementById("pomodoro-state").textContent = t(pomoMode === "work" ? "pomodoro_work" : "pomodoro_break");
            toast(pomoMode === "work" ? "该写作了 📝" : "休息一下 ☕", "info");
        }
        updatePomo();
    }, 1000);
    document.getElementById("pomodoro-start").textContent = t("pomodoro_pause");
}
function stopPomo() {
    clearInterval(pomoInterval);
    pomoInterval = null;
    document.getElementById("pomodoro-start").textContent = t("pomodoro_start");
}
document.getElementById("pomodoro-start").addEventListener("click", () => pomoInterval ? stopPomo() : startPomo());
document.getElementById("pomodoro-reset").addEventListener("click", () => { stopPomo(); pomoRemaining = 25 * 60; pomoMode = "work"; updatePomo(); });

// ---------- Theme + language + shortcuts ----------
document.getElementById("theme-toggle").addEventListener("click", () => {
    const html = document.documentElement;
    const next = html.dataset.theme === "dark" ? "light" : "dark";
    html.dataset.theme = next;
    localStorage.setItem("ai-novel-theme", next);
    document.getElementById("theme-toggle").textContent = next === "dark" ? "☀" : "☾";
});
document.getElementById("lang-switcher").addEventListener("change", (e) => {
    currentLang = e.target.value;
    localStorage.setItem("ai-novel-lang", currentLang);
    applyI18n();
    if (currentConfig) {
        renderTemplateGrid(currentConfig.novel_templates);
        renderSeedList(currentConfig.topic_seeds);
    }
    // Re-render the visible view so its dynamic content picks up the new language.
    const active = document.querySelector(".view-panel.is-active");
    if (active) {
        const id = active.id.replace("view-", "");
        if (id === "library") loadLibrary();
        else if (id === "queue") loadTaskQueue();
        else if (id === "showcase") loadShowcaseProjects();
        else if (id === "console") refreshConsolePicker();
        else if (id === "worldview") loadWorldviewProjects();
        else if (id === "mind_library") loadMindLibraryProjects();
    }
});

document.addEventListener("ai-novel:i18n", () => {
    // Same as above — fired from any other code path.
    const active = document.querySelector(".view-panel.is-active");
    if (active) {
        const id = active.id.replace("view-", "");
        if (id === "library") loadLibrary();
        else if (id === "queue") loadTaskQueue();
    }
});

document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
        document.querySelectorAll(".modal-backdrop.is-open").forEach((m) => m.classList.remove("is-open"));
    }
    if (e.key === "?" && !["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) {
        document.getElementById("shortcut-modal").classList.add("is-open");
    }
    if (e.key === "k" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        const lib = document.getElementById("view-library");
        if (lib.classList.contains("is-active")) {
            document.getElementById("library-search")?.focus();
        } else {
            switchView("library");
            setTimeout(() => document.getElementById("library-search")?.focus(), 100);
        }
    }
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        // Submit whichever primary action is in view.
        const active = document.querySelector(".view-panel.is-active");
        if (!active) return;
        const btn = active.querySelector("#generate-outline-btn, #start-generation-btn, #worldview-save-btn, #preview-save-btn");
        if (btn) btn.click();
    }
});

document.getElementById("shortcut-close").addEventListener("click", () => {
    document.getElementById("shortcut-modal").classList.remove("is-open");
});

// ---------- Misc ----------
function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
}

// ---------- Boot ----------
(async function init() {
    const savedTheme = localStorage.getItem("ai-novel-theme");
    if (savedTheme) document.documentElement.dataset.theme = savedTheme;
    document.getElementById("lang-switcher").value = currentLang;
    applyI18n();
    toggleCreatorOptions();
    updatePomo();

    // Fetch static config (seeds + templates).
    currentConfig = await api("/api/config");
    if (currentConfig) {
        renderTemplateGrid(currentConfig.novel_templates);
        renderSeedList(currentConfig.topic_seeds);
        // Pick first non-custom template as the default.
        if (!currentTemplate) {
            const def = currentConfig.novel_templates.find((t) => t.id === "webnovel") || currentConfig.novel_templates[0];
            currentTemplate = def;
            document.getElementById("chapters").value = def.chapters;
            document.getElementById("word_count").value = def.word_count;
            renderTemplateGrid(currentConfig.novel_templates);
        }
    }

    switchView("creator");
    connectSSE();
    loadLibrary();
})();
