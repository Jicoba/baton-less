import { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import { Loading, useApp } from "../ui";

interface Step { text: string; refs: { eid: string; text: string }[] }
interface Manual {
  exists?: boolean;
  mode?: string;
  model?: string;
  basis?: string;
  notice?: string;
  summary: string;
  first_week: Step[];
  monthly: { month: number; tasks: Step[] }[];
  faq: { q: string; a: string; refs: Step["refs"] }[];
}

export default function ManualPage() {
  const { project } = useOutletContext<ProjectOutlet>();
  const { toast } = useApp();
  const [manual, setManual] = useState<Manual | null>(null);
  const [busy, setBusy] = useState(false);
  const [checked, setChecked] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (project) api.get<Manual>(`/projects/${project.id}/manual`).then(setManual);
  }, [project?.id]);

  const make = async () => {
    setBusy(true);
    try {
      setManual(await api.post<Manual>(`/projects/${project!.id}/manual`));
      toast("업무매뉴얼을 만들었습니다.");
    } catch (e) {
      toast(e instanceof Error ? e.message : "만들지 못했습니다.");
    } finally {
      setBusy(false);
    }
  };

  const Refs = ({ refs }: { refs: Step["refs"] }) => refs.length ? (
    <span className="small faint" title={refs.map((r) => r.text).join("\n")}> [근거 {refs.map((r) => r.eid).join(", ")}]</span>
  ) : null;

  if (!manual) return <Loading />;
  const has = manual.exists !== false;
  return (
    <>
      <div className="page-head">
        <div>
          <h1>후임자 업무매뉴얼</h1>
          <p className="sub">승인된 인수인계서를 바탕으로 첫 주에 할 일, 월별 할 일, 자주 묻는 질문을 정리합니다.</p>
        </div>
        <div className="row">
          <button className="btn primary" onClick={make} disabled={busy}>{busy ? "만드는 중…" : has ? "다시 만들기" : "매뉴얼 만들기"}</button>
          {has && <button className="btn" onClick={() => window.print()}>인쇄</button>}
        </div>
      </div>
      {!has ? <div className="card empty">아직 매뉴얼이 없습니다. 인수인계서를 만든 뒤 '매뉴얼 만들기'를 누르세요.</div> : (
        <div style={{ display: "grid", gap: 16 }}>
          <div className="notice info">
            {manual.summary}
            <div className="small" style={{ marginTop: 4 }}>{manual.mode === "llm" ? `AI(${manual.model})` : "규칙 기반 구성"}{manual.basis ? ` · 기준: ${manual.basis}` : ""}</div>
          </div>
          <div className="card">
            <div className="card-head"><h3>첫 주에 할 일</h3><span className="small muted">체크는 이 브라우저에만 저장됩니다</span></div>
            <ul className="items">
              {manual.first_week.map((s, i) => (
                <li key={i} className="item" style={{ gridTemplateColumns: "24px 1fr" }}>
                  <input type="checkbox" checked={!!checked[`w${i}`]} onChange={(e) => setChecked({ ...checked, [`w${i}`]: e.target.checked })} aria-label="완료" />
                  <div className="text" style={{ textDecoration: checked[`w${i}`] ? "line-through" : "none" }}>{s.text}<Refs refs={s.refs} /></div>
                </li>
              ))}
            </ul>
          </div>
          <div className="card">
            <div className="card-head"><h3>월별 할 일</h3></div>
            <div className="card-pad" style={{ display: "grid", gap: 12 }}>
              {manual.monthly.map((m) => (
                <div key={m.month}>
                  <strong style={{ color: "var(--primary)" }}>{m.month ? `${m.month}월` : "상시"}</strong>
                  <ul style={{ margin: "4px 0 0", paddingLeft: 20 }}>
                    {m.tasks.map((t, i) => <li key={i}>{t.text}<Refs refs={t.refs} /></li>)}
                  </ul>
                </div>
              ))}
            </div>
          </div>
          {manual.faq.length > 0 && (
            <div className="card">
              <div className="card-head"><h3>자주 묻는 질문</h3></div>
              <div className="card-pad" style={{ display: "grid", gap: 10 }}>
                {manual.faq.map((f, i) => (
                  <div key={i}><strong>Q. {f.q}</strong><p>A. {f.a}<Refs refs={f.refs} /></p></div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}
