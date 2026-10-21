import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import type { Project } from "../types";
import { ErrorBox, Loading, Modal, StatusBadge, useApp } from "../ui";

const EMPTY = { name: "", org: "", dept: "", task_name: "", predecessor: "", successor: "", handover_date: "", description: "" };

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const nav = useNavigate();
  const { toast, role } = useApp();

  const load = () => api.get<Project[]>("/projects").then(setProjects).catch(setError);
  useEffect(() => {
    load();
  }, []);

  const create = async () => {
    if (!form.task_name.trim()) return toast("담당 업무명을 입력하세요.");
    try {
      const p = await api.post<Project>("/projects", {
        ...form,
        name: form.name || form.task_name,
        handover_date: form.handover_date || null,
      });
      setCreating(false);
      setForm(EMPTY);
      nav(`/p/${p.id}/docs`);
    } catch (e) {
      toast(e instanceof Error ? e.message : "만들지 못했습니다.");
    }
  };

  const resetDemo = async () => {
    if (!confirm("데모 프로젝트를 처음 상태로 되돌릴까요? 데모에서 한 수정은 사라집니다.")) return;
    try {
      await api.post("/demo/reset");
      toast("데모 프로젝트를 다시 불러왔습니다.");
      load();
    } catch (e) {
      toast(e instanceof Error ? e.message : "되돌리지 못했습니다.");
    }
  };

  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setForm({ ...form, [k]: e.target.value });

  return (
    <div className="main" style={{ maxWidth: 1180, margin: "0 auto" }}>
      <div className="page-head">
        <div>
          <h1>인수인계 프로젝트</h1>
          <p className="sub">전임자의 업무 폴더를 넣으면 출처가 붙은 인수인계서 초안을 만들고, 전임자가 검토·승인한 뒤 후임자에게 넘깁니다.</p>
        </div>
        {role === "predecessor" && <button className="btn primary" onClick={() => setCreating(true)}>+ 새 인수인계 시작</button>}
      </div>

      <div className="notice info" style={{ marginBottom: 16 }}>
        처음이라면 <strong>데모 프로젝트</strong>를 열어 보세요. 합성 모의데이터(가상의 '가온시' 교육 담당 업무 폴더)로 만든 초안이
        전임자 검토·승인·게시까지 끝난 상태입니다. 각 항목의 출처 표시를 누르면 원문 위치가 열립니다.
      </div>

      <ErrorBox error={error} />
      {!projects && !error && <Loading />}
      {projects && projects.length === 0 && <div className="card empty">아직 프로젝트가 없습니다. 새 인수인계를 시작하세요.</div>}
      <div className="grid grid-3">
        {projects?.map((p) => (
          <div key={p.id} className="card card-pad" style={{ display: "grid", gap: 10 }}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div className="row">
                <StatusBadge status={p.stats?.handover_status} />
                {p.is_demo && <span className="badge b-teal">데모</span>}
              </div>
              {p.stats?.handover_version ? <span className="small muted">v{p.stats.handover_version}</span> : null}
            </div>
            <div>
              <h3>{p.task_name || p.name}</h3>
              <p className="small muted">{[p.org, p.dept].filter(Boolean).join(" · ")}</p>
            </div>
            <p className="small">
              {p.predecessor || "전임자 미지정"} → {p.successor || "후임자 미지정"}
              {p.handover_date && <span className="muted"> · 기준일 {p.handover_date}</span>}
            </p>
            <p className="small muted">
              자료 {p.stats?.done ?? 0}건 처리
              {p.stats?.failed ? ` · 실패 ${p.stats.failed}` : ""}
              {p.stats?.skipped ? ` · 제외 ${p.stats.skipped}` : ""} · 개인정보 탐지 {p.stats?.pii ?? 0}건
            </p>
            <div className="row">
              <Link className="btn primary sm" to={`/p/${p.id}${role === "successor" ? "/handover" : ""}`}>열기</Link>
              {p.is_demo && role === "predecessor" && <button className="btn sm" onClick={resetDemo}>데모 초기화</button>}
            </div>
          </div>
        ))}
      </div>

      {creating && (
        <Modal
          title="새 인수인계 시작"
          onClose={() => setCreating(false)}
          footer={
            <>
              <button className="btn" onClick={() => setCreating(false)}>취소</button>
              <button className="btn primary" onClick={create}>만들고 자료 넣기</button>
            </>
          }
        >
          <div className="field"><label>담당 업무명 *</label><input className="input" value={form.task_name} onChange={set("task_name")} placeholder="예) 공무원 디지털 역량강화 교육 운영" /></div>
          <div className="grid grid-2">
            <div className="field"><label>기관</label><input className="input" value={form.org} onChange={set("org")} /></div>
            <div className="field"><label>부서</label><input className="input" value={form.dept} onChange={set("dept")} /></div>
            <div className="field"><label>전임자</label><input className="input" value={form.predecessor} onChange={set("predecessor")} placeholder="예) 홍길동 주무관" /></div>
            <div className="field"><label>후임자</label><input className="input" value={form.successor} onChange={set("successor")} /></div>
          </div>
          <div className="field"><label>인수인계 기준일</label><input className="input" type="date" value={form.handover_date} onChange={set("handover_date")} /></div>
          <div className="field"><label>메모</label><textarea className="textarea" value={form.description} onChange={set("description")} /></div>
          <p className="small muted">실제 업무자료에 개인정보가 있으면 자동 탐지하고, 외부 AI로 보낼 때는 가명처리합니다. 개발·시연 단계에서는 모의데이터를 사용하세요.</p>
        </Modal>
      )}
    </div>
  );
}
