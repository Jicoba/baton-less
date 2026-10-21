import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useParams } from "react-router-dom";
import { api } from "../api";
import type { Project } from "../types";
import { StatusBadge, useApp } from "../ui";

export function TopBar() {
  const { role, setRole, llmLabel, llmActive } = useApp();
  return (
    <header className="topbar">
      <Link to="/" className="brand">
        <img src="/favicon.svg" width="26" height="26" alt="" />
        Baton-less <small>업무 바통 · 인수인계 도우미</small>
      </Link>
      <div className="spacer" />
      <div className="role-switch" role="group" aria-label="사용자 역할">
        <button className={role === "predecessor" ? "on" : ""} onClick={() => setRole("predecessor")}>전임자</button>
        <button className={role === "successor" ? "on" : ""} onClick={() => setRole("successor")}>후임자</button>
      </div>
      <Link to="/settings" className="model-badge" title="모델 설정">
        <span className={`dot ${llmActive === "rules" ? "off" : ""}`} />
        {llmActive === "rules" ? "AI 미사용(규칙 기반)" : <><span className="lbl">AI:</span> {llmLabel}</>}
      </Link>
    </header>
  );
}

/** 프로젝트 화면: 왼쪽 메뉴 + 본문. 역할에 따라 메뉴가 달라진다. */
export function ProjectLayout() {
  const { pid } = useParams();
  const { role } = useApp();
  const [project, setProject] = useState<Project | null>(null);

  useEffect(() => {
    api.get<Project>(`/projects/${pid}`).then(setProject).catch(() => setProject(null));
    const t = window.setInterval(() => api.get<Project>(`/projects/${pid}`).then(setProject).catch(() => {}), 8000);
    return () => window.clearInterval(t);
  }, [pid]);

  const base = `/p/${pid}`;
  const link = (to: string, label: string, count?: number | null) => (
    <NavLink to={`${base}${to}`} end={to === ""} className={({ isActive }) => `navlink ${isActive ? "active" : ""}`}>
      <span>{label}</span>
      {count != null && count > 0 && <span className="count">{count}</span>}
    </NavLink>
  );
  const s = project?.stats;
  return (
    <div className="shell">
      <nav className="sidenav" aria-label="프로젝트 메뉴">
        <div className="proj-name">{project?.task_name || project?.name || "…"}</div>
        <div className="proj-meta">
          {project?.predecessor || "전임자"} → {project?.successor || "후임자"}
          <div style={{ marginTop: 6 }}><StatusBadge status={s?.handover_status} /> {project?.is_demo && <span className="badge b-teal">데모</span>}</div>
        </div>
        {role === "predecessor" ? (
          <>
            {link("", "개요")}
            <div className="nav-group">1. 자료</div>
            {link("/docs", "자료·문서", s?.documents)}
            <div className="nav-group">2. 인수인계서</div>
            {link("/handover", "초안 검토·수정")}
            {link("/checks", "확인 필요")}
            {link("/calendar", "연간 업무 달력")}
            {link("/history", "버전 이력·비교", s?.handover_version)}
            <div className="nav-group">3. 후임자 지원</div>
            {link("/qa", "질의응답")}
            {link("/manual", "업무매뉴얼")}
          </>
        ) : (
          <>
            {link("", "개요")}
            {link("/handover", "인수인계서(게시본)")}
            {link("/calendar", "연간 업무 달력")}
            {link("/qa", "질문하기")}
            {link("/manual", "업무매뉴얼")}
            {link("/docs", "원문 자료", s?.documents)}
          </>
        )}
      </nav>
      <main className="main">
        <Outlet context={{ project, setProject }} />
      </main>
    </div>
  );
}

export interface ProjectOutlet {
  project: Project | null;
  setProject: (p: Project) => void;
}
