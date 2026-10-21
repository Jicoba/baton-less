import { useEffect, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import type { DocumentInfo, HandoverDoc } from "../types";
import { FLAG_META, KIND_LABELS, StatusBadge, useApp } from "../ui";

export default function Dashboard() {
  const { project } = useOutletContext<ProjectOutlet>();
  const { role } = useApp();
  const [docs, setDocs] = useState<{ documents: DocumentInfo[]; kinds: { kind: string; label: string; count: number }[] } | null>(null);
  const [handover, setHandover] = useState<HandoverDoc | null>(null);

  useEffect(() => {
    if (!project) return;
    api.get<typeof docs>(`/projects/${project.id}/documents`).then(setDocs).catch(() => {});
    api.get<HandoverDoc>(`/projects/${project.id}/handover`).then(setHandover).catch(() => {});
  }, [project?.id, project?.stats?.handover_version, project?.stats?.done]);

  if (!project) return null;
  const s = project.stats!;
  const hv = handover?.exists ? handover : null;
  const step = !s.done ? 1 : !hv ? 2 : hv.status === "draft" || hv.status === "in_review" ? 3 : hv.status === "approved" ? 4 : 5;
  const steps = [
    { t: "자료 투입", d: "업무 폴더를 통째로 올리거나 서버 폴더·문서시스템에서 가져옵니다.", to: "/docs" },
    { t: "초안 생성", d: "AI 또는 규칙으로 섹션별 항목과 출처를 만듭니다.", to: "/handover" },
    { t: "전임자 검토", d: "출처를 대조하며 고치고, 확인 필요 항목을 정리합니다.", to: "/checks" },
    { t: "승인·게시", d: "승인 후 게시하면 후임자 화면에 나타납니다.", to: "/history" },
    { t: "후임자 활용", d: "게시본·달력·질의응답·업무매뉴얼로 업무를 잇습니다.", to: "/qa" },
  ];
  const formats: Record<string, number> = {};
  docs?.documents.forEach((d) => (formats[d.format_label] = (formats[d.format_label] || 0) + 1));

  return (
    <>
      <div className="page-head">
        <div>
          <h1>{project.task_name || project.name}</h1>
          <p className="sub">
            {[project.org, project.dept].filter(Boolean).join(" · ")} · {project.predecessor} → {project.successor}
            {project.handover_date && ` · 인수인계 기준일 ${project.handover_date}`}
          </p>
        </div>
        <div className="row">
          <StatusBadge status={s.handover_status} />
          {hv && <span className="badge b-outline">v{hv.version_no}{hv.published_version ? ` · 게시 v${hv.published_version}` : ""}</span>}
        </div>
      </div>
      {project.description && <div className="notice info" style={{ marginBottom: 16 }}>{project.description}</div>}

      {role === "predecessor" && (
        <div className="steps" style={{ marginBottom: 18 }}>
          {steps.map((st, i) => (
            <Link key={st.t} to={`/p/${project.id}${st.to}`} className={`step ${i + 1 < step ? "done" : i + 1 === step ? "now" : ""}`} style={{ color: "inherit", textDecoration: "none" }}>
              <span className="n">{i + 1 < step ? "✓" : i + 1}</span>
              <h4>{st.t}</h4>
              <p>{st.d}</p>
            </Link>
          ))}
        </div>
      )}

      <div className="grid grid-4" style={{ marginBottom: 16 }}>
        <div className="card stat"><div className="num">{s.done}</div><div className="lbl">처리된 자료 (전체 {s.documents})</div></div>
        <div className="card stat"><div className="num">{hv ? hv.sections.reduce((n, x) => n + x.items.length, 0) : 0}</div><div className="lbl">인수인계서 항목</div></div>
        <div className="card stat"><div className="num">{hv ? Object.entries(hv.flag_totals).filter(([k]) => k !== "memo_only").reduce((n, [, v]) => n + v, 0) : 0}</div><div className="lbl">확인 필요 표시</div></div>
        <div className="card stat"><div className="num">{s.pii}</div><div className="lbl">탐지한 개인정보</div></div>
      </div>

      <div className="grid grid-2">
        <div className="card">
          <div className="card-head"><h3>자료 구성</h3><Link to={`/p/${project.id}/docs`} className="small">자료 보기 →</Link></div>
          <div className="card-pad" style={{ display: "grid", gap: 12 }}>
            <div>
              <div className="small muted" style={{ marginBottom: 6 }}>문서 역할</div>
              <div className="row">{docs?.kinds.map((k) => <span key={k.kind} className="badge b-outline">{KIND_LABELS[k.kind] || k.label} {k.count}</span>)}</div>
            </div>
            <div>
              <div className="small muted" style={{ marginBottom: 6 }}>파일 형식</div>
              <div className="row">{Object.entries(formats).map(([f, n]) => <span key={f} className="badge b-outline">{f} {n}</span>)}</div>
            </div>
            {(s.failed > 0 || s.skipped > 0) && (
              <p className="small muted">처리하지 못한 파일 {s.failed}건, 제외(지원하지 않는 형식) {s.skipped}건 — 자료 화면에서 사유를 볼 수 있습니다.</p>
            )}
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h3>인수인계서 상태</h3><Link to={`/p/${project.id}/handover`} className="small">열기 →</Link></div>
          <div className="card-pad">
            {!hv ? (
              <p className="muted">아직 초안이 없습니다. {s.done ? "인수인계서 화면에서 초안을 만드세요." : "먼저 자료를 넣으세요."}</p>
            ) : (
              <div style={{ display: "grid", gap: 10 }}>
                <p className="small muted">작성 방식: {hv.generated_with || "-"}{hv.approved_by && ` · 승인: ${hv.approved_by}`}</p>
                <table className="tbl">
                  <tbody>
                    {hv.sections.map((sec) => (
                      <tr key={sec.key}>
                        <td>{sec.title}</td>
                        <td className="num">{sec.items.length}개</td>
                        <td>{sec.review_status === "reviewed" ? <span className="badge b-green">검토 완료</span> : <span className="badge b-gray">검토 전</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="row">
                  {Object.entries(hv.flag_totals).filter(([, v]) => v > 0).map(([k, v]) => (
                    <span key={k} className={`badge ${FLAG_META[k]?.cls}`}>{FLAG_META[k]?.label} {v}</span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
