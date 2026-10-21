import { useEffect, useRef, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import type { QAResult } from "../types";
import { CiteChip, fmtDate, useApp } from "../ui";

const SUGGEST = ["다음 달에 꼭 해야 할 일은?", "진행 중인 현안과 다음 조치는?", "협의할 사람과 연락처는?", "예산은 얼마이고 얼마나 썼나요?", "개인정보 자료는 어떻게 다루나요?"];

export default function QAPage() {
  const { project } = useOutletContext<ProjectOutlet>();
  const { openSource, toast, llmActive } = useApp();
  const [history, setHistory] = useState<(QAResult & { question: string })[]>([]);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!project) return;
    api.get<(QAResult & { question: string })[]>(`/projects/${project.id}/qa`).then((h) => setHistory(h.reverse()));
  }, [project?.id]);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [history.length, busy]);

  const ask = async (question: string) => {
    if (!question.trim() || !project) return;
    setBusy(true);
    setQ("");
    try {
      const r = await api.post<QAResult>(`/projects/${project.id}/qa`, { question });
      setHistory((h) => [...h, { ...r, question, created_at: new Date().toISOString() }]);
      if (r.notice) toast(r.notice);
    } catch (e) {
      toast(e instanceof Error ? e.message : "답변하지 못했습니다.");
      setQ(question);
    } finally {
      setBusy(false);
    }
  };

  const nextMonth = ((new Date().getMonth() + 1) % 12) + 1;
  const suggestions = [SUGGEST[0].replace("다음 달", `${nextMonth}월`), ...SUGGEST.slice(1)];

  return (
    <>
      <div className="page-head">
        <div>
          <h1>질의응답</h1>
          <p className="sub">게시된 인수인계서와 전임자 원문 자료를 근거로 답합니다. 답변의 출처를 눌러 원문을 확인하세요. 자료에 없으면 '찾을 수 없음'이라고 답합니다.</p>
        </div>
        <span className={`badge ${llmActive === "rules" ? "b-gray" : "b-teal"}`}>{llmActive === "rules" ? "AI 미연결: 근거 문장 발췌" : "AI 답변"}</span>
      </div>
      <div className="chat">
        {history.length === 0 && <div className="card empty">아래 예시 질문을 눌러 시작해 보세요.</div>}
        {history.map((h, i) => (
          <div key={i} style={{ display: "grid", gap: 8 }}>
            <div className="bubble q">{h.question}</div>
            <div className="bubble a">
              <div>{h.answer}</div>
              <div className="row" style={{ marginTop: 10 }}>
                {h.citations.map((c, j) => <CiteChip key={j} c={c} onOpen={openSource} />)}
              </div>
              <div className="small faint" style={{ marginTop: 8 }}>
                {h.mode === "llm" ? `AI(${h.model})` : "규칙(근거 발췌)"}{h.basis ? ` · 기준: ${h.basis}` : ""}{h.created_at ? ` · ${fmtDate(h.created_at)}` : ""}
              </div>
            </div>
          </div>
        ))}
        {busy && <div className="bubble a muted">근거를 찾는 중…</div>}
        <div ref={end} />
      </div>
      <div className="chat-input">
        <div className="suggest" style={{ marginBottom: 8 }}>
          {suggestions.map((s) => <button key={s} onClick={() => ask(s)} disabled={busy}>{s}</button>)}
        </div>
        <form className="row" onSubmit={(e) => { e.preventDefault(); ask(q); }}>
          <input className="input grow" style={{ width: "auto" }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="예) 대강당 대관은 누구에게 언제까지 확인하나요?" disabled={busy} aria-label="질문" />
          <button className="btn primary" type="submit" disabled={busy || !q.trim()}>질문</button>
        </form>
      </div>
    </>
  );
}
