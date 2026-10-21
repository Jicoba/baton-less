import { useEffect, useState } from "react";
import { api } from "../api";
import type { AppSettings } from "../types";
import { Loading, fmtDate, useApp } from "../ui";

interface Usage { last_24h: { profile: string; calls: number; input_tokens: number; output_tokens: number; pii_replaced: number }[]; last_hour: number; limit_per_hour: number }
interface Audit { id: number; at: string; actor: string; action: string; project_id: number | null; detail: Record<string, any> }

const PROVIDER: Record<string, string> = { anthropic: "Anthropic API", openai_compat: "OpenAI 호환", ollama: "Ollama(로컬)", none: "AI 미사용", local: "로컬(CPU)" };

export default function SettingsPage() {
  const { toast, refreshSettings } = useApp();
  const [s, setS] = useState<AppSettings | null>(null);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [audit, setAudit] = useState<Audit[]>([]);
  const [tests, setTests] = useState<Record<string, { ok: boolean; message: string } | "…">>({});

  const load = () => {
    api.get<AppSettings>("/settings").then(setS);
    api.get<Usage>("/usage").then(setUsage);
    api.get<Audit[]>("/audit?limit=40").then(setAudit);
  };
  useEffect(load, []);

  const choose = async (body: { llm_active?: string; embed_active?: string }) => {
    try {
      setS(await api.put<AppSettings>("/settings", body));
      refreshSettings();
      toast("설정을 바꿨습니다. 다음 AI 호출부터 적용됩니다.");
    } catch (e) {
      toast(e instanceof Error ? e.message : "변경 실패");
    }
  };
  const test = async (kind: "llm" | "embedding", key: string) => {
    setTests((t) => ({ ...t, [`${kind}:${key}`]: "…" }));
    const r = await api.post<{ ok: boolean; message: string }>("/settings/test", { kind, profile: key }).catch((e) => ({ ok: false, message: String(e.message || e) }));
    setTests((t) => ({ ...t, [`${kind}:${key}`]: r }));
  };

  if (!s) return <div className="main"><Loading /></div>;
  return (
    <div className="main" style={{ maxWidth: 1180, margin: "0 auto" }}>
      <div className="page-head">
        <div>
          <h1>모델 설정</h1>
          <p className="sub">특정 모델에 묶이지 않도록 LLM·임베딩 호출을 어댑터로 분리했습니다. 프로필은 <code>config.yaml</code> 한 곳에서 정의하고, API 키는 <code>.env</code>에 넣습니다. 여기서는 사용할 프로필을 고르고 연결을 시험합니다.</p>
        </div>
      </div>

      <div className="stack">
      <div className="card">
        <div className="card-head"><h3>LLM 프로필</h3><span className="small muted">실패 시 대체 순서: {s.llm.fallback.join(" → ")}</span></div>
        <table className="tbl">
          <thead><tr><th>사용</th><th>프로필</th><th>연결 방식</th><th>모델</th><th>개인정보</th><th>상태</th><th /></tr></thead>
          <tbody>
            {s.llm.profiles.map((p) => {
              const t = tests[`llm:${p.key}`];
              return (
                <tr key={p.key}>
                  <td><input type="radio" name="llm" checked={s.llm.active === p.key} onChange={() => choose({ llm_active: p.key })} aria-label={`${p.label} 사용`} /></td>
                  <td><strong>{p.label}</strong><div className="small faint mono">{p.key}</div></td>
                  <td className="small">{PROVIDER[p.provider] || p.provider}{p.base_url && <div className="faint mono">{p.base_url}</div>}</td>
                  <td className="small mono">{p.model || "-"}</td>
                  <td className="small">{p.provider === "none" ? "-" : p.external ? <span className="badge b-amber">외부 전송 시 가명처리</span> : <span className="badge b-green">기관 내부</span>}</td>
                  <td className="small">{p.configured ? <span className="badge b-green">준비됨</span> : <span className="badge b-red">{p.api_key_env} 없음</span>}
                    {t && t !== "…" && <div className="small" style={{ color: t.ok ? "var(--ok)" : "var(--danger)", maxWidth: 260 }}>{t.message}</div>}
                  </td>
                  <td>{p.provider !== "none" && <button className="btn sm" onClick={() => test("llm", p.key)} disabled={t === "…"}>{t === "…" ? "시험 중…" : "연결 시험"}</button>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className="card">
        <div className="card-head"><h3>임베딩(의미 검색)</h3><span className="small muted">미사용이면 한국어 bi-gram 키워드 검색만 씁니다. 바꾼 뒤에는 프로젝트 자료를 다시 처리하세요.</span></div>
        <table className="tbl">
          <tbody>
            {s.embedding.profiles.map((p) => {
              const t = tests[`embedding:${p.key}`];
              return (
                <tr key={p.key}>
                  <td style={{ width: 40 }}><input type="radio" name="emb" checked={s.embedding.active === p.key} onChange={() => choose({ embed_active: p.key })} aria-label={`${p.label} 사용`} /></td>
                  <td><strong>{p.label}</strong><div className="small faint mono">{p.model}{p.dim ? ` · ${p.dim}차원` : ""}</div></td>
                  <td className="small">{PROVIDER[p.provider] || p.provider}</td>
                  <td className="small">{t && t !== "…" && <span style={{ color: t.ok ? "var(--ok)" : "var(--danger)" }}>{t.message}</span>}</td>
                  <td style={{ width: 110 }}>{p.provider !== "none" && <button className="btn sm" onClick={() => test("embedding", p.key)}>연결 시험</button>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      </div>

      <div className="grid grid-2" style={{ marginTop: 16 }}>
        <div className="card card-pad">
          <h3 style={{ marginBottom: 8 }}>개인정보 처리 정책</h3>
          <ul style={{ margin: 0, paddingLeft: 18 }} className="small">
            <li>외부(상용) AI 전송: <strong>{s.pii.external_llm === "pseudonymize" ? "가명처리 후 전송, 응답에서 복원" : s.pii.external_llm === "mask" ? "마스킹 후 전송(복원 안 함)" : "처리 안 함"}</strong></li>
            <li>내부(로컬) AI 전송: <strong>{s.pii.local_llm === "none" ? "원문 그대로" : s.pii.local_llm}</strong></li>
            <li>응답에서 원래 값으로 되돌리는 유형: {s.pii.restorable_types.join(", ")} (주민번호·계좌·카드 등은 복원하지 않음)</li>
            <li>탐지 유형: {s.pii.enabled_types.join(", ")}</li>
          </ul>
        </div>
        <div className="card card-pad">
          <h3 style={{ marginBottom: 8 }}>AI 사용량 (최근 24시간)</h3>
          {usage && (
            <>
              <p className="small muted" style={{ marginBottom: 8 }}>최근 1시간 {usage.last_hour}회 / 상한 {usage.limit_per_hour}회</p>
              {usage.last_24h.length === 0 ? <p className="small muted">호출 기록이 없습니다.</p> : (
                <table className="tbl">
                  <thead><tr><th>프로필</th><th className="num">호출</th><th className="num">입력 토큰</th><th className="num">출력 토큰</th><th className="num">가명처리</th></tr></thead>
                  <tbody>{usage.last_24h.map((u) => <tr key={u.profile}><td>{u.profile}</td><td className="num">{u.calls}</td><td className="num">{u.input_tokens.toLocaleString()}</td><td className="num">{u.output_tokens.toLocaleString()}</td><td className="num">{u.pii_replaced}</td></tr>)}</tbody>
                </table>
              )}
            </>
          )}
        </div>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-head"><h3>감사 로그</h3><button className="btn sm" onClick={load}>새로 고침</button></div>
        <div style={{ overflowX: "auto" }}>
          <table className="tbl">
            <thead><tr><th>시각</th><th>동작</th><th>내용</th></tr></thead>
            <tbody>
              {audit.map((a) => (
                <tr key={a.id}>
                  <td className="small" style={{ whiteSpace: "nowrap" }}>{fmtDate(a.at)}</td>
                  <td><span className="badge b-outline">{a.action}</span></td>
                  <td className="small mono" style={{ wordBreak: "break-all" }}>{JSON.stringify(a.detail)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
