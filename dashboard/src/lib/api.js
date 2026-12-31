const BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
const DEFAULT_ADMIN_KEY = import.meta.env.VITE_ADMIN_API_KEY || "omni_admin_dev_key_change_me";

export function getApiBaseUrl() {
  return BASE_URL;
}

export function getAdminKey() {
  return localStorage.getItem("omniagent_admin_key") || DEFAULT_ADMIN_KEY;
}

export function setAdminKey(key) {
  localStorage.setItem("omniagent_admin_key", key);
}

async function request(path, options = {}) {
  const headers = {
    "X-Admin-Key": getAdminKey(),
    ...(options.headers || {}),
  };
  if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

export const api = {
  health: () => fetch(`${BASE_URL}/health`).then((r) => r.json()),

  // Platforms
  listPlatforms: () => request("/api/v1/platforms"),
  createPlatform: (body) => request("/api/v1/platforms", { method: "POST", body: JSON.stringify(body) }),
  updatePlatform: (id, body) => request(`/api/v1/platforms/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deletePlatform: (id) => request(`/api/v1/platforms/${id}`, { method: "DELETE" }),

  // BYOK Providers
  listProviders: (pid) => request(`/api/v1/platforms/${pid}/providers`),
  upsertProvider: (pid, body) => request(`/api/v1/platforms/${pid}/providers`, { method: "PUT", body: JSON.stringify(body) }),
  deleteProvider: (pid, provider) => request(`/api/v1/platforms/${pid}/providers/${provider}`, { method: "DELETE" }),

  // Knowledge Sources
  listSources: (pid) => request(`/api/v1/platforms/${pid}/sources`),
  addWebsiteSource: (pid, body) => request(`/api/v1/platforms/${pid}/sources/website`, { method: "POST", body: JSON.stringify(body) }),
  triggerCrawl: (pid, sid) => request(`/api/v1/platforms/${pid}/sources/${sid}/crawl`, { method: "POST" }),
  deleteSource: (pid, sid) => request(`/api/v1/platforms/${pid}/sources/${sid}`, { method: "DELETE" }),
  uploadDocument: (pid, file, title) => {
    const fd = new FormData();
    fd.append("file", file);
    if (title) fd.append("title", title);
    return request(`/api/v1/platforms/${pid}/sources/upload`, { method: "POST", body: fd });
  },

  // Golden Q&A
  listGoldenQA: (pid) => request(`/api/v1/platforms/${pid}/golden-qa`),
  createGoldenQA: (pid, body) => request(`/api/v1/platforms/${pid}/golden-qa`, { method: "POST", body: JSON.stringify(body) }),
  deleteGoldenQA: (pid, qid) => request(`/api/v1/platforms/${pid}/golden-qa/${qid}`, { method: "DELETE" }),

  // Training Jobs
  listTrainingJobs: (pid) => request(`/api/v1/platforms/${pid}/training-jobs`),

  // Self-Learning & Analytics
  getAnalytics: (pid) => request(`/api/v1/platforms/${pid}/analytics`),
  listGaps: (pid, status) => request(`/api/v1/platforms/${pid}/gaps${status ? `?status=${status}` : ""}`),
  suggestGap: (pid, gid) => request(`/api/v1/platforms/${pid}/gaps/${gid}/suggest`, { method: "POST" }),
  promoteGap: (pid, gid, body) => request(`/api/v1/platforms/${pid}/gaps/${gid}/promote`, { method: "POST", body: JSON.stringify(body) }),
  dismissGap: (pid, gid) => request(`/api/v1/platforms/${pid}/gaps/${gid}/dismiss`, { method: "POST" }),

  // Public Widget Feedback
  submitFeedback: (widgetKey, messageId, rating, correction_note) =>
    fetch(`${BASE_URL}/api/v1/messages/${messageId}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Platform-Key": widgetKey },
      body: JSON.stringify({ rating, correction_note }),
    }).then((r) => r.json()),

  // Public SSE Streaming Chat
  async streamChat(widgetKey, { message, conversation_id, visitor_id }, onEvent) {
    const res = await fetch(`${BASE_URL}/api/v1/chat/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Platform-Key": widgetKey },
      body: JSON.stringify({ message, conversation_id, visitor_id }),
    });
    if (!res.ok || !res.body) {
      throw new Error(`Chat stream failed (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";

      for (const block of blocks) {
        let eventName = "message";
        let dataLine = "";
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) eventName = line.slice(6).trim();
          if (line.startsWith("data:")) dataLine += line.slice(5).trim();
        }
        if (!dataLine) continue;
        try {
          onEvent(eventName, JSON.parse(dataLine));
        } catch {
          // ignore malformed event chunk
        }
      }
    }
  },
};
