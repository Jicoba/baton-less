// 관리자: 구현 단계(docs/roadmap.yaml) · 자가 점검 · 시스템 상태 · 벡터 다시 만들기 · 데모 다시 불러오기
import { api, waitJob } from "../api.js";
import { $, $$, fmtNum, html, mount, progressBar, toast } from "../ui.js";

const STATUS = { done: ["ok", "완료"], doing: ["warn", "진행 중"], todo: ["muted", "예정"] };
const CHECK = { ok: ["ok", "통과"], warn: ["warn", "확인 필요"], fail: ["fail", "실패"], skip: ["muted", "건너뜀"] };
const OPEN_KEY = "baton.admin.open";

export async function render(main, { refreshNav }) {
  const [roadmap, system] = await Promise.all([api.get("/admin/roadmap"), api.get("/admin/system")]);
  let checks = {};
  let open = new Set();
  try { open = new Set(JSON.parse(localStorage.getItem(OPEN_KEY) || "[]")); } catch { /* 저장소를 못 쓰면 기본값 */ }
  if (!open.size) roadmap.stages.filter((s) => s.status !== "todo").forEach((s) => open.add(s.id));
  let stopped = false;

  function draw() {
    const sum = roadmap.summary;
    mount(main, html`
      <div class="page-head">
        <div>
          <h1>관리자 · 구현 단계</h1>
          <p class="sub">단계별 구현 현황(docs/roadmap.yaml)과 실제 기능을 돌려 보는 자가 점검, 시스템 상태를 확인합니다. 갱신일 ${roadmap.updated}</p>
        </div>
        <div class="actions"><button class="btn primary" id="run-checks">자가 점검 실행</button></div>
      </div>
      <div class="card" style="margin-bottom:16px">
        <div class="row"><b>전체 진행률</b><span class="muted small">${sum.done} / ${sum.total} 항목 완료</span><span class="spacer"></span><b>${sum.percent}%</b></div>
        <div style="margin-top:8px">${progressBar(sum.percent / 100, sum.percent === 100)}</div>
        <div class="chips" style="margin-top:12px">
          ${roadmap.stages.map((s) => html`<span class="badge ${STATUS[s.status][0]}">${s.id} ${s.title} ${s.done_count}/${s.total}</span>`)}
        </div>
      </div>
      ${Object.keys(checks).length ? checksCard() : ""}
      <div class="stack" style="margin-bottom:16px">${roadmap.stages.map(stageView)}</div>
      ${systemCard()}`);
    bind();
  }

  function stageView(s) {
    const isOpen = open.has(s.id);
    return html`
      <div class="stage">
        <div class="stage-head" data-stage="${s.id}" role="button" tabindex="0" aria-expanded="${isOpen}">
          <span class="id">${s.id}</span>
          <div style="min-width:0"><h3>${s.title}</h3><div class="goal">${s.goal || ""}</div></div>
          <div class="right">
            <div class="mini-progress">${progressBar(s.total ? s.done_count / s.total : 0, s.status === "done")}</div>
            <span class="badge ${STATUS[s.status][0]}">${STATUS[s.status][1]} ${s.done_count}/${s.total}</span>
            <span class="muted">${isOpen ? "▾" : "▸"}</span>
          </div>
        </div>
        ${isOpen ? html`<div class="stage-body">${s.items.map((it) => {
          const st = it.status || "todo";
          const c = it.check && checks[it.check];
          return html`<div class="stage-item">
            <span class="mark ${st}">${st === "done" ? "✓" : st === "doing" ? "…" : ""}</span>
            <div>
              <div>${it.title} <span class="tiny faint mono">${it.id}</span></div>
              ${it.note ? html`<div class="tiny muted">${it.note}</div>` : ""}
              ${c ? html`<div class="tiny" style="margin-top:2px"><span class="badge ${CHECK[c.status][0]}">점검 ${CHECK[c.status][1]}</span> <span class="muted">${c.message}</span></div>` : ""}
            </div>
            <div class="row">
              ${it.check ? html`<span class="badge muted" title="자가 점검 항목">점검: ${it.check}</span>` : ""}
              <span class="badge ${STATUS[st][0]}">${STATUS[st][1]}</span>
              ${it.done ? html`<span class="tiny faint">${it.done}</span>` : ""}
            </div>
          </div>`;
        })}</div>` : ""}
      </div>`;
  }

  function checksCard() {
    const list = Object.values(checks);
    const bad = list.filter((c) => c.status === "fail").length;
    return html`
      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>자가 점검 결과</h2>
          <span class="badge ${bad ? "fail" : "ok"}">${bad ? `실패 ${bad}` : "모두 통과"}</span>
          <span class="muted small">통과 ${list.filter((c) => c.status === "ok").length} · 확인 필요 ${list.filter((c) => c.status === "warn").length} · 건너뜀 ${list.filter((c) => c.status === "skip").length}</span>
        </div>
        <div class="table-wrap"><table class="tbl">
          <thead><tr><th>점검</th><th>결과</th><th>내용</th><th class="num">시간</th></tr></thead>
          <tbody>${list.map((c) => html`<tr><td class="nowrap">${c.title}<div class="tiny faint mono">${c.id}</div></td>
            <td><span class="badge ${CHECK[c.status][0]}">${CHECK[c.status][1]}</span></td>
            <td class="small" style="word-break:break-all">${c.message}</td><td class="num tiny">${c.ms}ms</td></tr>`)}</tbody>
        </table></div>
      </div>`;
  }

  function systemCard() {
    const e = system.embedding, d = system.database, n = system.counts;
    const st = e.status;
    return html`
      <div class="grid-2">
        <div class="card">
          <div class="card-head"><h2>시스템</h2></div>
          <dl class="kv">
            <dt>버전</dt><dd>Baton-less ${system.version}</dd>
            <dt>실행 환경</dt><dd>Python ${system.python} · ${system.platform}</dd>
            <dt>DB</dt><dd>${d.mode === "embedded" ? "내장 PostgreSQL(pgserver)" : "외부 PostgreSQL"} ${d.postgres} · pgvector ${d.pgvector}</dd>
            <dt>접근 코드</dt><dd>${system.access_code ? "사용 중" : "사용 안 함"}</dd>
            <dt>자료</dt><dd>프로젝트 ${fmtNum(n.projects)} · 문서 ${fmtNum(n.documents)} · 청크 ${fmtNum(n.chunks)} · 개인정보 ${fmtNum(n.pii)}</dd>
          </dl>
          <hr class="sep">
          <div class="row">
            <button class="btn" id="reset-demo">데모 다시 불러오기</button>
            <span class="tiny muted">데모 프로젝트를 지우고 모의데이터에서 다시 만듭니다.</span>
          </div>
        </div>
        <div class="card">
          <div class="card-head"><h2>임베딩(벡터화) 모델</h2></div>
          <dl class="kv">
            <dt>활성 프로필</dt><dd><b>${e.active}</b> — ${e.label}</dd>
            <dt>모델</dt><dd class="mono">${e.model_id || "없음"}${e.dim ? ` · ${e.dim}차원` : ""}</dd>
            <dt>상태</dt><dd>${st.message}${st.state === "downloading" ? html`<div style="margin-top:6px">${progressBar(st.progress)}</div>` : ""}</dd>
            <dt>현재 모델 벡터</dt><dd>${fmtNum(n.vectors_current)} / ${fmtNum(n.chunks)} 청크</dd>
          </dl>
          <div id="embed-job" style="margin-top:10px"></div>
          <hr class="sep">
          <div class="row">
            <button class="btn" id="reembed">빠진 벡터 계산</button>
            <button class="btn danger" id="reembed-full">모든 벡터 다시 만들기</button>
          </div>
          <p class="tiny muted" style="margin-top:8px">모델 바꾸기: <code>.env</code> 의 <code>EMBED_ACTIVE</code> 를
            ${Object.keys(e.profiles).map((k, i) => html`${i ? ", " : ""}<code>${k}</code>`)} 중 하나로 고친 뒤 다시 실행하고, [빠진 벡터 계산]을 누릅니다(프로필 정의는 config.yaml).</p>
        </div>
      </div>`;
  }

  function bind() {
    $$("[data-stage]").forEach((h) => {
      const toggle = () => {
        const id = h.dataset.stage;
        open.has(id) ? open.delete(id) : open.add(id);
        try { localStorage.setItem(OPEN_KEY, JSON.stringify([...open])); } catch { /* 무시 */ }
        draw();
      };
      h.onclick = toggle;
      h.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } };
    });
    $("#run-checks").onclick = async () => {
      const btn = $("#run-checks");
      btn.disabled = true;
      btn.textContent = "점검 중…";
      try {
        const res = await api.post("/admin/checks", { names: [] });
        checks = Object.fromEntries(res.map((c) => [c.id, c]));
        const bad = res.filter((c) => c.status === "fail").length;
        toast(bad ? `점검 실패 ${bad}건` : "자가 점검을 모두 통과했습니다.", !!bad);
      } catch (err) { toast(err.message, true); }
      draw();
    };
    $("#reset-demo").onclick = async () => {
      if (!confirm("데모 프로젝트를 지우고 다시 불러올까요? 데모에서 한 검토 기록도 지워집니다.")) return;
      try {
        await api.post("/admin/demo/reset");
        toast("데모를 다시 불러왔습니다.");
        refreshNav();
      } catch (err) { toast(err.message, true); }
    };
    const reembed = async (full) => {
      if (full && !confirm("모든 벡터를 지우고 현재 모델로 다시 계산합니다. 계속할까요?")) return;
      try {
        const { job } = await api.post(`/admin/reembed?full=${full}`);
        const box = $("#embed-job");
        const final = await waitJob(job.id, (j) => {
          if (stopped) return false;
          mount(box, html`<div class="job"><div class="msg">${j.message}</div>${progressBar(j.progress)}</div>`);
        });
        toast(final.message || "완료", final.status === "failed");
        Object.assign(system, await api.get("/admin/system"));
        draw();
      } catch (err) { toast(err.message, true); }
    };
    $("#reembed").onclick = () => reembed(false);
    $("#reembed-full").onclick = () => reembed(true);
  }

  draw();
  return () => { stopped = true; };
}
