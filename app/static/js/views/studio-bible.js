/**
 * Story-bible panel: entities, foreshadow ledger and pending patches.
 * Split out of studio.js so each panel stays a small, readable module.
 */
import { api } from "../api.js";
import { el, toast, emptyState, errorState, skeletonLines, tag, statusTag,
         promptDialog, modal } from "../ui.js";

export function createBiblePanel(ctx) {
  // ----------------------------------------------------------------- bible
  async function paintBible() {
    ctx.panel.innerHTML = "";
    const summary = await api.bibleSummary(ctx.projectId);
    const stats = el("div", { class: "stat-grid" }, [
      ctx.stat("实体", summary.entity_total, summary.entity_counts?.character ? "人物 " + summary.entity_counts.character : ""),
      ctx.stat("关系", summary.relation_total, ""),
      ctx.stat("伏笔未回收", summary.foreshadow_open, "共 " + summary.foreshadow_total + " 条"),
      ctx.stat("待裁决补丁", summary.pending_patches, "来自生成后抽取"),
    ]);
    ctx.panel.append(stats);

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
        const payload = await api.listEntities(ctx.projectId, { entity_type: activeType || undefined, page_size: 100 });
        entityList.innerHTML = "";
        if (!payload.items.length) {
          entityList.append(emptyState({ icon: "✦", title: "还没有 " + (activeType || "") + " 条目",
            hint: "生成章节后系统会自动抽取设定；也可以手工新增。",
            action: { label: "新增实体", onClick: addEntity } }));
          return;
        }
        payload.items.forEach((entity) => {
          entityList.append(el("div", { class: "entity", onclick: () => openEntity(entity) }, [
            el("div", { class: "entity__mark", text: ctx.typeLabel(entity.entity_type) }),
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
    ctx.panel.append(el("div", { class: "row mt-5" }, [
      typeChips,
      el("div", { class: "spacer" }),
      el("button", { class: "btn btn--sm", text: "＋ 新增实体", onclick: addEntity }),
    ]), entityList);
    await loadEntities();

    // foreshadow ledger
    const foreshadows = await api.listForeshadows(ctx.projectId);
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
            ctx.repaint();
          } }),
      ]));
    });
    ctx.panel.append(ledger);

    // patches
    const patches = await api.listPatches(ctx.projectId, "pending");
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
              try { await api.applyPatch(patch.id); toast("已应用", "ok"); ctx.repaint(); }
              catch (error) { toast(error.message, "error"); }
            } }),
          el("button", { class: "btn btn--sm btn--ghost", text: "拒绝",
            onclick: async () => { await api.rejectPatch(patch.id); toast("已拒绝", "ok"); ctx.repaint(); } }),
        ]));
      });
      ctx.panel.append(card);
    }
  }

  async function addEntity() {
    const name = await promptDialog({ title: "新增实体", label: "名称" });
    if (!name) return;
    const summary = await promptDialog({ title: "新增实体", label: "一句话描述", multiline: true });
    try {
      await api.createEntity(ctx.projectId, { entity_type: "character", name, summary: summary || "" });
      toast("已创建", "ok");
      ctx.repaint();
    } catch (error) { toast(error.message, "error"); }
  }

  function openEntity(entity) {
    const summary = el("textarea", { class: "textarea", style: { minHeight: "110px" } });
    summary.value = entity.summary || "";
    modal({
      title: entity.name,
      body: el("div", {}, [
        el("div", { class: "row" }, [tag(ctx.typeLabel(entity.entity_type), "accent"),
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
            ctx.repaint();
          } catch (error) { toast(error.message, "error"); return false; }
        } },
      ],
    });
  }

  return paintBible;
}
