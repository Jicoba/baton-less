import { useEffect, useRef, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api, downloadUrl } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import type { DocumentInfo, Job, Project, SegmentView } from "../types";
import { ErrorBox, JobProgress, KIND_LABELS, KindBadge, Loading, Modal, fmtSize, useApp, useJob } from "../ui";

interface DocList {
  documents: DocumentInfo[];
  kinds: { kind: string; label: string; count: number }[];
}

type PickedFile = { file: File; path: string };

/** 드래그한 폴더를 하위 폴더까지 펼친다. */
async function filesFromDrop(e: React.DragEvent): Promise<PickedFile[]> {
  const out: PickedFile[] = [];
  const walk = (entry: any, prefix: string): Promise<void> =>
    new Promise((resolve) => {
      if (entry.isFile) {
        entry.file((f: File) => {
          out.push({ file: f, path: prefix + f.name });
          resolve();
        }, () => resolve());
      } else if (entry.isDirectory) {
        const reader = entry.createReader();
        const all: any[] = [];
        const read = () =>
          reader.readEntries(async (batch: any[]) => {
            if (!batch.length) {
              for (const ch of all) await walk(ch, `${prefix}${entry.name}/`);
              resolve();
            } else {
              all.push(...batch);
              read();
            }
          }, () => resolve());
        read();
      } else resolve();
    });
  const items = Array.from(e.dataTransfer.items || []);
  const entries = items.map((it) => (it as any).webkitGetAsEntry?.()).filter(Boolean);
  if (entries.length) {
    for (const en of entries) await walk(en, "");
  } else {
    Array.from(e.dataTransfer.files).forEach((f) => out.push({ file: f, path: f.name }));
  }
  return out;
}

export default function DocumentsPage() {
  const { project, setProject } = useOutletContext<ProjectOutlet>();
  const { role, toast } = useApp();
  const [list, setList] = useState<DocList | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [upload, setUpload] = useState<number | null>(null);
  const [over, setOver] = useState(false);
  const [viewer, setViewer] = useState<number | null>(null);
  const [importing, setImporting] = useState(false);
  const [filter, setFilter] = useState("all");
  const folderInput = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const pid = project?.id;

  const load = () => pid && api.get<DocList>(`/projects/${pid}/documents`).then(setList).catch(setError);
  const [job, setJob] = useJob(project?.active_job, (j) => {
    load();
    api.get<Project>(`/projects/${pid}`).then(setProject);
    if (j.status === "done") {
      const r = j.result as any;
      toast(`자료 처리 완료: ${r.processed ?? 0}건 처리${r.failed ? `, 실패 ${r.failed}건` : ""}`);
    }
  });
  useEffect(() => {
    load();
  }, [pid]);
  useEffect(() => {
    if (project?.active_job && !job) setJob(project.active_job);
  }, [project?.active_job?.id]);

  const send = async (files: PickedFile[]) => {
    if (!files.length || !pid) return;
    const form = new FormData();
    files.forEach(({ file, path }) => {
      form.append("files", file, file.name);
      form.append("paths", path);
    });
    setUpload(0);
    try {
      const res = await api.upload<{ job: Job; registered: any }>(`/projects/${pid}/upload`, form, setUpload);
      setJob(res.job);
      const r = res.registered;
      toast(`${r.added}건 추가${r.updated ? `, ${r.updated}건 갱신` : ""}${r.skipped ? `, ${r.skipped}건 건너뜀` : ""}${r.unsupported?.length ? `, 미지원 ${r.unsupported.length}건` : ""}`);
    } catch (e) {
      toast(e instanceof Error ? e.message : "업로드 실패");
    } finally {
      setUpload(null);
    }
  };

  const fromInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []).map((f) => ({ file: f, path: (f as any).webkitRelativePath || f.name }));
    e.target.value = "";
    send(files);
  };

  const changeKind = async (d: DocumentInfo, kind: string) => {
    try {
      await api.patch(`/documents/${d.id}`, { doc_kind: kind });
      toast(`'${d.filename}'을(를) ${KIND_LABELS[kind]}(으)로 지정했습니다. 초안을 다시 만들면 반영됩니다.`);
      load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "변경 실패");
    }
  };

  const remove = async (d: DocumentInfo) => {
    if (!confirm(`'${d.filename}'을(를) 자료에서 뺄까요? (보관 사본과 원본 파일은 그대로 둡니다)`)) return;
    await api.del(`/documents/${d.id}`);
    load();
  };

  const reprocess = async () => {
    try {
      const r = await api.post<{ job: Job }>(`/projects/${pid}/reprocess`);
      setJob(r.job);
    } catch (e) {
      toast(e instanceof Error ? e.message : "재처리 실패");
    }
  };

  const busy = upload != null || (job && (job.status === "queued" || job.status === "running"));
  const docs = (list?.documents || []).filter((d) => filter === "all" || (filter === "problem" ? d.extract_status !== "done" : d.doc_kind === filter));
  const editable = role === "predecessor";

  return (
    <>
      <div className="page-head">
        <div>
          <h1>자료·문서</h1>
          <p className="sub">한글(HWP·HWPX)·PDF·엑셀·워드·CSV·텍스트·메일(EML) 파일을 폴더째 넣을 수 있습니다. 원본은 읽기만 하고 고치지 않습니다.</p>
        </div>
        {editable && list && list.documents.length > 0 && <button className="btn sm" onClick={reprocess} disabled={!!busy}>전체 다시 처리</button>}
      </div>

      {editable && (
        <div
          className={`dropzone ${over ? "over" : ""}`}
          style={{ marginBottom: 16 }}
          onDragOver={(e) => {
            e.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={async (e) => {
            e.preventDefault();
            setOver(false);
            send(await filesFromDrop(e));
          }}
        >
          <p style={{ fontWeight: 700, marginBottom: 6 }}>업무 폴더를 여기에 끌어다 놓으세요</p>
          <p className="small muted" style={{ marginBottom: 12 }}>하위 폴더 구조는 출처 경로로 남습니다. ZIP 파일도 풀어서 처리합니다.</p>
          <div className="row" style={{ justifyContent: "center" }}>
            <button className="btn primary" onClick={() => folderInput.current?.click()} disabled={!!busy}>폴더 선택</button>
            <button className="btn" onClick={() => fileInput.current?.click()} disabled={!!busy}>파일 선택(ZIP 포함)</button>
            <button className="btn" onClick={() => setImporting(true)} disabled={!!busy}>서버 폴더·문서시스템에서 가져오기</button>
          </div>
          <input ref={folderInput} type="file" multiple hidden onChange={fromInput} {...({ webkitdirectory: "", directory: "" } as any)} />
          <input ref={fileInput} type="file" multiple hidden onChange={fromInput} />
          {upload != null && (
            <div style={{ maxWidth: 420, margin: "14px auto 0" }}>
              <div className="progress"><div style={{ width: `${upload * 100}%` }} /></div>
              <p className="small muted" style={{ marginTop: 4 }}>업로드 중 {Math.round(upload * 100)}%</p>
            </div>
          )}
        </div>
      )}

      <div style={{ marginBottom: 16 }}><JobProgress job={job} /></div>
      <ErrorBox error={error} />

      <div className="card">
        <div className="card-head">
          <div className="seg" role="tablist" aria-label="문서 거르기">
            <button className={filter === "all" ? "on" : ""} onClick={() => setFilter("all")}>전체 {list?.documents.length ?? 0}</button>
            {list?.kinds.map((k) => (
              <button key={k.kind} className={filter === k.kind ? "on" : ""} onClick={() => setFilter(k.kind)}>{KIND_LABELS[k.kind] || k.label} {k.count}</button>
            ))}
            <button className={filter === "problem" ? "on" : ""} onClick={() => setFilter("problem")}>실패·제외</button>
          </div>
        </div>
        {!list ? <Loading /> : docs.length === 0 ? (
          <div className="empty">문서가 없습니다.</div>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table className="tbl">
              <thead>
                <tr><th>파일</th><th>형식</th><th>역할</th><th>문서일</th><th className="num">분량</th><th className="num">개인정보</th><th>상태</th><th /></tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id}>
                    <td style={{ maxWidth: 360 }}>
                      <button className="btn ghost sm" style={{ padding: 0, height: "auto", fontWeight: 600, textAlign: "left", whiteSpace: "normal" }} onClick={() => d.extract_status === "done" && setViewer(d.id)} disabled={d.extract_status !== "done"}>
                        {d.title || d.filename}
                      </button>
                      <div className="small faint ellipsis" title={d.rel_path}>{d.rel_path}</div>
                    </td>
                    <td><span className="badge b-outline">{d.format_label}</span></td>
                    <td>
                      {editable && d.extract_status === "done" ? (
                        <select className="select" style={{ width: 110, padding: "3px 6px" }} value={d.doc_kind} onChange={(e) => changeKind(d, e.target.value)} title={d.kind_reason}>
                          {Object.entries(KIND_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                        </select>
                      ) : <KindBadge kind={d.doc_kind} />}
                      <div className="small faint" style={{ maxWidth: 200 }}>{d.kind_manual ? "직접 지정" : d.kind_reason}</div>
                    </td>
                    <td className="small nowrap">{d.doc_date || "-"}</td>
                    <td className="num small">{d.char_count ? `${d.char_count.toLocaleString()}자` : fmtSize(d.size)}</td>
                    <td className="num">{d.pii_count ? <span className="badge b-red">{d.pii_count}</span> : <span className="faint">0</span>}</td>
                    <td>
                      {d.extract_status === "done" && <span className="badge b-green">처리됨</span>}
                      {d.extract_status === "pending" && <span className="badge b-gray">대기</span>}
                      {d.extract_status === "failed" && <span className="badge b-red" title={d.extract_error}>실패</span>}
                      {d.extract_status === "skipped" && <span className="badge b-outline" title={d.extract_error}>제외</span>}
                      {d.extract_error && <div className="small" style={{ color: "var(--danger)", maxWidth: 220 }}>{d.extract_error}</div>}
                      {d.warnings?.map((w, i) => <div key={i} className="small" style={{ color: "var(--warn)", maxWidth: 220 }}>{w}</div>)}
                    </td>
                    <td>{editable && <button className="btn ghost sm" onClick={() => remove(d)} title="자료에서 빼기">빼기</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {viewer != null && <DocumentViewer id={viewer} onClose={() => setViewer(null)} />}
      {importing && pid && <ImportDialog pid={pid} onClose={() => setImporting(false)} onStarted={(j) => { setImporting(false); setJob(j); }} />}
    </>
  );
}

function DocumentViewer({ id, onClose }: { id: number; onClose: () => void }) {
  const [data, setData] = useState<{ document: DocumentInfo; segments: SegmentView[]; pii_summary: { type: string; label: string; count: number }[] } | null>(null);
  const [masked, setMasked] = useState(false);
  useEffect(() => {
    api.get<typeof data>(`/documents/${id}`).then(setData);
  }, [id]);

  const render = (s: SegmentView) => {
    if (masked) return s.text_masked || s.text;
    if (!s.pii?.length) return s.text;
    const parts: React.ReactNode[] = [];
    let pos = 0;
    [...s.pii].sort((a, b) => a.start - b.start).forEach((p, i) => {
      if (p.start < pos) return;
      parts.push(s.text.slice(pos, p.start));
      parts.push(<mark key={i} className="pii" title={`${p.label} → ${p.masked}`}>{s.text.slice(p.start, p.end)}</mark>);
      pos = p.end;
    });
    parts.push(s.text.slice(pos));
    return parts;
  };

  return (
    <Modal title={data?.document.title || "문서"} onClose={onClose}>
      {!data ? <Loading /> : (
        <>
          <div className="row small">
            <KindBadge kind={data.document.doc_kind} />
            <span className="badge b-outline">{data.document.format_label}</span>
            <span className="muted">{data.document.rel_path}</span>
          </div>
          {data.pii_summary.length > 0 && (
            <div className="notice warn">
              개인정보 {data.pii_summary.reduce((n, p) => n + p.count, 0)}건 탐지: {data.pii_summary.map((p) => `${p.label} ${p.count}`).join(", ")}
              <label className="row small" style={{ marginTop: 6, gap: 4 }}>
                <input type="checkbox" checked={masked} onChange={(e) => setMasked(e.target.checked)} /> 마스킹 결과로 보기
              </label>
            </div>
          )}
          <div>
            {data.segments.map((s) => (
              <div key={s.id} className="src-seg" style={{ color: "var(--text)" }}>
                <span className="lbl">{s.label}{s.kind !== "paragraph" ? ` · ${{ heading: "제목", table_row: "표", sheet_row: "시트", email_header: "메일 머리글", note: "각주" }[s.kind] || s.kind}` : ""}</span>
                {render(s)}
              </div>
            ))}
          </div>
          <a className="btn sm" href={downloadUrl(`/documents/${id}/original`)}>원본 파일 내려받기</a>
        </>
      )}
    </Modal>
  );
}

function ImportDialog({ pid, onClose, onStarted }: { pid: number; onClose: () => void; onStarted: (j: Job) => void }) {
  const { toast } = useApp();
  const [connectors, setConnectors] = useState<{ name: string; label: string; description: string }[]>([]);
  const [conn, setConn] = useState("folder");
  const [path, setPath] = useState("");
  const [listing, setListing] = useState<{ path: string; root_label: string; entries: any[] } | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    api.get<typeof connectors>("/connectors").then(setConnectors);
  }, []);
  useEffect(() => {
    setError(null);
    api.get<typeof listing>(`/connectors/${conn}/browse?path=${encodeURIComponent(path)}`).then(setListing).catch(setError);
  }, [conn, path]);

  const start = async (target: string) => {
    try {
      const r = await api.post<{ job: Job; registered: any }>(`/projects/${pid}/import`, { connector: conn, path: target });
      toast(`${r.registered.added}건을 가져왔습니다. 처리를 시작합니다.`);
      onStarted(r.job);
    } catch (e) {
      setError(e);
    }
  };

  const up = path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
  return (
    <Modal title="서버 폴더·문서시스템에서 가져오기" onClose={onClose}>
      <div className="seg">
        {connectors.map((c) => (
          <button key={c.name} className={conn === c.name ? "on" : ""} onClick={() => { setConn(c.name); setPath(""); }}>{c.label}</button>
        ))}
      </div>
      <p className="small muted">{connectors.find((c) => c.name === conn)?.description}</p>
      <ErrorBox error={error} />
      <div className="row small">
        <strong>{listing?.root_label}</strong>
        <span className="muted">/ {path || "(최상위)"}</span>
        {path && <button className="btn ghost sm" onClick={() => setPath(up)}>↑ 위로</button>}
      </div>
      <div className="card" style={{ maxHeight: 320, overflowY: "auto" }}>
        <table className="tbl">
          <tbody>
            {listing?.entries.map((e) => (
              <tr key={e.path}>
                <td>
                  {e.type === "dir" ? <button className="btn ghost sm" onClick={() => setPath(e.path)}>📁 {e.name}</button> : <span className="small">{e.type === "doc" ? "📄" : "·"} {e.name}</span>}
                  {e.date && <span className="small faint"> {e.date}</span>}
                </td>
                <td className="small muted num">{e.type === "dir" ? `${e.files}건` : e.size ? fmtSize(e.size) : e.doc_no}</td>
                <td style={{ width: 90 }}>
                  {(e.type === "dir" || e.type === "doc") && <button className="btn sm" onClick={() => start(e.path)}>가져오기</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Modal>
  );
}
