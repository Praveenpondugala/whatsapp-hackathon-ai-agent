// Backend client. In dev, Vite proxies /api to the FastAPI server (see vite.config.js).
const TOKEN_KEY = "hackathon:token";

export const getToken = () => {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
};
export const setToken = (t) => {
  try {
    t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* ignore */
  }
};

/** Who is signed in, read from the session token (for display and hiding pages; the server enforces roles). */
export const sessionUser = () => {
  try {
    const part = (getToken() || "").split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    const claims = JSON.parse(atob(part));
    return { username: claims.sub || "admin", role: claims.role || "admin" };
  } catch {
    return { username: "admin", role: "admin" };
  }
};

export class AuthError extends Error {
  name = "AuthError";
}

/** Fired once when the server rejects the session, so the app can return to the sign-in screen from anywhere. */
export const AUTH_EXPIRED_EVENT = "hackathon:auth-expired";

const UNREACHABLE = "Can't reach the server. Check your connection and try again.";
const DEFAULT_TIMEOUT_MS = 30000;
const LONG_TIMEOUT_MS = 180000; // uploads, broadcasts and go-live send to many people

async function request(path, { method = "GET", body, form, timeout, file = false } = {}) {
  const headers = { Accept: file ? "*/*" : "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body) headers["Content-Type"] = "application/json";

  const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
  const ms = timeout ?? (method === "GET" ? DEFAULT_TIMEOUT_MS : LONG_TIMEOUT_MS);
  const timer = ctrl && setTimeout(() => ctrl.abort(), ms);

  let res;
  try {
    // FormData (file uploads) sets its own multipart Content-Type header.
    res = await fetch(path, {
      method,
      headers,
      body: form ?? (body ? JSON.stringify(body) : undefined),
      signal: ctrl?.signal,
      cache: "no-store",
    });
  } catch (err) {
    throw new Error(err?.name === "AbortError" ? "The server took too long to respond. Please try again." : UNREACHABLE);
  } finally {
    if (timer) clearTimeout(timer);
  }

  if (res.status === 401 && path !== "/api/auth/login") {
    setToken(null);
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    throw new AuthError("Session expired, please log in again.");
  }
  if (!res.ok) {
    let detail = [502, 503, 504].includes(res.status) ? UNREACHABLE : res.statusText || `Request failed (${res.status})`;
    try {
      detail = (await res.json()).detail || detail;
    } catch {
      /* not JSON */
    }
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg?.replace(/^Value error, /, "") || JSON.stringify(d)).join("; ");
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  if (res.status === 204) return null;
  if (file) {
    // File downloads: { blob, filename } with the name the server chose (Content-Disposition).
    const name = /filename="?([^";]+)"?/.exec(res.headers.get("content-disposition") || "")?.[1] || "download";
    return { blob: await res.blob(), filename: name };
  }
  // A misconfigured proxy answers /api/* with the HTML app page: report that instead of a JSON parse error.
  const type = res.headers.get("content-type") || "";
  if (!type.includes("json")) throw new Error("The server sent an unexpected response. Check that /api is routed to the backend.");
  return res.json();
}

export const api = {
  login: (username, password) => request("/api/auth/login", { method: "POST", body: { username, password } }),
  publicApp: () => request("/api/public/app"),
  appSettings: () => request("/api/admin/settings"),
  saveAppSettings: (patch) => request("/api/admin/settings", { method: "PATCH", body: patch }),
  /** One page of participants: { items, total }. */
  users: ({ status = "registered", search = "", limit, offset = 0 } = {}) =>
    request(`/api/admin/users?${new URLSearchParams({ status, offset, ...(limit ? { limit } : {}), ...(search ? { search } : {}) })}`),
  /** All participants matching the filter as a file (format: csv | xlsx | pdf), times in the browser's time zone. */
  exportUsers: (format, { status = "registered", search = "" } = {}) =>
    request(`/api/admin/users/export?${new URLSearchParams({ format, status, tz_offset: new Date().getTimezoneOffset(), ...(search ? { search } : {}) })}`, { file: true, timeout: LONG_TIMEOUT_MS }),
  deleteUser: (id) => request(`/api/admin/users/${id}`, { method: "DELETE" }),
  stats: () => request("/api/admin/stats"),
  accounts: () => request("/api/admin/accounts"),
  addAccount: (body) => request("/api/admin/accounts", { method: "POST", body }),
  deleteAccount: (id) => request(`/api/admin/accounts/${id}`, { method: "DELETE" }),
  /** One page of the audit log: { items, total, actors }. */
  audit: ({ limit, offset = 0, actor = "", kind = "all", search = "" }) =>
    request(`/api/admin/audit?${new URLSearchParams({ limit, offset, kind, ...(actor ? { actor } : {}), ...(search ? { search } : {}) })}`),
  // question set library: drafts are editable; a sent set is locked and reused by duplicating it
  questionSets: (status = "") => request(`/api/admin/question-sets${status ? `?status=${status}` : ""}`),
  createQuestionSet: (body) => request("/api/admin/question-sets", { method: "POST", body }),
  updateQuestionSet: (id, body) =>
    request(`/api/admin/question-sets/${encodeURIComponent(id)}`, { method: "PUT", body }),
  duplicateQuestionSet: (id) =>
    request(`/api/admin/question-sets/${encodeURIComponent(id)}/duplicate`, { method: "POST" }),
  // Sends return a broadcast job at once; follow it with waitForJob (jobs.js).
  sendQuestionSet: (id, audience) =>
    request(`/api/admin/question-sets/${encodeURIComponent(id)}/send`, { method: "POST", body: { audience } }),
  resendQuestionSet: (id, audience) =>
    request(`/api/admin/question-sets/${encodeURIComponent(id)}/resend`, { method: "POST", body: { audience } }),
  releaseNextQuestion: (id, audience, expectedIndex) =>
    request(`/api/admin/question-sets/${encodeURIComponent(id)}/release`, {
      method: "POST",
      body: { audience, expected_index: expectedIndex },
    }),
  announcements: () => request("/api/admin/announcements"),
  sendAnnouncement: (text, audience) => request("/api/admin/announcements", { method: "POST", body: { text, audience } }),
  audienceCount: (audience) => request("/api/admin/audience/count", { method: "POST", body: audience }),
  job: (id) => request(`/api/admin/jobs/${encodeURIComponent(id)}`),
  deleteQuestionSet: (id) => request(`/api/admin/question-sets/${encodeURIComponent(id)}`, { method: "DELETE" }),
  addAdminAnswers: (id, userId, answers) =>
    request(`/api/admin/question-sets/${encodeURIComponent(id)}/responses`, {
      method: "POST",
      body: { user_id: userId, answers },
    }),
  leaderboard: (setId = "", page = 1, pageSize = 10) =>
    request(`/api/admin/leaderboard?page=${page}&page_size=${pageSize}${setId ? `&set_id=${encodeURIComponent(setId)}` : ""}`),
  responses: (setId = "") => request(`/api/admin/responses${setId ? `?set_id=${encodeURIComponent(setId)}` : ""}`),
  editUser: (id, body) => request(`/api/admin/users/${id}`, { method: "PATCH", body }),

  templates: () => request("/api/admin/templates"),
  defaultTemplate: () => request("/api/admin/templates/default"),
  createTemplate: (name, config) => request("/api/admin/templates", { method: "POST", body: { name, config } }),
  updateTemplate: (id, name, config) => request(`/api/admin/templates/${id}`, { method: "PUT", body: { name, config } }),
  activateTemplate: (id, active) => request(`/api/admin/templates/${id}/activate?active=${active}`, { method: "POST" }),
  deleteTemplate: (id) => request(`/api/admin/templates/${id}`, { method: "DELETE" }),
  previewTemplate: (config, state, text = "", replyId = "") =>
    request("/api/admin/templates/preview", { method: "POST", body: { config, state, text, reply_id: replyId } }),

  teams: () => request("/api/admin/teams"),
  /** Every team, one row per person, as a file (format: csv | xlsx | pdf). */
  exportTeams: (format) => request(`/api/admin/teams/export?${new URLSearchParams({ format })}`, { file: true, timeout: LONG_TIMEOUT_MS }),
  createTeam: (name) => request("/api/admin/teams", { method: "POST", body: { name } }),
  renameTeam: (id, name) => request(`/api/admin/teams/${id}`, { method: "PATCH", body: { name } }),
  lockAllStatus: () => request("/api/admin/teams/lock"),
  lockAllTeams: (locked) => request("/api/admin/teams/lock", { method: "PUT", body: { locked } }),
  lockTeam: (id, locked) => request(`/api/admin/teams/${id}/lock`, { method: "PUT", body: { locked } }),
  deleteTeam: (id) => request(`/api/admin/teams/${id}`, { method: "DELETE" }),
  addMember: (teamId, body) => request(`/api/admin/teams/${teamId}/members`, { method: "POST", body }),
  editMember: (id, body) => request(`/api/admin/team-members/${id}`, { method: "PATCH", body }),
  deleteMember: (id) => request(`/api/admin/team-members/${id}`, { method: "DELETE" }),
  removeTeamUser: (teamId, userId) => request(`/api/admin/teams/${teamId}/users/${userId}`, { method: "DELETE" }),
  assignProblem: (teamId, problemId, notify = true) =>
    request(`/api/admin/teams/${teamId}/problem`, { method: "PUT", body: { problem_statement_id: problemId, notify } }),
  saveFeedback: (teamId, body) => request(`/api/admin/teams/${teamId}/feedback`, { method: "PUT", body }),
  sendFeedback: (teamId) => request(`/api/admin/teams/${teamId}/feedback/send`, { method: "POST" }),
  problemStatements: () => request("/api/admin/problem-statements"),
  createProblem: (body) => request("/api/admin/problem-statements", { method: "POST", body }),
  editProblem: (id, body) => request(`/api/admin/problem-statements/${id}`, { method: "PATCH", body }),
  deleteProblem: (id) => request(`/api/admin/problem-statements/${id}`, { method: "DELETE" }),
  setProblemMode: (mode) => request("/api/admin/problem-statements/mode", { method: "PUT", body: { mode } }),
  approveProblem: (id) => request(`/api/admin/problem-statements/${id}/approve`, { method: "POST" }),
  rejectProblem: (id, reason) => request(`/api/admin/problem-statements/${id}/reject`, { method: "POST", body: { reason } }),
  askLeaders: () => request("/api/admin/problem-statements/ask", { method: "POST" }),

  // knowledge base (RAG)
  documents: () => request("/api/admin/documents"),
  uploadDocuments: (files) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request("/api/admin/documents", { method: "POST", form });
  },
  deleteDocument: (id) => request(`/api/admin/documents/${id}`, { method: "DELETE" }),
  documentChunks: (id) => request(`/api/admin/documents/${id}/chunks`),
  reindex: (onlyOutdated = true) =>
    request(`/api/admin/documents/reindex?only_outdated=${onlyOutdated}`, { method: "POST" }),
  ragSettings: () => request("/api/admin/rag/settings"),
  saveRagSettings: (values) => request("/api/admin/rag/settings", { method: "PUT", body: values }),
  resetRagSettings: () => request("/api/admin/rag/settings", { method: "DELETE" }),
  ragQuery: (query, opts) => request("/api/admin/rag/query", { method: "POST", body: { query, ...opts } }),

  // team formation (go live) and team size
  live: () => request("/api/admin/live"),
  goLive: (message) => request("/api/admin/live", { method: "POST", body: { message } }),
  remindLive: () => request("/api/admin/live/remind", { method: "POST" }),
  saveLiveMessage: (message) => request("/api/admin/live/message", { method: "PUT", body: { message } }),
  stopLive: () => request("/api/admin/live", { method: "DELETE" }),
  teamSettings: () => request("/api/admin/team/settings"),
  saveTeamSettings: (values) => request("/api/admin/team/settings", { method: "PUT", body: values }),
  resetTeamSettings: () => request("/api/admin/team/settings", { method: "DELETE" }),

  // chat with the bot without WhatsApp
  simulate: (phone, text, replyId = "") =>
    request("/api/admin/simulate", { method: "POST", body: { phone, text, reply_id: replyId } }),
  messages: (id) => request(`/api/admin/users/${id}/messages`),

  deleteResponses: (setId, userId) =>
    request(`/api/admin/responses?set_id=${encodeURIComponent(setId)}&user_id=${userId}`, { method: "DELETE" }),
};
