// Baton LLM 서버 상태 화면: 사양 · 모델(이 PC 적합성) · 연결 정보 · 요청 기록 · 시험. Baton-less 와 같은 화면 틀(사이드바 · 위쪽 바 · 카드)
const $ = (s, r = document) => r.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const KEY = "baton-llm-key";

function key() {
  try { return sessionStorage.getItem(KEY) || ""; } catch { return ""; }
}

async function call(method, path, body) {
  const headers = { "Content-Type": "application/json" };
  if (key()) headers.Authorization = `Bearer ${key()}`;
  const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) { askKey(); throw new Error(data.detail || "API 키가 필요합니다."); }
  if (!res.ok) throw new Error(data.detail || data.error?.message || `요청 실패(${res.status})`);
  return data;
}

let toastTimer;
function toast(msg, error = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.className = `toast show${error ? " error" : ""}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = "toast"), error ? 5000 : 2600);
}

function askKey() {
  if ($("#keyform")) return;
  const box = document.createElement("form");
  box.id = "keyform";
  box.className = "keyform";
  box.innerHTML = `<p>이 PC 밖에서 열었습니다. 서버의 API 키를 넣어야 상태를 볼 수 있습니다.</p>
    <input class="input grow" type="password" id="k-in" placeholder="API 키(bl-…)" aria-label="API 키" autocomplete="off"><button class="btn primary">열기</button>`;
  $("#keybox").appendChild(box);
  box.onsubmit = (e) => {
    e.preventDefault();
    try { sessionStorage.setItem(KEY, $("#k-in").value.trim()); } catch { /* 저장 못 해도 이번 요청만 */ }
    box.remove();
    load();
  };
}

const gb = (v) => (v || v === 0 ? `${Number(v).toFixed(v >= 10 ? 0 : 1)}GB` : "-");
const FIT_TEXT = { gpu: "GPU 전부", partial: "일부 CPU(느림)", no: "메모리 부족", unknown: "알 수 없음" };
// 모델 버튼 설명(마우스를 올리거나 키보드로 고르면 보임)
const TIPS = {
  pull: "모델 파일을 인터넷에서 이 PC 로 내려받습니다. 한 번 받으면 다시 받지 않고, 인터넷 없이도 씁니다.",
  load: "모델을 GPU·메모리에 미리 올려 첫 응답을 빠르게 합니다. 하지 않아도 첫 요청 때 저절로 올라갑니다(그때만 몇~수십 초 더 걸림).",
  unload: "GPU·메모리에서 모델을 비워 다른 모델·프로그램이 쓰게 합니다. 받은 파일은 그대로 남고, 다음 요청 때 다시 올라갑니다.",
  default: "모델을 정하지 않고 보낸 요청(Baton-less 의 기본 설정 등)이 이 모델을 씁니다. 서버 모델 목록에서도 맨 앞에 보입니다.",
};
const actBtn = (name, cls, label, m, extra = "") =>
  `<button class="btn ${cls}" data-act="${name}" data-m="${esc(m.id)}" data-tip="${esc(TIPS[name])}" aria-description="${esc(TIPS[name])}" ${extra}>${label}</button>`;
let state = null;
let modelsHtml = "";
let filter = "fit";
let timer = null;

function renderHw(hw) {
  const g = hw.gpus[0];
  const vramUsed = g ? g.used_gb : 0;
  const ramUsed = hw.ram_total_gb - hw.ram_free_gb;
  $("#hw").innerHTML = `
    <div class="stat"><div class="k">GPU</div><div class="v">${g ? esc(gb(g.total_gb)) : "없음"}<small>${g ? esc(g.name.replace("NVIDIA GeForce ", "")) : "CPU 로 실행"}</small></div>
      <div class="bar" title="사용 ${gb(vramUsed)}"><i style="width:${g ? Math.min(100, (vramUsed / g.total_gb) * 100) : 0}%"></i></div>
      <div class="d">${g ? `사용 ${esc(gb(vramUsed))}` : "GPU 가 없으면 모델이 CPU 에서 느리게 돕니다"}</div></div>
    <div class="stat"><div class="k">RAM</div><div class="v">${esc(gb(hw.ram_total_gb))}<small>여유 ${esc(gb(hw.ram_free_gb))}</small></div>
      <div class="bar ram"><i style="width:${Math.min(100, (ramUsed / hw.ram_total_gb) * 100)}%"></i></div><div class="d">사용 ${esc(gb(ramUsed))}</div></div>
    <div class="stat"><div class="k">불러온 모델</div><div class="v">${state.health.loaded}<small>설치 ${state.health.installed}</small></div>
      <div class="d">처리 중 ${state.health.busy} · 대기 ${state.health.waiting}</div></div>`;
}

function modelCard(m) {
  const fit = m.measured_fit || m.fit;
  const pull = m.pull;
  const pulling = pull && pull.state === "running";
  const pct = pull && pull.total ? Math.round((pull.completed / pull.total) * 100) : 0;
  const acts = [];
  if (!m.installed && m.allowed) acts.push(actBtn("pull", "primary", pulling ? `받는 중 ${pct}%` : `받기 ${gb(m.size_gb)}`, m, pulling ? "disabled" : ""));
  if (m.installed && !m.loaded && m.allowed) acts.push(actBtn("load", "primary", "불러오기", m));
  if (m.loaded) acts.push(actBtn("unload", "", "내리기", m));
  if (m.installed && m.allowed && state.default_model !== m.id) acts.push(actBtn("default", "quiet", "기본으로", m));
  return `<article class="model ${m.allowed ? "" : "off"} ${m.loaded ? "loaded" : ""}">
    <div class="top"><span class="fam">${esc(m.family || "직접 받은 모델")}</span>${m.gov ? '<span class="badge gov">공통기반</span>' : ""}
      ${m.recommended ? '<span class="badge">권장</span>' : ""}${state.default_model === m.id ? '<span class="badge info">기본 모델</span>' : ""}</div>
    <h3>${esc(m.label || m.id)}</h3>
    <div class="id">${esc(m.id)}</div>
    <div><span class="flag ${esc(fit)}" title="${esc(m.fit_reason)}">${esc(FIT_TEXT[fit] || fit)}</span>
      ${m.loaded ? `<span class="tiny muted"> · GPU ${gb(m.loaded_vram_gb)} / ${gb(m.loaded_gb)} 사용 중</span>` : ""}</div>
    <div class="facts"><div>크기<b>${esc(gb(m.installed_gb || m.size_gb))}</b></div><div>필요<b>${esc(gb(m.need_gb))}</b></div>
      <div>문맥<b>${m.ctx ? `${Math.round(m.ctx / 1024)}K` : "-"}</b></div></div>
    ${m.note ? `<p class="note">${esc(m.note)}</p>` : ""}
    ${!m.allowed ? `<p class="tiny err">${esc(m.blocked_reason)}</p>` : ""}
    ${pulling ? `<div class="prog"><i style="width:${pct}%"></i></div><div class="tiny muted">${esc(pull.status)}</div>` : ""}
    ${pull && pull.state === "error" ? `<p class="tiny err">${esc(pull.error)}</p>` : ""}
    <div class="tiny muted">${esc(m.license || "")}${m.quant ? ` · ${esc(m.quant)}` : ""}</div>
    <div class="actions">${acts.join("")}</div>
  </article>`;
}

function renderModels() {
  let rows = state.models;
  if (filter === "fit") rows = rows.filter((m) => m.allowed && m.fit !== "no");
  if (filter === "installed") rows = rows.filter((m) => m.installed);
  const order = { gpu: 0, partial: 1, unknown: 2, no: 3 };
  rows = [...rows].sort((a, b) => (b.installed - a.installed) || (order[a.fit] - order[b.fit]) || (b.gov - a.gov) || (b.recommended - a.recommended));
  const html = rows.length ? rows.map(modelCard).join("") : `<div class="empty">해당하는 모델이 없습니다.</div>`;
  if (html === modelsHtml) return; // 6초마다 다시 읽어도 바뀐 게 없으면 그대로 둔다(보던 설명·초점 유지)
  modelsHtml = html;
  $("#model-grid").innerHTML = html;
}

function renderConn() {
  const url = state.urls[state.urls.length - 1] || state.urls[0];
  const keyNote = state.config.keys ? `API 키 ${state.config.keys}개 설정됨` : "API 키 없음 — 이 PC 에서만 받습니다";
  $("#conn").innerHTML = `
    <div class="box"><div class="box-head"><h3>Baton-less .env</h3><button class="btn quiet right" data-copy="env">복사</button></div><pre id="env-text">BATON_LLM_URL=${esc(url)}
BATON_LLM_API_KEY=&lt;키&gt;
BATON_LLM_MODEL=${esc(state.default_model || "exaone3.5:7.8b")}
LLM_ACTIVE=mypc</pre></div>
    <div class="box"><div class="box-head"><h3>이 서버</h3></div><pre>${state.urls.map(esc).join("\n")}</pre>
      <p class="k">${esc(keyNote)} · 엔진 ${esc(state.config.engine)} (${esc(state.config.engine_url)})<br>
      동시 실행 ${state.config.max_concurrent} · 대기 한도 ${state.config.max_queue}${state.config.allow_partial ? " · 일부 CPU 모델 허용" : ""}<br>
      밖(인터넷)에서 쓰려면 <code>--host 0.0.0.0</code> 과 키를 정한 뒤 터널(예: <code>cloudflared tunnel --url http://localhost:${state.config.port}</code>)을 쓰세요.</p></div>`;
}

function renderReq() {
  const rows = state.requests;
  $("#nav-req").textContent = rows.length || "";
  if (!rows.length) { $("#req").innerHTML = `<div class="empty">아직 요청이 없습니다.</div>`; return; }
  const t = (s) => new Date(s * 1000).toLocaleTimeString("ko-KR", { hour12: false });
  $("#req").innerHTML = `<div class="table-wrap"><table><thead><tr><th>시각</th><th>보낸 곳</th><th>모델</th><th>상태</th>
    <th class="num">입력·출력 토큰</th><th class="num">초당 토큰</th><th class="num">시간</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${t(r.at)}</td><td>${esc(r.client)}</td><td>${esc(r.model)}</td><td><span class="flag ${esc(r.status)}">${esc({ ok: "완료", error: "실패", running: "처리 중", waiting: "대기" }[r.status] || r.status)}</span></td>
      <td class="num">${r.prompt_tokens ?? "-"} · ${r.completion_tokens ?? "-"}</td><td class="num">${r.tokens_per_s ?? "-"}</td><td class="num">${r.ms ? `${(r.ms / 1000).toFixed(1)}초` : "-"}</td></tr>`).join("")}
    </tbody></table></div>`;
}

function renderTest() {
  const sel = $("#t-model");
  const cur = sel.value;
  const opts = state.models.filter((m) => m.installed && m.allowed);
  sel.innerHTML = `<option value="">기본 모델${state.default_model ? ` (${esc(state.default_model)})` : ""}</option>` + opts.map((m) => `<option value="${esc(m.id)}">${esc(m.label || m.id)}</option>`).join("");
  sel.value = cur;
}

async function load() {
  clearTimeout(timer);
  try {
    state = await call("GET", "/admin/state");
  } catch (e) {
    setHealth(false, "열 수 없음");
    toast(e.message, true);
    return;
  }
  const h = state.health;
  setHealth(h.ok, h.ok ? `${h.engine} ${h.engine_version} · 정상` : "엔진 연결 안 됨");
  $("#engine-pill").textContent = h.ok ? `모델 ${h.loaded}개 불러옴 · 처리 중 ${h.busy}` : "";
  $("#nav-models").textContent = h.installed || "";
  renderHw(state.hardware);
  renderModels();
  renderConn();
  renderReq();
  renderTest();
  const busy = state.models.some((m) => m.pull && m.pull.state === "running") || h.busy || h.waiting;
  timer = setTimeout(load, busy ? 1500 : 6000);
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]");
  if (!b) return;
  const model = b.dataset.m;
  const act = b.dataset.act;
  b.disabled = true;
  try {
    if (act === "pull") await call("POST", "/admin/pull", { model });
    if (act === "load") { b.textContent = "불러오는 중…"; const r = await call("POST", "/admin/load", { model }); toast(`불러옴 · ${(r.ms / 1000).toFixed(1)}초`); }
    if (act === "unload") await call("POST", "/admin/unload", { model });
    if (act === "default") { await call("POST", "/admin/default", { model }); toast("기본 모델을 바꿨습니다."); }
  } catch (err) {
    toast(err.message, true);
  }
  load();
});

$("#filter").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-f]");
  if (!b) return;
  filter = b.dataset.f;
  [...$("#filter").children].forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-selected", String(x === b)); });
  renderModels();
});

function setHealth(ok, text) {
  $("#health .t").textContent = text;
  $("#health").className = `pill-dark ${ok ? "ok" : "fail"}`;
}

// ── 화면 틀: 밝기 · 좁은 화면 메뉴 · 지금 보는 구역 ──
const SUN = '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>';
const MOON = '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>';
function applyTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  $("#theme-btn").innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${dark ? SUN : MOON}</svg>`;
  $("#theme-btn").title = dark ? "밝은 화면으로" : "어두운 화면으로";
}
$("#theme-btn").onclick = () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  if (dark) document.documentElement.dataset.theme = "dark";
  else delete document.documentElement.dataset.theme;
  try { localStorage.setItem("baton.theme", dark ? "dark" : "light"); } catch { /* 저장 못 해도 이번 화면만 */ }
  applyTheme();
};
applyTheme();

const menu = (open) => { $("#app").classList.toggle("open", open); $("#menu-btn").setAttribute("aria-expanded", String(open)); };
$("#menu-btn").onclick = () => menu(!$("#app").classList.contains("open"));
$("#side-back").onclick = () => menu(false);
document.querySelectorAll("[data-nav]").forEach((a) => a.addEventListener("click", () => menu(false)));

const LABELS = { overview: "상태", models: "모델", connect: "연결", requests: "요청 기록", test: "시험" };
const inView = new Set();
const io = new IntersectionObserver((entries) => {
  entries.forEach((en) => (en.isIntersecting ? inView.add(en.target.id) : inView.delete(en.target.id)));
  const top = [...document.querySelectorAll("main .sec")].find((s) => inView.has(s.id));
  if (!top) return;
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === top.id));
  $("#crumb-here").textContent = LABELS[top.id] || "";
}, { rootMargin: "-60px 0px -55% 0px" });
document.querySelectorAll("main .sec").forEach((s) => io.observe(s));

document.addEventListener("click", async (e) => {
  if (!e.target.closest("[data-copy]")) return;
  try { await navigator.clipboard.writeText($("#env-text").textContent); toast("복사했습니다."); } catch { toast("복사하지 못했습니다. 글을 직접 골라 복사하세요.", true); }
});

$("#t-run").onclick = async () => {
  const out = $("#t-out");
  out.classList.remove("hidden");
  out.textContent = "묻는 중…";
  $("#t-run").disabled = true;
  try {
    const r = await call("POST", "/admin/test", { model: $("#t-model").value, prompt: $("#t-prompt").value });
    const tps = r.timings?.tokens_per_s ? ` · 초당 ${r.timings.tokens_per_s}토큰` : "";
    out.textContent = `${r.text}\n\n— ${r.model} · ${(r.ms / 1000).toFixed(1)}초${tps}`;
  } catch (err) {
    out.textContent = err.message;
  }
  $("#t-run").disabled = false;
  load();
};

load();
