import { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api, downloadUrl } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import type { DiffResult, Revision } from "../types";
import { FlagBadge, Loading, fmtDate, useApp } from "../ui";

const ACTION: Record<string, { label: string; cls: string }> = {
  generate: { label: "초안 생성", cls: "b-teal" },
  save: { label: "검토·수정", cls: "b-amber" },
  approve: { label: "승인", cls: "b-blue" },
  publish: { label: "게시", cls: "b-green" },
  restore: { label: "복원", cls: "b-purple" },
  reopen: { label: "검토 재개", cls: "b-gray" },
};

export default function HistoryPage() {
  const { project } = useOutletContext<ProjectOutlet>();
  const { toast } = useApp();
  const [revs, setRevs] = useState<Revision[] | null>(null);
  const [a, setA] = useState<number | null>(null);
  const [b, setB] = useState<number | null>(null);
  const [diff, setDiff] = useState<DiffResult | null>(null);
  const [showSame, setShowSame] = useState(false);
  const pid = project?.id;

  const load = () =>
    pid && api.get<Revision[]>(`/projects/${pid}/handover/revisions`).then((r) => {
      setRevs(r);
      // 기본: 첫 초안 ↔ 최신 버전 비교
      const gen = [...r].reverse().find((x) => x.action === "generate");
      if (r.length >= 2) {
        setA(gen && gen.version_no !== r[0].version_no ? gen.version_no : r[1].version_no);
        setB(r[0].version_no);
      }
    });
  useEffect(() => {
    load();
  }, [pid]);
  useEffect(() => {
    if (pid && a && b && a !== b) api.get<DiffResult>(`/projects/${pid}/handover/diff?a=${Math.min(a, b)}&b=${Math.max(a, b)}`).then(setDiff);
  }, [pid, a, b]);

  const restore = async (v: number) => {
    if (!confirm(`v${v} 내용으로 되돌릴까요? 현재 내용은 이력에 남고 새 버전으로 복원됩니다.`)) return;
    await api.post(`/projects/${pid}/handover/restore`, { version: v });
    toast(`v${v}을(를) 복원했습니다.`);
    load();
  };

  if (!revs) return <Loading />;
  if (!revs.length) return <div className="card empty">아직 버전이 없습니다. 인수인계서 초안을 만들면 버전 이력이 시작됩니다.</div>;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>버전 이력·비교</h1>
          <p className="sub">초안 생성·수정·승인·게시마다 전체 내용을 버전으로 남깁니다. 두 버전을 골라 무엇이 바뀌었는지 비교하세요.</p>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: "minmax(280px, 360px) 1fr", alignItems: "start" }}>
        <div className="card">
          <div className="card-head"><strong>버전 {revs.length}개</strong><span className="small muted">A·B 를 골라 비교</span></div>
          <table className="tbl">
            <tbody>
              {revs.map((r) => (
                <tr key={r.version_no}>
                  <td style={{ width: 56 }}>
                    <div className="row" style={{ gap: 2 }}>
                      <button className={`btn sm ${a === r.version_no ? "primary" : ""}`} onClick={() => setA(r.version_no)} aria-label={`v${r.version_no}을 A로`}>A</button>
                      <button className={`btn sm ${b === r.version_no ? "primary" : ""}`} onClick={() => setB(r.version_no)} aria-label={`v${r.version_no}을 B로`}>B</button>
                    </div>
                  </td>
                  <td>
                    <div className="row"><strong>v{r.version_no}</strong><span className={`badge ${ACTION[r.action]?.cls || "b-gray"}`}>{ACTION[r.action]?.label || r.action}</span>{r.published && <span className="badge b-green">게시본</span>}</div>
                    <div className="small muted">{r.author} · {fmtDate(r.created_at)}</div>
                    {r.comment && <div className="small">{r.comment}</div>}
                    <div className="row" style={{ marginTop: 4 }}>
                      <a className="small" href={downloadUrl(`/projects/${pid}/handover/export?format=docx&version=${r.version_no}`)}>DOCX</a>
                      {r.version_no !== revs[0].version_no && <button className="btn ghost sm" onClick={() => restore(r.version_no)}>이 버전으로 복원</button>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card">
          <div className="card-head">
            <strong>{a && b && a !== b ? `v${Math.min(a, b)} → v${Math.max(a, b)} 비교` : "비교할 두 버전을 고르세요"}</strong>
            {diff && (
              <div className="row small">
                <span className="badge b-green">추가 {diff.summary.added}</span>
                <span className="badge b-amber">수정 {diff.summary.changed}</span>
                <span className="badge b-red">삭제 {diff.summary.removed}</span>
                <label className="row" style={{ gap: 4 }}><input type="checkbox" checked={showSame} onChange={(e) => setShowSame(e.target.checked)} /> 같은 항목도 보기</label>
              </div>
            )}
          </div>
          <div className="card-pad">
            {!diff || a === b ? <p className="muted">버전을 고르면 항목 단위(추가·수정·삭제)와 글자 단위 차이를 보여 줍니다.</p> : (
              diff.sections.map((s) => {
                const rows = s.rows.filter((r) => showSame || r.type !== "unchanged");
                const reviewChanged = s.review_old !== s.review_new;
                if (!rows.length && !reviewChanged) return null;
                return (
                  <div key={s.key} style={{ marginBottom: 16 }}>
                    <h3 style={{ marginBottom: 8 }}>{s.title} {reviewChanged && <span className="badge b-blue">{s.review_new === "reviewed" ? "검토 완료로 바뀜" : "검토 전으로 바뀜"}</span>}</h3>
                    {rows.map((r, i) => (
                      <div key={i} className={`diff-row ${r.type}`}>
                        {r.type === "changed" && r.ops ? r.ops.map(([op, t], j) => op === "insert" ? <ins key={j}>{t}</ins> : op === "delete" ? <del key={j}>{t}</del> : <span key={j}>{t}</span>) : (r.new || r.old)}
                        {r.type === "changed" && JSON.stringify(r.flags_old) !== JSON.stringify(r.flags_new) && (
                          <div className="small row" style={{ marginTop: 4 }}>
                            표시: {(r.flags_old || []).map((f) => <FlagBadge key={`o${f}`} flag={f} />)} → {(r.flags_new || []).length ? (r.flags_new || []).map((f) => <FlagBadge key={`n${f}`} flag={f} />) : <span className="badge b-green">없음</span>}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </>
  );
}
