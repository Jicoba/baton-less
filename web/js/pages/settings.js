// AI 설정: 쓸 AI 를 고른다 — AI 없이(규칙) · 외부 LLM API(Claude · ChatGPT · Gemini) · LLM 서버.
//   LLM 서버는 모델이 도는 곳으로 다시 나눈다: 이 PC 바로 실행(설치 없이 ONNX, provider local) · 이 PC 에서 켠 LLM 서버 · 다른 PC 의 LLM 서버.
//   맨 위에 AI 기능별로 지금 쓸 수 있는지(못 쓰면 이유)를 보여 주고, 키·서버 주소·모델을 넣으면 바로 다시 판정한다.
//   LLM 서버가 다른 PC 면(주소가 127.0.0.1 이 아니면) 외부 API 처럼 개인정보를 가명처리해 보낸다(config.yaml mypc.external: auto).
//   그 아래 '이 PC 진단'은 CPU·메모리·GPU·디스크로 검색 모델·OCR·글쓰기 AI 를 권하고, OCR 엔진을 고르고 받는다(app/sysinfo.py).
import { api, waitJob } from "../api.js";
import { PLACES, aiChanged, byPlace, placeChip, placeOf } from "../ai.js";
import { $, $$, fmtNum, html, icon, mount, progressBar, toast } from "../ui.js";
import { go } from "../nav.js";

const MODES = [
  ["none", "off", "AI 없이", "규칙 기능만 씁니다. 모델·키·인터넷이 없어도 규칙 초안·검색·달력·개인정보는 그대로 동작하고, AI 기능은 '제한'으로 막습니다."],
  ["api", "cloud", "외부 LLM API", "Claude · ChatGPT · Gemini 같은 AI 회사의 API 에 연결합니다. API 키와 인터넷이 필요하고, 보내는 글의 개인정보는 가명으로 바꿉니다."],
  ["server", "server", "LLM 서버", "오픈모델(EXAONE · Gemma · Qwen …)을 직접 돌려 씁니다. 이 PC 에서 돌리거나 다른 PC 의 LLM 서버에 연결합니다. 사용료가 없습니다."],
];
// LLM 서버 — 모델이 도는 곳
const WHERE = [
  ["builtin", "이 PC · 바로 실행", "설치 없이 앱이 작은 모델(Gemma 3 1B · EXAONE 3.5 2.4B)을 직접 돌립니다. GPU 가 없어도 됩니다."],
  ["here", "이 PC · LLM 서버", "llm-server 폴더의 run.bat 을 더블클릭해 켜 두면 Ollama 로 더 큰 모델(7B 이상)을 돌립니다. GPU 권장."],
  ["remote", "다른 PC · LLM 서버", "GPU 가 있는 다른 PC·기관 서버의 주소와 키를 넣습니다. 개인정보는 가명으로 바꿔 보냅니다."],
];
const MARK = { claude: "C", openai: "G", gemini: "◆" };
const KEY_NAME = { ANTHROPIC_API_KEY: "Claude", OPENAI_API_KEY: "ChatGPT", GEMINI_API_KEY: "Gemini" };
const keyNames = (list) => (list || []).map((n) => KEY_NAME[n] || n).join(" · ");
const FIT = { gpu: ["ok", "GPU 전부"], partial: ["warn", "일부 CPU"], no: ["fail", "메모리 부족"], unknown: ["muted", "알 수 없음"] };
const mb = (n) => (n >= 1000 ? `${(n / 1024).toFixed(1)}GB` : `${fmtNum(n)}MB`);
const SAME_PC_URL = "http://127.0.0.1:8100/v1";

export async function render(main) {
  let st = await api.get("/settings/ai");
  let mode = kindOf(st.active);
  let stopped = false;
  let test = null;
  let remote = null;   // LLM 서버가 알려 준 모델 목록 { models, error }
  let diag = null;     // 이 PC 진단(따로 불러 채운다 — GPU 확인에 시간이 걸릴 수 있음)
  let proc = null;     // 이 PC 의 LLM 서버 프로그램: 켜짐 · 켜는 중 · 꺼짐 · Ollama 유무(따로 불러 채운다)
  let ocrBusy = "";
  let sub = whereOf(st.active) || (st.profiles.find((x) => x.key === st.server_profile)?.same_pc === false ? "remote" : "here");

  // 연결 방식(none · api · server). 이 PC 바로 실행(kind local)도 이 PC 에서 도는 LLM 서버로 묶는다
  function kindOf(key) {
    const p = st.profiles.find((x) => x.key === key);
    return !p || p.kind === "none" ? "none" : p.kind === "local" ? "server" : p.kind;
  }

  // LLM 서버 안에서 모델이 도는 곳(builtin · here · remote). LLM 서버가 아니면 null
  function whereOf(key) {
    const p = st.profiles.find((x) => x.key === key);
    return p?.kind === "local" ? "builtin" : p?.kind === "server" ? (p.same_pc ? "here" : "remote") : null;
  }

  async function reload() {
    st = await api.get("/settings/ai");
    aiChanged();  // 도우미 · 왼쪽 아래 상태 · 다른 화면이 저장해 둔 AI 목록을 버리고 다시 읽는다(고른 AI 가 화면마다 같게)
    window.dispatchEvent(new CustomEvent("baton:status"));
    if (!stopped) draw();
  }

  function draw() {
    const cur = st.profiles.find((p) => p.active);
    const caps = st.capabilities;
    const feats = Object.entries(caps.features);
    const ok = feats.filter(([, f]) => f.available).length;
    const using = cur && cur.kind !== "none";
    const others = otherTasks();
    // 지금 쓰는 AI 와 다른 AI 로 도는 기능이 있으면 그 사실을 먼저 말한다('AI 없이'인데 '모든 기능 사용 가능'처럼 어긋나 보이지 않게)
    const otherNote = others.length ? html` <b>${others.map((t) => t.label).join(" · ")}</b>은(는) 맨 아래 기능별 AI 에서 따로 정한 대로 씁니다.` : "";
    mount(main, html`
      <section class="tile dark" style="margin-bottom:28px">
        <div class="ai-hero">
          <div><div class="small muted" style="margin-bottom:8px">지금 쓰는 AI</div>
            <h1>${cur && cur.kind !== "none" ? cur.name : "AI 없이(규칙 기능만)"}</h1>
            ${cur && cur.kind !== "none" ? html`<div class="small muted" style="margin:-4px 0 8px">${MODES.find(([k]) => k === kindOf(cur.key))?.[2]} · ${cur.place}</div>` : ""}
            <p class="lead muted">${!using && caps.any ? html`AI 없이로 정했지만 AI 기능 ${feats.length}개 중 ${ok}개는 AI 를 씁니다.${otherNote}`
              : caps.all ? html`모든 AI 기능을 쓸 수 있습니다.${otherNote}` : caps.any ? html`AI 기능 ${feats.length}개 중 ${ok}개를 쓸 수 있습니다. 나머지는 기능별 AI 를 확인하세요.${otherNote}`
              : st.provided?.available && !st.provided.expired && !st.provided.unlocked ? `AI 기능은 제한됩니다. 제공 키 코드(받은 폴더 맨 위 제공키_코드.txt)를 아래 외부 LLM API 에 넣고 ${keyNames(st.provided.usable) || "API"} 의 [이 AI 쓰기]를 누르면 됩니다. 규칙 기능은 그대로 씁니다.`
              : "AI 기능은 제한됩니다. 아래에서 외부 LLM API 키를 넣거나 LLM 서버를 연결하세요. 규칙 기능은 그대로 씁니다."}</p></div>
          <div class="row" style="justify-content:flex-end">${st.active !== st.config_default ? html`<span class="badge outline" style="color:var(--on-dark-muted)">화면에서 고름 · 설정 파일: ${st.config_default}</span>` : html`<span class="badge outline" style="color:var(--on-dark-muted)">설정 파일 기본값(LLM_ACTIVE)</span>`}</div>
        </div>
        <div class="cap-grid">${feats.map(([, f]) => html`<div class="cap-tile"><span class="dot ${f.available ? "ok" : "fail"}"></span>
          <div><b>${f.label}</b><span>${f.available ? f.model.name : `제한 — ${f.reason}`}</span></div></div>`)}</div>
        <div class="small muted" style="margin-top:16px">이 PC 메모리 ${st.memory.total_gb}GB · CPU ${st.memory.cpu.logical}스레드 · ${st.runtime.gpu ? "GPU(CUDA) 런타임" : "GPU 런타임 없음"}${st.offline ? " · 오프라인 모드(외부 API 꺼짐)" : ""}</div>
      </section>
      ${st.can_edit ? "" : html`<div class="notice warn" style="margin-bottom:20px">
        이 서버에서는 AI 와 API 키를 바꿀 수 없습니다(서버 PC 의 브라우저에서 바꿉니다). 화면마다 'AI 고르기'에서 준비된 모델을 골라 쓰세요.</div>`}
      <div id="diag">${diagCard()}</div>
      <h2 class="section-title">연결 방식</h2>
      <p class="small muted" style="margin:-8px 0 14px">방식을 누르면 아래에 고를 수 있는 모델이 나옵니다. 모델의 [이 AI 쓰기]를 눌러야 실제로 바뀌고, 그때 맨 아래 기능별 AI 도 모두 그 AI 를 따르게 맞춥니다(기능마다 다른 AI 를 쓰려면 바꾼 뒤 기능별 AI 에서 고릅니다).</p>
      <div class="mode-grid">${MODES.map(([k, ic, title, desc]) => html`
        <button type="button" class="mode-card ${mode === k ? "on" : ""}" data-mode="${k}" aria-pressed="${mode === k}">
          ${icon(ic, "ico-lg")}<b>${title}</b><span class="small muted">${desc}</span>
          ${kindOf(st.active) === k ? html`<span class="badge ok" style="width:fit-content">지금 사용</span>` : ""}</button>`)}</div>
      <div id="mode-body" style="margin-top:20px">${mode === "none" ? noneBody() : mode === "server" ? llmServerBody() : apiBody()}</div>
      ${testCard()}
      ${tasksCard()}
      <p class="tiny faint" style="margin-top:20px">설정 파일로 정하려면 <code>.env</code> 의 <code>LLM_ACTIVE</code>(none · 외부 API: claude · openai · gemini · LLM 서버: mypc · gemma3-1b · exaone3.5-2.4b)를 고칩니다.</p>`);
    bind();
    bindDiag();
  }

  // 이 PC 진단: 사양 → 권장 구성(검색 모델 · OCR · 글쓰기 AI), OCR 엔진 고르기·받기·지우기, 받아 둔 모델 용량
  function diagCard() {
    if (!diag) return html`<div class="card small muted" style="margin-bottom:28px">이 PC 사양을 확인하는 중…</div>`;
    const d = diag, o = d.ocr;
    return html`<div class="card" style="margin-bottom:28px">
      <div class="card-head"><h2>이 PC 진단</h2><span class="badge ${d.tier === "gpu" ? "ok" : d.tier === "standard" ? "info" : "muted"}">${d.tier_label}</span>
        <span class="spacer"></span><span class="small muted">${d.tier_note}</span></div>
      ${d.run && d.run.length ? html`<div class="run-status" aria-label="지금 실행 상태">
        ${d.run.map((r) => html`<div class="run-row"><span class="dot ${r.ok ? "ok" : "warn"}"></span><b>${r.label}</b><span>${r.text}</span></div>`)}
      </div>` : ""}
      <div class="stats">
        <div class="stat"><div class="label">CPU</div><div class="value">${d.cpu.logical}<small>스레드</small></div><div class="detail">${d.cpu.name}</div></div>
        <div class="stat"><div class="label">메모리</div><div class="value">${d.memory.total_gb}<small>GB</small></div><div class="detail">지금 여유 ${d.memory.available_gb}GB</div></div>
        <div class="stat"><div class="label">GPU</div><div class="value">${d.gpu ? d.gpu.vram_gb : "–"}<small>${d.gpu ? "GB" : ""}</small></div>
          <div class="detail">${d.gpu ? `${d.gpu.name} · ${d.gpu_runtime ? "GPU 런타임으로 실행 중" : "run.bat 으로 켜면 GPU 사용"}` : "NVIDIA GPU 없음 — CPU 로 동작"}</div></div>
        <div class="stat"><div class="label">디스크 여유</div><div class="value">${fmtNum(Math.round(d.disk_free_gb))}<small>GB</small></div><div class="detail">받아 둔 모델 ${mb(d.models.total_mb)}</div></div>
      </div>
      <div class="table-wrap"><table class="tbl"><thead><tr><th>항목</th><th>이 PC 권장</th><th>지금</th><th>상태</th></tr></thead><tbody>
        ${d.recommendations.map((r) => html`<tr><td><b>${r.title}</b><div class="tiny faint">${r.why}</div></td><td>${r.pick}</td><td>${r.now}</td>
          <td><span class="flag ${r.ok ? "ready" : "warn"}">${r.ok ? "맞음" : "바꾸면 좋음"}</span><div class="tiny faint">${r.where}</div></td></tr>`)}
      </tbody></table></div>
      <h3 style="margin:22px 0 4px">OCR — 스캔 PDF·그림 글자 읽기</h3>
      <p class="small muted" style="margin-bottom:10px">글자 층이 없는 PDF 쪽과 그림 파일을 이 PC 에서 읽습니다(PP-OCRv5, 밖으로 보내지 않음). 바꾼 뒤 이미 올린 스캔 문서는 자료 화면의 [전체 다시 처리]로 다시 읽습니다.</p>
      <div class="row">${Object.entries(o.choices).map(([k, label]) => html`<button class="btn sm ${o.setting === k ? "primary" : ""}" data-ocr="${k}"
        aria-pressed="${o.setting === k}" ${st.can_edit && !ocrBusy ? "" : "disabled"}>${label}</button>`)}</div>
      <div class="row small" style="margin-top:10px">${Object.entries(o.engines).map(([k, e]) => html`<span class="flag ${e.ready ? "ready" : "muted"}">${o.choices[k]} ${e.ready ? `받음(${e.total_mb}MB)` : `받지 않음(${e.download_mb}MB)`}</span>
        ${e.ready ? (o.engine !== k && st.can_edit ? html`<button class="btn ghost sm" data-ocr-del="${k}" ${ocrBusy ? "disabled" : ""}>지우기</button>` : "")
          : st.can_edit && !o.offline ? html`<button class="btn sm" data-ocr-get="${k}" ${ocrBusy ? "disabled" : ""}>${ocrBusy === k ? "받는 중…" : "받기"}</button>` : ""}`)}</div>
      <details style="margin-top:18px"><summary class="small muted" style="cursor:pointer">받아 둔 모델 ${mb(d.models.total_mb)} — 저장소에는 모델이 없고, 처음 실행 때 검색 모델(약 130MB)만 받습니다</summary>
        <div class="table-wrap" style="margin-top:8px"><table class="tbl"><tbody>${d.models.items.map((m) => html`<tr><td class="small muted">${m.group}</td><td>${m.name}</td><td class="num">${mb(m.mb)}</td></tr>`)}</tbody></table></div>
        <p class="tiny faint" style="margin-top:6px">지우기: 이 PC LLM 은 LLM 서버 → 이 PC 바로 실행의 모델 카드, OCR 은 위 [지우기]. 위치: ${d.models.path}</p></details>
    </div>`;
  }

  // 제공 키: 운영자가 넣어 둔 키를 암호화해 둔 파일(app/provided_keys.json)을 코드(제공키_코드.txt)로 연다(app/keybox.py)
  function providedBox() {
    const b = st.provided;
    if (!b || !b.available) return "";
    const off = !st.can_edit;
    // 운영자 크레딧이 떨어진 API(provided_keys.json 의 no_credit) — 심사·체험 때 헷갈리지 않게 먼저 알린다
    const dry = b.no_credit?.length ? html`<div class="notice warn small" style="margin-top:10px"><span class="flag fail">크레딧 없음</span>
      지금 제공 키로는 <b>${keyNames(b.usable) || "없음"}</b> 만 쓸 수 있습니다. <b>${keyNames(b.no_credit)}</b> 은(는) 운영자의 선불 크레딧이 떨어져 제공 키로 부르지 않습니다(내 API 키를 넣으면 씀).</div>` : "";
    if (b.expired) return html`<div class="notice warn small" style="margin-bottom:16px">운영자 제공 키는 ${b.until}까지였습니다. 아래에 내 API 키를 넣어 쓰세요.</div>`;
    if (b.unlocked) {
      const own = (b.offered || []).filter((n) => !b.names.includes(n)).map((n) => KEY_NAME[n] || n);
      return html`<div class="notice small" style="margin-bottom:16px"><div class="row">
      <span class="flag ok">제공 키 사용 중</span><span>${keyNames(b.names.filter((n) => !(b.no_credit || []).includes(n))) || "없음"} 은(는) 운영자의 키로 씁니다 · ${b.until}까지${b.days_left != null ? `(${b.days_left}일 남음)` : ""}</span>
      <span class="spacer"></span><button class="btn ghost sm" id="prov-off" ${off ? "disabled" : ""}>제공 키 끄기</button></div>
      ${own.length ? html`<div class="tiny muted" style="margin-top:6px">${own.join(" · ")} 은(는) 이 PC 에 넣어 둔 내 키를 씁니다. 제공 키로 쓰려면 아래 그 API 의 [지우기]로 내 키를 지우세요.</div>` : ""}${dry}</div>`;
    }
    return html`<div class="card" style="margin-bottom:16px"><h3>운영자 제공 키로 쓰기</h3>
      <p class="small muted" style="margin:6px 0 10px">API 키가 없어도 <b>제공 키 코드</b>(받은 폴더 맨 위 <code>제공키_코드.txt</code>)를 넣으면 ${keyNames(b.usable) || "상용 API"} 를 바로 씁니다(${b.until}까지).
        사용료는 운영자의 선불 크레딧에서 나가니 체험·시연 위주로 써 주세요. 내 키를 넣은 API 는 늘 내 키를 씁니다. 보내는 글의 개인정보는 가명으로 바꿉니다.</p>
      <div class="row"><input class="input" id="prov-code" type="password" autocomplete="off" placeholder="XXXXX-XXXXX-XXXXX-XXXXX" style="flex:1;min-width:200px" ${off ? "disabled" : ""}>
        <button class="btn sm primary" id="prov-on" ${off ? "disabled" : ""}>코드 넣기</button></div>
      ${b.error ? html`<div class="tiny" style="color:var(--warn);margin-top:6px">${b.error}</div>` : ""}${dry}</div>`;
  }

  async function loadDiag() {
    try { diag = await api.get("/settings/diagnosis"); } catch { return; }
    const box = $("#diag");
    if (!stopped && box) { mount(box, diagCard()); bindDiag(); }
  }

  function bindDiag() {
    const run = async (key, fn, done) => {
      ocrBusy = key;
      loadDiagView();
      try { await fn(); toast(done); } catch (err) { toast(err.message, true); }
      ocrBusy = "";
      await loadDiag();
    };
    $$("[data-ocr]").forEach((b) => { b.onclick = () => run("set", () => api.put("/settings/ocr", { engine: b.dataset.ocr }), `OCR: ${b.textContent.trim()}`); });
    $$("[data-ocr-get]").forEach((b) => { b.onclick = () => run(b.dataset.ocrGet, () => api.post(`/settings/ocr/${b.dataset.ocrGet}/download`), "OCR 모델을 받았습니다."); });
    $$("[data-ocr-del]").forEach((b) => { b.onclick = () => run("del", () => api.del(`/settings/ocr/${b.dataset.ocrDel}/files`), "OCR 모델을 지웠습니다."); });
  }

  function loadDiagView() {
    const box = $("#diag");
    if (box) { mount(box, diagCard()); bindDiag(); }
  }

  // 기능별 AI: 느리거나 품질이 모자란 기능만 다른 AI 로(비우면 지금 쓰는 AI)
  // 지금 쓰는 AI(또는 그 경량 짝)가 아닌 AI 로 도는 기능
  function otherTasks() {
    const cur = st.profiles.find((p) => p.active && p.kind !== "none");
    return st.tasks.filter((t) => t.profile !== st.active && t.profile !== cur?.light);
  }

  function tasksCard() {
    const usable = st.profiles.filter((p) => p.kind !== "none" && p.available);
    const hint = { draft: "자료를 많이 읽고 길게 씀 — CPU 에서 가장 느림(GPU LLM 서버·외부 API 권장)", review: "항목마다 출처와 대조 — 항목이 많으면 느림",
      qa: "짧은 답 — 이 PC 바로 실행 모델로도 쓸 만함", manual: "초안 항목을 묶어 정리 — 출력이 길어 CPU 에서 느림",
      summary: "문서 하나를 근거 번호와 함께 요약", classify: "규칙이 애매한 문서만 공식문서·개인메모 등으로 판정",
      facts: "상용 API 로 초안을 쓸 때 경량 모델이 자료를 넓게 읽어 사실만 뽑음(비용 절감·더 넓게 읽기)" };
    const src = { screen: "화면에서 고름", config: "설정 파일(llm.tasks)", active: "지금 쓰는 AI 따름", light: "지금 쓰는 AI 의 경량 모델" };
    const cur = st.profiles.find((p) => p.active && p.kind !== "none");
    const other = otherTasks();
    return html`<div class="card" style="margin-top:20px">
      <div class="card-head"><h2>기능별 AI</h2><span class="spacer"></span>
        ${other.length ? html`<button class="btn sm" id="tasks-follow" ${st.can_edit ? "" : "disabled"}>모두 지금 쓰는 AI 따르기</button>` : ""}
        <a class="small" href="/" id="lab-link">기능 시험실에서 재어 보기 →</a></div>
      <p class="small muted" style="margin:0 0 6px">비워 두면 위에서 고른 AI(${cur ? html`<b>${cur.name} · ${cur.place}</b>` : "AI 없이"})를 씁니다. 연결 방식에서 다른 AI 를 고르면 여기도 모두 그 AI 로 맞춰집니다. 쓸 수 없는 AI 는 고를 수 없고, 고른 AI 를 쓸 수 없게 되면 그 기능은 '제한'으로 표시됩니다.
        ${other.length ? html`<b>지금 ${other.length}개 기능(${other.map((t) => t.label).join(" · ")})은 다른 AI 를 씁니다</b> — 도우미와 각 화면의 '쓸 AI' 에도 그 AI 가 보입니다.` : ""}</p>
      <div class="row tiny muted" style="margin:0 0 10px">도는 곳: ${Object.entries(PLACES).map(([k, v]) => html`<span class="ai-place ${k}">${v.tag}</span>`)}
        <span>외부 API 는 개인정보를 가명으로 바꿔 보내고 사용료가 들며, 이 PC 는 자료가 밖으로 나가지 않습니다.</span></div>
      <div class="task-grid">${st.tasks.map((t) => {
        const f = st.capabilities.features[t.key];
        // 초안과 같은 외부 API 를 고르면 사실표로 줄일 까닭이 없어 앱이 이 단계를 건너뛴다(handover/factsheet.py) — 고른 것이 그대로 쓰인다고 오해하지 않게
        const draft = st.tasks.find((x) => x.key === "draft");
        const skipped = t.key === "facts" && draft?.profile === t.profile && st.profiles.find((p) => p.key === t.profile)?.kind === "api";
        // 많이 읽고 짧게 쓰는 일(요약 · 분류 · 사실표)에 상위 모델을 직접 고르면 같은 회사의 경량 모델을 권한다(비우면 자동으로 씀)
        const chosen = st.profiles.find((p) => p.key === t.profile);
        const light = ["summary", "classify", "facts"].includes(t.key) && t.source === "screen" && chosen?.kind === "api" && chosen.light
          ? st.profiles.find((p) => p.key === chosen.light) : null;
        return html`<div class="task-row">
        <div><b>${t.label}</b> ${f ? html`<span class="flag ${f.available ? "muted" : "fail"}">${f.available ? "사용 가능" : "제한"}</span>` : ""}<div class="tiny muted">${hint[t.key] || ""}</div>
          ${skipped ? html`<div class="tiny" style="color:var(--warn)">초안과 같은 AI 라 이 단계는 건너뜁니다. 초안 AI 가 원문을 바로 읽어 씁니다.</div>` : ""}
          ${light && !skipped ? html`<div class="tiny" style="color:var(--warn)">많이 읽고 짧게 쓰는 일이라 같은 회사의 경량 모델(${light.name})로도 충분하고 사용료가 훨씬 적습니다(목록에서 고름).</div>` : ""}</div>
        <select class="select input ai-select" data-task="${t.key}" data-place="${placeOf(chosen)}" aria-label="${t.label}에 쓸 AI" ${st.can_edit ? "" : "disabled"}>
          <option value="" ${t.source !== "screen" ? "selected" : ""}>${t.source === "light" ? "자동(경량 모델)" : "지금 쓰는 AI 따름"}${t.config ? ` (설정 파일: ${t.config})` : ""}</option>
          <option value="none" ${t.source === "screen" && t.profile === "none" ? "selected" : ""}>AI 없이(규칙 기반)</option>
          ${byPlace(usable).map(([k, list]) => html`<optgroup label="${PLACES[k].group}">${list.map((p) => html`
            <option value="${p.key}" ${t.source === "screen" && t.profile === p.key ? "selected" : ""}>${p.name} · ${p.place}</option>`)}</optgroup>`)}
        </select>
        <span class="tiny faint task-now">${placeChip(chosen)}<span>${src[t.source]} · 지금: ${chosen && chosen.kind !== "none" ? `${chosen.name} · ${chosen.place}` : "AI 없이"}</span></span>
      </div>`;
      })}</div>
    </div>`;
  }

  function useBtn(p) {
    if (p.active) return html`<span class="badge ok">지금 사용</span>`;
    return html`<button class="btn sm primary" data-use="${p.key}" ${st.can_edit && p.available ? "" : "disabled"} title="${p.available ? "" : p.reason}">이 AI 쓰기</button>`;
  }

  function avail(p) {
    return p.available ? html`<span class="flag muted">쓸 수 있음</span>` : html`<span class="flag fail" title="${p.reason}">쓸 수 없음</span>`;
  }

  function noneBody() {
    const active = kindOf(st.active) === "none";
    return html`<div class="card"><div class="row"><div style="flex:1;min-width:240px"><h3>AI 없이 쓰기</h3>
      <p class="small muted" style="margin-top:6px">모델이나 키가 없어도 모든 화면이 열립니다. AI 기능(${st.capabilities.blocked.join(" · ") || "없음"})은 '제한'으로 표시되고 버튼이 잠깁니다.</p></div>
      ${active ? html`<span class="badge ok">지금 사용</span>` : html`<button class="btn primary" data-use="none" ${st.can_edit ? "" : "disabled"}>AI 없이 쓰기</button>`}</div></div>`;
  }

  function keyField(p) {
    const k = st.keys.find((x) => x.name === p.key_env) || {};
    return html`<div class="field"><label for="key-${p.key}">API 키 <span class="muted">(${p.key_env})</span></label>
      <div class="row">
        <input class="input" id="key-${p.key}" type="password" autocomplete="off" placeholder="${k.set ? k.masked : `${k.prefix || ""}… 붙여 넣기`}" style="flex:1;min-width:150px" ${st.can_edit ? "" : "disabled"}>
        <button class="btn sm" data-savekey="${p.key_env}" data-input="key-${p.key}" ${st.can_edit ? "" : "disabled"}>저장</button>
        ${k.set ? html`<button class="btn ghost sm" data-delkey="${p.key_env}" ${st.can_edit ? "" : "disabled"}>지우기</button>` : ""}
      </div>
      <div class="tiny muted">${k.set ? html`<span class="flag muted">키 있음 ${k.masked}</span>${st.provided?.unlocked ? html` <span class="faint">· 내 키를 씀</span>` : ""}`
        : (st.provided?.no_credit || []).includes(p.key_env) ? html`<span class="flag fail">제공 키 크레딧 없음</span> <span class="faint">· 내 키를 넣어야 씀</span>`
        : p.provided ? html`<span class="flag ok">제공 키 사용 중</span> <span class="faint">· 내 키를 넣으면 내 키를 씀</span>` : html`<span class="flag warn">키 없음</span>`}
        ${k.url ? html` · <a href="${k.url}" target="_blank" rel="noopener noreferrer">키 발급 ↗</a>` : ""}</div></div>`;
  }

  // 제공 키로 쓸 수 있는가 — 내 키를 넣은 API 는 표시하지 않는다
  function provTag(p) {
    const b = st.provided;
    if (!b?.available || b.expired || st.keys.find((x) => x.name === p.key_env)?.set) return "";
    if ((b.no_credit || []).includes(p.key_env)) return html`<span class="flag fail" title="운영자 크레딧이 떨어져 제공 키로는 쓸 수 없습니다">제공 키 ✕ 크레딧 없음</span>`;
    if ((b.usable || []).includes(p.key_env)) return html`<span class="flag ok" title="제공 키 코드로 바로 씁니다">제공 키 ✓</span>`;
    return "";
  }

  function apiBody() {
    const apis = st.profiles.filter((p) => p.kind === "api" && p.role !== "light");
    return html`
      ${providedBox()}
      <div class="notice small" style="margin-bottom:16px">API 키는 이 PC 의 <code>${st.env_path}</code> 에만 저장되고(저장소·DB 에 남지 않음), 화면에는 끝 4자리만 보입니다.
        ${st.calls_per_hour ? `외부 API 는 시간당 ${st.calls_per_hour}회까지 부릅니다.` : ""} 보내는 글의 개인정보는 [인물1] 같은 가명으로 바꾸고 답에서 되돌립니다.</div>
      <div class="provider-grid">${apis.map((p) => html`<div class="card provider ${p.active ? "active" : ""}">
          <div class="ph"><span class="mark-ico">${MARK[p.key] || p.label.slice(0, 1)}</span><div style="min-width:0;flex:1"><h3>${p.label} ${provTag(p)}</h3><div class="tiny muted"><code>${p.model}</code></div></div>${useBtn(p)}</div>
          <div class="small muted">${p.info.summary}</div>
          ${keyField(p)}
          <div class="row">${avail(p)}<span class="spacer"></span><button class="btn ghost sm" data-test="${p.key}" ${p.available ? "" : "disabled"}>연결 시험</button></div>
        </div>`)}</div>
      <p class="tiny faint" style="margin-top:12px">모델 이름은 <code>.env</code> 의 <code>ANTHROPIC_MODEL</code> · <code>OPENAI_MODEL</code> · <code>GEMINI_MODEL</code> 로 바꿉니다.</p>`;
  }

  // LLM 서버: 모델이 도는 곳(이 PC 바로 실행 · 이 PC 서버 · 다른 PC 서버)을 고르면 그 아래에 모델이 나온다
  function llmServerBody() {
    const using = whereOf(st.active);
    return html`
      <div class="where-grid" role="radiogroup" aria-label="모델을 돌리는 곳">${WHERE.map(([k, title, desc]) => html`
        <button type="button" class="mode-card ${sub === k ? "on" : ""}" data-sub="${k}" role="radio" aria-checked="${sub === k}">
          <b>${title}</b><span class="small muted">${desc}</span>
          ${using === k ? html`<span class="badge ok" style="width:fit-content">지금 사용</span>` : ""}</button>`)}</div>
      <div style="margin-top:16px">${sub === "builtin" ? localBody() : serverBody()}</div>`;
  }

  // 이 PC 의 LLM 서버 켜기·끄기 — 앱이 Ollama 와 llm-server 를 창 없이 띄운다(app/llm/server_proc.py)
  function powerBox() {
    if (!proc) return html`<div class="notice small" id="power-box">이 PC 의 LLM 서버 상태를 확인하는 중…</div>`;
    const off = !st.can_edit;
    if (proc.running) return html`<div class="notice small row" id="power-box"><span class="flag ok">서버 켜짐 · 포트 ${proc.port}</span>
      <a href="http://127.0.0.1:${proc.port}" target="_blank" rel="noopener noreferrer">서버 상태 화면(모델 받기) ↗</a><span class="spacer"></span>
      <button class="btn ghost sm" id="srv-stop" ${off ? "disabled" : ""}>서버 끄기</button></div>`;
    if (proc.starting) return html`<div class="notice small" id="power-box"><span class="flag ready">서버 켜는 중… ${proc.elapsed || 0}초</span>
      <span class="tiny muted">처음에는 필요한 패키지를 받느라 1~2분 걸립니다.</span>${proc.log ? html`<pre class="tiny faint" style="white-space:pre-wrap;margin:6px 0 0">${proc.log}</pre>` : ""}</div>`;
    return html`<div class="notice ${proc.error || !proc.ollama ? "warn" : ""} small" id="power-box">
      <div class="row"><span class="flag muted">서버 꺼짐</span>
        ${proc.ollama ? html`<span class="tiny muted">Ollama ${proc.ollama_running ? "켜짐" : "있음(같이 켭니다)"}</span>`
          : html`<span class="tiny">Ollama 가 없습니다 — <a href="${proc.download}" target="_blank" rel="noopener noreferrer">내려받아 설치 ↗</a> 한 뒤 누르세요.</span>`}
        <span class="spacer"></span><button class="btn sm primary" id="srv-start" ${off || !proc.ollama ? "disabled" : ""}>서버 켜기</button></div>
      ${proc.error ? html`<div class="small" style="margin-top:6px">${proc.error}</div>` : ""}
      ${proc.log ? html`<pre class="tiny faint" style="white-space:pre-wrap;margin:6px 0 0">${proc.log}</pre>` : ""}</div>`;
  }

  // 켜는 중이면 2초마다 다시 본다. 켜지면 서버 모델 목록과 AI 상태를 새로 읽는다
  async function loadProc() {
    const was = proc?.running;
    try { proc = await api.get("/settings/ai/server/process"); } catch { return; }
    if (stopped) return;
    if (proc.running && !was && mode === "server" && sub === "here") { remote = null; await loadRemote(); await reload(); return; }
    const box = $("#power-wrap");
    if (box) { mount(box, powerBox()); bindPower(); }
    if (proc.starting) setTimeout(loadProc, 2000);
  }

  function bindPower() {
    const run = async (action) => {
      try {
        proc = await api.post(`/settings/ai/server/${action}`);
        toast(action === "start" ? "LLM 서버를 켜는 중입니다." : "LLM 서버를 껐습니다.");
      } catch (err) { toast(err.message, true); }
      if (action === "stop") { remote = null; await reload(); } else loadProc();
    };
    if ($("#srv-start")) $("#srv-start").onclick = () => run("start");
    if ($("#srv-stop")) $("#srv-stop").onclick = () => run("stop");
  }

  function serverBody() {
    const p = st.profiles.find((x) => x.key === st.server_profile);
    const others = st.profiles.filter((x) => x.kind === "server" && x.key !== st.server_profile);
    if (!p) return html`<div class="card muted">config.yaml 에 LLM 서버 프로필(mypc)이 없습니다.</div>`;
    const here = sub === "here";
    const saved = here === p.same_pc;   // 저장된 서버 주소가 지금 고른 곳(이 PC · 다른 PC)과 같은가
    const models = saved ? remote?.models || [] : [];
    const statusUrl = p.base_url.replace(/\/v1\/?$/, "");
    const privacy = p.external
      ? html`<span class="flag warn">개인정보 가명처리해 보냄</span><span class="tiny muted">다른 PC 로 보내므로 외부 API 처럼 이름·전화 등을 [인물1] 같은 가명으로 바꿔 보내고 답에서 되돌립니다.</span>`
      : !here && p.same_pc && p.external_mode === "auto"
        ? html`<span class="flag muted">저장 전</span><span class="tiny muted">다른 PC 의 주소를 저장하면 외부 API 처럼 개인정보를 가명처리해 보냅니다.</span>`
        : html`<span class="flag muted">원문 그대로</span><span class="tiny muted">${p.same_pc ? "이 PC 안에서만 오가므로 자료가 밖으로 나가지 않습니다." : "가명처리하지 않도록 정한 서버입니다(BATON_LLM_EXTERNAL=false)."}</span>`;
    return html`
      <div class="card provider ${p.active ? "active" : ""}">
        <div class="ph"><span class="mark-ico">${icon("server")}</span><div style="flex:1;min-width:0"><h3>${here ? "이 PC 의 LLM 서버" : "다른 PC 의 LLM 서버"}</h3>
          <div class="tiny muted">앱의 [서버 켜기] 또는 <code>llm-server\\run.bat</code> 으로 켠 서버가 Ollama 위에서 OpenAI 호환 API(/v1)를 제공합니다.${saved ? html` 지금 모델: <code>${p.model}</code>` : ""}</div></div>
          ${saved ? useBtn(p) : ""}</div>
        ${saved ? "" : html`<div class="notice small">${here
          ? html`저장된 서버 주소가 다른 PC(<code>${p.base_url}</code>)입니다. <button class="btn sm primary" id="srv-here" ${st.can_edit ? "" : "disabled"}>이 PC 의 서버로 바꾸기</button>`
          : "아래에 서버 PC 의 주소를 넣고 [저장]하세요. 저장하면 이 PC 의 서버 대신 그 서버를 씁니다."}</div>`}
        ${here ? html`<div id="power-wrap">${powerBox()}</div>` : ""}
        <div class="small muted">${here
          ? html`[서버 켜기]를 누르면 앱이 Ollama 와 LLM 서버를 뒤에서 켭니다(<code>llm-server\\run.bat</code> 을 더블클릭해도 같습니다). 주소는 <code>${SAME_PC_URL}</code>, API 키 없이 연결됩니다.`
          : html`서버 PC 에서 <code>llm-server\\run.bat lan</code> 으로 켜면 창에 주소(<code>http://내부IP:8100/v1</code>)와 API 키를 알려 줍니다. 같은 망 밖이면 터널 주소(<code>https://…/v1</code>)를 넣습니다.`}</div>
        <div class="grid-2" style="gap:14px">
          <div class="field"><label for="srv-url">서버 주소</label>
            <div class="row"><input class="input" id="srv-url" value="${here || !p.same_pc ? p.base_url : ""}" placeholder="http://192.168.0.10:8100/v1" style="flex:1;min-width:180px" ${st.can_edit && !here ? "" : "disabled"}>
              <button class="btn sm" id="srv-save" ${st.can_edit && !here ? "" : "disabled"}>저장</button></div></div>
          ${keyField(p)}
        </div>
        <div class="row">${privacy}</div>
        ${saved ? html`<div class="row">${avail(p)}<span class="tiny muted">${p.reason}</span><span class="spacer"></span>
          <button class="btn sm" id="srv-models">서버 모델 불러오기</button><button class="btn ghost sm" data-test="${p.key}" ${p.available ? "" : "disabled"}>연결 시험</button></div>
        ${remote?.error ? html`<div class="notice fail small">${remote.error}</div>` : ""}` : ""}
        ${models.length ? html`<div><div class="small" style="font-weight:600;margin-bottom:8px">서버가 제공하는 모델 — 눌러서 고르기
          <span class="tiny muted">(서버 PC 에 받아 두었고 그 PC 사양으로 돌 수 있는 모델만 보입니다. 다른 모델은 <a href="${statusUrl}" target="_blank" rel="noopener noreferrer">서버 상태 화면 ↗</a>에서 [받기])</span></div>
          <div class="server-models">${models.map((m) => html`<div class="server-model ${m.id === p.model ? "on" : ""}" data-model="${m.id}" role="radio" aria-checked="${m.id === p.model}" tabindex="0">
            <input type="radio" ${m.id === p.model ? "checked" : ""} tabindex="-1" aria-hidden="true">
            <div style="min-width:0"><div class="nm">${m.label || m.id} ${m.gov ? html`<span class="badge dark">공통기반</span>` : ""} ${m.default ? html`<span class="badge outline">서버 기본</span>` : ""}</div>
              <div class="tiny muted"><code>${m.id}</code>${m.size_gb ? ` · ${m.size_gb}GB` : ""}${m.ctx ? ` · 문맥 ${Math.round(m.ctx / 1024)}K` : ""}${m.note ? ` · ${m.note}` : ""}</div></div>
            <span class="row">${m.fit ? html`<span class="flag ${FIT[m.fit]?.[0] || "muted"}">${FIT[m.fit]?.[1] || m.fit}</span>` : ""}${m.loaded ? html`<span class="badge info">불러옴</span>` : ""}</span>
          </div>`)}</div></div>` : saved ? html`<div class="small muted">지금 모델: <code>${p.model}</code> — [서버 모델 불러오기]로 서버에 있는 모델을 보고 고르세요.</div>` : ""}
      </div>
      ${others.length && here ? html`<details class="card" style="margin-top:16px"><summary class="small" style="cursor:pointer"><b>고급: Ollama · vLLM 을 직접 연결</b> — 서버 앞단 없이</summary>
        ${others.map((x) => html`<div class="row small" style="margin-top:10px"><b>${x.label}</b><code>${x.model}</code>${avail(x)}<span class="tiny muted">${x.reason}</span><span class="spacer"></span>
          <button class="btn ghost sm" data-test="${x.key}">연결 시험</button>${useBtn(x)}</div>`)}
        <div class="tiny muted" style="margin-top:8px">주소·모델은 <code>.env</code> 의 <code>LOCAL_LLM_BASE_URL</code> · <code>LOCAL_LLM_MODEL</code> 로 바꿉니다. Ollama 기본 문맥(4K)에 맞춰 근거를 줄여 보냅니다.</div></details>` : ""}`;
  }

  function localBody() {
    const locals = st.profiles.filter((p) => p.kind === "local");
    return html`
      <div class="notice small" style="margin-bottom:16px">
        ${st.runtime.gpu ? html`<b>GPU(CUDA)로 실행 중</b> — CPU 보다 약 7배 빠르고 더 긴 자료(문맥)를 읽습니다.`
          : html`지금은 <b>CPU</b> 로 실행합니다. NVIDIA GPU 가 있는 PC 는 <code>run.bat</code> 이 GPU 판 런타임으로 켭니다(<code>run.bat cpu</code> 로 켰다면 그냥 <code>run.bat</code> 으로). 더 큰 모델은 [이 PC · LLM 서버]나 [다른 PC · LLM 서버]를 쓰세요.`}
        모델 파일 위치: <code>data/models/llm/</code></div>
      <div class="model-grid">${locals.map((p) => {
        const m = p.measure || {};
        const speed = st.runtime.gpu && m.rate_gpu ? `GPU 초당 ${m.rate_gpu}토큰` : m.rate ? `CPU 초당 ${m.rate}토큰` : p.info.speed || "-";
        return html`<div class="card model-card ${p.active ? "active" : ""}">
          <div class="row"><h3>${p.label}</h3>${p.info.korean ? html`<span class="badge ready">한국어</span>` : ""}<span class="spacer"></span>${useBtn(p)}</div>
          <div class="summary">${p.info.summary}</div>
          <dl class="model-stats">
            <div><dt>모델 파일</dt><dd>${p.downloaded ? `${mb(p.downloaded_mb)} 받아 둠` : `${mb(p.info.download_mb || 0)} 내려받기`}</dd></div>
            <div><dt>권장 메모리</dt><dd>${p.info.min_ram_gb || 8}GB 이상 ${p.fits ? "" : html`<span class="flag warn">이 PC 부족</span>`}</dd></div>
            <div><dt>속도</dt><dd>${speed}</dd></div>
            <div><dt>읽는 길이</dt><dd>${fmtNum(p.context)}토큰</dd></div>
            <div><dt>라이선스</dt><dd>${p.info.license || "-"}</dd></div>
            <div><dt>상태</dt><dd>${p.status.message}</dd></div>
          </dl>
          ${p.status.state === "downloading" ? progressBar(p.status.progress) : ""}
          <div class="row">${p.downloaded ? "" : html`<button class="btn sm" data-download="${p.key}" ${st.can_edit ? "" : "disabled"}>미리 내려받기</button>`}
            <button class="btn ghost sm" data-test="${p.key}" ${p.available ? "" : "disabled"}>연결 시험</button>
            ${p.info.url ? html`<a class="small" href="${p.info.url}" target="_blank" rel="noopener noreferrer">모델 설명 ↗</a>` : ""}</div>
        </div>`;
      })}</div>`;
  }

  function testCard() {
    if (!test) return "";
    if (test.busy) return html`<div class="card" style="margin-top:20px" id="test-card"><div class="muted small">${test.label} 에 묻는 중… (처음에는 모델을 불러오느라 시간이 걸립니다)</div></div>`;
    return html`<div class="card" style="margin-top:20px" id="test-card">
      <div class="card-head"><h2>연결 시험 — ${test.label}</h2></div>
      ${test.error ? html`<div class="notice fail">${test.error}</div>` : html`
        <div class="row small"><span class="flag muted">응답</span><span class="muted">${(test.elapsed_ms / 1000).toFixed(1)}초 · 입력 ${fmtNum(test.input_tokens)} / 출력 ${fmtNum(test.output_tokens)} 토큰
          ${test.extra?.tokens_per_s ? ` · 초당 ${test.extra.tokens_per_s}토큰` : ""}${test.extra?.device ? ` · ${test.extra.device === "cuda" ? "GPU" : "CPU"}` : ""} · <code>${test.model}</code></span>
          ${test.external ? html`<span class="badge ${test.pii_replaced ? "warn" : "outline"}">개인정보 ${test.pii_replaced}건 가명처리해 보냄</span>` : ""}</div>
        <pre class="md" style="background:var(--pearl);padding:14px;border-radius:var(--r-md);margin-top:10px">${test.text}</pre>`}
    </div>`;
  }

  // 연결 방식(지금 쓰는 AI)을 바꾸면 기능별 AI 도 모두 그 AI 를 따른다(서버가 함께 맞춤) — 기능마다 달리 쓰려면 바꾼 뒤 아래에서 고른다
  async function choose(key) {
    try {
      const r = await api.put("/settings/ai/active", { key });
      await reload();
      const name = st.profiles.find((p) => p.active && p.kind !== "none")?.label || "AI 없이(규칙 기반)";
      toast(`이제 '${name}'을(를) 씁니다.${r.tasks_changed?.length ? ` 기능별 AI(${r.tasks_changed.join(" · ")})도 함께 맞췄습니다.` : ""}`);
    } catch (err) { toast(err.message, true); }
  }

  async function loadRemote() {
    try {
      remote = await api.get(`/settings/ai/remote-models?profile=${encodeURIComponent(st.server_profile)}`);
    } catch (err) {
      remote = { models: [], error: err.message };
    }
  }

  function bind() {
    $$("[data-mode]").forEach((b) => (b.onclick = async () => {
      mode = b.dataset.mode;
      if (mode === "server" && sub !== "builtin" && !remote) { draw(); await loadRemote(); }
      if (!stopped) draw();
    }));
    $$("[data-sub]").forEach((b) => (b.onclick = async () => {
      sub = b.dataset.sub;
      draw();
      if (sub === "remote") $("#srv-url")?.focus();
      if (sub !== "builtin" && !remote) { await loadRemote(); if (!stopped) draw(); }
    }));
    $$("[data-use]").forEach((b) => (b.onclick = () => {
      const p = st.profiles.find((x) => x.key === b.dataset.use);
      if (p && p.kind === "local" && !p.downloaded && !confirm(`처음 쓸 때 모델 파일 ${mb(p.info.download_mb || 0)}를 Hugging Face 에서 내려받습니다. 계속할까요?`)) return;
      choose(b.dataset.use);
    }));
    $$("[data-savekey]").forEach((b) => (b.onclick = async () => {
      const v = $(`#${b.dataset.input}`).value.trim();
      if (!v) return toast("API 키를 붙여 넣으세요.", true);
      try { await api.put("/settings/ai/key", { name: b.dataset.savekey, value: v }); toast("저장했습니다. [연결 시험]으로 확인하세요."); remote = null; await reload(); } catch (err) { toast(err.message, true); }
    }));
    $$("[data-delkey]").forEach((b) => (b.onclick = async () => {
      if (!confirm("이 API 키를 .env 에서 지울까요?")) return;
      try { await api.put("/settings/ai/key", { name: b.dataset.delkey, value: "" }); toast("지웠습니다."); await reload(); } catch (err) { toast(err.message, true); }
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
      $("#test-card")?.scrollIntoView({ block: "nearest" });
      try {
        test = { ...(await api.post("/llm/test", { profile: p.key, max_tokens: 300 })), label: p.label };
      } catch (err) { test = { error: err.message, label: p.label }; }
      if (!stopped) { draw(); $("#test-card")?.scrollIntoView({ block: "nearest" }); }
    }));
    if ($("#tasks-follow")) $("#tasks-follow").onclick = async () => {
      try {
        const r = await api.put("/settings/ai/tasks/follow");
        await reload();
        toast(r.tasks_changed?.length ? `기능별 AI(${r.tasks_changed.join(" · ")})를 지금 쓰는 AI 에 맞췄습니다.` : "이미 모두 지금 쓰는 AI 를 따릅니다.");
      } catch (err) { toast(err.message, true); }
    };
    $$("[data-task]").forEach((sel) => (sel.onchange = async () => {
      try {
        await api.put("/settings/ai/task", { task: sel.dataset.task, key: sel.value || null });
        toast("기능별 AI 를 바꿨습니다.");
        await reload();
      } catch (err) { toast(err.message, true); }
    }));
    if ($("#srv-here")) $("#srv-here").onclick = async () => {
      try {
        await api.put("/settings/ai/server", { base_url: SAME_PC_URL });
        toast("이 PC 에서 켠 LLM 서버로 연결합니다.");
        await loadRemote();
        await reload();
      } catch (err) { toast(err.message, true); }
    };
    if ($("#srv-save")) $("#srv-save").onclick = async () => {
      const url = $("#srv-url").value.trim();
      if (!url) return toast("서버 PC 의 주소를 넣으세요(예: http://192.168.0.10:8100/v1).", true);
      try {
        await api.put("/settings/ai/server", { base_url: url });
        toast("서버 주소를 저장했습니다.");
        await loadRemote();
        await reload();
      } catch (err) { toast(err.message, true); }
    };
    if ($("#srv-models")) $("#srv-models").onclick = async () => { await loadRemote(); await reload(); };
    $$("[data-model]").forEach((row) => {
      const pick = async () => {
        if (!st.can_edit) return toast("이 서버에서는 바꿀 수 없습니다.", true);
        try {
          await api.put("/settings/ai/server", { model: row.dataset.model });
          toast(`LLM 서버 모델: ${row.dataset.model}`);
          await reload();
        } catch (err) { toast(err.message, true); }
      };
      row.onclick = pick;
      row.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    });
    bindPower();
    if ($("#prov-on")) $("#prov-on").onclick = async () => {
      try {
        st = await api.put("/settings/ai/provided", { code: $("#prov-code").value });
        toast("제공 키를 켰습니다.");
        await reload();
      } catch (err) { toast(err.message, true); }
    };
    if ($("#prov-off")) $("#prov-off").onclick = async () => {
      if (!confirm("제공 키를 끌까요? 내 키를 넣지 않은 API 는 쓸 수 없게 됩니다.")) return;
      try { st = await api.put("/settings/ai/provided", { code: "" }); toast("제공 키를 껐습니다."); await reload(); }
      catch (err) { toast(err.message, true); }
    };
    const lab = $("#lab-link");
    if (lab) lab.onclick = async (e) => {
      e.preventDefault();
      try {
        const list = await api.get("/projects");
        const p = list.find((x) => x.is_demo) || list[0];
        go(p ? `/p/${p.id}/lab` : "/");
      } catch { go("/"); }
    };
  }

  if (mode === "server" && sub !== "builtin") await loadRemote();
  draw();
  loadDiag();
  loadProc();
  return () => { stopped = true; };
}
