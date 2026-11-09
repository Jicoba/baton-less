// 버전 비교: 같은 자료로 만든 두 버전을 나란히 놓고, 모델이나 사람의 수정에 따라 무엇이 달라졌는지 본다(인수인계서 · 업무매뉴얼)
import { api } from "../api.js";
import { showSource, sourceChips } from "../ai.js";
import { setUrl } from "../nav.js";
import { $, $$, esc, fmtDate, fmtNum, html, mount, pageChip, raw, stackBar, toast } from "../ui.js";

const DOCS = { handover: "인수인계서", manual: "업무매뉴얼" };
const KINDS = {
  same: ["같음", "vs-same"], changed: ["표현이 달라짐", "vs-changed"], only_a: ["A 에만", "vs-a"], only_b: ["B 에만", "vs-b"],
};

const shortDate = (s) => fmtDate(s).slice(5);
const modelNames = (v) => v.models.map((m) => m.label).join(" + ") || "규칙";
const optionLabel = (v) => `v${v.version_no} · ${v.main_model.label}${v.models.length > 1 ? ` 외 ${v.models.length - 1}` : ""} · ${shortDate(v.created_at)} · ${v.action_label}`;
const flagCount = (v) => Object.values(v.stats.flags || {}).reduce((n, x) => n + x, 0);
const pct = (n, total) => (total ? `${Math.round((100 * n) / total)}%` : "-");

/** 비교할 두 버전의 기본값: B 는 가장 최근 버전, A 는 B 와 모델이 다른 가장 가까운 버전(없으면 바로 앞 버전) */
export function defaultPair(list, a, b) {
  const has = (n) => list.some((v) => v.version_no === n);
  const right = has(b) ? list.find((v) => v.version_no === b) : list[0];
  if (!right) return [0, 0];
  if (has(a) && a !== right.version_no) return [a, right.version_no];
  const older = list.filter((v) => v.version_no < right.version_no);
  const pick = older.find((v) => v.main_model.ref !== right.main_model.ref) || older[0]
    || list.find((v) => v.version_no !== right.version_no);
  return [pick ? pick.version_no : right.version_no, right.version_no];
}

/** 버전 목록을 대표 모델별로 묶는다(최근 버전이 앞): 모델끼리 바로 고르는 카드 */
export function modelGroups(list) {
  const groups = new Map();
  for (const v of list) {
    const ref = v.main_model.ref;
    if (!groups.has(ref)) groups.set(ref, { ref, label: v.main_model.label, latest: v, count: 0 });
    groups.get(ref).count += 1;
  }
  return [...groups.values()];
}

export async function render(main, { project, query }) {
  const pid = project.id;
  const [ho, ma] = await Promise.all([api.get(`/projects/${pid}/handover/versions`), api.get(`/projects/${pid}/manual`)]);
  const lists = { handover: ho.versions, manual: ma.versions };
  let doc = query.get("doc") === "manual" || (!lists.handover.length && lists.manual.length) ? "manual" : "handover";
  let onlyChanged = query.get("all") !== "1";
  let showSources = true;
  let result = null;
  let stopped = false;
  let [a, b] = defaultPair(lists[doc], Number(query.get("a")), Number(query.get("b")));
  const cited = {};

  function sync() {
    setUrl(`/p/${pid}/versions?doc=${doc}&a=${a}&b=${b}${onlyChanged ? "" : "&all=1"}`);
  }

  function metricRows(va, vb) {
    const num = (x) => (x === undefined || x === null ? "-" : fmtNum(x));
    const delta = (x, y) => {
      if (x === undefined || y === undefined || x === null || y === null) return "";
      const d = y - x;
      return d === 0 ? html`<span class="faint">같음</span>` : html`<span class="vs-delta ${d > 0 ? "up" : "down"}">${d > 0 ? "+" : ""}${fmtNum(d)}</span>`;
    };
    const row = (label, x, y) => html`<tr><th scope="row">${label}</th><td class="num">${num(x)}</td><td class="num">${num(y)}</td><td class="num">${delta(x, y)}</td></tr>`;
    const text = (label, x, y) => html`<tr><th scope="row">${label}</th><td>${x}</td><td>${y}</td><td></td></tr>`;
    const money = (v) => (v.usage?.cost_usd !== undefined && v.usage.priced ? `$${v.usage.cost_usd}` : "-");
    const secs = (v) => (v.usage?.seconds !== undefined ? `${fmtNum(v.usage.seconds)}초` : "-");
    return html`
      ${text("작성 모델", html`<b>${modelNames(va)}</b>`, html`<b>${modelNames(vb)}</b>`)}
      ${text("한 일", html`${va.action_label}<div class="tiny faint">${shortDate(va.created_at)}</div>`, html`${vb.action_label}<div class="tiny faint">${shortDate(vb.created_at)}</div>`)}
      ${row("항목", va.stats.items, vb.stats.items)}
      ${text("출처 있는 항목", `${fmtNum(va.stats.cited)} (${pct(va.stats.cited, va.stats.items)})`, `${fmtNum(vb.stats.cited)} (${pct(vb.stats.cited, vb.stats.items)})`)}
      ${row("AI 가 쓴 항목", va.stats.ai_items, vb.stats.ai_items)}
      ${row("사람이 확인한 항목", va.stats.confirmed, vb.stats.confirmed)}
      ${row("확인 필요 표시", flagCount(va), flagCount(vb))}
      ${row("글자 수", va.chars, vb.chars)}
      ${row("AI 호출", va.usage?.calls, vb.usage?.calls)}
      ${text("어림 사용료", money(va), money(vb))}
      ${text("걸린 시간", secs(va), secs(vb))}`;
  }

  function readout(r) {
    const s = r.summary;
    const total = s.same + s.changed + s.only_a + s.only_b;
    if (!total) return "두 버전 모두 항목이 없습니다.";
    if (!(s.changed + s.only_a + s.only_b)) return "두 버전의 내용이 같습니다.";
    const parts = [];
    if (s.same) parts.push(`${fmtNum(s.same)}개는 같고`);
    if (s.changed) parts.push(`${fmtNum(s.changed)}개는 같은 내용을 다르게 썼습니다`);
    const only = [s.only_a ? `A 에만 ${fmtNum(s.only_a)}개` : "", s.only_b ? `B 에만 ${fmtNum(s.only_b)}개` : ""].filter(Boolean).join(", ");
    return `${parts.join(" ")}${parts.length && only ? ". " : ""}${only ? `${only} 있습니다` : ""}.`.replace("..", ".").replace("같고.", "같습니다.");
  }

  function changedText(row, side) {
    if (!row.ops) return esc(row[side].text);
    const keep = side === "a" ? "delete" : "insert";
    return row.ops.map(([op, t]) => (op === "equal" ? esc(t) : op === keep ? `<mark class="${side === "a" ? "del" : "ins"}">${esc(t)}</mark>` : "")).join("");
  }

  function cell(row, side, key) {
    const it = row[side];
    const name = side.toUpperCase();
    if (!it) return html`<div class="vs-cell none"><span class="vs-mark">${name}</span><span class="tiny faint">이 버전에는 없습니다</span></div>`;
    const text = row.type === "changed" ? raw(changedText(row, side)) : it.text;
    cited[`${key}-${side}`] = it;
    return html`<div class="vs-cell ${row.type === "only_a" || row.type === "only_b" ? "only" : ""}"><span class="vs-mark">${name}</span>
      <div class="vs-body">
        ${it.when ? html`<div class="vs-when">${it.when}</div>` : it.title ? html`<div class="vs-when">${it.title}</div>` : ""}
        <div class="vs-text">${text}</div>
        ${it.origin === "user" ? html`<span class="flag muted">사람이 고침</span>` : ""}
        ${showSources ? html`<div class="srcs" data-cite="${key}-${side}">${sourceChips(it.citations, 2)}</div>` : ""}
      </div></div>`;
  }

  function rowView(row, key) {
    const tag = row.type === "changed" && !row.ops ? "다시 씀" : KINDS[row.type][0];
    const srcNote = row.same_sources === false ? html`<span class="tiny faint">출처도 다름</span>` : "";
    return html`<article class="vs-row ${row.type}">
      <div class="vs-tag"><span class="vs-dot ${KINDS[row.type][1]}"></span>${tag} ${srcNote}</div>
      <div class="vs-cells">${cell(row, "a", key)}${cell(row, "b", key)}</div></article>`;
  }

  function sectionView(sec, si) {
    const c = sec.counts;
    const rows = sec.rows.map((r, i) => ({ r, i })).filter(({ r }) => !onlyChanged || r.type !== "same" || r.same_sources === false);
    const hidden = sec.rows.length - rows.length;
    const byNote = sec.by_a === sec.by_b ? sec.by_b : `${sec.by_a || "없음"} → ${sec.by_b || "없음"}`;
    return html`<section class="vs-sec card" id="vs-s-${si}">
      <div class="vs-sec-head"><h3>${sec.title}</h3><span class="tiny muted">${byNote}</span><span class="spacer"></span>
        ${!sec.in_a ? html`<span class="badge muted">B 에만 있는 섹션</span>` : !sec.in_b ? html`<span class="badge muted">A 에만 있는 섹션</span>` : ""}
        <span class="tiny muted">같음 ${c.same} · 달라짐 ${c.changed} · A ${c.only_a} · B ${c.only_b}</span></div>
      ${rows.length ? rows.map(({ r, i }) => rowView(r, `${si}-${i}`)) : html`<div class="tiny muted vs-allsame">이 섹션은 두 버전이 같습니다.</div>`}
      ${hidden && rows.length ? html`<div class="tiny faint vs-allsame">같은 항목 ${hidden}개는 숨겼습니다.</div>` : ""}
    </section>`;
  }

  function drawCompare() {
    const box = $("#vs-out");
    const r = result;
    if (!r) return mount(box, "");
    const s = r.summary;
    const shown = r.sections.filter((x) => x.rows.length);
    mount(box, html`
      <section class="card vs-summary">
        <div class="vs-summary-grid">
          <div class="vs-glance"><h2>한눈에 보기</h2>
            <p class="vs-readout">${readout(r)}</p>
            ${stackBar(Object.entries(KINDS).map(([k, [label, cls]]) => ({ label, value: s[k], cls })))}
            ${s.sources_changed ? html`<div class="tiny muted" style="margin-top:8px">짝이 맞는 항목 중 ${fmtNum(s.sources_changed)}개는 근거로 든 출처가 다릅니다.</div>` : ""}
            <h3 class="vs-index-title">섹션별 차이 <span class="tiny faint">누르면 그 섹션으로 갑니다</span></h3>
            <div class="vs-index-list">${r.sections.map((sec, si) => {
              const c = sec.counts;
              const diff = c.changed + c.only_a + c.only_b;
              return html`<button type="button" class="vs-index-row ${diff ? "" : "same"}" data-jump="${si}"><span class="t">${sec.title}</span>
                <span class="bar">${stackBar(Object.entries(KINDS).map(([k, [label, cls]]) => ({ label, value: c[k], cls })), { legend: false })}</span>
                <span class="n">${diff ? `${diff}곳 다름` : "같음"}</span></button>`;
            })}</div>
          </div>
          <div class="table-wrap"><table class="tbl vs-metrics"><thead><tr><th></th><th>A · v${r.a.version_no}</th><th>B · v${r.b.version_no}</th><th class="num">차이</th></tr></thead>
            <tbody>${metricRows(r.a, r.b)}</tbody></table></div>
        </div>
      </section>
      <div class="vs-controls">
        <label class="check small"><input type="checkbox" id="vs-only" ${onlyChanged ? "checked" : ""}> 달라진 것만</label>
        <label class="check small"><input type="checkbox" id="vs-src" ${showSources ? "checked" : ""}> 출처 함께 보기</label>
      </div>
      <div id="vs-body">${shown.length ? r.sections.map((sec, si) => (sec.rows.length ? sectionView(sec, si) : "")) : html`<div class="card empty">두 버전 모두 항목이 없습니다.</div>`}</div>`);
    $("#vs-only", box).onchange = (e) => { onlyChanged = e.target.checked; sync(); drawCompare(); };
    $("#vs-src", box).onchange = (e) => { showSources = e.target.checked; drawCompare(); };
    $$("[data-jump]", box).forEach((el) => (el.onclick = () => {
      document.getElementById(`vs-s-${el.dataset.jump}`)?.scrollIntoView({ block: "start", behavior: "smooth" });
    }));
    $("#vs-body", box).onclick = (e) => {
      const chip = e.target.closest("[data-src], [data-src-more]");
      if (!chip) return;
      const holder = chip.closest("[data-cite]");
      const it = holder && cited[holder.dataset.cite];
      if (!it) return;
      showSource(pid, it.citations[chip.dataset.srcMore ? 2 : Number(chip.dataset.src)], it.text);
    };
  }

  async function load() {
    const box = $("#vs-out");
    if (!a || !b || a === b) { result = null; return drawCompare(); }
    mount(box, html`<div class="loading">두 버전을 맞대는 중…</div>`);
    try {
      const r = await api.get(`/projects/${pid}/${doc === "manual" ? "manual" : "handover"}/compare?a=${a}&b=${b}`);
      if (stopped) return;
      result = r;
      drawCompare();
    } catch (err) {
      toast(err.message, true);
      mount(box, "");
    }
  }

  function drawHead() {
    const list = lists[doc];
    const groups = modelGroups(list);
    const openHref = doc === "manual" ? `/p/${pid}/manual` : `/p/${pid}/handover`;
    const pickBox = $("#vs-pick");
    if (list.length < 2) {
      mount(pickBox, html`<div class="card empty"><div class="big">${list.length ? "버전이 하나뿐입니다" : `${DOCS[doc]} 버전이 아직 없습니다`}</div>
        <p>다른 AI 를 골라 다시 만들면 버전이 쌓이고, 모델마다 결과가 어떻게 다른지 여기서 비교할 수 있습니다.</p>
        <a class="btn primary" href="${openHref}">${DOCS[doc]}로 가기</a></div>`);
      result = null;
      mount($("#vs-out"), "");
      return false;
    }
    mount(pickBox, html`
      ${groups.length > 1 ? html`<div class="vs-models" aria-label="모델별 최근 버전">${groups.map((g) => {
        const v = g.latest;
        const onA = a === v.version_no;
        const onB = b === v.version_no;
        return html`<div class="vs-model ${onA ? "on-a" : ""} ${onB ? "on-b" : ""}">
          <div class="vs-model-name" title="${g.label}">${g.label}</div>
          <div class="tiny muted">최근 v${v.version_no} · ${shortDate(v.created_at)} · 버전 ${g.count}개</div>
          <div class="tiny muted">항목 ${fmtNum(v.stats.items)} · 출처 ${pct(v.stats.cited, v.stats.items)}</div>
          <div class="row vs-model-acts"><button type="button" class="btn sm ${onA ? "primary" : ""}" data-set-a="${v.version_no}">A 로</button>
            <button type="button" class="btn sm ${onB ? "primary" : ""}" data-set-b="${v.version_no}">B 로</button></div></div>`;
      })}</div>` : ""}
      <div class="card vs-pickers">
        <div class="field"><label for="vs-a"><span class="vs-mark">A</span> 기준 버전</label>
          <select class="select input" id="vs-a">${list.map((v) => html`<option value="${v.version_no}" ${v.version_no === a ? "selected" : ""}>${optionLabel(v)}</option>`)}</select></div>
        <button type="button" class="btn vs-swap" id="vs-swap" title="A·B 바꾸기" aria-label="A·B 바꾸기">⇄</button>
        <div class="field"><label for="vs-b"><span class="vs-mark">B</span> 비교할 버전</label>
          <select class="select input" id="vs-b">${list.map((v) => html`<option value="${v.version_no}" ${v.version_no === b ? "selected" : ""}>${optionLabel(v)}</option>`)}</select></div>
      </div>
      ${a === b ? html`<div class="notice warn small" style="margin-bottom:14px">같은 버전을 골랐습니다. 다른 버전을 고르세요.</div>` : ""}`);
    const set = (na, nb) => { a = na; b = nb; sync(); drawHead(); load(); };
    $("#vs-a", pickBox).onchange = (e) => set(Number(e.target.value), b);
    $("#vs-b", pickBox).onchange = (e) => set(a, Number(e.target.value));
    $("#vs-swap", pickBox).onclick = () => set(b, a);
    $$("[data-set-a]", pickBox).forEach((x) => (x.onclick = () => set(Number(x.dataset.setA), b)));
    $$("[data-set-b]", pickBox).forEach((x) => (x.onclick = () => set(a, Number(x.dataset.setB))));
    return true;
  }

  mount(main, html`
    <div class="page-head">
      <div>${pageChip("versions")}<h1>버전 비교</h1>
        <p class="sub">같은 자료로 만든 두 버전을 나란히 놓고, 모델이나 수정에 따라 무엇이 달라졌는지 봅니다.</p></div>
      <div class="actions"><div class="tabs" id="vs-doc" role="group" aria-label="비교할 결과물">
        ${Object.entries(DOCS).map(([k, label]) => html`<button type="button" class="${k === doc ? "on" : ""}" data-doc="${k}">${label} ${lists[k].length}</button>`)}
      </div></div>
    </div>
    <div id="vs-pick"></div>
    <div id="vs-out"></div>`);
  $$("#vs-doc button").forEach((el) => (el.onclick = () => {
    doc = el.dataset.doc;
    $$("#vs-doc button").forEach((x) => x.classList.toggle("on", x === el));
    [a, b] = defaultPair(lists[doc], 0, 0);
    sync();
    if (drawHead()) load();
  }));
  sync();
  if (drawHead()) await load();
  return () => { stopped = true; };
}
