import { useCallback, useEffect, useMemo, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api, downloadUrl } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import type { AppSettings, Citation, HandoverDoc, HandoverItem, HandoverSection, Job } from "../types";
import { CiteChip, ErrorBox, FLAG_META, FlagBadge, JobProgress, Loading, Modal, OriginBadge, StatusBadge, fmtDate, useApp, useJob } from "../ui";

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

export default function HandoverPage() {
  const { project } = useOutletContext<ProjectOutlet>();
  const { role, toast, openSource, llmActive } = useApp();
  const [doc, setDoc] = useState<HandoverDoc | null>(null);
  const [draft, setDraft] = useState<HandoverSection[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [editing, setEditing] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [flagFilter, setFlagFilter] = useState<string | null>(null);
  const [showGen, setShowGen] = useState(false);
  const [saving, setSaving] = useState(false);
  const pid = project?.id;
  const readOnly = role === "successor";

  const load = useCallback(() => {
    if (!pid) return;
    api.get<HandoverDoc>(readOnly ? `/projects/${pid}/handover/published` : `/projects/${pid}/handover`)
      .then((d) => {
        setDoc(d);
        setDraft(d.exists ? clone(d.sections) : null);
        setDirty(false);
      })
      .catch(setError);
  }, [pid, readOnly]);

  useEffect(() => {
    load();
    setEditing(false);
  }, [load]);

  const [job, setJob] = useJob(project?.active_job?.type === "generate" ? project.active_job : null, (j) => {
    if (j.status === "done") {
      const r = j.result as any;
      toast(r.message || "초안을 만들었습니다.");
      if (r.notices?.length) setTimeout(() => toast(r.notices.join(" / ")), 4500);
    }
    load();
  });

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const mutate = (fn: (secs: HandoverSection[]) => void) => {
    setDraft((prev) => {
      const next = clone(prev || []);
      fn(next);
      return next;
    });
    setDirty(true);
  };

  const save = async (comment = "") => {
    if (!pid || !draft) return;
    setSaving(true);
    try {
      const d = await api.put<HandoverDoc>(`/projects/${pid}/handover`, { sections: draft, comment });
      setDoc(d);
      setDraft(clone(d.sections));
      setDirty(false);
      toast(`저장했습니다 (v${d.version_no}).`);
    } catch (e) {
      toast(e instanceof Error ? e.message : "저장 실패");
    } finally {
      setSaving(false);
    }
  };

  const status = async (action: "approve" | "publish" | "reopen") => {
    if (dirty) return toast("먼저 수정한 내용을 저장하세요.");
    const msg = {
      approve: "검토를 마치고 승인할까요? 승인 후 게시하면 후임자 화면에 나타납니다.",
      publish: "후임자에게 게시할까요? 후임자는 이 버전을 기준으로 보고 질문합니다.",
      reopen: "다시 검토 중 상태로 돌릴까요?",
    }[action];
    if (!confirm(msg)) return;
    try {
      const d = await api.post<HandoverDoc>(`/projects/${pid}/handover/status`, { action });
      setDoc(d);
      setDraft(clone(d.sections));
      toast({ approve: "승인했습니다.", publish: "후임자에게 게시했습니다.", reopen: "검토를 다시 시작합니다." }[action]);
    } catch (e) {
      toast(e instanceof Error ? e.message : "처리하지 못했습니다.");
    }
  };

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    draft?.forEach((s) => s.items.forEach((it) => it.flags.forEach((f) => (c[f] = (c[f] || 0) + 1))));
    return c;
  }, [draft]);
  const unreviewed = draft?.filter((s) => s.review_status !== "reviewed").length ?? 0;

  if (!project) return null;
  if (error) return <ErrorBox error={error} />;
  if (!doc) return <Loading />;

  if (readOnly && !doc.exists) {
    return (
      <div className="card empty">
        <h2 style={{ marginBottom: 8 }}>아직 게시된 인수인계서가 없습니다</h2>
        <p>전임자가 초안을 검토·승인한 뒤 게시하면 여기에 나타납니다. 그동안 원문 자료와 질의응답을 이용할 수 있습니다.</p>
      </div>
    );
  }

  if (!doc.exists) {
    return (
      <>
        <div className="page-head"><div><h1>인수인계서 초안</h1><p className="sub">자료를 근거로 섹션별 항목과 출처를 만듭니다.</p></div></div>
        <JobProgress job={job} />
        {!job || job.status !== "running" ? <GeneratePanel pid={project.id} llmActive={llmActive} onStarted={setJob} hasDocs={(project.stats?.done ?? 0) > 0} /> : null}
      </>
    );
  }

  return (
    <>
      <div className="page-head">
        <div>
          <div className="row" style={{ marginBottom: 4 }}>
            <StatusBadge status={doc.status} />
            <span className="badge b-outline">v{doc.version_no}</span>
            {doc.published_version && <span className="badge b-green">게시 v{doc.published_version}</span>}
            {readOnly && <span className="badge b-blue">후임자용 게시본</span>}
          </div>
          <h1>{doc.title}</h1>
          <p className="sub">
            작성: {doc.generated_with || "-"}
            {doc.approved_by && ` · 승인: ${doc.approved_by} ${fmtDate(doc.approved_at)}`}
          </p>
        </div>
        <div className="row">
          {!readOnly && !editing && (
            <>
              <button className="btn" onClick={() => setShowGen(true)}>초안 다시 만들기</button>
              <button className="btn primary" onClick={() => setEditing(true)}>검토·수정</button>
            </>
          )}
          {!readOnly && editing && (
            <>
              <button className="btn" onClick={() => { if (!dirty || confirm("저장하지 않은 수정을 버릴까요?")) { setDraft(clone(doc.sections)); setDirty(false); setEditing(false); } }}>편집 닫기</button>
              <button className="btn primary" disabled={!dirty || saving} onClick={() => save(prompt("수정 내용 메모(선택)") || "")}>{saving ? "저장 중…" : dirty ? "저장" : "저장됨"}</button>
            </>
          )}
          {!readOnly && !editing && doc.status !== "approved" && doc.status !== "published" && <button className="btn accent" onClick={() => status("approve")}>승인</button>}
          {!readOnly && doc.status === "approved" && <button className="btn accent" onClick={() => status("publish")}>후임자에게 게시</button>}
          {!readOnly && (doc.status === "approved" || doc.status === "published") && !editing && <button className="btn" onClick={() => status("reopen")}>검토 재개</button>}
          <a className="btn" href={downloadUrl(`/projects/${project.id}/handover/export?format=docx${readOnly && doc.published_version ? `&version=${doc.published_version}` : ""}`)}>DOCX</a>
          <a className="btn" href={downloadUrl(`/projects/${project.id}/handover/export?format=md${readOnly && doc.published_version ? `&version=${doc.published_version}` : ""}`)}>MD</a>
        </div>
      </div>

      <JobProgress job={job} />

      {!readOnly && (
        <div className="notice info" style={{ marginBottom: 14 }}>
          항목마다 붙은 <strong>출처</strong>를 누르면 원문 위치가 열립니다. 노란·빨간 표시는 원문 대조가 필요한 항목입니다.
          {unreviewed > 0 && ` 검토 전 섹션 ${unreviewed}개가 남았습니다.`}
          {editing ? " 수정 후 저장하면 새 버전이 만들어지고, 버전 이력에서 비교할 수 있습니다." : ""}
        </div>
      )}

      <div className="row" style={{ marginBottom: 14 }}>
        <span className="small muted">표시만 보기:</span>
        <button className={`btn sm ${flagFilter === null ? "primary" : ""}`} onClick={() => setFlagFilter(null)}>전체</button>
        {Object.entries(FLAG_META).map(([k, m]) => counts[k] ? (
          <button key={k} className={`btn sm ${flagFilter === k ? "primary" : ""}`} onClick={() => setFlagFilter(flagFilter === k ? null : k)} title={m.help}>
            {m.label} {counts[k]}
          </button>
        ) : null)}
      </div>

      <div className="doc-sections">
        {draft?.map((sec, si) => (
          <SectionCard
            key={sec.key}
            pid={project.id}
            sec={sec}
            editing={editing}
            flagFilter={flagFilter}
            onOpen={openSource}
            onChange={(fn) => mutate((secs) => fn(secs[si]))}
          />
        ))}
      </div>

      {showGen && (
        <Modal title="초안 다시 만들기" onClose={() => setShowGen(false)}>
          <div className="notice warn">지금 내용은 버전 이력에 남고, 새 초안이 다음 버전으로 만들어집니다. 직접 고친 내용은 새 초안에 자동으로 옮겨지지 않습니다.</div>
          <GeneratePanel pid={project.id} llmActive={llmActive} hasDocs onStarted={(j) => { setShowGen(false); setJob(j); }} compact />
        </Modal>
      )}
    </>
  );
}

function GeneratePanel({ pid, llmActive, onStarted, hasDocs, compact }: { pid: number; llmActive: string; onStarted: (j: Job) => void; hasDocs: boolean; compact?: boolean }) {
  const { toast } = useApp();
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [mode, setMode] = useState<"auto" | "rules">(llmActive === "rules" ? "rules" : "auto");
  const [profile, setProfile] = useState(llmActive);
  useEffect(() => {
    api.get<AppSettings>("/settings").then((s) => {
      setSettings(s);
      setProfile(s.llm.active);
    });
  }, []);
  const start = async () => {
    try {
      const r = await api.post<{ job: Job }>(`/projects/${pid}/handover/generate`, { mode, profile: mode === "auto" ? profile : null });
      onStarted(r.job);
    } catch (e) {
      toast(e instanceof Error ? e.message : "시작하지 못했습니다.");
    }
  };
  const aiProfiles = settings?.llm.profiles.filter((p) => p.provider !== "none") || [];
  return (
    <div className={compact ? "" : "card card-pad"} style={{ display: "grid", gap: 14 }}>
      {!hasDocs && <div className="notice warn">처리된 자료가 없습니다. 먼저 자료를 넣어 주세요.</div>}
      <div className="grid grid-2">
        <label className={`card card-pad ${mode === "auto" ? "step now" : ""}`} style={{ cursor: "pointer" }}>
          <div className="row"><input type="radio" checked={mode === "auto"} onChange={() => setMode("auto")} /> <strong>AI로 작성</strong></div>
          <p className="small muted" style={{ marginTop: 6 }}>섹션마다 근거(E1…)를 붙여 AI에 보내고, 근거 번호와 숫자·날짜를 원문과 대조합니다. 외부 AI에는 개인정보를 가명처리해 보냅니다.</p>
          <select className="select" style={{ marginTop: 8 }} value={profile} onChange={(e) => { setProfile(e.target.value); setMode("auto"); }}>
            {aiProfiles.map((p) => <option key={p.key} value={p.key} disabled={!p.configured}>{p.label}{p.configured ? "" : " (키 미설정)"}</option>)}
          </select>
        </label>
        <label className={`card card-pad ${mode === "rules" ? "step now" : ""}`} style={{ cursor: "pointer" }}>
          <div className="row"><input type="radio" checked={mode === "rules"} onChange={() => setMode("rules")} /> <strong>AI 없이(규칙) 작성</strong></div>
          <p className="small muted" style={{ marginTop: 6 }}>일정·연락처·현안·역할 분담을 규칙으로 추출하고 원문 문장을 그대로 항목으로 씁니다. 모델이 없어도 바로 동작합니다.</p>
        </label>
      </div>
      <p className="small muted">연락망·주요 문서 목록은 정확성을 위해 항상 원문에서 그대로 가져옵니다. AI 호출이 실패하면 해당 섹션은 규칙 결과로 대체됩니다.</p>
      <div><button className="btn primary" onClick={start} disabled={!hasDocs}>초안 만들기</button></div>
    </div>
  );
}

function SectionCard({ pid, sec, editing, flagFilter, onOpen, onChange }: {
  pid: number; sec: HandoverSection; editing: boolean; flagFilter: string | null;
  onOpen: (c: Citation) => void; onChange: (fn: (s: HandoverSection) => void) => void;
}) {
  const [adding, setAdding] = useState(false);
  const items = sec.items.map((it, i) => ({ it, i })).filter(({ it }) => !flagFilter || it.flags.includes(flagFilter));
  if (flagFilter && items.length === 0) return null;
  const flagCounts: Record<string, number> = {};
  sec.items.forEach((it) => it.flags.forEach((f) => (flagCounts[f] = (flagCounts[f] || 0) + 1)));

  return (
    <section className="card" aria-label={sec.title}>
      <div className="sec-head">
        <h3>{sec.title}</h3>
        <span className="small muted">{sec.items.length}개</span>
        {Object.entries(flagCounts).map(([f, n]) => <span key={f} className={`badge ${FLAG_META[f]?.cls}`}>{FLAG_META[f]?.label} {n}</span>)}
        <span className="grow" />
        {editing ? (
          <>
            <label className="row small" style={{ gap: 4 }}>
              <input type="checkbox" checked={sec.review_status === "reviewed"} onChange={(e) => onChange((s) => { s.review_status = e.target.checked ? "reviewed" : "pending"; })} />
              검토 완료
            </label>
            <button className="btn sm" onClick={() => setAdding(true)}>+ 항목 추가</button>
          </>
        ) : sec.review_status === "reviewed" ? <span className="badge b-green">검토 완료</span> : <span className="badge b-gray">검토 전</span>}
      </div>
      {sec.note && <div className="sec-note">{sec.note}</div>}
      <ul className="items">
        {items.map(({ it, i }) => (
          <ItemRow
            key={it.id ?? `new-${i}`}
            pid={pid}
            sectionKey={sec.key}
            item={it}
            editing={editing}
            onOpen={onOpen}
            first={i === 0}
            last={i === sec.items.length - 1}
            onChange={(fn) => onChange((s) => fn(s.items[i]))}
            onDelete={() => onChange((s) => { s.items.splice(i, 1); })}
            onMove={(d) => onChange((s) => { const [x] = s.items.splice(i, 1); s.items.splice(i + d, 0, x); })}
          />
        ))}
      </ul>
      {adding && (
        <ItemEditor
          pid={pid}
          title={`${sec.title}에 항목 추가`}
          initial={{ id: null, text: "", origin: "user", certainty: "high", flags: [], review_status: "edited", data: {}, citations: [] }}
          onClose={() => setAdding(false)}
          onSave={(item) => { onChange((s) => { s.items.push(item); }); setAdding(false); }}
        />
      )}
    </section>
  );
}

function ItemRow({ pid, sectionKey, item, editing, onOpen, onChange, onDelete, onMove, first, last }: {
  pid: number; sectionKey: string; item: HandoverItem; editing: boolean; onOpen: (c: Citation) => void;
  onChange: (fn: (it: HandoverItem) => void) => void; onDelete: () => void; onMove: (d: number) => void; first: boolean; last: boolean;
}) {
  const [edit, setEdit] = useState(false);
  const d = item.data || {};
  const when = sectionKey === "schedule" ? d.display : "";
  const details = [d.unverified, d.uncertain, ...(Array.isArray(d.conflicts) ? d.conflicts : [])].filter(Boolean);
  const cls = item.review_status === "confirmed" ? "confirmed" : item.flags.length ? "flagged" : "";
  return (
    <li className={`item ${cls}`}>
      <span className="bullet" aria-hidden="true" />
      <div>
        <div className="text">
          {when && <span className="when">{when}</span>}
          {item.text}
        </div>
        {details.length > 0 && <div className="detail">{details.join(" · ")}</div>}
        {d.original_text && editing && <div className="small faint" style={{ marginTop: 4 }}>원래 문장: {d.original_text}</div>}
        <div className="meta">
          <OriginBadge origin={item.origin} />
          {item.review_status === "confirmed" && <span className="badge b-green">확인 완료</span>}
          {item.review_status === "edited" && item.origin !== "user" && <span className="badge b-blue">수정됨</span>}
          {item.flags.map((f) => <FlagBadge key={f} flag={f} />)}
          {item.citations.map((c, ci) => <CiteChip key={c.id ?? ci} c={c} onOpen={onOpen} />)}
          {item.citations.length === 0 && item.origin !== "user" && <span className="small faint">출처 없음</span>}
        </div>
      </div>
      {editing && (
        <div className="actions">
          {item.flags.length > 0 && <button className="btn sm" title="원문을 확인했으면 표시를 지웁니다" onClick={() => onChange((it) => { it.flags = []; it.review_status = "confirmed"; })}>확인 완료</button>}
          <button className="btn ghost sm" onClick={() => setEdit(true)}>수정</button>
          <button className="btn ghost sm" disabled={first} onClick={() => onMove(-1)} aria-label="위로">↑</button>
          <button className="btn ghost sm" disabled={last} onClick={() => onMove(1)} aria-label="아래로">↓</button>
          <button className="btn ghost sm" style={{ color: "var(--danger)" }} onClick={() => confirm("이 항목을 지울까요?") && onDelete()}>삭제</button>
        </div>
      )}
      {edit && (
        <ItemEditor
          pid={pid}
          title="항목 수정"
          initial={item}
          onClose={() => setEdit(false)}
          onSave={(next) => { onChange((it) => Object.assign(it, next)); setEdit(false); }}
        />
      )}
    </li>
  );
}

interface SearchHit { chunk_id: number; document_id: number; filename: string; label: string; text: string; kind_label: string; doc_kind: string }

function ItemEditor({ pid, title, initial, onClose, onSave }: { pid: number; title: string; initial: HandoverItem; onClose: () => void; onSave: (it: HandoverItem) => void }) {
  const [text, setText] = useState(initial.text);
  const [cites, setCites] = useState<Citation[]>(initial.citations);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);
  const search = async () => {
    if (!q.trim()) return;
    setHits(await api.get<SearchHit[]>(`/projects/${pid}/search?q=${encodeURIComponent(q)}&limit=8`));
  };
  const attach = (h: SearchHit) => {
    const line = h.text.split("\n").find((l) => q.split(/\s+/).some((w) => w && l.includes(w))) || h.text.split("\n")[0];
    setCites([...cites, { chunk_id: h.chunk_id, document_id: h.document_id, label: `${h.filename} · ${h.label}`, quote: line.slice(0, 220), doc_kind: h.doc_kind }]);
  };
  return (
    <Modal
      title={title}
      onClose={onClose}
      footer={
        <>
          <button className="btn" onClick={onClose}>취소</button>
          <button className="btn primary" disabled={!text.trim()} onClick={() => onSave({ ...initial, text: text.trim(), citations: cites, review_status: "edited" })}>적용</button>
        </>
      }
    >
      <div className="field">
        <label>내용</label>
        <textarea className="textarea" rows={4} value={text} onChange={(e) => setText(e.target.value)} autoFocus />
      </div>
      <div className="field">
        <label>출처 ({cites.length})</label>
        <div className="row">
          {cites.map((c, i) => (
            <span key={i} className="cite" title={c.quote}>
              <span>{c.label}</span>
              <button className="btn ghost sm" style={{ height: 18, padding: "0 4px" }} onClick={() => setCites(cites.filter((_, j) => j !== i))} aria-label="출처 빼기">✕</button>
            </span>
          ))}
          {cites.length === 0 && <span className="small faint">아래에서 원문을 검색해 출처를 연결하세요.</span>}
        </div>
      </div>
      <div className="field">
        <label>원문 검색으로 출처 연결</label>
        <div className="row">
          <input className="input grow" style={{ width: "auto" }} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()} placeholder="예) 대관 회신" />
          <button className="btn" onClick={search}>검색</button>
        </div>
        {hits && (
          <div className="card" style={{ maxHeight: 220, overflowY: "auto" }}>
            {hits.length === 0 && <div className="empty">결과 없음</div>}
            {hits.map((h) => (
              <div key={h.chunk_id} className="row" style={{ padding: "8px 10px", borderBottom: "1px solid var(--border)", alignItems: "flex-start" }}>
                <div className="grow" style={{ minWidth: 0 }}>
                  <div className="small"><strong>{h.filename}</strong> · {h.label} <span className="faint">{h.kind_label}</span></div>
                  <div className="small muted" style={{ whiteSpace: "pre-wrap" }}>{h.text.slice(0, 180)}</div>
                </div>
                <button className="btn sm" onClick={() => attach(h)}>연결</button>
              </div>
            ))}
          </div>
        )}
      </div>
      <p className="small muted">고친 문장은 '수정됨'으로 표시되고 원래 문장은 버전 이력에 남습니다.</p>
    </Modal>
  );
}
