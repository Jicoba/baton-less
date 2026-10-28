// AI 설정: 인수인계서 초안 · 질의응답 · 업무매뉴얼에 쓸 AI 를 고른다(규칙만 · 이 PC 공통기반 모델 · 상용 API) + API 키 넣기
import { api, waitJob } from "../api.js";
import { aiOptions } from "../ai.js";
import { $, $$, fmtNum, html, mount, progressBar, toast } from "../ui.js";

const MODES = [
  ["none", "AI 없이(규칙 기반)", "모델·API 키·인터넷 없이 동작합니다. 자료에서 찾은 문장·표·일정·연락처를 그대로 정리하고, 질문에는 근거 문장을 보여 줍니다."],
  ["local", "이 PC 의 공통기반 모델", "Gemma·EXAONE(행정안전부 AI 공통기반 지원 모델)을 이 PC 에서 직접 실행합니다. 자료가 밖으로 나가지 않습니다. 처음에 모델 파일을 내려받습니다."],
  ["api", "상용 AI API", "Claude·ChatGPT 로 가장 좋은 품질을 냅니다. API 키·인터넷·사용료가 필요하고, 개인정보는 [인물1] 같은 가명으로 바꿔 보낸 뒤 답에서 되돌립니다."],
];
const mb = (n) => (n >= 1000 ? `${(n / 1024).toFixed(1)}GB` : `${fmtNum(n)}MB`);

export async function render(main) {
  let st = await api.get("/settings/ai");
  let mode = kindOf(st.active);
  let stopped = false;
  let test = null;

  function kindOf(key) {
    const p = st.profiles.find((x) => x.key === key);
    return !p || p.kind === "none" ? "none" : p.kind === "server" ? "local" : p.kind;
  }

  async function reload() {
    st = await api.get("/settings/ai");
    await aiOptions(true);
    if (!stopped) draw();
  }

  function draw() {
    const cur = st.profiles.find((p) => p.active);
    mount(main, html`
      <div class="page-head">
        <div><h1>AI 설정</h1>
          <p class="sub">고른 AI 가 모든 화면(인수인계서 초안 · 질의응답 · 업무매뉴얼)의 기본값이 됩니다. 화면마다 따로 고를 수도 있습니다.</p></div>
      </div>
      ${st.can_edit ? "" : html`<div class="notice warn" style="margin-bottom:14px">
        이 서버에서는 관리자만 AI 와 API 키를 바꿀 수 있습니다. 화면마다 'AI 고르기'에서 준비된 모델을 골라 쓰세요.
        <form id="admin-form" class="row" style="margin-top:8px"><input class="input" id="admin-code" type="password" placeholder="관리자 코드" style="max-width:220px">
          <button class="btn sm">관리자로 들어가기</button></form></div>`}
      <div class="card" style="margin-bottom:14px">
        <div class="row"><span class="muted small">지금 쓰는 AI</span><b>${cur ? cur.label : "AI 없이(규칙 기반)"}</b>
          ${st.active !== st.config_default ? html`<span class="badge outline">화면에서 고름(설정 파일 기본값: ${st.config_default})</span>` : html`<span class="badge outline">설정 파일 기본값</span>`}
          <span class="spacer"></span><span class="tiny muted">이 PC 메모리 ${st.memory.total_gb}GB · CPU ${st.memory.cpu.logical}스레드 · ${st.runtime.gpu ? "GPU(CUDA) 사용 가능" : "GPU 런타임 없음"}</span></div>
      </div>
      <div class="mode-grid">${MODES.map(([k, title, desc]) => html`
        <button type="button" class="mode-card ${mode === k ? "on" : ""}" data-mode="${k}" aria-pressed="${mode === k}">
          <span class="mode-dot"></span><b>${title}</b><span class="small muted">${desc}</span></button>`)}</div>
      <div id="mode-body" style="margin-top:14px">${mode === "none" ? noneBody() : mode === "local" ? localBody() : apiBody()}</div>
      ${tasksCard()}
      ${testCard()}
      <p class="tiny faint" style="margin-top:14px">자세한 설정(폴백 모델 · 호출 기록 · 외부 API 시간당 상한)은 관리자 화면 [LLM 모델]에서 봅니다.
        설정 파일로 정하려면 <code>.env</code> 의 <code>LLM_ACTIVE</code> 를 고칩니다.</p>`);
    bind();
  }

  // 기능별 AI: CPU 로 느리거나 품질이 모자란 기능만 GPU·상용 API 로 돌린다(비우면 지금 쓰는 AI)
  function tasksCard() {
    const usable = st.profiles.filter((p) => p.kind !== "none" && p.status.state !== "error");
    const hint = { draft: "자료를 많이 읽고 길게 씀 — CPU 에서 가장 느림(GPU·상용 API 권장)", review: "항목마다 출처와 대조 — 항목이 많으면 느림",
      qa: "짧은 답 — 이 PC 모델(CPU)로도 쓸 만함", manual: "초안 항목을 묶어 정리 — 출력이 길어 CPU 에서 느림" };
    const src = { screen: "화면에서 고름", config: "설정 파일(llm.tasks)", active: "지금 쓰는 AI 따름" };
    return html`<div class="card" style="margin-top:14px">
      <div class="card-head"><h2>기능별 AI</h2><span class="spacer"></span><a class="small" href="${location.hash.includes("/p/") ? "" : "#/"}" id="lab-link">기능 시험실에서 재어 보기 →</a></div>
      <p class="small muted" style="margin:0 0 10px">이 PC CPU 로 느리거나 품질이 모자란 기능만 GPU(이 PC 모델) 또는 상용 API 로 돌릴 수 있습니다. 비워 두면 위에서 고른 AI 를 씁니다.
        AI 가 실패하면 늘 규칙 결과를 씁니다.</p>
      <div class="task-grid">${st.tasks.map((t) => html`<div class="task-row">
        <div><b>${t.label}</b><div class="tiny muted">${hint[t.key] || ""}</div></div>
        <select class="select input" data-task="${t.key}" aria-label="${t.label}에 쓸 AI" ${st.can_edit ? "" : "disabled"}>
          <option value="" ${t.source !== "screen" ? "selected" : ""}>지금 쓰는 AI 따름${t.config ? ` (설정 파일: ${t.config})` : ""}</option>
          <option value="none" ${t.source === "screen" && t.profile === "none" ? "selected" : ""}>AI 없이(규칙 기반)</option>
          ${usable.map((p) => html`<option value="${p.key}" ${t.source === "screen" && t.profile === p.key ? "selected" : ""}>${p.label}</option>`)}
        </select>
        <span class="tiny faint">${src[t.source]} · 지금: ${st.profiles.find((p) => p.key === t.profile)?.label || t.profile}</span>
      </div>`)}</div>
    </div>`;
  }

  function useBtn(p) {
    if (p.active) return html`<span class="badge ok">지금 사용</span>`;
    return html`<button class="btn sm primary" data-use="${p.key}" ${st.can_edit ? "" : "disabled"}>이 모델 쓰기</button>`;
  }

  function noneBody() {
    const active = st.active === "none" || !st.profiles.find((p) => p.active && p.kind !== "none");
    return html`<div class="card"><div class="row"><span class="small">AI 를 부르지 않고 규칙만 씁니다. 심사·시연용 PC 에 모델이나 키가 없을 때도 모든 화면이 동작합니다.</span>
      <span class="spacer"></span>${active ? html`<span class="badge ok">지금 사용</span>` : html`<button class="btn primary sm" data-use="none" ${st.can_edit ? "" : "disabled"}>AI 없이 쓰기</button>`}</div></div>`;
  }

  function localBody() {
    const locals = st.profiles.filter((p) => p.kind === "local");
    const servers = st.profiles.filter((p) => p.kind === "server");
    return html`
      <div class="notice small" style="margin-bottom:12px">
        ${st.runtime.gpu ? html`<b>GPU(CUDA)로 실행 중</b> — 이 PC 모델이 CPU 보다 약 7배 빠르고 더 긴 자료(문맥)를 읽습니다.`
          : html`지금은 <b>CPU</b> 로 실행합니다. NVIDIA GPU 가 있는 PC 는 <code>run-gpu.bat</code>(또는 <code>uv run --with "onnxruntime-gpu[cuda,cudnn]" baton</code>)으로 켜면 GPU 를 씁니다.`}
        모델 파일 위치: <code>data/models/llm/</code></div>
      <div class="model-grid">${locals.map((p) => {
        const m = p.measure || {};
        const speed = st.runtime.gpu && m.rate_gpu ? `GPU 초당 ${m.rate_gpu}토큰(이 PC)` : m.rate ? `CPU 초당 ${m.rate}토큰(이 PC)` : p.info.speed || "-";
        return html`<div class="card model-card ${p.active ? "active" : ""}">
          <div class="row"><h3>${p.label}</h3>${p.info.korean ? html`<span class="badge ready">한국어</span>` : ""}<span class="spacer"></span>${useBtn(p)}</div>
          <div class="summary">${p.info.summary}</div>
          <dl class="model-stats">
            <div><dt>모델 파일</dt><dd>${p.downloaded ? `${mb(p.downloaded_mb)} 받아 둠` : `${mb(p.info.download_mb || 0)} 내려받기`}</dd></div>
            <div><dt>권장 메모리</dt><dd>${p.info.min_ram_gb || 8}GB 이상 ${p.fits ? "" : html`<span class="badge warn">이 PC 부족</span>`}</dd></div>
            <div><dt>속도</dt><dd>${speed}</dd></div>
            <div><dt>읽는 길이</dt><dd>${fmtNum(p.context)}토큰</dd></div>
            <div><dt>라이선스</dt><dd>${p.info.license || "-"}</dd></div>
            <div><dt>상태</dt><dd>${p.status.message}</dd></div>
          </dl>
          ${p.status.state === "downloading" ? progressBar(p.status.progress) : ""}
          <div class="row">${p.downloaded ? "" : html`<button class="btn sm" data-download="${p.key}" ${st.can_edit ? "" : "disabled"}>미리 내려받기</button>`}
            <button class="btn ghost sm" data-test="${p.key}">연결 시험</button>
            ${p.info.url ? html`<a class="small" href="${p.info.url}" target="_blank" rel="noopener noreferrer">모델 설명 ↗</a>` : ""}</div>
        </div>`;
      })}</div>
      ${servers.length ? html`<details class="card" style="margin-top:12px"><summary class="small" style="cursor:pointer"><b>고급: 로컬 서버(Ollama · vLLM · LM Studio)</b> — 더 큰 모델을 GPU 서버로</summary>
        ${servers.map((p) => html`<div class="row small" style="margin-top:8px"><b>${p.label}</b><code>${p.model}</code><span class="muted">${p.status.message}</span><span class="spacer"></span>
          <button class="btn ghost sm" data-test="${p.key}">연결 시험</button>${useBtn(p)}</div>`)}
        <div class="tiny muted" style="margin-top:6px">주소·모델은 <code>.env</code> 의 <code>LOCAL_LLM_BASE_URL</code> · <code>LOCAL_LLM_MODEL</code> 로 바꿉니다.</div></details>` : ""}`;
  }

  function apiBody() {
    const apis = st.profiles.filter((p) => p.kind === "api");
    const keyOf = (env) => st.keys.find((k) => k.name === env);
    return html`
      <div class="notice small" style="margin-bottom:12px">API 키는 이 PC 의 <code>${st.env_path}</code> 파일에만 저장되고(저장소·DB 에 남지 않음), 화면에는 끝 4자리만 보입니다.
        ${st.calls_per_hour ? `외부 API 는 시간당 ${st.calls_per_hour}회까지 부릅니다.` : ""} 보내는 글의 개인정보는 가명으로 바꿉니다.</div>
      <div class="model-grid">${apis.map((p) => {
        const k = keyOf(p.key_env) || {};
        return html`<div class="card model-card ${p.active ? "active" : ""}">
          <div class="row"><h3>${p.label}</h3><span class="spacer"></span>${useBtn(p)}</div>
          <div class="summary">${p.info.summary}</div>
          <div class="small">모델 <code>${p.model}</code> <span class="tiny muted">(.env 에서 바꿈)</span></div>
          <div class="field"><label for="key-${p.key}">API 키 <span class="muted">(${p.key_env})</span></label>
            <div class="row">
              <input class="input" id="key-${p.key}" type="password" autocomplete="off" placeholder="${k.set ? k.masked : `${k.prefix || ""}… 붙여 넣기`}" style="flex:1;min-width:160px" ${st.can_edit ? "" : "disabled"}>
              <button class="btn sm" data-savekey="${p.key_env}" data-input="key-${p.key}" ${st.can_edit ? "" : "disabled"}>저장</button>
              ${k.set ? html`<button class="btn ghost sm" data-delkey="${p.key_env}" ${st.can_edit ? "" : "disabled"}>지우기</button>` : ""}
            </div>
            <div class="tiny muted">${k.set ? html`<span class="badge ok">키 있음</span> ${k.masked}` : html`<span class="badge warn">키 없음</span>`}
              ${k.url ? html` · <a href="${k.url}" target="_blank" rel="noopener noreferrer">키 발급 ↗</a>` : ""}</div></div>
          <div class="row"><button class="btn ghost sm" data-test="${p.key}" ${k.set ? "" : "disabled"}>연결 시험</button>
            <span class="tiny muted">${p.status.message}</span></div>
        </div>`;
      })}</div>`;
  }

  function testCard() {
    if (!test) return "";
    if (test.busy) return html`<div class="card" style="margin-top:14px"><div class="muted small">${test.label} 에 묻는 중… (이 PC 모델은 처음에 불러오느라 시간이 걸립니다)</div></div>`;
    return html`<div class="card" style="margin-top:14px" id="test-card">
      <div class="card-head"><h2>연결 시험 — ${test.label}</h2></div>
      ${test.error ? html`<div class="notice fail">${test.error}</div>` : html`
        <div class="row small"><span class="badge ok">응답</span><span class="muted">${(test.elapsed_ms / 1000).toFixed(1)}초 · 입력 ${fmtNum(test.input_tokens)} / 출력 ${fmtNum(test.output_tokens)} 토큰
          ${test.extra?.tokens_per_s ? ` · 초당 ${test.extra.tokens_per_s}토큰` : ""}${test.extra?.device ? ` · ${test.extra.device === "cuda" ? "GPU" : "CPU"}` : ""}</span>
          ${test.external ? html`<span class="badge ${test.pii_replaced ? "warn" : "outline"}">개인정보 ${test.pii_replaced}건 가명처리해 보냄</span>` : ""}</div>
        <pre class="md" style="background:var(--bg);padding:12px;border-radius:8px;margin-top:8px">${test.text}</pre>`}
    </div>`;
  }

  async function choose(key) {
    try {
      st = await api.put("/settings/ai/active", { key });
      await aiOptions(true);
      toast(`이제 '${st.profiles.find((p) => p.active)?.label || "AI 없이(규칙 기반)"}'을(를) 씁니다.`);
      draw();
    } catch (err) { toast(err.message, true); }
  }

  function bind() {
    $$("[data-mode]").forEach((b) => (b.onclick = () => { mode = b.dataset.mode; draw(); }));
    $$("[data-use]").forEach((b) => (b.onclick = () => {
      const p = st.profiles.find((x) => x.key === b.dataset.use);
      if (p && p.kind === "api" && !st.keys.find((k) => k.name === p.key_env)?.set) return toast("먼저 API 키를 저장하세요.", true);
      if (p && p.kind === "local" && !p.downloaded && !confirm(`처음 쓸 때 모델 파일 ${mb(p.info.download_mb || 0)}를 Hugging Face 에서 내려받습니다. 계속할까요?`)) return;
      choose(b.dataset.use);
    }));
    $$("[data-savekey]").forEach((b) => (b.onclick = async () => {
      const v = $(`#${b.dataset.input}`).value.trim();
      if (!v) return toast("API 키를 붙여 넣으세요.", true);
      try { st = await api.put("/settings/ai/key", { name: b.dataset.savekey, value: v }); toast("저장했습니다. 연결 시험을 눌러 확인하세요."); draw(); } catch (err) { toast(err.message, true); }
    }));
    $$("[data-delkey]").forEach((b) => (b.onclick = async () => {
      if (!confirm("이 API 키를 .env 에서 지울까요?")) return;
      try { st = await api.put("/settings/ai/key", { name: b.dataset.delkey, value: "" }); toast("지웠습니다."); draw(); } catch (err) { toast(err.message, true); }
    }));
    $$("[data-download]").forEach((b) => (b.onclick = async () => {
      try {
        const r = await api.post(`/llm/${encodeURIComponent(b.dataset.download)}/download`);
        const final = await waitJob(r.job.id, () => !stopped, 1200);
        toast(final.message, final.status === "failed");
        reload();
      } catch (err) { toast(err.message, true); }
    }));
    $$("[data-test]").forEach((b) => (b.onclick = async () => {
      const p = st.profiles.find((x) => x.key === b.dataset.test);
      test = { busy: true, label: p.label };
      draw();
      try {
        test = { ...(await api.post("/llm/test", { profile: p.key, max_tokens: 300 })), label: p.label };
      } catch (err) { test = { error: err.message, label: p.label }; }
      if (!stopped) { draw(); $("#test-card")?.scrollIntoView({ block: "nearest" }); }
    }));
    $$("[data-task]").forEach((sel) => (sel.onchange = async () => {
      try {
        st = await api.put("/settings/ai/task", { task: sel.dataset.task, key: sel.value || null });
        await aiOptions(true);
        toast("기능별 AI 를 바꿨습니다.");
        draw();
      } catch (err) { toast(err.message, true); }
    }));
    const lab = $("#lab-link");
    if (lab) lab.onclick = async (e) => {
      e.preventDefault();
      try {
        const list = await api.get("/projects");
        const p = list.find((x) => x.is_demo) || list[0];
        location.hash = p ? `#/p/${p.id}/lab` : "#/";
      } catch { location.hash = "#/"; }
    };
    const af = $("#admin-form");
    if (af) af.onsubmit = async (e) => {
      e.preventDefault();
      try { await api.post("/session/admin", { code: $("#admin-code").value }); toast("관리자로 들어왔습니다."); reload(); } catch (err) { toast(err.message, true); }
    };
  }

  draw();
  return () => { stopped = true; };
}
