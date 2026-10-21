import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { api, getRole, setRole as saveRole } from "./api";
import SourcePanel from "./components/SourcePanel";
import { ProjectLayout, TopBar } from "./components/Layout";
import AccessGate from "./pages/AccessGate";
import CalendarPage from "./pages/Calendar";
import ChecksPage from "./pages/Checks";
import Dashboard from "./pages/Dashboard";
import DocumentsPage from "./pages/Documents";
import HandoverPage from "./pages/Handover";
import HistoryPage from "./pages/History";
import ManualPage from "./pages/Manual";
import ProjectsPage from "./pages/Projects";
import QAPage from "./pages/QA";
import SettingsPage from "./pages/Settings";
import type { AppSettings, Citation, Role } from "./types";
import { AppContext, useToast } from "./ui";

export default function App() {
  const [role, setRoleState] = useState<Role>(getRole());
  const [source, setSource] = useState<Citation | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [gate, setGate] = useState<{ required: boolean; ok: boolean } | null>(null);
  const { toast, node } = useToast();

  const refreshSettings = useCallback(() => {
    api.get<AppSettings>("/settings").then(setSettings).catch(() => {});
  }, []);

  useEffect(() => {
    api.get<{ required: boolean; ok: boolean }>("/session").then(setGate).catch(() => setGate({ required: false, ok: true }));
    const onUnauth = () => setGate({ required: true, ok: false });
    window.addEventListener("baton:unauthorized", onUnauth);
    return () => window.removeEventListener("baton:unauthorized", onUnauth);
  }, []);

  useEffect(() => {
    if (gate?.ok) refreshSettings();
  }, [gate, refreshSettings]);

  const setRole = (r: Role) => {
    saveRole(r);
    setRoleState(r);
    toast(r === "predecessor" ? "전임자 화면: 자료 투입·초안 검토·승인을 합니다." : "후임자 화면: 게시된 인수인계서와 질의응답을 봅니다.");
  };

  if (!gate) return null;
  if (gate.required && !gate.ok) return <AccessGate onOk={() => setGate({ required: true, ok: true })} />;

  const active = settings?.llm.profiles.find((p) => p.key === settings.llm.active);
  return (
    <AppContext.Provider
      value={{ role, setRole, toast, openSource: setSource, llmLabel: active?.label || "…", llmActive: settings?.llm.active || "rules", refreshSettings }}
    >
      <BrowserRouter>
        <TopBar />
        <Routes>
          <Route path="/" element={<ProjectsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/p/:pid" element={<ProjectLayout />}>
            <Route index element={<Dashboard />} />
            <Route path="docs" element={<DocumentsPage />} />
            <Route path="handover" element={<HandoverPage />} />
            <Route path="checks" element={<ChecksPage />} />
            <Route path="calendar" element={<CalendarPage />} />
            <Route path="history" element={<HistoryPage />} />
            <Route path="qa" element={<QAPage />} />
            <Route path="manual" element={<ManualPage />} />
          </Route>
          <Route path="*" element={<div className="main empty">페이지를 찾을 수 없습니다.</div>} />
        </Routes>
      </BrowserRouter>
      {source && <SourcePanel citation={source} onClose={() => setSource(null)} />}
      {node}
    </AppContext.Provider>
  );
}
