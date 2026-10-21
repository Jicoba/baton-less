import type { Role } from "./types";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const ROLE_KEY = "baton.role";
const NAME_KEY = "baton.name";

export function getRole(): Role {
  try {
    return (localStorage.getItem(ROLE_KEY) as Role) || "predecessor";
  } catch {
    return "predecessor";
  }
}

export function setRole(role: Role) {
  try {
    localStorage.setItem(ROLE_KEY, role);
  } catch {
    /* 저장소를 쓸 수 없는 환경에서는 무시 */
  }
}

export function getUserName(): string {
  try {
    return localStorage.getItem(NAME_KEY) || "";
  } catch {
    return "";
  }
}

export function setUserName(name: string) {
  try {
    localStorage.setItem(NAME_KEY, name);
  } catch {
    /* 무시 */
  }
}

function headers(json = true): HeadersInit {
  const h: Record<string, string> = {
    "X-User-Role": getRole(),
    "X-User-Name": encodeURIComponent(getUserName()),
  };
  if (json) h["Content-Type"] = "application/json";
  return h;
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `요청 실패 (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* 본문 없음 */
    }
    if (res.status === 401) window.dispatchEvent(new CustomEvent("baton:unauthorized"));
    throw new ApiError(res.status, msg);
  }
  const type = res.headers.get("content-type") || "";
  return (type.includes("application/json") ? res.json() : (res.text() as unknown)) as Promise<T>;
}

export const api = {
  get: <T>(path: string) => fetch(`/api${path}`, { headers: headers(false), credentials: "same-origin" }).then((r) => handle<T>(r)),
  post: <T>(path: string, body?: unknown) =>
    fetch(`/api${path}`, { method: "POST", headers: headers(), body: JSON.stringify(body ?? {}), credentials: "same-origin" }).then((r) =>
      handle<T>(r),
    ),
  put: <T>(path: string, body: unknown) =>
    fetch(`/api${path}`, { method: "PUT", headers: headers(), body: JSON.stringify(body), credentials: "same-origin" }).then((r) =>
      handle<T>(r),
    ),
  patch: <T>(path: string, body: unknown) =>
    fetch(`/api${path}`, { method: "PATCH", headers: headers(), body: JSON.stringify(body), credentials: "same-origin" }).then((r) =>
      handle<T>(r),
    ),
  del: <T>(path: string) => fetch(`/api${path}`, { method: "DELETE", headers: headers(false), credentials: "same-origin" }).then((r) => handle<T>(r)),
  upload: <T>(path: string, form: FormData, onProgress?: (p: number) => void) =>
    new Promise<T>((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api${path}`);
      const h = headers(false) as Record<string, string>;
      Object.entries(h).forEach(([k, v]) => xhr.setRequestHeader(k, v));
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      xhr.onload = () => {
        let body: any = null;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          /* JSON 아님 */
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
        else reject(new ApiError(xhr.status, body?.detail || `업로드 실패 (${xhr.status})`));
      };
      xhr.onerror = () => reject(new ApiError(0, "네트워크 오류로 업로드하지 못했습니다."));
      xhr.send(form);
    }),
};

export function downloadUrl(path: string) {
  return `/api${path}`;
}
