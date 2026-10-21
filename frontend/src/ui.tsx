import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "./api";
import type { Citation, Job, Role } from "./types";

/* ───────── 배지 ───────── */

export const FLAG_META: Record<string, { label: string; cls: string; help: string }> = {
  unverified: { label: "검증 필요", cls: "b-amber", help: "문장의 숫자·날짜가 인용 원문에서 확인되지 않았거나 근거 번호가 없습니다." },
  conflict: { label: "충돌", cls: "b-red", help: "문서마다 날짜·연락처 등이 서로 다릅니다." },
  uncertain: { label: "불확실", cls: "b-amber", help: "'~것 같음', '미정', '확인 필요' 같은 불확실한 표현이 있습니다." },
  memo_only: { label: "개인메모 근거", cls: "b-purple", help: "공식 문서가 아니라 개인 메모에만 근거한 내용입니다." },
  missing: { label: "누락", cls: "b-gray", help: "자료에서 이 항목의 근거를 찾지 못했습니다." },
};

export function FlagBadge({ flag }: { flag: string }) {
  const m = FLAG_META[flag];
  if (!m) return null;
  return (
    <span className={`badge ${m.cls}`} title={m.help}>
      {m.label}
    </span>
  );
}

const KIND_CLS: Record<string, string> = {
  official: "b-blue", memo: "b-purple", reference: "b-teal", external: "b-gray", email: "b-green", unknown: "b-outline",
};
export const KIND_LABELS: Record<string, string> = {
  official: "공식문서", memo: "개인메모", reference: "참고자료", external: "외부자료", email: "업무메일", unknown: "미분류",
};
export function KindBadge({ kind }: { kind: string }) {
  return <span className={`badge ${KIND_CLS[kind] || "b-outline"}`}>{KIND_LABELS[kind] || kind}</span>;
}

export function OriginBadge({ origin }: { origin: string }) {
  if (origin === "llm") return <span className="badge b-teal" title="AI가 근거를 바탕으로 작성">AI 작성</span>;
  if (origin === "user") return <span className="badge b-blue" title="전임자가 직접 작성">직접 작성</span>;
  return <span className="badge b-gray" title="규칙으로 원문에서 추출">원문 발췌</span>;
}

export const STATUS_LABELS: Record<string, string> = { draft: "초안", in_review: "검토 중", approved: "승인", published: "게시" };
export function StatusBadge({ status }: { status: string | null | undefined }) {
  if (!status) return <span className="badge b-outline">인수인계서 없음</span>;
  const cls = { draft: "b-gray", in_review: "b-amber", approved: "b-blue", published: "b-green" }[status] || "b-gray";
  return <span className={`badge ${cls}`}>{STATUS_LABELS[status] || status}</span>;
}

/* ───────── 앱 컨텍스트 (역할·알림·출처 패널) ───────── */

interface AppCtx {
  role: Role;
  setRole: (r: Role) => void;
  toast: (msg: string) => void;
  openSource: (c: Citation) => void;
  llmLabel: string;
  llmActive: string;
  refreshSettings: () => void;
}
export const AppContext = createContext<AppCtx>(null as unknown as AppCtx);
export const useApp = () => useContext(AppContext);

export function useToast() {
  const [msg, setMsg] = useState<string | null>(null);
  const timer = useRef<number>();
  const toast = useCallback((m: string) => {
    setMsg(m);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setMsg(null), 4200);
  }, []);
  const node = msg ? <div className="toast" role="status">{msg}</div> : null;
  return { toast, node };
}

/* ───────── 작업 진행 ───────── */

export function useJob(initial: Job | null | undefined, onDone?: (j: Job) => void) {
  const [job, setJob] = useState<Job | null>(initial ?? null);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;
  useEffect(() => {
    if (!job || job.status === "done" || job.status === "failed") return;
    const t = window.setTimeout(async () => {
      try {
        const j = await api.get<Job>(`/jobs/${job.id}`);
        setJob(j);
        if (j.status === "done" || j.status === "failed") doneRef.current?.(j);
      } catch {
        /* 다음 주기에 다시 시도 */
      }
    }, 900);
    return () => window.clearTimeout(t);
  }, [job]);
  return [job, setJob] as const;
}

export function JobProgress({ job }: { job: Job | null }) {
  if (!job) return null;
  if (job.status === "failed") return <div className="notice error">작업 실패: {job.message}</div>;
  if (job.status === "done") return null;
  const label = { ingest: "자료 처리", generate: "초안 생성", embed: "임베딩 계산" }[job.type] || job.type;
  return (
    <div className="card card-pad" aria-live="polite">
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
        <strong>{label} 중…</strong>
        <span className="muted small">{Math.round(job.progress * 100)}%</span>
      </div>
      <div className="progress"><div style={{ width: `${Math.max(4, job.progress * 100)}%` }} /></div>
      <p className="muted small" style={{ marginTop: 6 }}>{job.message}</p>
    </div>
  );
}

/* ───────── 공통 조각 ───────── */

export function Modal({ title, onClose, children, footer }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h2>{title}</h2>
          <button className="btn ghost sm" onClick={onClose} aria-label="닫기">✕</button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function CiteChip({ c, onOpen }: { c: Citation; onOpen: (c: Citation) => void }) {
  return (
    <button className={`cite ${c.doc_kind === "memo" ? "memo" : ""}`} onClick={() => onOpen(c)} title={c.quote || c.label}>
      <svg width="11" height="11" viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M4 1h6l4 4v10H4zM10 1v4h4" opacity=".9" /></svg>
      <span>{c.eid ? `${c.eid} · ` : ""}{c.label}</span>
    </button>
  );
}

export function Loading({ text = "불러오는 중…" }: { text?: string }) {
  return <div className="empty">{text}</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  return <div className="notice error">{error instanceof Error ? error.message : String(error)}</div>;
}

/** 원문 문장에서 인용문을 찾아 강조한다(공백 차이는 무시). */
export function highlight(text: string, quote: string): ReactNode {
  const q = (quote || "").replace(/…$/, "").trim();
  if (!q || q.length < 4) return text;
  let idx = text.indexOf(q);
  let len = q.length;
  if (idx < 0) {
    const head = q.slice(0, Math.min(24, q.length));
    idx = text.indexOf(head);
    len = head.length;
  }
  if (idx < 0) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark>{text.slice(idx, idx + len)}</mark>
      {text.slice(idx + len)}
    </>
  );
}

export function fmtDate(iso?: string | null) {
  if (!iso) return "";
  const d = new Date(iso);
  return `${d.getFullYear()}. ${d.getMonth() + 1}. ${d.getDate()}. ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export function fmtSize(n: number) {
  if (n < 1024) return `${n}B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)}KB`;
  return `${(n / 1024 / 1024).toFixed(1)}MB`;
}
