import { useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import type { Citation } from "../types";
import { CiteChip, FLAG_META, Loading, useApp } from "../ui";

interface ChecksData {
  version: number | null;
  groups: { flag: string; label: string; items: { section: string; item_id: number; text: string; detail: string; conflicts: string[]; citations: Citation[] }[] }[];
  documents: { id: number; rel_path: string; status: string; error: string }[];
}

const ORDER = ["conflict", "unverified", "uncertain", "missing", "memo_only"];

export default function ChecksPage() {
  const { project } = useOutletContext<ProjectOutlet>();
  const { openSource } = useApp();
  const [data, setData] = useState<ChecksData | null>(null);

  useEffect(() => {
    if (project) api.get<ChecksData>(`/projects/${project.id}/checks`).then(setData);
  }, [project?.id]);

  if (!data) return <Loading />;
  const groups = ORDER.map((f) => data.groups.find((g) => g.flag === f)).filter(Boolean) as ChecksData["groups"];
  const total = groups.filter((g) => g.flag !== "memo_only").reduce((n, g) => n + g.items.length, 0);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>확인 필요</h1>
          <p className="sub">문서끼리 충돌하거나, 원문에서 확인되지 않거나, 불확실하거나, 개인 메모에만 근거한 내용입니다. 원문을 대조한 뒤 인수인계서 화면에서 고치거나 '확인 완료'로 표시하세요.</p>
        </div>
        <Link className="btn primary" to={`/p/${project?.id}/handover`}>인수인계서에서 고치기</Link>
      </div>
      {!data.version ? <div className="card empty">인수인계서 초안이 아직 없습니다.</div> : total === 0 && groups.every((g) => !g.items.length) ? (
        <div className="notice ok">확인이 필요한 항목이 없습니다.</div>
      ) : null}
      <div style={{ display: "grid", gap: 16 }}>
        {groups.map((g) => g.items.length > 0 && (
          <div key={g.flag} className="card">
            <div className="card-head">
              <div className="row"><span className={`badge ${FLAG_META[g.flag]?.cls}`}>{g.label}</span><strong>{g.items.length}건</strong></div>
              <span className="small muted">{FLAG_META[g.flag]?.help}</span>
            </div>
            <table className="tbl">
              <tbody>
                {g.items.map((it) => (
                  <tr key={`${g.flag}-${it.item_id}`}>
                    <td style={{ width: 150 }} className="small muted">{it.section}</td>
                    <td>
                      <div>{it.text}</div>
                      {(it.detail || it.conflicts?.length > 0) && <div className="small" style={{ color: "var(--warn)", marginTop: 4 }}>{[it.detail, ...(it.conflicts || [])].filter(Boolean).join(" · ")}</div>}
                      <div className="row" style={{ marginTop: 6 }}>{it.citations.map((c, i) => <CiteChip key={i} c={c} onOpen={openSource} />)}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {data.documents.length > 0 && (
          <div className="card">
            <div className="card-head"><strong>처리하지 못한 자료 {data.documents.length}건</strong><Link className="small" to={`/p/${project?.id}/docs`}>자료 보기 →</Link></div>
            <table className="tbl">
              <tbody>
                {data.documents.map((d) => (
                  <tr key={d.id}><td className="small">{d.rel_path}</td><td className="small" style={{ color: "var(--danger)" }}>{d.error}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
