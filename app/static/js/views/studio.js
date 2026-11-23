/**
 * Studio: the writing workspace — TOC + reader, plus plan / bible / versions /
 * review tabs for the selected chapter or project.
 */
import { api } from "../api.js";
import { el, toast, emptyState, errorState, skeletonLines, tag, statusTag,
         fmtWords, fmtTime, progressBar, confirmDialog, promptDialog, modal } from "../ui.js";
import { navigate, notify } from "../app.js";
import { waitForTask } from "./creator.js";

const TABS = [
  { id: "read", label: "正文" },
  { id: "plan", label: "规划" },
  { id: "bible", label: "故事圣经" },
  { id: "versions", label: "版本" },
  { id: "review", label: "审校" },
  { id: "context", label: "上下文" },
];

export async function renderStudio(view, appState) {
  const params = appState.route.params || {};
  const projectId = Number(params.id || appState.currentProject?.id || 0);
  if (!projectId) {
    view.append(emptyState({
      icon: "📚", title: "请选择一部作品", hint: "从作品库进入写作台。",
      action: { label: "去作品库", onClick: () => navigate("library") },
    }));
    return () => {};
  }

  const project = await api.getProject(projectId);
  const tree = await api.projectTree(projectId);
  appState.currentProject = project;

  let activeChapterId = Number(params.chapter || 0) || firstChapterId(tree);
  let activeTab = params.tab || "read";

  const toc = el("div", { class: "toc" });
  const panel = el("div", { class: "studio__panel" });
  const tabsBar = el("div", { class: "tabs" });
  const sideHead = el("div", { class: "studio__side-head" }, [
    el("div", { class: "studio__side-title", text: project.title }),
    el("div", { class: "row mt-2" }, [
      tag((tree.written_chapters || 0) + "/" + (tree.total_chapters || 0) + " 章", "accent"),
      tag(fmtWords(tree.total_words || 0), ""),
    ]),
    el("div", { class: "row mt-2", style: { gap: "6px" } }, [
      el("button", { class: "btn btn--sm btn--primary", text: "连续写作",
        onclick: () => startWriting() }),
      el("button", { class: "btn btn--sm", text: "写下一章",
        onclick: () => generateCurrent() }),
    ]),
  ]);

  view.append(el("div", { class: "studio" }, [
    el("aside", { class: "studio__side" }, [sideHead, toc]),
    el("div", { class: "studio__main" }, [tabsBar, panel]),
  ]));

  function paintToc() {
    toc.innerHTML = "";
    const volumes = tree.volumes || [];
    const addChapter = (chapter) => {
      toc.append(el("button", {
        class: "toc__item" + (chapter.id === activeChapterId ? " is-active" : ""),
        onclick: () => selectChapter(chapter.id),
      }, [
        el("span", { class: "toc__seq", text: String(chapter.seq).padStart(2, "0") }),
        el("span", { class: "toc__title", text: chapter.title, title: chapter.title }),
        chapter.has_content ? el("span", { class: "dot dot--ok" }) :
          (chapter.stale_reason ? el("span", { class: "tag tag--warn", text: "过期" }) : null),
      ]));
    };
    if (!volumes.length) {
      (tree.orphan_chapters || []).forEach(addChapter);
    } else {
      volumes.forEach((volume) => {
        toc.append(el("div", { class: "toc__volume", text: "第" + volume.seq + "卷 · " + volume.title }));
        (volume.chapters || []).forEach(addChapter);
      });
      (tree.orphan_chapters || []).forEach(addChapter);
    }
    if (!toc.children.length) {
      toc.append(el("div", { class: "empty" }, [
        el("div", { class: "empty__hint", text: "还没有章节" }),
        el("button", { class: "btn btn--sm", text: "生成大纲", onclick: () => startOutline() }),
      ]));
    }
  }

  function paintTabs() {
    tabsBar.innerHTML = "";
    TABS.forEach((tab) => {
      tabsBar.append(el("button", {
        class: "tab" + (tab.id === activeTab ? " is-active" : ""),
        text: tab.label,
        onclick: () => { activeTab = tab.id; paintTabs(); paintPanel(); },
      }));
    });
    tabsBar.append(el("div", { class: "spacer" }));
    tabsBar.append(el("button", {
      class: "btn btn--sm btn--ghost", style: { alignSelf: "center", marginRight: "12px" },
      text: "作品库", onclick: () => navigate("library"),
    }));
  }

  async function paintPanel() {
    panel.innerHTML = "";
    panel.append(skeletonLines(6));
    try {
      if (activeTab === "read") await paintReader();
      else if (activeTab === "plan") await paintPlan();
      else if (activeTab === "bible") await paintBible();
      else if (activeTab === "versions") await paintVersions();
      else if (activeTab === "review") await paintReview();
      else if (activeTab === "context") await paintContext();
    } catch (error) {
      panel.innerHTML = "";
      panel.append(errorState(error, paintPanel));
    }
  }

  // ---------------------------------------------------------------- reader
  async function paintReader() {
    panel.innerHTML = "";
    if (!activeChapterId) {
      panel.append(emptyState({ icon: "✎", title: "还没有章节", hint: "先生成全书大纲。",
        action: { label: "生成大纲", onClick: () => startOutline() } }));
      return;
    }
    const detail = await api.getChapter(activeChapterId);
    let editing = false;
    const article = el("div", { class: "reader" });
    const contentBox = el("div", { class: "prose" });
    contentBox.innerHTML = detail.content_html || "";
    if (!detail.content_html) {
      contentBox.append(emptyState({
        icon: "◌", title: "本章还没有正文",
        hint: "点击「生成本章」让 AI 依据故事圣经与章节规划写这一章。",
      }));
    }
    const editor = el("textarea", { class: "textarea hide", style: { minHeight: "420px" } });
    editor.value = detail.content_md || "";

    const head = el("div", { class: "reader__head" }, [
      el("div", { class: "reader__eyebrow", text: "第 " + detail.seq + " 章" }),
      el("h2", { class: "reader__title", text: stripSeqPrefix(detail.title, detail.seq) }),
      el("div", { class: "reader__meta" }, [
        tag(fmtWords(detail.word_count), "accent"),
        statusTag(detail.status),
        detail.stale_reason ? tag("规划已变更", "warn") : null,
        el("span", { text: "更新于 " + fmtTime(detail.updated_at) }),
      ]),
    ]);

    const editBtn = el("button", { class: "btn btn--sm", text: "编辑正文" });
    const saveBtn = el("button", { class: "btn btn--sm btn--primary hide", text: "保存为新版本" });
    const cancelBtn = el("button", { class: "btn btn--sm btn--ghost hide", text: "取消" });
    editBtn.addEventListener("click", () => {
      editing = true;
      editor.classList.remove("hide");
      contentBox.classList.add("hide");
      editBtn.classList.add("hide"); saveBtn.classList.remove("hide"); cancelBtn.classList.remove("hide");
    });
    cancelBtn.addEventListener("click", () => {
      editing = false;
      editor.value = detail.content_md || "";
      editor.classList.add("hide");
      contentBox.classList.remove("hide");
      editBtn.classList.remove("hide"); saveBtn.classList.add("hide"); cancelBtn.classList.add("hide");
    });
    saveBtn.addEventListener("click", async () => {
      try {
        await api.saveVersion(activeChapterId, {
          content_md: editor.value, expected_version_id: detail.current_version_id,
        });
        toast("已保存为新版本", "ok");
        await refreshTree();
        paintPanel();
      } catch (error) {
        toast(error.message, "error");
        if (error.code === "VERSION_CONFLICT") paintPanel();
      }
    });

    article.append(head, contentBox, editor, el("div", { class: "reader__actions" }, [
      el("button", { class: "btn btn--sm btn--primary", text: "生成本章", onclick: () => generateCurrent() }),
      el("button", { class: "btn btn--sm", text: "局部重写", onclick: () => rewriteCurrent() }),
      editBtn, saveBtn, cancelBtn,
      el("div", { class: "spacer" }),
      el("a", { class: "btn btn--sm btn--ghost", href: api.exportChapterUrl(activeChapterId, "md"),
        text: "↓ MD" }),
      el("a", { class: "btn btn--sm btn--ghost", href: api.exportChapterUrl(activeChapterId, "txt"),
        text: "↓ TXT" }),
      el("a", { class: "btn btn--sm btn--ghost", href: api.exportChapterUrl(activeChapterId, "docx"),
        text: "↓ DOCX" }),
    ]));
    panel.append(article);
  }

  // ------------------------------------------------------------------ plan
  async function paintPlan() {
    panel.innerHTML = "";
    const plans = await api.planTree(projectId);
    const book = plans.book;
    if (!book) {
      panel.append(emptyState({ icon: "◫", title: "还没有全书总纲",
        hint: "总纲是分层规划的根：卷规划、章节大纲与节拍都从它派生。",
        action: { label: "生成全书总纲", onClick: () => startOutline() } }));
      return;
    }
    const bookCard = el("div", { class: "card" }, [
      el("div", { class: "row", style: { justifyContent: "space-between" } }, [
        el("h3", { class: "card__title", style: { margin: "0" }, text: "全书总纲" }),
        el("div", { class: "row" }, [
          tag("修订 " + book.revision, ""),
          el("button", { class: "btn btn--sm", text: "编辑", onclick: editBook }),
        ]),
      ]),
      el("p", { class: "mt-2", style: { color: "var(--ink-700)" }, text: book.content.logline || "" }),
      kvRow("主题", book.content.theme),
      kvRow("主角弧光", book.content.protagonist_arc),
      kvRow("对手弧光", book.content.antagonist_arc),
      (book.content.foreshadows || []).length ? el("div", { class: "mt-3" }, [
        el("div", { class: "label", text: "全书伏笔（" + book.content.foreshadows.length + "）" }),
        el("div", { class: "chip-list mt-2" }, (book.content.foreshadows || []).map((f) =>
          el("span", { class: "chip", title: f.description || "", text: f.code + " " + f.title }))),
      ]) : null,
    ]);
    panel.append(bookCard);

    if (plans.impact && plans.impact.total) {
      panel.append(el("div", { class: "banner banner--warn mt-4" }, [
        el("div", { text: "有 " + plans.impact.total + " 章是基于旧版规划写成的，建议重排或重写。" }),
      ]));
    }

    for (const volume of plans.volumes || []) {
      const card = el("div", { class: "card mt-4" }, [
        el("div", { class: "row", style: { justifyContent: "space-between" } }, [
          el("h3", { class: "card__title", style: { margin: "0" }, text: "第" + volume.seq + "卷 · " + volume.title }),
          el("button", { class: "btn btn--sm", text: "细化本卷", onclick: () => generateVolume(volume) }),
        ]),
        kvRow("意图", volume.intent),
        kvRow("弧线", volume.arc),
        kvRow("高潮", volume.climax),
      ]);
      (volume.chapters || []).forEach((node) => card.append(chapterPlanRow(node)));
      panel.append(card);
    }
  }

  function chapterPlanRow(node) {
    const content = node.content || {};
    const summary = content.outline || node.summary || "（未生成）";
    const row = el("div", { class: "task", style: { cursor: "pointer" } }, [
      el("div", { class: "task__id", text: String(node.seq).padStart(2, "0") }),
      el("div", { class: "task__body" }, [
        el("div", { class: "task__title", text: node.title || "" }),
        el("div", { class: "small muted", text: summary.slice(0, 92) }),
      ]),
      tag(((content.beats || []).length) + " 节拍", (content.beats || []).length ? "accent" : ""),
    ]);
    row.addEventListener("click", () => openNode(node));
    return row;
  }

  function openNode(node) {
    const content = node.content || {};
    const outline = el("textarea", { class: "textarea", style: { minHeight: "120px" } });
    outline.value = content.outline || "";
    const beatsBox = el("div", { class: "vlist mt-3" });
    const paintBeats = (beats) => {
      beatsBox.innerHTML = "";
      (beats || []).forEach((beat, index) => {
        beatsBox.append(el("div", { class: "vitem" }, [
          el("div", { class: "vitem__no", text: "#" + beat.seq }),
          el("div", { style: { flex: "1" } }, [
            el("div", { class: "small", text: beat.summary || "" }),
            el("div", { class: "hint", text: (beat.kind || "") + (beat.goal ? " · " + beat.goal : "") }),
          ]),
          el("button", { class: "btn btn--sm btn--ghost", text: "删除",
            onclick: async () => { await api.deleteBeat(node.id, index); redraw(); } }),
        ]));
      });
    };
    let current = content.beats || [];
    paintBeats(current);
    const dialog = modal({
      title: node.title || ("第" + node.seq + "章"),
      wide: true,
      body: el("div", {}, [
        el("div", { class: "field" }, [el("label", { class: "label", text: "章节大纲" }), outline]),
        kvRow("视角人物", content.pov), kvRow("本章目标", content.goal),
        kvRow("核心冲突", content.conflict), kvRow("转折点", content.turning_point),
        kvRow("章末钩子", content.ending_hook),
        el("div", { class: "label mt-4", text: "节拍" }),
        beatsBox,
        el("button", { class: "btn btn--sm mt-3", text: "＋ 新增节拍", onclick: async () => {
          const summary = await promptDialog({ title: "新增节拍", label: "节拍内容", multiline: true });
          if (!summary) return;
          const result = await api.addBeat(node.id, { summary, kind: "scene" });
          current = result.beats;
          paintBeats(current);
        } }),
      ]),
      actions: [
        { label: "取消", variant: "ghost" },
        { label: "保存大纲", variant: "primary", onClick: async () => {
          try {
            await api.updatePlanNode(node.id, { outline: outline.value, expected_revision: node.revision });
            toast("已保存", "ok");
            paintPanel();
          } catch (error) { toast(error.message, "error"); return false; }
        } },
      ],
    });
    return dialog;
  }

  async function editBook() {
    const plans = await api.planTree(projectId);
    const node = plans.book;
    const textarea = el("textarea", { class: "textarea", style: { minHeight: "360px" } });
    textarea.value = JSON.stringify(node.content || {}, null, 2);
    modal({
      title: "编辑全书总纲（JSON）",
      wide: true,
      body: el("div", {}, [
        el("p", { class: "small muted", text: "字段与后端 schema 一致；保存后 revision 自增，受影响的章节会被标记为过期。" }),
        textarea,
      ]),
      actions: [
        { label: "取消", variant: "ghost" },
        { label: "保存", variant: "primary", onClick: async () => {
          try {
            const parsed = JSON.parse(textarea.value);
            await api.editBookPlan(projectId, { ...parsed, expected_revision: node.revision });
            toast("总纲已更新", "ok");
            paintPanel();
          } catch (error) { toast("保存失败：" + error.message, "error"); return false; }
        } },
      ],
    });
  }

  // ----------------------------------------------------------------- bible
  async function paintBible() {
    panel.innerHTML = "";
    const summary = await api.bibleSummary(projectId);
    const stats = el("div", { class: "stat-grid" }, [
      stat("实体", summary.entity_total, summary.entity_counts?.character ? "人物 " + summary.entity_counts.character : ""),
      stat("关系", summary.relation_total, ""),
      stat("伏笔未回收", summary.foreshadow_open, "共 " + summary.foreshadow_total + " 条"),
      stat("待裁决补丁", summary.pending_patches, "来自生成后抽取"),
    ]);
    panel.append(stats);

    const typeChips = el("div", { class: "chip-list mt-5" });
    const entityList = el("div", { class: "mt-3" });
    const types = [["", "全部"], ["character", "人物"], ["location", "地点"], ["item", "物品"],
                   ["org", "组织"], ["rule", "规则"], ["concept", "概念"]];
    let activeType = "";
    const paintChips = () => {
      typeChips.innerHTML = "";
      types.forEach(([value, label]) => {
        typeChips.append(el("button", {
          class: "chip" + (value === activeType ? " is-active" : ""), text: label,
          onclick: () => { activeType = value; paintChips(); loadEntities(); },
        }));
      });
    };
    async function loadEntities() {
      entityList.innerHTML = "";
      entityList.append(skeletonLines(4));
      try {
        const payload = await api.listEntities(projectId, { entity_type: activeType || undefined, page_size: 100 });
        entityList.innerHTML = "";
        if (!payload.items.length) {
          entityList.append(emptyState({ icon: "✦", title: "还没有 " + (activeType || "") + " 条目",
            hint: "生成章节后系统会自动抽取设定；也可以手工新增。",
            action: { label: "新增实体", onClick: addEntity } }));
          return;
        }
        payload.items.forEach((entity) => {
          entityList.append(el("div", { class: "entity", onclick: () => openEntity(entity) }, [
            el("div", { class: "entity__mark", text: typeLabel(entity.entity_type) }),
            el("div", { style: { flex: "1" } }, [
              el("div", { class: "row" }, [
                el("span", { class: "entity__name", text: entity.name }),
                tag(entity.importance === "major" ? "主要" : "次要", entity.importance === "major" ? "seal" : ""),
                (entity.locked_fields || []).length ? tag("已锁定", "accent") : null,
              ]),
              el("p", { class: "entity__summary", text: entity.summary || "（暂无描述）" }),
            ]),
          ]));
        });
      } catch (error) {
        entityList.innerHTML = "";
        entityList.append(errorState(error, loadEntities));
      }
    }
    paintChips();
    panel.append(el("div", { class: "row mt-5" }, [
      typeChips,
      el("div", { class: "spacer" }),
      el("button", { class: "btn btn--sm", text: "＋ 新增实体", onclick: addEntity }),
    ]), entityList);
    await loadEntities();

    // foreshadow ledger
    const foreshadows = await api.listForeshadows(projectId);
    const ledger = el("div", { class: "card mt-5" }, [
      el("div", { class: "row", style: { justifyContent: "space-between" } }, [
        el("h3", { class: "card__title", style: { margin: "0" }, text: "伏笔账本" }),
        el("span", { class: "hint", text: "未回收 " + summary.foreshadow_open + " / 已回收 " + summary.foreshadow_paid }),
      ]),
    ]);
    (foreshadows.items || []).forEach((item) => {
      ledger.append(el("div", { class: "task" }, [
        el("div", { class: "task__id", text: item.code }),
        el("div", { class: "task__body" }, [
          el("div", { class: "task__title", text: item.title }),
          el("div", { class: "small muted", text: item.description || "" }),
        ]),
        tag("计划回收 第" + (item.planned_payoff_chapter_seq || "?") + "章", ""),
        statusTag(item.status),
        el("button", { class: "btn btn--sm btn--ghost", text: "标记回收",
          onclick: async () => {
            await api.updateForeshadow(item.id, { status: "paid_off" });
            toast("已标记为回收", "ok");
            paintPanel();
          } }),
      ]));
    });
    panel.append(ledger);

    // patches
    const patches = await api.listPatches(projectId, "pending");
    if ((patches.items || []).length) {
      const card = el("div", { class: "card mt-4" }, [
        el("h3", { class: "card__title", text: "待裁决的圣经补丁（" + patches.items.length + "）" }),
      ]);
      patches.items.forEach((patch) => {
        const payload = patch.payload || {};
        card.append(el("div", { class: "task" }, [
          el("div", { class: "task__id", text: "#" + patch.id }),
          el("div", { class: "task__body" }, [
            el("div", { class: "task__title", text: "第 " + patch.chapter_id + " 章抽取结果" }),
            el("div", { class: "small muted", text:
              (payload.entities || []).length + " 实体 · " +
              (payload.relations || []).length + " 关系 · " +
              (payload.foreshadows || []).length + " 伏笔 · " +
              (payload.timeline || []).length + " 时间线" }),
          ]),
          el("button", { class: "btn btn--sm btn--ghost", text: "查看",
            onclick: () => modal({ title: "补丁 #" + patch.id + " 内容", wide: true,
              body: el("pre", { class: "mono", style: { whiteSpace: "pre-wrap" },
                text: JSON.stringify(payload, null, 2) }),
              actions: [{ label: "关闭", variant: "ghost" }] }) }),
          el("button", { class: "btn btn--sm btn--primary", text: "应用",
            onclick: async () => {
              try { await api.applyPatch(patch.id); toast("已应用", "ok"); paintPanel(); }
              catch (error) { toast(error.message, "error"); }
            } }),
          el("button", { class: "btn btn--sm btn--ghost", text: "拒绝",
            onclick: async () => { await api.rejectPatch(patch.id); toast("已拒绝", "ok"); paintPanel(); } }),
        ]));
      });
      panel.append(card);
    }
  }

  async function addEntity() {
    const name = await promptDialog({ title: "新增实体", label: "名称" });
    if (!name) return;
    const summary = await promptDialog({ title: "新增实体", label: "一句话描述", multiline: true });
    try {
      await api.createEntity(projectId, { entity_type: "character", name, summary: summary || "" });
      toast("已创建", "ok");
      paintPanel();
    } catch (error) { toast(error.message, "error"); }
  }

  function openEntity(entity) {
    const summary = el("textarea", { class: "textarea", style: { minHeight: "110px" } });
    summary.value = entity.summary || "";
    modal({
      title: entity.name,
      body: el("div", {}, [
        el("div", { class: "row" }, [tag(typeLabel(entity.entity_type), "accent"),
          (entity.locked_fields || []).length ? tag("锁定字段：" + entity.locked_fields.join("、"), "warn") : null]),
        el("div", { class: "field mt-3" }, [el("label", { class: "label", text: "描述" }), summary]),
        el("pre", { class: "mono", style: { whiteSpace: "pre-wrap" },
          text: JSON.stringify(entity.attributes || {}, null, 2) }),
      ]),
      actions: [
        { label: "关闭", variant: "ghost" },
        { label: "保存", variant: "primary", onClick: async () => {
          try {
            await api.updateEntity(entity.id, { summary: summary.value });
            toast("已保存（字段已锁定，补丁不会覆盖）", "ok");
            paintPanel();
          } catch (error) { toast(error.message, "error"); return false; }
        } },
      ],
    });
  }

  // -------------------------------------------------------------- versions
  async function paintVersions() {
    panel.innerHTML = "";
    if (!activeChapterId) { panel.append(emptyState({ icon: "⧉", title: "请选择章节" })); return; }
    const payload = await api.listVersions(activeChapterId);
    if (!payload.items.length) {
      panel.append(emptyState({ icon: "⧉", title: "还没有版本", hint: "生成或手动保存后会产生版本记录。" }));
      return;
    }
    const list = el("div", { class: "vlist" });
    payload.items.forEach((version, index) => {
      const isCurrent = index === 0;
      list.append(el("div", { class: "vitem" + (isCurrent ? " is-current" : "") }, [
        el("div", { class: "vitem__no", text: "v" + version.version_no }),
        el("div", { style: { flex: "1" } }, [
          el("div", { class: "small", text: sourceLabel(version.source) + " · " + fmtWords(version.word_count) }),
          el("div", { class: "hint", text: fmtTime(version.created_at) +
            (version.rewrite_scope?.instruction ? " · " + version.rewrite_scope.instruction : "") }),
        ]),
        el("button", { class: "btn btn--sm btn--ghost", text: "查看",
          onclick: async () => {
            const detail = await api.getVersion(activeChapterId, version.id);
            modal({ title: "v" + version.version_no + " 正文", wide: true,
              body: el("div", { class: "prose", html: detail.content_html }),
              actions: [{ label: "关闭", variant: "ghost" }] });
          } }),
        el("button", { class: "btn btn--sm", text: "对比",
          onclick: async () => {
            const diff = await api.diffVersion(activeChapterId, version.id);
            const box = el("div", { class: "diff" });
            (diff.hunks || []).forEach((hunk) => {
              box.append(el("div", { class: "diff__header", text: hunk.header || "" }));
              hunk.lines.forEach((line) => box.append(el("div", {
                class: "diff__line diff__line--" + line.kind, text: line.text || " ",
              })));
            });
            modal({ title: "v" + version.version_no + " 对比当前版本", wide: true, body: box,
              actions: [{ label: "关闭", variant: "ghost" }] });
          } }),
        isCurrent ? tag("当前", "ok") : el("button", { class: "btn btn--sm", text: "回滚",
          onclick: async () => {
            if (!(await confirmDialog("回滚版本", "将 v" + version.version_no + " 的内容复制为新版本？", "回滚"))) return;
            await api.restoreVersion(activeChapterId, version.id);
            toast("已回滚", "ok");
            await refreshTree();
            paintPanel();
          } }),
      ]));
    });
    panel.append(list);
  }

  // ---------------------------------------------------------------- review
  async function paintReview() {
    panel.innerHTML = "";
    if (!activeChapterId) { panel.append(emptyState({ icon: "✓", title: "请选择章节" })); return; }
    const payload = await api.listReviews(activeChapterId);
    if (!payload.items.length) {
      panel.append(emptyState({ icon: "✓", title: "还没有审校记录",
        hint: "生成正文后会自动审校；也可以手动发起一次。",
        action: { label: "发起审校", onClick: () => runReview() } }));
      return;
    }
    const review = await api.getReview(payload.items[0].id);
    const scores = review.scores || {};
    panel.append(el("div", { class: "stat-grid" }, [
      stat("综合", scores.overall ?? "—", review.summary ? "" : ""),
      stat("一致性", scores.consistency ?? "—", ""),
      stat("文风", scores.style ?? "—", ""),
      stat("节奏", scores.pacing ?? "—", ""),
    ]));
    panel.append(el("div", { class: "row mt-4" }, [
      el("button", { class: "btn btn--sm", text: "重新审校", onclick: () => runReview() }),
      el("span", { class: "hint", text: review.summary || "" }),
    ]));
    const issues = await api.reviewIssues(review.id);
    const box = el("div", { class: "mt-4" });
    (issues.items || []).forEach((issue) => {
      box.append(el("div", { class: "card card--tight mt-2" }, [
        el("div", { class: "row" }, [
          tag(severityLabel(issue.severity), issue.severity === "minor" ? "" : "danger"),
          tag(categoryLabel(issue.category), "accent"),
          (issue.foreshadow_codes || []).length ? tag(issue.foreshadow_codes.join(","), "warn") : null,
          el("div", { class: "spacer" }),
          issue.status === "open" ? el("button", { class: "btn btn--sm btn--ghost", text: "忽略",
            onclick: async () => {
              await api.updateIssue(review.id, issue.id, { status: "ignored" });
              toast("已忽略", "ok"); paintPanel();
            } }) : tag("已处理", "ok"),
        ]),
        el("p", { class: "mt-2", style: { margin: "8px 0 0" }, text: issue.description }),
        issue.quote ? el("blockquote", { class: "small muted", style: { margin: "8px 0 0",
          paddingLeft: "10px", borderLeft: "2px solid var(--line-strong)" }, text: issue.quote }) : null,
        issue.suggestion ? el("div", { class: "hint mt-2", text: "建议：" + issue.suggestion }) : null,
      ]));
    });
    if (!(issues.items || []).length) {
      box.append(el("div", { class: "banner mt-3" }, [el("div", { text: "未发现明显问题。" })]));
    }
    panel.append(box);
  }

  async function runReview() {
    try {
      const task = await api.createReview(activeChapterId);
      toast("审校任务已排队", "info");
      await waitForTask(task.task_id);
      toast("审校完成", "ok");
      paintPanel();
    } catch (error) { toast(error.message, "error"); }
  }

  // --------------------------------------------------------------- context
  async function paintContext() {
    panel.innerHTML = "";
    if (!activeChapterId) { panel.append(emptyState({ icon: "⌘", title: "请选择章节" })); return; }
    const payload = await api.chapterContext(activeChapterId);
    const sections = payload.stats.sections || {};
    panel.append(el("div", { class: "banner" }, [
      el("div", { text: "上下文总 tokens：" + payload.stats.total_tokens + " / 预算 " +
        payload.stats.budget + "。区段优先级：规划 → 圣经 → 近期全文 → 关键片段检索。" }),
    ]));
    panel.append(el("div", { class: "bars mt-4" }, Object.entries(sections).map(([name, meta]) =>
      el("div", { class: "bar-row" }, [
        el("div", { class: "small", text: sectionLabel(name) }),
        el("div", { class: "bar-track" }, [el("i", { style: {
          width: Math.min(100, Math.round(((meta.tokens || 0) / Math.max(payload.stats.budget, 1)) * 100)) + "%" } })]),
        el("div", { class: "small muted mono", text: (meta.tokens || 0) + " tk" }),
      ]))));
    if ((payload.stats.dropped || []).length) {
      panel.append(el("div", { class: "banner banner--warn mt-4" }, [
        el("div", { text: "因预算被淘汰：" + payload.stats.dropped.map((item) =>
          (item.name || item.section) + "(" + (item.reason || "") + ")").join("、") }),
      ]));
    }
    Object.entries(payload.sections || {}).forEach(([name, text]) => {
      const pre = el("pre", { class: "mono", style: {
        whiteSpace: "pre-wrap", background: "var(--paper-2)", padding: "12px",
        borderRadius: "var(--radius-sm)", maxHeight: "240px", overflow: "auto" } });
      pre.textContent = text || "（空）";
      panel.append(el("div", { class: "mt-4" }, [
        el("div", { class: "label", text: sectionLabel(name) }), pre,
      ]));
    });
  }

  // --------------------------------------------------------------- actions
  function firstChapterId(treeData) {
    for (const volume of treeData.volumes || []) {
      if ((volume.chapters || []).length) return volume.chapters[0].id;
    }
    const orphan = treeData.orphan_chapters || [];
    return orphan.length ? orphan[0].id : 0;
  }

  function selectChapter(chapterId) {
    activeChapterId = chapterId;
    paintToc();
    paintPanel();
  }

  async function refreshTree() {
    const fresh = await api.projectTree(projectId);
    Object.assign(tree, fresh);
    paintToc();
  }

  async function startOutline() {
    try {
      const task = await api.generateOutline(projectId, {});
      toast("大纲任务已排队", "info");
      await waitForTask(task.task_id);
      toast("全书总纲已生成", "ok");
      await refreshTree();
      paintPanel();
    } catch (error) { toast("生成失败：" + error.message, "error"); }
  }

  async function startWriting() {
    try {
      const task = await api.writeProject(projectId, { force: false });
      toast("已开始连续写作，可在任务控制台查看进度", "ok");
      navigate("console", { id: task.task_id });
    } catch (error) { toast(error.message, "error"); }
  }

  async function generateCurrent() {
    if (!activeChapterId) { toast("请先选择章节", "error"); return; }
    try {
      const task = await api.generateChapter(activeChapterId, { force: true });
      toast("本章生成任务已排队", "info");
      await waitForTask(task.task_id);
      toast("本章已生成", "ok");
      await refreshTree();
      if (activeTab !== "read") { activeTab = "read"; paintTabs(); }
      paintPanel();
    } catch (error) { toast("生成失败：" + error.message, "error", 6000); }
  }

  async function rewriteCurrent() {
    if (!activeChapterId) return;
    const instruction = await promptDialog({
      title: "局部重写", label: "改写要求",
      placeholder: "例如：把对峙写得更克制，减少解释性叙述", multiline: true,
    });
    if (!instruction) return;
    try {
      const task = await api.rewriteChapter(activeChapterId, instruction);
      toast("重写任务已排队", "info");
      await waitForTask(task.task_id);
      toast("重写完成，已生成新版本", "ok");
      await refreshTree();
      paintPanel();
    } catch (error) { toast("重写失败：" + error.message, "error"); }
  }

  async function generateVolume(volume) {
    try {
      await api.generatePlan(projectId, { scope: "volume", volume_id: volume.id });
      toast("本卷规划已细化", "ok");
      paintPanel();
    } catch (error) { toast(error.message, "error"); }
  }

  paintToc();
  paintTabs();
  await paintPanel();

  return () => { /* no timers */ };
}

// ------------------------------------------------------------------ helpers
function kvRow(label, value) {
  if (!value) return null;
  return el("div", { class: "row mt-2", style: { alignItems: "flex-start" } }, [
    el("span", { class: "label", style: { width: "76px", flex: "none" }, text: label }),
    el("span", { class: "small", style: { color: "var(--ink-700)" }, text: value }),
  ]);
}

function stat(label, value, hint) {
  return el("div", { class: "stat" }, [
    el("div", { class: "stat__label", text: label }),
    el("div", { class: "stat__value", text: String(value ?? "—") }),
    hint ? el("div", { class: "stat__hint", text: hint }) : null,
  ]);
}

function stripSeqPrefix(title, seq) {
  const text = String(title || "");
  const stripped = text.replace(new RegExp("^第\\s*" + seq + "\\s*[章回节]\\s*"), "").trim();
  return stripped || text;
}
function typeLabel(type) {
  return { character: "人", location: "地", item: "物", org: "组",
           rule: "规", concept: "念" }[type] || "念";
}
function sourceLabel(source) {
  return { generated: "AI 生成", rewritten: "局部重写", manual: "手动编辑",
           restored: "版本回滚", imported: "导入" }[source] || source;
}
function severityLabel(severity) {
  return { blocker: "阻断", major: "重要", minor: "轻微" }[severity] || severity;
}
function categoryLabel(category) {
  return { consistency: "一致性", foreshadow: "伏笔", style: "文风",
           pacing: "节奏", character: "人物" }[category] || category;
}
function sectionLabel(name) {
  return { plan: "分层规划", bible: "故事圣经切片", recent: "近期全文",
           recall: "关键片段检索" }[name] || name;
}
