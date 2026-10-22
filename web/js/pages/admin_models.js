// 관리자: 임베딩 모델 고르기 — 이 PC 메모리(RAM)와 모델 특징(한국어 특화·속도·품질·메모리)을 보고 고른다
import { api, waitJob } from "../api.js";
import { $, $$, fmtNum, html, modal, mount, progressBar, toast } from "../ui.js";

const KIND = { local: ["이 PC(CPU)", "info"], server: ["Ollama(로컬 서버)", "muted"], api: ["외부 API", "warn"], none: ["모델 없음", "muted"] };
const FIT = { ok: "ok", tight: "warn", no: "fail", na: "muted" };
const FILTERS = [["all", "전체"], ["fit", "이 PC에서 여유"], ["korean", "한국어 특화"], ["local", "이 PC(CPU)"], ["server", "Ollama"], ["api", "외부 API"]];
const TIERS = [[8, "8GB PC", "가장 흔한 사무용 노트북"], [16, "16GB PC", "요즘 업무용 PC 의 주류"], [32, "32GB 이상", "고사양 PC"]];

const dots = (n) => html`<span class="dots" title="${n} / 5">${[1, 2, 3, 4, 5].map((i) => html`<span class="${i <= n ? "" : "off"}">●</span>`)}</span>`;
const pct = (x) => (x === undefined || x === null ? "-" : `${Math.round(x * 100)}%`);
const mb = (n) => (n >= 1000 ? `${(n / 1024).toFixed(1)}GB` : `${fmtNum(n)}MB`);
const eta = (s) => (s === null || s === undefined ? "" : s < 60 ? `약 ${Math.max(1, Math.round(s))}초` : `약 ${Math.round(s / 60)}분`);

export async function renderModels(box, { refreshNav }) {
  let cat = await api.get("/admin/embedding");
  let filter = "all";
  let stopped = false;
  let following = false;

  async function reload() {
    cat = await api.get("/admin/embedding");
    if (!stopped) draw();
  }

  function memoryCard() {
    const m = cat.memory;
    const used = Math.max(m.total_gb - m.available_gb, 0);
    const cur = cat.profiles.find((p) => p.active);
    const rec = cat.profiles.find((p) => p.recommended);
    return html`
      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>이 PC</h2>
          <span class="badge info">${m.pc_class}GB급 PC</span>
          ${m.container ? html`<span class="badge muted">컨테이너 한도 기준</span>` : ""}
          <div class="right small muted">CPU ${m.cpu.physical}코어 ${m.cpu.logical}스레드</div></div>
        <div class="row small"><b>메모리 ${m.total_gb}GB</b><span class="muted">쓰는 중 ${used.toFixed(1)}GB · 남은 ${m.available_gb}GB · 이 프로그램 ${mb(m.process_mb)}</span></div>
        <div class="meter" style="margin-top:6px" role="img" aria-label="메모리 사용 ${used.toFixed(1)}GB / ${m.total_gb}GB">
          <span class="used" style="width:${(100 * used) / m.total_gb}%"></span><span class="free" style="width:${(100 * m.available_gb) / m.total_gb}%"></span></div>
        <div class="row" style="margin-top:12px">
          <span>지금 쓰는 모델: <b>${cur?.label || cat.active}</b>${cat.overridden ? html` <span class="badge outline">화면에서 고름</span>` : html` <span class="badge outline">설정 파일 기본값</span>`}</span>
          ${rec ? html`<span>· 이 PC 추천: <b>${rec.label}</b></span>` : ""}
          <span class="spacer"></span>
          ${rec && !rec.active ? html`<button class="btn primary sm" data-use="${rec.key}">추천 모델로 바꾸기</button>` : ""}
          ${cat.overridden ? html`<button class="btn sm" id="use-default" title="config.yaml · .env(EMBED_ACTIVE) 의 값으로">기본값(${cat.config_default})으로</button>` : ""}
        </div>
        <p class="tiny muted" style="margin-top:8px">웹 주소로 접속했다면 서버의 메모리입니다. 모델은 계산할 때 메모리를 더 쓰므로, 남은 메모리의 60% 안에 들면 '여유', 90% 안이면 '빠듯함'으로 봅니다.
          현재 자료 ${fmtNum(cat.total_chunks)}청크 · 지금 모델 벡터 ${fmtNum(cat.vectors_current)}개.</p>
        <div id="model-job"></div>
      </div>`;
  }

  function tiersCard() {
    const local = cat.profiles.filter((p) => p.kind === "local");
    return html`
      <div class="tiers" style="margin-bottom:16px">${TIERS.map(([gb, title, desc]) => {
        const fits = local.filter((p) => (p.info.min_ram_gb || 8) <= gb).sort((a, b) => b.info.quality - a.info.quality || a.info.ram_mb - b.info.ram_mb);
        return html`<div class="tier ${cat.memory.pc_class === gb ? "here" : ""}">
          <h3>${title}${cat.memory.pc_class === gb ? html`<span class="badge info">이 PC</span>` : ""}</h3>
          <div class="tiny muted">${desc}</div>
          <ul>${fits.slice(0, 3).map((p) => html`<li>${p.label} <span class="tiny faint">+${mb(p.info.ram_mb)}</span></li>`)}</ul>
          ${gb === 32 ? html`<div class="tiny muted" style="margin-top:6px">CPU 로는 더 큰 모델의 이득이 작습니다(실측). GPU 가 있으면 Ollama 모델을 쓰세요.</div>` : ""}
        </div>`;
      })}</div>`;
  }

  function benchView(p) {
    const b = p.info.bench || {};
    if (b.demo_h1 === undefined) return "";
    const bar = (label, v) => html`<div class="bench-bar"><span>${label}</span>${progressBar(v, v >= 0.85)}<span>${pct(v)}</span></div>`;
    return html`<div class="bench">
      ${bar("데모 질문 1위", b.demo_h1)}${bar("데모 3위 안", b.demo_h3)}${bar("공공문서 1위", b.public_h1)}</div>`;
  }

  function card(p) {
    const m = p.measure || {};
    const e = p.eval || {};
    const downloaded = p.kind === "local" ? (p.downloaded ? `${mb(p.disk_mb)} 받아 둠` : `${mb(p.info.download_mb)} 내려받기`) : "-";
    const speed = m.rate ? `초당 ${m.rate}청크(이 PC)` : p.info.bench?.rate ? `초당 ${p.info.bench.rate}청크(개발 PC)` : "-";
    const ram = p.kind === "local" ? html`+${mb(p.info.ram_mb)}${m.load_mb ? html`<span class="tiny faint"> · 이 PC 불러올 때 +${mb(m.load_mb)}</span>` : ""}`
      : p.kind === "server" ? "Ollama 가 사용" : "거의 없음";
    return html`
      <div class="card model-card ${p.active ? "active" : ""} ${p.available ? "" : "unavailable"}" id="model-${p.key}">
        <div class="row">
          <h3 style="min-width:0">${p.label}</h3>
          ${p.active ? html`<span class="badge ok">지금 사용</span>` : ""}
          ${p.recommended ? html`<span class="badge info">이 PC 추천</span>` : ""}
          ${p.info.korean ? html`<span class="badge ready">한국어 특화</span>` : ""}
          ${p.default ? html`<span class="badge outline">기본값</span>` : ""}
        </div>
        <div class="row small"><span class="badge ${KIND[p.kind][1]}">${KIND[p.kind][0]}</span>
          ${p.kind === "local" ? html`<span class="badge outline">${p.info.min_ram_gb || 8}GB 이상 PC 권장</span>` : ""}
          <span class="badge ${FIT[p.fit]}" title="${p.fit_reason}">메모리 ${cat.fit_labels[p.fit]}</span></div>
        <div class="summary">${p.info.summary}</div>
        ${!p.available ? html`<div class="notice warn small">${p.reason}</div>` : p.fit !== "na" && p.fit !== "ok" ? html`<div class="tiny" style="color:var(--warn)">${p.fit_reason}</div>` : ""}
        <dl class="model-stats">
          <div><dt>검색 품질</dt><dd>${dots(p.info.quality || 0)}</dd></div>
          <div><dt>속도</dt><dd>${dots(p.info.speed || 0)}</dd></div>
          <div><dt>계산 중 메모리</dt><dd>${ram}</dd></div>
          <div><dt>계산 속도</dt><dd>${speed}</dd></div>
          <div><dt>모델 파일</dt><dd>${downloaded}</dd></div>
          <div><dt>현재 자료 계산</dt><dd>${p.kind === "local" ? eta(p.eta_s) || "-" : "-"}</dd></div>
        </dl>
        ${benchView(p)}
        ${e.hit1 !== undefined ? html`<div class="small"><span class="badge ok">이 PC 시험</span> 1위 ${pct(e.hit1)} · 3위 안 ${pct(e.hit3)} · MRR ${e.mrr} <span class="tiny faint">${e.at}</span></div>` : ""}
        <div class="grid-2" style="gap:8px">
          <ul class="pc-list pros">${(p.info.pros || []).map((x) => html`<li>${x}</li>`)}</ul>
          <ul class="pc-list cons">${(p.info.cons || []).map((x) => html`<li>${x}</li>`)}</ul>
        </div>
        <div class="row small">
          <span class="muted">${p.info.license || ""}</span>
          ${p.info.url ? html`<a href="${p.info.url}" target="_blank" rel="noopener noreferrer">모델 설명 ↗</a>` : ""}
          ${p.dim ? html`<span class="faint">${p.dim}차원</span>` : ""}
          <span class="spacer"></span>
          ${p.kind === "local" && p.downloaded && !p.active ? html`<button class="btn ghost sm" data-delete="${p.key}">파일 지우기</button>` : ""}
          ${p.active ? "" : html`<button class="btn ${p.recommended ? "primary" : ""} sm" data-use="${p.key}" ${p.available ? "" : "disabled"}>이 모델 쓰기</button>`}
        </div>
      </div>`;
  }

  function evalCard() {
    const tried = cat.profiles.filter((p) => p.eval && p.eval.hit1 !== undefined);
    const active = cat.profiles.find((p) => p.active);
    return html`
      <div class="card" style="margin-bottom:16px">
        <div class="card-head"><h2>검색 품질 시험(이 PC)</h2>
          <div class="right"><button class="btn sm" id="run-eval" ${active?.kind === "none" ? "disabled" : ""}>지금 모델로 시험</button></div></div>
        <p class="small muted">데모 자료에 사람이 칠 법한 질문 18개를 던져, 정답이 들어 있는 내용이 1위·3위 안에 나오는지 셉니다(사례5 Docufinder 의 품질 회귀셋 방식).
          모델을 바꿔 가며 시험하면 아래에 함께 남습니다. 카드의 막대는 ${cat.bench_note || "개발 PC"} 기준입니다.</p>
        ${tried.length ? html`<div class="table-wrap" style="margin-top:10px"><table class="tbl">
          <thead><tr><th>모델</th><th class="num">1위 적중</th><th class="num">3위 안</th><th class="num">MRR</th><th>시험한 때</th></tr></thead>
          <tbody>${tried.map((p) => html`<tr><td>${p.label}${p.active ? html` <span class="badge ok">지금</span>` : ""}</td>
            <td class="num">${pct(p.eval.hit1)}</td><td class="num">${pct(p.eval.hit3)}</td><td class="num">${p.eval.mrr}</td>
            <td class="tiny">${p.eval.at}${p.eval.misses?.length ? html`<div class="faint">놓친 질문: ${p.eval.misses.join(" / ")}</div>` : ""}</td></tr>`)}</tbody>
        </table></div>` : ""}
      </div>`;
  }

  function draw() {
    const pass = (p) => filter === "all" || (filter === "fit" ? p.fit === "ok" && p.available && p.kind === "local"
      : filter === "korean" ? p.info.korean : p.kind === filter);
    mount(box, html`
      ${memoryCard()}
      ${tiersCard()}
      ${evalCard()}
      <div class="chips" style="margin-bottom:12px" id="model-filter">
        ${FILTERS.map(([k, l]) => html`<button class="chip ${filter === k ? "on" : ""}" data-filter="${k}">${l}</button>`)}
      </div>
      <div class="model-grid">${cat.profiles.filter(pass).map(card)}</div>`);
    bind();
    if (cat.job && !following) follow(cat.job);
  }

  async function follow(job) {
    following = true;
    const show = (j) => {
      const el = $("#model-job", box);
      if (el) mount(el, html`<div class="job" style="margin-top:10px"><div class="msg">${j.message}</div>${progressBar(j.progress)}</div>`);
    };
    show(job);
    const final = await waitJob(job.id, (j) => (stopped ? false : show(j)), 900);
    following = false;
    if (stopped) return;
    toast(final.message || "완료", final.status === "failed");
    refreshNav();
    reload();
  }

  async function choose(key) {
    try {
      const res = await api.put("/admin/embedding", { key, rebuild: true });
      cat = res;
      toast(`임베딩 모델을 '${res.profiles.find((p) => p.active)?.label}'(으)로 바꿨습니다.`);
      draw();
      window.dispatchEvent(new CustomEvent("baton:status"));
      if (res.started) follow(res.started);
    } catch (err) { toast(err.message, true); }
  }

  function confirmChoose(p) {
    modal(`'${p.label}' 쓰기`, (body, close) => {
      const steps = [];
      if (p.kind === "local" && !p.downloaded) steps.push(`모델 파일 ${mb(p.info.download_mb)}를 내려받습니다(처음 한 번).`);
      if (cat.total_chunks) steps.push(`자료 ${fmtNum(cat.total_chunks)}청크의 벡터를 새 모델로 다시 계산합니다${p.eta_s ? `(${eta(p.eta_s)})` : ""}.`);
      steps.push("계산이 끝날 때까지 의미 검색은 키워드 결과로 대신하거나 일부 자료만 찾습니다.");
      if (p.external) steps.push("외부 API 로는 개인정보를 가린 글만 보냅니다.");
      mount(body, html`
        <div class="stack">
          ${p.fit === "tight" || p.fit === "no" ? html`<div class="notice ${p.fit === "no" ? "fail" : "warn"}">${p.fit_reason}</div>` : ""}
          <ul class="small" style="margin:0;padding-left:18px">${steps.map((s) => html`<li>${s}</li>`)}</ul>
          <div class="foot"><button class="btn" id="c-cancel">취소</button><button class="btn primary" id="c-ok">바꾸기</button></div>
        </div>`);
      $("#c-cancel", body).onclick = close;
      $("#c-ok", body).onclick = () => { close(); choose(p.key); };
    });
  }

  function bind() {
    $$("[data-filter]", box).forEach((b) => (b.onclick = () => { filter = b.dataset.filter; draw(); }));
    $$("[data-use]", box).forEach((b) => (b.onclick = () => {
      const p = cat.profiles.find((x) => x.key === b.dataset.use);
      if (p) confirmChoose(p);
    }));
    const def = $("#use-default", box);
    if (def) def.onclick = () => choose(null);
    $$("[data-delete]", box).forEach((b) => (b.onclick = async () => {
      if (!confirm("내려받은 모델 파일을 지울까요? 다시 쓰면 다시 내려받습니다.")) return;
      try { await api.del(`/admin/embedding/${encodeURIComponent(b.dataset.delete)}/files`); toast("지웠습니다."); reload(); } catch (err) { toast(err.message, true); }
    }));
    const run = $("#run-eval", box);
    if (run) run.onclick = async () => {
      run.disabled = true;
      run.textContent = "시험 중…";
      try {
        const r = await api.post("/admin/embedding/eval");
        toast(`1위 적중 ${pct(r.hit1)} · 3위 안 ${pct(r.hit3)} · MRR ${r.mrr}`);
        reload();
      } catch (err) {
        toast(err.message, true);
        run.disabled = false;
        run.textContent = "지금 모델로 시험";
      }
    };
  }

  draw();
  return () => { stopped = true; };
}
