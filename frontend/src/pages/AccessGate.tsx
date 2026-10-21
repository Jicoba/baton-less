import { useState } from "react";
import { api } from "../api";

/** 공개 URL 운영 시 접근 코드 입력 화면(설정한 경우에만 표시). */
export default function AccessGate({ onOk }: { onOk: () => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.post("/session", { code });
      onOk();
    } catch (err) {
      setError(err instanceof Error ? err.message : "확인하지 못했습니다.");
    }
  };
  return (
    <div style={{ minHeight: "100%", display: "grid", placeItems: "center", padding: 16 }}>
      <form className="card card-pad" style={{ width: "min(400px, 100%)", display: "grid", gap: 12 }} onSubmit={submit}>
        <h1>Baton-less 업무 바통</h1>
        <p className="muted">운영자에게 받은 접근 코드를 입력하세요.</p>
        <input className="input" type="password" value={code} onChange={(e) => setCode(e.target.value)} autoFocus aria-label="접근 코드" />
        {error && <div className="notice error">{error}</div>}
        <button className="btn primary" type="submit">들어가기</button>
      </form>
    </div>
  );
}
