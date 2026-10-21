// 서버 API 호출

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

async function handle(res) {
  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent("baton:auth-required"));
  }
  const type = res.headers.get("content-type") || "";
  const body = type.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) {
    let msg = typeof body === "string" ? body : body.detail;
    if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join(", ");
    throw new ApiError(msg || `요청 실패(${res.status})`, res.status);
  }
  return body;
}

export const api = {
  get: (path) => fetch(`/api${path}`, { credentials: "same-origin" }).then(handle),
  send: (method, path, data) => fetch(`/api${path}`, {
    method, credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: data === undefined ? undefined : JSON.stringify(data),
  }).then(handle),
  post: (path, data) => api.send("POST", path, data ?? {}),
  put: (path, data) => api.send("PUT", path, data),
  patch: (path, data) => api.send("PATCH", path, data),
  del: (path) => api.send("DELETE", path),

  /** FormData 업로드(진행률 콜백). */
  upload(path, form, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api${path}`);
      xhr.withCredentials = true;
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      xhr.onload = () => {
        let body = xhr.responseText;
        try { body = JSON.parse(body); } catch { /* 글자 응답 */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body);
        else reject(new ApiError(body?.detail || `업로드 실패(${xhr.status})`, xhr.status));
      };
      xhr.onerror = () => reject(new ApiError("서버에 연결할 수 없습니다.", 0));
      xhr.send(form);
    });
  },
};

/** 작업이 끝날 때까지 진행률을 받아 온다. */
export async function waitJob(jobId, onUpdate, interval = 700) {
  for (;;) {
    const job = await api.get(`/jobs/${jobId}`);
    if (onUpdate?.(job) === false) return job; // 화면을 떠나면 그만 받는다
    if (job.status === "done" || job.status === "failed") return job;
    await new Promise((r) => setTimeout(r, interval));
  }
}
