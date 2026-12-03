// 설정 → LLM 서버: 이 PC 의 LLM 서버(Ollama 위의 오픈모델)를 앱 안에서 켜고 끄고, 모델을 받고·불러오고·기본으로 정하고, 시험한다.
//   서버 상태 화면(http://127.0.0.1:8100)을 따로 열지 않아도 되게 서버의 관리 API 를 앱이 대신 부른다(app/api/ai.py · app/llm/server_proc.py).
//   [Baton-less 에서 이 서버 쓰기] 한 번으로 AI 연결(LLM 서버 · 이 PC)과 모델을 함께 맞춘다. 다른 PC 에 열면 주소와 키를 보여 준다.
import { api } from "../api.js";
import { aiChanged } from "../ai.js";
import { $, fmtNum, html, mount, toast } from "../ui.js";

const SAME_PC_URL = "http://127.0.0.1:8100/v1";
const FIT = { gpu: ["ready", "GPU 전부"], partial: ["warn", "일부 CPU(느림)"], no: ["fail", "메모리 부족"], unknown: ["muted", "알 수 없음"] };
const TIPS = {
  pull: "모델 파일을 이 PC 로 내려받습니다. 한 번 받으면 인터넷 없이도 씁니다.",
  load: "모델을 GPU·메모리에 미리 올려 첫 응답을 빠르게 합니다. 하지 않아도 첫 요청 때 저절로 올라갑니다.",
  unload: "GPU·메모리에서 모델을 비웁니다. 받은 파일은 그대로 남습니다.",
  default: "모델을 정하지 않고 보낸 요청이 이 모델을 씁니다.",
  delete: "받은 모델 파일을 지웁니다. 다시 쓰려면 다시 받아야 합니다.",
};
const gb = (v) => (v || v === 0 ? `${Number(v).toFixed(v >= 10 ? 0 : 1)}GB` : "-");

export async function renderServer(box) {
  let st = null;          // GET /settings/llm-server
  let ai = null;          // GET /settings/ai(이 서버를 Baton-less 가 쓰는지)
  let filter = "fit";
  let busy = "";          // 진행 중인 단추(모델:동작)
  let test = null;
  let timer = null;
  let stopped = false;
  const last = {};

  mount(box, html`
    <div id="ls-power"></div>
    <div id="ls-stats"></div>
    <div id="ls-models"></div>
    <div class="grid-2" style="margin-top:20px"><div id="ls-conn"></div><div id="ls-test"></div></div>
    <div id="ls-req"></div>`);

  // 바뀐 칸만 다시 그린다(몇 초마다 다시 읽어도 보던 자리·고른 값이 흔들리지 않게)
  function put(id, tpl) {
    const text = tpl.__html ?? String(tpl);
    if (last[id] === text) return;
    last[id] = text;
    const el = $(`#${id}`, box);
    if (el) mount(el, tpl);
  }

  async function load(withAi = false) {
    clearTimeout(timer);
    try {
      [st, ai] = await Promise.all([api.get("/settings/llm-server"), withAi || !ai ? api.get("/settings/ai") : ai]);
    } catch (err) {
      put("ls-power", html`<div class="notice fail">${err.message}</div>`);
      return;
    }
    if (stopped) return;
    draw();
    const a = st.admin;
    const moving = st.starting || (a && (a.models.some((m) => m.pull?.state === "running") || a.health?.busy || a.health?.waiting));
    timer = setTimeout(() => load(), moving ? 1500 : 8000);
  }

  function serverProfile() {
    return ai?.profiles.find((p) => p.key === ai.server_profile);
  }

  function draw() {
    put("ls-power", powerCard());
    put("ls-stats", statsCard());
    put("ls-models", modelsCard());
    put("ls-conn", connCard());
    put("ls-test", testCard());
    put("ls-req", reqCard());
  }

  function powerCard() {
    const edit = st.can_edit;
    const a = st.admin;
    const lanOn = a && ["0.0.0.0", "::"].includes(a.config.host);
    const state = st.running ? html`<span class="flag ready">켜짐 · 포트 ${st.port}${lanOn ? " · 다른 PC 에도 열림" : ""}</span>`
      : st.starting ? html`<span class="flag warn">켜는 중… ${st.elapsed || 0}초</span>` : html`<span class="flag muted">꺼짐</span>`;
    const btn = st.running
      ? html`<button class="btn" data-power="stop" ${edit && !busy ? "" : "disabled"}>서버 끄기</button>`
      : html`<button class="btn primary" data-power="start" ${edit && st.ollama && !st.starting && !busy ? "" : "disabled"}>서버 켜기</button>`;
    return html`<div class="card">
      <div class="card-head"><h2>이 PC 의 LLM 서버</h2>${state}<span class="spacer"></span>${btn}</div>
      <p class="small muted" style="margin:-6px 0 12px">Ollama 로 더 큰 오픈모델(EXAONE · Gemma · Qwen 7B 이상)을 이 PC 의 GPU 에서 돌립니다. 자료는 이 PC 밖으로 나가지 않습니다.
        켜 두면 [AI] 탭에서 '이 PC · LLM 서버'로 고를 수 있고, 앱을 꺼도 서버는 계속 돕니다(끄기는 여기서).</p>
      <div class="row small">
        ${st.ollama ? html`<span class="flag ready">Ollama ${st.ollama_running ? "켜짐" : "설치됨(서버를 켜면 함께 켭니다)"}</span>`
          : html`<span class="flag warn">Ollama 없음</span><span class="muted">— <a href="${st.download}" target="_blank" rel="noopener noreferrer">내려받아 설치 ↗</a>한 뒤 [서버 켜기]를 누르세요.</span>`}
        <span class="spacer"></span>
        <label class="check" title="켜면 같은 망의 다른 PC 가 이 PC 의 서버를 씁니다. 서버가 API 키를 만들어 두고, 아래 [연결 정보]에 주소와 키가 보입니다.">
          <input type="checkbox" id="ls-lan" ${lanOn ? "checked" : ""} ${edit && !busy && (st.running || st.ollama) && !st.starting ? "" : "disabled"}> 다른 PC 에도 열기</label>
      </div>
      ${edit ? "" : html`<div class="notice warn small" style="margin-top:10px">LLM 서버는 이 PC 에서 연 화면에서만 켜고 끄고 모델을 바꿉니다.</div>`}
      ${st.error ? html`<div class="notice fail small" style="margin-top:10px">${st.error}</div>` : ""}
      ${st.admin_error ? html`<div class="notice warn small" style="margin-top:10px">${st.admin_error}</div>` : ""}
      ${st.starting ? html`<div class="tiny muted" style="margin-top:8px">${st.frozen ? "처음에는 서버를 준비하느라 조금 걸립니다." : "처음에는 필요한 패키지를 받느라 1~2분 걸립니다."}</div>` : ""}
      ${st.log ? html`<pre class="tiny faint" style="white-space:pre-wrap;margin:8px 0 0">${st.log}</pre>` : ""}
    </div>`;
  }

  function statsCard() {
    const a = st.admin;
    if (!a) return "";
    const hw = a.hardware, g = hw.gpus[0], h = a.health;
    return html`<div class="stats" style="margin-top:20px">
      <div class="stat"><div class="label">GPU</div><div class="value">${g ? gb(g.total_gb) : "없음"}</div>
        <div class="detail">${g ? `${g.name.replace("NVIDIA GeForce ", "")} · 사용 ${gb(g.used_gb)}` : "GPU 가 없으면 모델이 CPU 에서 느리게 돕니다"}</div></div>
      <div class="stat"><div class="label">메모리</div><div class="value">${gb(hw.ram_total_gb)}</div><div class="detail">여유 ${gb(hw.ram_free_gb)}</div></div>
      <div class="stat"><div class="label">모델</div><div class="value">${fmtNum(h.installed)}<small>받음</small></div>
        <div class="detail">불러옴 ${h.loaded} · 처리 중 ${h.busy} · 대기 ${h.waiting}</div></div>
      <div class="stat"><div class="label">엔진</div><div class="value">${h.ok ? "정상" : "연결 안 됨"}</div><div class="detail">${h.engine || ""} ${h.engine_version || ""}</div></div>
    </div>`;
  }

  function act(name, cls, label, m, off = false) {
    return html`<button class="btn sm ${cls}" data-act="${name}" data-m="${m.id}" title="${TIPS[name]}" ${off || busy || !st.can_edit ? "disabled" : ""}>${label}</button>`;
  }

  function modelsCard() {
    const a = st.admin;
    if (!a) {
      return st.running || st.starting ? "" : html`<div class="card" style="margin-top:20px"><h2>모델</h2>
        <p class="small muted" style="margin-top:6px">서버를 켜면 이 PC 의 GPU·메모리에 맞는 모델 목록이 나옵니다. 받은 모델은 Ollama 폴더(<code>OLLAMA_MODELS</code>)에 남아 다음부터는 받지 않습니다.</p></div>`;
    }
    let rows = a.models;
    if (filter === "fit") rows = rows.filter((m) => m.allowed && m.fit !== "no");
    if (filter === "installed") rows = rows.filter((m) => m.installed);
    const order = { gpu: 0, partial: 1, unknown: 2, no: 3 };
    rows = [...rows].sort((x, y) => (y.installed - x.installed) || (order[x.fit] - order[y.fit]) || (y.gov - x.gov) || (y.recommended - x.recommended));
    const tabs = [["fit", "이 PC 에 맞는 모델"], ["installed", "받은 모델"], ["all", "전체"]];
    return html`<div class="card" style="margin-top:20px">
      <div class="card-head"><h2>모델</h2><span class="count">${fmtNum(a.models.filter((m) => m.installed).length)}개 받음</span><span class="spacer"></span>
        <div class="tabs" role="tablist">${tabs.map(([k, l]) => html`<button role="tab" data-filter="${k}" class="${filter === k ? "on" : ""}" aria-selected="${filter === k}">${l}</button>`)}</div></div>
      <p class="small muted" style="margin:-6px 0 12px">필요한 메모리(모델 + 문맥 + 여유)를 이 PC 의 GPU 와 견줘 판정합니다. [불러오기]는 하지 않아도 첫 요청 때 저절로 올라갑니다.</p>
      <div class="srv-list">${rows.length ? rows.map((m) => {
        const fit = m.measured_fit || m.fit;
        const pull = m.pull;
        const pulling = pull?.state === "running";
        const pct = pull?.total ? Math.round((pull.completed / pull.total) * 100) : 0;
        const isDefault = a.default_model === m.id;
        return html`<div class="srv-row ${m.allowed ? "" : "off"}">
          <div class="srv-main">
            <div class="nm">${m.label || m.id} ${m.gov ? html`<span class="badge dark">공통기반</span>` : ""} ${m.recommended ? html`<span class="badge outline">권장</span>` : ""}
              ${isDefault ? html`<span class="badge info">서버 기본</span>` : ""} ${m.loaded ? html`<span class="badge ok">불러옴</span>` : ""}</div>
            <div class="tiny muted"><code>${m.id}</code> · 크기 ${gb(m.installed_gb || m.size_gb)} · 필요 ${gb(m.need_gb)}${m.ctx ? ` · 문맥 ${Math.round(m.ctx / 1024)}K` : ""}${m.license ? ` · ${m.license}` : ""}</div>
            ${m.note ? html`<div class="tiny faint">${m.note}</div>` : ""}
            ${!m.allowed ? html`<div class="tiny err">${m.blocked_reason}</div>` : ""}
            ${pulling ? html`<div class="srv-prog"><i style="width:${pct}%"></i></div><div class="tiny muted">${pull.status} ${pct}%</div>` : ""}
            ${pull?.state === "error" ? html`<div class="tiny err">${pull.error}</div>` : ""}
          </div>
          <div class="srv-side"><span class="flag ${FIT[fit]?.[0] || "muted"}" title="${m.fit_reason || ""}">${FIT[fit]?.[1] || fit}</span>
            <div class="acts">
              ${!m.installed && m.allowed ? act("pull", "primary", pulling ? `받는 중 ${pct}%` : `받기 ${gb(m.size_gb)}`, m, pulling) : ""}
              ${m.installed && !m.loaded && m.allowed ? act("load", "", busy === `${m.id}:load` ? "불러오는 중…" : "불러오기", m) : ""}
              ${m.loaded ? act("unload", "ghost", "내리기", m) : ""}
              ${m.installed && m.allowed && !isDefault ? act("default", "ghost", "기본으로", m) : ""}
              ${m.installed && !m.loaded ? act("delete", "ghost", "지우기", m) : ""}
            </div></div>
        </div>`;
      }) : html`<div class="empty small">해당하는 모델이 없습니다.</div>`}</div>
    </div>`;
  }

  function connCard() {
    const a = st.admin;
    const p = serverProfile();
    const using = ai && p && ai.active === p.key && p.same_pc;
    const model = a?.default_model || p?.model || "";
    const lanUrls = (a?.urls || []).filter((u) => !u.includes("127.0.0.1"));
    return html`<div class="card"><div class="card-head"><h2>연결 정보</h2></div>
      <h3 class="small" style="margin-bottom:6px">이 PC 의 Baton-less</h3>
      ${using ? html`<div class="row small"><span class="flag ready">이 서버를 쓰는 중</span><span class="muted">모델 <code>${p.model}</code></span>
          ${a && a.default_model && a.default_model !== p.model ? html`<button class="btn sm" data-use="${a.default_model}" ${busy ? "disabled" : ""}>서버 기본 모델(${a.default_model})로</button>` : ""}</div>`
        : html`<div class="row small"><span class="muted">주소 <code>${SAME_PC_URL}</code> · 키 없이</span><span class="spacer"></span>
          <button class="btn sm primary" data-use="${model}" ${st.running && model && ai?.can_edit && !busy ? "" : "disabled"}
            title="AI 연결을 'LLM 서버 · 이 PC'로 바꾸고 서버 기본 모델을 씁니다">Baton-less 에서 이 서버 쓰기</button></div>
          ${st.running && !model ? html`<div class="tiny muted" style="margin-top:4px">먼저 모델을 받고 [기본으로]를 눌러 주세요.</div>` : ""}`}
      <h3 class="small" style="margin:16px 0 6px">다른 PC 에서</h3>
      ${lanUrls.length ? html`<div class="kv small"><dt>주소</dt><dd>${lanUrls.map((u) => html`<code>${u}</code> `)}</dd>
          <dt>서버 키</dt><dd>${st.key ? html`<code id="ls-key" data-key="${st.key}">${st.key.slice(0, 6)}…${st.key.slice(-4)}</code>
            <button class="btn ghost sm" data-copy="key">복사</button>` : html`<span class="muted">${a.config.keys ? `${a.config.keys}개 설정됨` : "없음"}</span>`}</dd></div>
        <p class="tiny muted" style="margin-top:6px">그 PC 의 Baton-less → [설정 → AI] → LLM 서버 → 다른 PC 에 이 주소와 키를 넣습니다. 그 PC 는 개인정보를 가명으로 바꿔 보냅니다.</p>`
        : html`<p class="small muted">위의 [다른 PC 에도 열기]를 켜면 같은 망의 다른 PC 가 쓸 주소와 키가 여기에 나옵니다.</p>`}
    </div>`;
  }

  function testCard() {
    const a = st.admin;
    const ready = a ? a.models.filter((m) => m.installed && m.allowed) : [];
    return html`<div class="card"><div class="card-head"><h2>시험</h2></div>
      ${a ? html`<div class="row"><select class="select input" id="ls-tmodel" aria-label="시험할 모델" style="flex:1;min-width:160px">
          <option value="">서버 기본 모델${a.default_model ? ` (${a.default_model})` : ""}</option>
          ${ready.map((m) => html`<option value="${m.id}" ${test?.model === m.id ? "selected" : ""}>${m.label || m.id}</option>`)}</select>
        <button class="btn sm" data-test ${busy || !st.can_edit || !ready.length ? "disabled" : ""}>${busy === "test" ? "묻는 중…" : "물어보기"}</button></div>
        <p class="tiny muted" style="margin-top:6px">짧은 질문을 보내 응답 시간과 초당 토큰을 잽니다(처음에는 모델을 불러오느라 더 걸림).</p>
        ${test?.error ? html`<div class="notice fail small">${test.error}</div>` : ""}
        ${test?.text ? html`<div class="small muted" style="margin-top:8px">${test.model} · ${(test.ms / 1000).toFixed(1)}초${test.usage?.completion_tokens ? ` · 출력 ${test.usage.completion_tokens} 토큰` : ""}</div>
          <pre class="md" style="background:var(--pearl);padding:12px;border-radius:var(--r-md);margin-top:6px;white-space:pre-wrap">${test.text}</pre>` : ""}`
        : html`<p class="small muted">서버를 켜면 받은 모델에 짧은 질문을 보내 볼 수 있습니다.</p>`}
    </div>`;
  }

  function reqCard() {
    const rows = st.admin?.requests || [];
    if (!rows.length) return "";
    const t = (s) => new Date(s * 1000).toLocaleTimeString("ko-KR", { hour12: false });
    return html`<details class="card" style="margin-top:20px"><summary class="small" style="cursor:pointer"><b>최근 요청 ${rows.length}건</b> — 본문은 남기지 않습니다</summary>
      <div class="table-wrap" style="margin-top:10px"><table class="tbl"><thead><tr><th>시각</th><th>보낸 곳</th><th>모델</th><th>상태</th><th class="num">입력·출력</th><th class="num">초당</th><th class="num">시간</th></tr></thead><tbody>
        ${rows.map((r) => html`<tr><td>${t(r.at)}</td><td>${r.client}</td><td>${r.model}</td><td>${{ ok: "완료", error: "실패", running: "처리 중", waiting: "대기" }[r.status] || r.status}</td>
          <td class="num">${r.prompt_tokens ?? "-"} · ${r.completion_tokens ?? "-"}</td><td class="num">${r.tokens_per_s ?? "-"}</td><td class="num">${r.ms ? `${(r.ms / 1000).toFixed(1)}초` : "-"}</td></tr>`)}
      </tbody></table></div></details>`;
  }

  async function run(key, fn) {
    busy = key;
    draw();
    try { await fn(); } catch (err) { toast(err.message, true); }
    busy = "";
    if (!stopped) await load(true);
  }

  // 단추는 칸을 다시 그려도 그대로 듣게 상자 하나에서 받는다
  box.onclick = (e) => {
    const t = e.target.closest("button, [data-filter]");
    if (!t || t.disabled) return;
    if (t.dataset.filter) { filter = t.dataset.filter; last["ls-models"] = ""; put("ls-models", modelsCard()); return; }
    if (t.dataset.power) {
      const lan = $("#ls-lan", box)?.checked || false;
      return run("power", async () => {
        st = await api.post(`/settings/ai/server/${t.dataset.power}`, t.dataset.power === "start" ? { lan } : undefined);
        toast(t.dataset.power === "start" ? "LLM 서버를 켜는 중입니다." : "LLM 서버를 껐습니다.");
        aiChanged();
      });
    }
    if (t.dataset.act) {
      const model = t.dataset.m, action = t.dataset.act;
      if (action === "delete" && !confirm(`${model} 모델 파일을 지울까요? 다시 쓰려면 다시 받아야 합니다.`)) return;
      return run(`${model}:${action}`, async () => {
        const r = await api.post(`/settings/llm-server/${action}`, { model });
        if (action === "load") toast(`불러왔습니다 · ${(r.ms / 1000).toFixed(1)}초`);
        else if (action === "pull") toast("받기 시작했습니다. 다 받을 때까지 여기서 진행이 보입니다.");
        else if (action === "default") toast("서버 기본 모델을 바꿨습니다.");
        else if (action === "delete") toast("지웠습니다.");
        aiChanged();
      });
    }
    if (t.dataset.use !== undefined) {
      const model = t.dataset.use;
      return run("use", async () => {
        await api.put("/settings/ai/server", { base_url: SAME_PC_URL, model });
        await api.put("/settings/ai/active", { key: ai.server_profile });
        aiChanged();
        window.dispatchEvent(new CustomEvent("baton:status"));
        toast(`이제 이 PC 의 LLM 서버(${model})를 씁니다.`);
      });
    }
    if (t.dataset.copy === "key") {
      navigator.clipboard?.writeText($("#ls-key", box)?.dataset.key || "").then(() => toast("서버 키를 복사했습니다."), () => toast("복사하지 못했습니다.", true));
      return;
    }
    if (t.dataset.test !== undefined) {
      const ready = st.admin.models.filter((m) => m.installed && m.allowed);
      const model = $("#ls-tmodel", box)?.value || st.admin.default_model || ready[0]?.id || "";
      return run("test", async () => {
        try { test = await api.post("/settings/llm-server/test", { model }); }
        catch (err) { test = { error: err.message, model }; }
      });
    }
  };
  box.onchange = (e) => {
    if (e.target.id !== "ls-lan") return;
    const lan = e.target.checked;
    if (!st.running) return;  // 꺼져 있으면 [서버 켜기] 때 반영
    run("power", async () => {
      await api.post("/settings/ai/server/stop");
      st = await api.post("/settings/ai/server/start", { lan });
      toast(lan ? "다른 PC 에도 열어 서버를 다시 켜는 중입니다." : "이 PC 에서만 쓰도록 서버를 다시 켜는 중입니다.");
    });
  };

  await load(true);
  return () => { stopped = true; clearTimeout(timer); };
}
