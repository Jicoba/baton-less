// 관리자: LLM 모델 — 외부 LLM API(Claude·ChatGPT·Gemini)와 LLM 서버(Gemma·EXAONE — 이 PC 바로 실행·서버)를 고르고 연결을 시험한다
import { api, waitJob } from "../api.js";
import { $, $$, fmtDate, fmtNum, html, modal, mount, progressBar, toast } from "../ui.js";

const KIND = { local: ["LLM 서버 · 이 PC 바로 실행", "info"], server: ["LLM 서버", "muted"], api: ["외부 LLM API", "warn"], none: ["AI 없음", "muted"] };
const STATE = { ready: "ok", missing: "muted", downloading: "info", error: "fail", off: "muted" };
const mb = (n) => (n >= 1000 ? `${(n / 1024).toFixed(1)}GB` : `${fmtNum(n)}MB`);

export async function renderLLM(box) {
  let st = await api.get("/llm");
  let stopped = false;
  let following = false;
  let testKey = st.active === "none" ? (st.profiles.find((p) => p.kind === "local")?.key || st.active) : st.active;
  let lastResult = null;
  const form = {
    prompt: "공공기관 업무 인수인계서에 꼭 들어가야 할 항목 세 가지를 한 줄씩 쓰세요.",
    system: "당신은 공공기관 업무 인수인계를 돕는 도우미입니다. 한국어로 짧게 답하세요.",
    max: 300,
  };

  async function reload() {
    st = await api.get("/llm");
    if (!stopped) draw();
  }

  function headCard() {
    const cur = st.profiles.find((p) => p.active);
    const fb = st.fallback.map((k) => st.profiles.find((p) => p.key === k)?.label || k);
    return html`
      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>지금 쓰는 LLM</h2>
          ${st.offline ? html`<span class="badge warn">오프라인 모드</span>` : ""}
          <div class="right small muted">이 PC 메모리 ${st.memory.total_gb}GB · 남은 ${st.memory.available_gb}GB</div></div>
        <div class="row">
          <b>${cur?.label || st.active}</b>
          ${cur ? html`<span class="badge ${KIND[cur.kind][1]}">${KIND[cur.kind][0]}</span>` : ""}
          ${st.overridden ? html`<span class="badge outline">화면에서 고름</span>` : html`<span class="badge outline">설정 파일 기본값</span>`}
          <span class="spacer"></span>
          ${st.overridden ? html`<button class="btn sm" id="use-default" title="config.yaml · .env(LLM_ACTIVE) 의 값으로">기본값(${st.config_default})으로</button>` : ""}
        </div>
        <ul class="small muted" style="margin:10px 0 0;padding-left:18px">
          <li>기능별 AI 를 정하지 않은 기능은 모두 이 모델을 씁니다. 설정 파일로 바꾸려면 <code>.env</code> 의 <code>LLM_ACTIVE</code>(또는 <code>config.yaml</code> 의 <code>llm.active</code>)를 고칩니다.</li>
          <li>실패하면 대신 쓸 모델(폴백): ${fb.length ? fb.join(" → ") : "없음"} <span class="faint">(config.yaml 의 llm.fallback)</span></li>
          <li>외부 API 로는 개인정보를 <b>[인물1]</b> 같은 가명으로 바꿔 보내고, 답에서 ${st.restore_types.join("·")} 만 원래 값으로 되돌립니다.</li>
          ${st.calls_per_hour ? html`<li>외부 API 시간당 호출 상한 ${st.calls_per_hour}회</li>` : ""}
        </ul>
        <div id="llm-job"></div>
      </div>`;
  }

  function testCard() {
    const r = lastResult;
    const opts = st.profiles.filter((p) => p.kind !== "none");
    return html`
      <div class="card" style="margin-bottom:16px" id="llm-test">
        <div class="card-head"><h2>연결 시험</h2><div class="right tiny muted">외부 API 는 실제로 호출하므로 사용료가 듭니다</div></div>
        <div class="grid-2" style="gap:10px">
          <div class="field"><label for="t-model">모델</label>
            <select class="select input" id="t-model">${opts.map((p) => html`<option value="${p.key}" ${p.key === testKey ? "selected" : ""}>${p.label}</option>`)}</select></div>
          <div class="field"><label for="t-max">최대 출력 토큰</label><input class="input" id="t-max" type="number" min="1" max="4000" value="${form.max}"></div>
        </div>
        <div class="field" style="margin-top:10px"><label for="t-prompt">질문</label>
          <textarea class="input" id="t-prompt" rows="3">${form.prompt}</textarea></div>
        <details class="small" style="margin-top:8px"><summary class="muted">시스템 지시</summary>
          <textarea class="input" id="t-system" rows="2" style="width:100%;margin-top:6px">${form.system}</textarea></details>
        <div class="row" style="margin-top:10px"><span class="spacer"></span><button class="btn primary" id="t-run">묻기</button></div>
        ${r ? html`<div class="stack" style="margin-top:12px">
          ${r.error ? html`<div class="notice fail">${r.error}</div>` : html`
            <div class="row small"><span class="badge ok">응답</span><b>${r.model}</b>
              <span class="muted">${(r.elapsed_ms / 1000).toFixed(1)}초 · 입력 ${fmtNum(r.input_tokens)} / 출력 ${fmtNum(r.output_tokens)} 토큰${r.extra?.tokens_per_s ? ` · 초당 ${r.extra.tokens_per_s}토큰` : ""}</span>
              ${r.external ? html`<span class="badge ${r.pii_replaced ? "warn" : "outline"}">개인정보 ${r.pii_replaced}건 가명처리해 보냄</span>` : ""}</div>
            <pre class="md" style="background:var(--bg);padding:12px;border-radius:8px">${r.text}</pre>
            ${r.sent?.length ? html`<details class="small"><summary class="muted">외부로 실제로 보낸 글(가명처리 후)</summary>
              <pre class="md" style="margin-top:6px">${r.sent.filter(Boolean).join("\n\n────────\n\n")}</pre></details>` : ""}`}
        </div>` : ""}
      </div>`;
  }

  function card(p) {
    const m = p.measure || {};
    const i = p.info || {};
    const s = p.status || {};
    const stats = [];
    if (i.params) stats.push(["매개변수", i.params]);
    if (p.kind === "local") {
      stats.push(["모델 파일", p.downloaded_mb ? `${mb(p.downloaded_mb)} 받아 둠` : `${mb(i.download_mb || 0)} 내려받기`]);
      stats.push(["불러올 때 메모리", m.load_mb ? `+${mb(m.load_mb)}(이 PC)` : i.ram_mb ? `+${mb(i.ram_mb)}` : "-"]);
      stats.push(["생성 속도", m.rate ? `초당 ${m.rate}토큰(이 PC)` : i.speed || "-"]);
      stats.push(["입력 읽기", m.prefill_rate ? `초당 ${fmtNum(m.prefill_rate)}토큰` : "-"]);
      stats.push(["최대 문맥", `${fmtNum(p.max_context)}토큰`]);
    } else if (p.kind !== "none") {
      stats.push(["모델", p.model]);
      if (p.key_env) stats.push(["API 키", p.key_env]);
      if (p.kind === "server") stats.push(["서버", p.base_url]);
    }
    return html`
      <div class="card model-card ${p.active ? "active" : ""}" id="llm-${p.key}">
        <div class="row">
          <h3 style="min-width:0">${p.label}</h3>
          ${p.active ? html`<span class="badge ok">지금 사용</span>` : ""}
          ${p.fallback ? html`<span class="badge outline">폴백</span>` : ""}
          ${i.korean ? html`<span class="badge ready">한국어</span>` : ""}
        </div>
        <div class="row small"><span class="badge ${KIND[p.kind][1]}">${KIND[p.kind][0]}</span>
          ${p.kind === "local" && i.min_ram_gb ? html`<span class="badge ${p.fits ? "outline" : "warn"}">${i.min_ram_gb}GB 이상 PC 권장</span>` : ""}
          ${p.loaded ? html`<span class="badge info">메모리에 불러옴</span>` : ""}
          <span class="badge ${STATE[s.state] || "muted"}" title="${s.message}">${s.message}</span></div>
        <div class="summary">${i.summary || ""}</div>
        ${s.state === "downloading" ? progressBar(s.progress) : ""}
        ${stats.length ? html`<dl class="model-stats">${stats.map(([k, v]) => html`<div><dt>${k}</dt><dd style="word-break:break-all">${v}</dd></div>`)}</dl>` : ""}
        <div class="grid-2" style="gap:8px">
          <ul class="pc-list pros">${(i.pros || []).map((x) => html`<li>${x}</li>`)}</ul>
          <ul class="pc-list cons">${(i.cons || []).map((x) => html`<li>${x}</li>`)}</ul>
        </div>
        <div class="row small">
          <span class="muted">${i.license || ""}</span>
          ${i.url ? html`<a href="${i.url}" target="_blank" rel="noopener noreferrer">모델 설명 ↗</a>` : ""}
          <span class="spacer"></span>
          ${p.kind === "local" && !p.downloaded_mb ? html`<button class="btn sm" data-download="${p.key}">내려받기</button>` : ""}
          ${p.loaded ? html`<button class="btn ghost sm" data-unload="${p.key}" title="메모리를 비웁니다(다음에 쓸 때 다시 불러옴)">메모리에서 내리기</button>` : ""}
          ${p.kind === "local" && p.downloaded_mb && !p.active ? html`<button class="btn ghost sm" data-delete="${p.key}">파일 지우기</button>` : ""}
          ${p.kind !== "none" ? html`<button class="btn ghost sm" data-test="${p.key}">시험</button>` : ""}
          ${p.active ? "" : html`<button class="btn sm" data-use="${p.key}">이 모델 쓰기</button>`}
        </div>
      </div>`;
  }

  function recentCard() {
    if (!st.recent.length) return "";
    return html`
      <div class="card" style="margin-top:16px">
        <div class="card-head"><h2>최근 호출</h2><div class="right tiny muted">보낸 글과 답은 저장하지 않습니다</div></div>
        <div class="table-wrap"><table class="tbl">
          <thead><tr><th>때</th><th>모델</th><th>작업</th><th class="num">입력/출력 토큰</th><th class="num">사용료(어림)</th><th class="num">시간</th><th>결과</th></tr></thead>
          <tbody>${st.recent.map((c) => html`<tr>
            <td class="tiny nowrap">${fmtDate(c.at)}</td>
            <td class="small">${c.profile}${c.external ? html` <span class="badge warn">외부</span>` : ""}<div class="tiny faint">${c.model}</div></td>
            <td class="small">${c.task || "-"}</td>
            <td class="num small">${c.ok ? (c.from_cache ? "저장한 응답" : `${fmtNum(c.input_tokens)} / ${fmtNum(c.output_tokens)}`) : "-"}${c.cached_tokens ? html`<div class="tiny faint">캐시 ${fmtNum(c.cached_tokens)}</div>` : ""}</td>
            <td class="num small">${c.ok && c.cost_usd != null ? `$${c.cost_usd.toFixed(4)}` : "-"}</td>
            <td class="num small">${c.ok ? `${(c.elapsed_ms / 1000).toFixed(1)}초` : "-"}</td>
            <td class="small">${c.ok ? html`<span class="badge ok">성공</span>${c.pii_replaced ? html` <span class="tiny muted">가명 ${c.pii_replaced}건</span>` : ""}` : html`<span class="badge fail">실패</span> <span class="tiny muted">${c.error}</span>`}</td>
          </tr>`)}</tbody>
        </table></div>
      </div>`;
  }

  function draw() {
    mount(box, html`
      ${headCard()}
      ${testCard()}
      <div class="model-grid">${st.profiles.map(card)}</div>
      ${recentCard()}`);
    bind();
    if (st.job && st.job.kind === "llm_download" && !following) follow(st.job);
  }

  async function follow(job) {
    following = true;
    const show = (j) => {
      const el = $("#llm-job", box);
      if (el) mount(el, html`<div class="job" style="margin-top:10px"><div class="msg">${j.message}</div>${progressBar(j.progress)}</div>`);
    };
    show(job);
    const final = await waitJob(job.id, (j) => (stopped ? false : show(j)), 900);
    following = false;
    if (stopped) return;
    toast(final.message || "완료", final.status === "failed");
    reload();
  }

  async function choose(key) {
    try {
      st = await api.put("/llm/active", { key });
      toast(`LLM 을 '${st.profiles.find((p) => p.active)?.label}'(으)로 바꿨습니다.`);
      draw();
    } catch (err) { toast(err.message, true); }
  }

  function confirmChoose(p) {
    modal(`'${p.label}' 쓰기`, (body, close) => {
      const notes = [];
      if (p.kind === "local") {
        if (!p.downloaded_mb) notes.push(`처음 쓸 때 모델 파일 ${mb(p.info.download_mb || 0)}를 Hugging Face 에서 내려받습니다(설치는 필요 없음).`);
        notes.push("이 PC 의 CPU 로 생성하므로 외부 API 보다 느립니다. 자료는 외부로 나가지 않습니다.");
        if (!p.fits) notes.push(`이 PC 메모리(${st.memory.total_gb}GB)가 권장(${p.info.min_ram_gb}GB)보다 작습니다.`);
      }
      if (p.external) notes.push("외부 API 로 보낼 때는 개인정보를 가명으로 바꿔 보냅니다. 사용료가 듭니다.");
      if (p.status.state === "error") notes.push(`지금 상태: ${p.status.message}`);
      mount(body, html`
        <div class="stack">
          <ul class="small" style="margin:0;padding-left:18px">${notes.map((s) => html`<li>${s}</li>`)}</ul>
          <div class="foot"><button class="btn" id="c-cancel">취소</button><button class="btn primary" id="c-ok">바꾸기</button></div>
        </div>`);
      $("#c-cancel", body).onclick = close;
      $("#c-ok", body).onclick = () => { close(); choose(p.key); };
    });
  }

  async function runTest() {
    const btn = $("#t-run", box);
    testKey = $("#t-model", box).value;
    const p = st.profiles.find((x) => x.key === testKey);
    btn.disabled = true;
    btn.textContent = p?.kind === "local" && !p.loaded ? "불러오는 중…" : "묻는 중…";
    form.prompt = $("#t-prompt", box).value;
    form.system = $("#t-system", box).value;
    form.max = Number($("#t-max", box).value) || 300;
    try {
      lastResult = await api.post("/llm/test", { profile: testKey, prompt: form.prompt, system: form.system, max_tokens: form.max });
    } catch (err) {
      lastResult = { error: err.message };
    }
    await reload();
    $("#llm-test", box)?.scrollIntoView({ block: "nearest" });
  }

  function bind() {
    $$("[data-use]", box).forEach((b) => (b.onclick = () => {
      const p = st.profiles.find((x) => x.key === b.dataset.use);
      if (p) confirmChoose(p);
    }));
    const def = $("#use-default", box);
    if (def) def.onclick = () => choose(null);
    $("#t-run", box).onclick = runTest;
    $$("[data-test]", box).forEach((b) => (b.onclick = () => {
      testKey = b.dataset.test;
      $("#t-model", box).value = testKey;
      $("#llm-test", box).scrollIntoView({ block: "start", behavior: "smooth" });
    }));
    $$("[data-download]", box).forEach((b) => (b.onclick = async () => {
      try { const r = await api.post(`/llm/${encodeURIComponent(b.dataset.download)}/download`); follow(r.job); } catch (err) { toast(err.message, true); }
    }));
    $$("[data-unload]", box).forEach((b) => (b.onclick = async () => {
      try { st = await api.post(`/llm/${encodeURIComponent(b.dataset.unload)}/unload`); toast("메모리에서 내렸습니다."); draw(); } catch (err) { toast(err.message, true); }
    }));
    $$("[data-delete]", box).forEach((b) => (b.onclick = async () => {
      if (!confirm("내려받은 모델 파일을 지울까요? 다시 쓰면 다시 내려받습니다.")) return;
      try { st = await api.del(`/llm/${encodeURIComponent(b.dataset.delete)}/files`); toast("지웠습니다."); draw(); } catch (err) { toast(err.message, true); }
    }));
  }

  draw();
  return () => { stopped = true; };
}
