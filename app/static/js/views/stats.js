/** Usage & settings: tokens, cost, model profiles/routes, health metrics. */
import { api } from "../api.js";
import { el, toast, emptyState, errorState, skeletonLines, tag, fmtNumber } from "../ui.js";

export async function renderStats(view, appState) {
  const head = el("div", { class: "page-head" }, [
    el("h1", { class: "page-head__title", text: "用量与设置" }),
    el("p", { class: "page-head__sub",
      text: "按用途统计 tokens 与成本；模型档案与路由决定每个任务类型走哪个模型，失败会自动降级。" }),
  ]);
  const body = el("div", { class: "page-body" });
  view.append(head, body);
  body.append(skeletonLines(6));

  async function load() {
    body.innerHTML = "";
    try {
      const [usage, health, profiles, routes, metrics] = await Promise.all([
        api.usageSummary({ days: 30 }),
        api.health(),
        api.listProfiles(),
        api.listRoutes(),
        api.metrics(),
      ]);

      body.append(el("div", { class: "stat-grid" }, [
        stat("总 tokens", fmtNumber(usage.total_tokens), usage.total_prompt_tokens + " 入 / " +
          usage.total_completion_tokens + " 出"),
        stat("调用次数", fmtNumber(usage.total_calls), "近 " + usage.since + " 起"),
        stat("预估成本", (usage.total_cost || 0).toFixed(3) + " " + (usage.currency || ""), "按档案价格计算"),
        stat("任务失败率", ((metrics.tasks?.failure_rate || 0) * 100).toFixed(1) + "%",
          "共 " + (metrics.tasks?.total || 0) + " 个任务"),
      ]));

      const bars = el("div", { class: "bars mt-5" });
      const maxCost = Math.max(...(usage.buckets || []).map((b) => b.cost || 0), 1);
      (usage.buckets || []).forEach((bucket) => {
        bars.append(el("div", { class: "bar-row" }, [
          el("div", { class: "small", text: purposeLabel(bucket.key) }),
          el("div", { class: "bar-track" }, [el("i", {
            style: { width: Math.max(2, Math.round(((bucket.cost || 0) / maxCost) * 100)) + "%" } })]),
          el("div", { class: "small muted mono", text: fmtNumber(bucket.prompt_tokens + bucket.completion_tokens) }),
        ]));
      });
      body.append(el("div", { class: "card mt-5" }, [
        el("h3", { class: "card__title", text: "按用途分布（近 30 天）" }),
        (usage.buckets || []).length ? bars : el("p", { class: "muted small", text: "还没有调用记录。" }),
        el("div", { class: "row mt-4" }, [
          el("a", { class: "btn btn--sm", href: api.usageExportUrl({}), text: "导出 CSV" }),
        ]),
      ]));

      // model profiles
      const profileCard = el("div", { class: "card mt-4" }, [
        el("div", { class: "row", style: { justifyContent: "space-between" } }, [
          el("h3", { class: "card__title", style: { margin: "0" }, text: "模型档案" }),
          el("span", { class: "hint", text: health.mock_mode ?
            "当前为本地模拟模型（无需 API Key，可离线演示）" : "当前为真实模型" }),
        ]),
      ]);
      (profiles.items || []).forEach((profile) => {
        profileCard.append(el("div", { class: "task" }, [
          el("div", { class: "task__body" }, [
            el("div", { class: "row" }, [
              el("span", { class: "task__title", text: profile.name }),
              tag(profile.provider_kind, "accent"),
              tag(profile.enabled ? "启用" : "停用", profile.enabled ? "ok" : ""),
            ]),
            el("div", { class: "small muted", text: profile.model + (profile.base_url ? " · " + profile.base_url : "") }),
          ]),
          el("button", { class: "btn btn--sm", text: "探测",
            onclick: async () => {
              const result = await api.probeProfile(profile.id);
              toast(result.ok ? "探测成功（" + result.latency_ms + "ms）" : "探测失败：" + result.message,
                result.ok ? "ok" : "error");
            } }),
        ]));
      });
      body.append(profileCard);

      // routes
      const routeCard = el("div", { class: "card mt-4" }, [
        el("h3", { class: "card__title", text: "任务类型路由（失败按顺序降级）" }),
      ]);
      const byPurpose = {};
      (routes.items || []).forEach((route) => {
        (byPurpose[route.purpose] = byPurpose[route.purpose] || []).push(route);
      });
      Object.entries(byPurpose).forEach(([purpose, chain]) => {
        routeCard.append(el("div", { class: "row mt-2" }, [
          el("span", { class: "label", style: { width: "78px", flex: "none" }, text: purposeLabel(purpose) }),
          el("div", { class: "chip-list" }, chain.sort((a, b) => a.rank - b.rank).map((route) =>
            el("span", { class: "chip is-active", text: (route.rank + 1) + ". " + route.profile_name }))),
        ]));
      });
      body.append(routeCard);

      // health
      body.append(el("div", { class: "card mt-4" }, [
        el("h3", { class: "card__title", text: "运行状态" }),
        kv("数据库", health.database),
        kv("部署形态", health.mode),
        kv("worker", (health.worker?.running ? "运行中" : "未运行") + " · " + (health.worker?.id || "—")),
        kv("队列", "排队 " + health.queue.depth + " · 执行 " + health.queue.running +
          " · 失败 " + health.queue.failed),
        kv("模型调用平均耗时", (metrics.llm?.avg_latency_ms || 0) + " ms"),
      ]));
    } catch (error) {
      body.innerHTML = "";
      body.append(errorState(error, load));
    }
  }

  await load();
  return () => {};
}

function stat(label, value, hint) {
  return el("div", { class: "stat" }, [
    el("div", { class: "stat__label", text: label }),
    el("div", { class: "stat__value", text: String(value ?? "—") }),
    hint ? el("div", { class: "stat__hint", text: hint }) : null,
  ]);
}
function kv(label, value) {
  return el("div", { class: "row mt-2" }, [
    el("span", { class: "label", style: { width: "140px", flex: "none" }, text: label }),
    el("span", { class: "small mono", text: String(value ?? "—") }),
  ]);
}
function purposeLabel(purpose) {
  return { plan: "规划", write: "写作", review: "审校", summary: "摘要",
           bible: "圣经抽取", rewrite: "改写", embed: "向量", reply: "对话" }[purpose] || purpose;
}
