/**
 * Thin API client for the v1 contract.
 * Every failure surfaces as an ApiError carrying the backend error code, so the
 * UI can render a precise message instead of a generic failure banner.
 */
export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details || {};
  }
}

const BASE = "/api/v1";

async function request(path, { method = "GET", body, headers = {}, raw = false } = {}) {
  const options = { method, headers: { ...headers } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(BASE + path, options);
  } catch (error) {
    throw new ApiError(0, "NETWORK_ERROR", "无法连接服务，请确认后端已启动", { cause: String(error) });
  }
  if (response.status === 204) return null;
  const text = await response.text();
  let payload = null;
  if (text) {
    try { payload = JSON.parse(text); } catch { payload = { raw: text }; }
  }
  if (!response.ok) {
    const error = (payload && payload.error) || {};
    throw new ApiError(response.status, error.code || "INTERNAL_ERROR",
      error.message || ("请求失败（" + response.status + "）"), error.details);
  }
  return raw ? { payload, response } : payload;
}

function qs(params) {
  const search = new URLSearchParams();
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") search.set(key, value);
  });
  const text = search.toString();
  return text ? "?" + text : "";
}

export const api = {
  config: () => request("/config"),
  health: () => request("/ops/health"),
  metrics: () => request("/ops/metrics"),

  // projects
  listProjects: (params) => request("/projects" + qs(params)),
  getProject: (id) => request("/projects/" + id),
  createProject: (payload) => request("/projects", { method: "POST", body: payload }),
  updateProject: (id, payload) => request("/projects/" + id, { method: "PATCH", body: payload }),
  deleteProject: (id) => request("/projects/" + id, { method: "DELETE" }),
  projectTree: (id) => request("/projects/" + id + "/tree"),
  generateOutline: (id, payload = {}) =>
    request("/projects/" + id + "/outline/generate", { method: "POST", body: payload }),
  writeProject: (id, payload = {}) =>
    request("/projects/" + id + "/write", { method: "POST", body: payload }),

  // chapters
  listChapters: (projectId) => request("/projects/" + projectId + "/chapters"),
  getChapter: (id) => request("/chapters/" + id),
  updateChapter: (id, payload) => request("/chapters/" + id, { method: "PATCH", body: payload }),
  chapterPlan: (id) => request("/chapters/" + id + "/plan"),
  chapterContext: (id) => request("/chapters/" + id + "/context"),
  generateChapter: (id, payload = {}) =>
    request("/chapters/" + id + "/generate", { method: "POST", body: payload }),
  rewriteChapter: (id, instruction) =>
    request("/chapters/" + id + "/rewrite", { method: "POST", body: { instruction } }),

  // versions
  listVersions: (id) => request("/chapters/" + id + "/versions"),
  getVersion: (id, versionId) => request("/chapters/" + id + "/versions/" + versionId),
  saveVersion: (id, payload) => request("/chapters/" + id + "/versions", { method: "POST", body: payload }),
  diffVersion: (id, versionId, baseId) =>
    request("/chapters/" + id + "/versions/" + versionId + "/diff" + qs({ base_version_id: baseId })),
  restoreVersion: (id, versionId) =>
    request("/chapters/" + id + "/versions/" + versionId + "/restore", { method: "POST" }),
  exportChapterUrl: (id, format, versionId) =>
    BASE + "/chapters/" + id + "/export" + qs({ format, version_id: versionId }),

  // reviews
  listReviews: (id) => request("/chapters/" + id + "/reviews"),
  createReview: (id) => request("/chapters/" + id + "/reviews", { method: "POST" }),
  getReview: (id) => request("/reviews/" + id),
  reviewIssues: (id, params) => request("/reviews/" + id + "/issues" + qs(params)),
  updateIssue: (reviewId, issueId, payload) =>
    request("/reviews/" + reviewId + "/issues/" + issueId, { method: "PATCH", body: payload }),

  // plans
  planTree: (projectId) => request("/projects/" + projectId + "/plans"),
  editBookPlan: (projectId, payload) =>
    request("/projects/" + projectId + "/plans/book", { method: "PUT", body: payload }),
  generatePlan: (projectId, payload) =>
    request("/projects/" + projectId + "/plans/generate", { method: "POST", body: payload }),
  planImpact: (projectId) => request("/projects/" + projectId + "/plans/impact"),
  updatePlanNode: (nodeId, payload) =>
    request("/plan-nodes/" + nodeId, { method: "PATCH", body: payload }),
  addBeat: (nodeId, payload) => request("/plan-nodes/" + nodeId + "/beats", { method: "POST", body: payload }),
  deleteBeat: (nodeId, index) => request("/plan-nodes/" + nodeId + "/beats/" + index, { method: "DELETE" }),

  // bible
  bibleSummary: (projectId) => request("/projects/" + projectId + "/bible"),
  listEntities: (projectId, params) => request("/projects/" + projectId + "/bible/entities" + qs(params)),
  createEntity: (projectId, payload) =>
    request("/projects/" + projectId + "/bible/entities", { method: "POST", body: payload }),
  getEntity: (id) => request("/bible/entities/" + id),
  updateEntity: (id, payload) => request("/bible/entities/" + id, { method: "PATCH", body: payload }),
  listForeshadows: (projectId) => request("/projects/" + projectId + "/bible/foreshadows"),
  createForeshadow: (projectId, payload) =>
    request("/projects/" + projectId + "/bible/foreshadows", { method: "POST", body: payload }),
  updateForeshadow: (id, payload) =>
    request("/bible/foreshadows/" + id, { method: "PATCH", body: payload }),
  listTimeline: (projectId) => request("/projects/" + projectId + "/bible/timeline"),
  listRelations: (projectId) => request("/projects/" + projectId + "/bible/relations"),
  listPatches: (projectId, status) => request("/projects/" + projectId + "/bible/patches" + qs({ status })),
  applyPatch: (id) => request("/bible/patches/" + id + "/apply", { method: "POST" }),
  rejectPatch: (id) => request("/bible/patches/" + id + "/reject", { method: "POST" }),
  searchBible: (projectId, payload) =>
    request("/projects/" + projectId + "/bible/search", { method: "POST", body: payload }),

  // tasks
  listTasks: (params) => request("/tasks" + qs(params)),
  getTask: (id) => request("/tasks/" + id),
  taskControl: (id, control) => request("/tasks/" + id + "/" + control, { method: "POST" }),
  eventHistory: (params) => request("/events/history" + qs(params)),

  // usage & models
  usageSummary: (params) => request("/usage/summary" + qs(params)),
  usageExportUrl: (params) => BASE + "/usage/export" + qs(params),
  listProfiles: () => request("/model-profiles"),
  listRoutes: () => request("/model-routes"),
  probeProfile: (id) => request("/model-profiles/" + id + "/probe", { method: "POST" }),

  // import / export / share
  scanImports: (path) => request("/imports/scan", { method: "POST", body: { path } }),
  runImport: (path) => request("/imports", { method: "POST", body: { path } }),
  startExport: (projectId) => request("/projects/" + projectId + "/exports", { method: "POST", body: {} }),
  exportDownloadUrl: (taskId) => BASE + "/exports/" + taskId + "/download",
  createShare: (projectId) => request("/projects/" + projectId + "/share-links", { method: "POST", body: {} }),
  rewritePreview: (text, instruction) =>
    request("/rewrite/preview", { method: "POST", body: { text, instruction } }),
};

export function connectEvents(onEvent) {
  if (!window.EventSource) return null;
  const source = new EventSource(BASE + "/events");
  ["task_queued", "task_started", "task_progress", "step_done", "task_done",
   "task_failed", "task_paused", "task_resumed", "task_cancelled", "task_recovered",
   "plan_ready", "context_ready", "prose_ready", "version_committed",
   "review_done", "bible_patch_ready", "bible_patch_applied"].forEach((type) => {
    source.addEventListener(type, (event) => {
      try { onEvent(type, JSON.parse(event.data)); } catch { /* ignore malformed frame */ }
    });
  });
  source.onerror = () => { /* browser auto-reconnects */ };
  return source;
}
