/** Creator: template -> topic -> constraints -> generate outline -> start writing. */
import { api } from "../api.js";
import { el, toast, errorState, skeletonLines } from "../ui.js";
import { navigate, state, notify } from "../app.js";

export async function renderCreator(view, appState) {
  const config = appState.config || (await api.config());
  const templates = config.novel_templates || [];

  let selectedTemplate = templates[0] || null;
  let outlineDraft = "";
  let projectId = null;

  const templateGrid = el("div", { class: "projects", style: { gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))" } });
  const topicInput = el("input", { class: "input", id: "topic", placeholder: "例如：一个被时间困在同一天的快递员" });
  const seedList = el("div", { class: "chip-list mt-2" });
  (config.topic_seeds || []).slice(0, 6).forEach((seed) => {
    seedList.append(el("button", {
      class: "chip", text: seed.length > 22 ? seed.slice(0, 22) + "…" : seed,
      title: seed,
      onclick: () => { topicInput.value = seed; },
    }));
  });
  const wordCount = el("input", { class: "input", type: "number", value: config.defaults?.word_count || 2200, min: 300, max: 20000, step: 100 });
  const chapters = el("input", { class: "input", type: "number", value: config.defaults?.chapters || 12, min: 1, max: 120 });
  const titleInput = el("input", { class: "input", placeholder: "留空则自动从大纲中提取" });

  function renderTemplates() {
    templateGrid.innerHTML = "";
    templates.forEach((template) => {
      const active = selectedTemplate && selectedTemplate.id === template.id;
      const name = template.name?.zh || template.id;
      const desc = template.description?.zh || "";
      const card = el("button", {
        class: "project-card",
        style: { textAlign: "left", cursor: "pointer",
                 borderColor: active ? "var(--accent)" : "",
                 background: active ? "var(--accent-soft)" : "" },
        onclick: () => {
          selectedTemplate = template;
          wordCount.value = template.word_count || wordCount.value;
          chapters.value = template.chapters || chapters.value;
          renderTemplates();
        },
      }, [
        el("div", { class: "row" }, [
          el("div", { class: "entity__mark", text: name.slice(0, 1) }),
          el("strong", { class: "project-card__title", text: name }),
        ]),
        el("p", { class: "project-card__topic", text: desc }),
        el("div", { class: "project-card__meta" }, [
          el("span", { text: (template.chapters || "—") + " 章" }),
          el("span", { text: (template.word_count || "—") + " 字/章" }),
        ]),
      ]);
      templateGrid.append(card);
    });
  }
  renderTemplates();

  const previewCard = el("div", { class: "card hide" });
  const outlineArea = el("textarea", { class: "textarea", style: { minHeight: "260px" } });

  const generateBtn = el("button", { class: "btn btn--primary btn--lg btn--block" }, ["生成全书总纲"]);
  const startBtn = el("button", { class: "btn btn--lg btn--block", disabled: true }, ["确认并开始写作"]);

  generateBtn.addEventListener("click", async () => {
    const topic = topicInput.value.trim();
    if (!topic) { toast("请先写一个题材或点选下方的灵感种子", "error"); topicInput.focus(); return; }
    const buttons = [generateBtn, startBtn];
    buttons.forEach((b) => { b.disabled = true; });
    previewCard.classList.remove("hide");
    previewCard.innerHTML = "";
    previewCard.append(el("h3", { class: "card__title", text: "正在生成全书总纲…" }), skeletonLines(6));
    try {
      const created = await api.createProject({
        title: titleInput.value.trim() || "",
        topic,
        template_id: selectedTemplate?.id || null,
        target_words: Number(wordCount.value) || 2200,
        chapters: Number(chapters.value) || 12,
        target_chapters: Number(chapters.value) || 12,
      });
      projectId = created.id;
      const task = await api.generateOutline(projectId, { chapters: Number(chapters.value) || 12 });
      await waitForTask(task.task_id);
      const tree = await api.projectTree(projectId);
      const book = (await api.planTree(projectId)).book;
      outlineDraft = JSON.stringify(book?.content || {}, null, 2);
      previewCard.innerHTML = "";
      previewCard.append(
        el("div", { class: "row", style: { justifyContent: "space-between" } }, [
          el("h3", { class: "card__title", style: { margin: "0" }, text: "全书总纲" }),
          el("span", { class: "tag tag--ok", text: (tree.total_chapters || chapters.value) + " 章规划完成" }),
        ]),
        el("p", { class: "muted small mt-2", text: book?.content?.logline || "" }),
        el("div", { class: "grid grid--2 mt-4" }, [
          infoBlock("主题", book?.content?.theme),
          infoBlock("主角弧光", book?.content?.protagonist_arc),
          infoBlock("对手弧光", book?.content?.antagonist_arc),
          infoBlock("前提", book?.content?.premise),
        ]),
        el("label", { class: "label mt-4", text: "总纲 JSON（可编辑后保存）" }),
        outlineArea,
        el("div", { class: "row mt-3" }, [
          el("button", {
            class: "btn btn--sm", text: "保存修改",
            onclick: async () => {
              try {
                const parsed = JSON.parse(outlineArea.value);
                const node = await api.planTree(projectId);
                await api.editBookPlan(projectId, { ...parsed, expected_revision: node.book.revision });
                toast("总纲已保存", "ok");
              } catch (error) {
                toast("保存失败：" + error.message, "error");
              }
            },
          }),
          el("button", { class: "btn btn--sm btn--ghost", text: "打开写作台",
            onclick: () => navigate("studio", { id: projectId }) }),
        ]),
      );
      outlineArea.value = outlineDraft;
      startBtn.disabled = false;
      toast("总纲生成完成", "ok");
    } catch (error) {
      previewCard.innerHTML = "";
      previewCard.append(errorState(error, () => generateBtn.click()));
    } finally {
      buttons.forEach((b) => { b.disabled = b === startBtn ? !projectId : false; });
    }
  });

  startBtn.addEventListener("click", async () => {
    if (!projectId) return;
    startBtn.disabled = true;
    try {
      const saved = outlineArea.value.trim();
      if (saved) {
        try {
          const parsed = JSON.parse(saved);
          const tree = await api.planTree(projectId);
          await api.editBookPlan(projectId, { ...parsed, expected_revision: tree.book.revision });
        } catch { /* keep the generated plan if the edit is not parseable */ }
      }
      const task = await api.writeProject(projectId, { force: false });
      toast("已加入写作队列（任务 #" + task.task_id + "）", "ok");
      navigate("studio", { id: projectId });
    } catch (error) {
      toast(error.message, "error");
      startBtn.disabled = false;
    }
  });

  view.append(
    el("div", { class: "page-head" }, [
      el("h1", { class: "page-head__title", text: "新建作品" }),
      el("p", { class: "page-head__sub", text: "先选定题材与体量，系统会先生成全书总纲、分卷与伏笔账本，再逐章写作。" }),
    ]),
    el("div", { class: "page-body" }, [
      el("div", { class: "card" }, [
        el("label", { class: "label", text: "题材模板" }),
        templateGrid,
        el("div", { class: "grid grid--2 mt-5" }, [
          el("div", { class: "field" }, [el("label", { class: "label", text: "书名（可选）" }), titleInput]),
          el("div", { class: "field" }, [el("label", { class: "label", text: "题材 / 一句话灵感" }), topicInput]),
        ]),
        seedList,
        el("div", { class: "grid grid--2 mt-5" }, [
          el("div", { class: "field" }, [el("label", { class: "label", text: "每章目标字数" }), wordCount]),
          el("div", { class: "field" }, [el("label", { class: "label", text: "计划章节数" }), chapters]),
        ]),
        generateBtn,
      ]),
      el("div", { class: "mt-5" }, [previewCard]),
      el("div", { class: "mt-5" }, [startBtn]),
    ]),
  );

  return () => { /* no intervals to clear */ };
}

function infoBlock(label, value) {
  return el("div", { class: "card card--tight" }, [
    el("div", { class: "label", text: label }),
    el("div", { class: "small", style: { color: "var(--ink-700)" }, text: value || "—" }),
  ]);
}

export async function waitForTask(taskId, { timeout = 240000 } = {}) {
  const started = Date.now();
  while (Date.now() - started < timeout) {
    const task = await api.getTask(taskId);
    if (["done", "failed", "cancelled"].includes(task.status)) {
      if (task.status === "failed") {
        const error = new Error(task.error_message || "任务失败");
        error.code = task.error_code;
        throw error;
      }
      return task;
    }
    await new Promise((resolve) => setTimeout(resolve, 700));
  }
  throw new Error("任务超时，请到任务控制台查看进度");
}
