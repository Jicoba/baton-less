import { useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "../api";
import type { ProjectOutlet } from "../components/Layout";
import type { CalendarEntry } from "../types";
import { FlagBadge, Loading, useApp } from "../ui";

interface CalendarData {
  version: number | null;
  months: { month: number; items: CalendarEntry[] }[];
  floating: CalendarEntry[];
}

const REC = { yearly: "매년", monthly: "매월", quarterly: "분기", half: "반기", weekly: "매주", once: "" } as Record<string, string>;

export default function CalendarPage() {
  const { project } = useOutletContext<ProjectOutlet>();
  const { role, openSource } = useApp();
  const [data, setData] = useState<CalendarData | null>(null);
  const [onlyDeadline, setOnlyDeadline] = useState(false);
  const thisMonth = new Date().getMonth() + 1;

  useEffect(() => {
    if (!project) return;
    api.get<CalendarData>(`/projects/${project.id}/calendar?view=${role === "successor" ? "published" : "current"}`).then(setData);
  }, [project?.id, role]);

  if (!data) return <Loading />;
  const empty = data.months.every((m) => m.items.length === 0) && data.floating.length === 0;
  const open = (e: CalendarEntry) => e.citations[0] && openSource(e.citations[0]);
  const show = (e: CalendarEntry) => !onlyDeadline || e.deadline;

  return (
    <>
      <div className="page-head">
        <div>
          <h1>연간 업무 달력</h1>
          <p className="sub">자료에서 찾은 시기별 할 일을 월별로 모았습니다. 항목을 누르면 출처 원문이 열립니다.{data.version ? ` (인수인계서 v${data.version} 기준)` : ""}</p>
        </div>
        <label className="row small"><input type="checkbox" checked={onlyDeadline} onChange={(e) => setOnlyDeadline(e.target.checked)} /> 마감(~까지)만 보기</label>
      </div>
      {empty ? (
        <div className="card empty">{role === "successor" ? "게시된 인수인계서가 없습니다." : "인수인계서 초안을 만들면 '연간 업무 일정' 항목이 달력에 표시됩니다."}</div>
      ) : (
        <>
          {data.floating.length > 0 && (
            <div className="card card-pad" style={{ marginBottom: 14 }}>
              <h3 style={{ marginBottom: 8 }}>반복·상시 업무</h3>
              <ul className="cal-list" style={{ padding: 0 }}>
                {data.floating.filter(show).map((e) => (
                  <li key={e.id} className="cal-item" onClick={() => open(e)}>
                    <span className="d">{e.display || REC[e.recurrence] || "상시"}</span>{e.text}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="cal">
            {data.months.map((m) => (
              <div key={m.month} className={`cal-month ${m.month === thisMonth ? "now" : ""}`}>
                <h3>
                  <span>{m.month}월</span>
                  <span className="small muted">{m.items.filter(show).length || ""}</span>
                </h3>
                <ul className="cal-list">
                  {m.items.filter(show).map((e) => (
                    <li key={`${e.id}-${m.month}`} className={`cal-item ${e.flags.includes("conflict") ? "conflict" : ""}`} onClick={() => open(e)} title={e.conflicts.join("\n") || e.text}>
                      <span className="d">{e.day ? `${e.day}일` : e.part || ""}</span>
                      {REC[e.recurrence] && <span className="badge b-teal" style={{ marginRight: 4 }}>{REC[e.recurrence]}</span>}
                      {e.deadline && <span className="badge b-amber" style={{ marginRight: 4 }}>마감</span>}
                      {e.text}
                      {e.flags.filter((f) => f !== "memo_only").map((f) => <span key={f} style={{ marginLeft: 4 }}><FlagBadge flag={f} /></span>)}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </>
      )}
    </>
  );
}
