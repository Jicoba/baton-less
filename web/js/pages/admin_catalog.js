// 관리자: 기능 지도 · 참고 사례 기능 적용 현황 · 기술 스택 · 참고 자료 (DB catalog_items — 기본 목록은 app/catalog.py)
//   기능 지도: 자료가 흘러가는 단계(catalog.FLOW)를 누르면 하는 일 · 도는 곳 · 쓰는 기술(기술의 data.stages) · 관련 화면.
import { api } from "../api.js";
import { $, $$, html, icon, modal, mount, toast } from "../ui.js";

const ORDER = ["done", "doing", "ready", "todo", "skip"];
const BADGE = { done: "ok", doing: "warn", ready: "ready", todo: "muted", skip: "skip", using: "ok", planned: "info", dev: "muted" };
const MODE_KEY = "baton.admin.cases";

const host = (url) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return url; } };
// 화면에서 고친 주소도 들어오므로 http(s) 주소만 링크로 만든다.
const ext = (url, label) => (/^https?:\/\//i.test(url || "")
  ? html`<a href="${url}" target="_blank" rel="noopener noreferrer">${label || host(url)} ↗</a>` : "");

export async function renderCatalog(box, view, { goTab }) {
  let cat = await api.get("/admin/catalog");
  let filter = "";
  let stage = "extract";  // 기능 지도에서 연 단계
  let demoId = null;      // 관련 화면 링크(데모 프로젝트)
  if (view === "map") {
    try { demoId = (await api.get("/projects")).find((p) => p.is_demo)?.id ?? null; } catch { /* 링크 없이 */ }
  }
  let mode = "case";
  try { mode = localStorage.getItem(MODE_KEY) || "case"; } catch { /* 기본값 */ }

  const refById = () => Object.fromEntries(cat.refs.map((r) => [r.id, r]));
  const featuresOf = (refId) => cat.features.filter((f) => f.parent === refId);
  const statusLabel = (s) => cat.feature_status[s] || s;

  async function reload() {
    cat = await api.get("/admin/catalog");
    draw();
  }

  function stackbar(items) {
    const n = items.length || 1;
    return html`<div class="stackbar">${ORDER.map((k) => {
      const c = items.filter((f) => f.status === k).length;
      return c ? html`<span class="st-${k}" style="width:${(100 * c) / n}%" title="${statusLabel(k)} ${c}"></span>` : "";
    })}</div>`;
  }

  function sourceBadge(item) {
    return item.source === "user" ? html`<span class="badge outline" title="화면에서 고치거나 더한 항목">화면에서 수정</span>` : "";
  }

  // ── 사례 적용 ──
  function casesView() {
    const all = cat.features;
    const active = all.filter((f) => f.status !== "skip");
    const s = cat.summary;
    const shown = (list) => (filter ? list.filter((f) => f.status === filter) : list);
    const refs = cat.refs.filter((r) => featuresOf(r.id).length);
    return html`
      <div class="card" style="margin-bottom:16px">
        <div class="row"><b>참고 사례 기능 적용 현황</b>
          <span class="muted small">채택한 기능 ${active.length}개 중 구현 완료 ${s.counts.done}개 · 채택 안 함 ${s.counts.skip}개</span>
          <span class="spacer"></span><b>${s.percent}%</b></div>
        <div style="margin-top:10px">${stackbar(all)}</div>
        <div class="chips" style="margin-top:12px" id="status-filter">
          <button class="chip ${filter ? "" : "on"}" data-status="">전체 <span class="n">${all.length}</span></button>
          ${ORDER.map((k) => html`<button class="chip ${filter === k ? "on" : ""}" data-status="${k}"><span class="legend"><i class="st-${k}"></i>${statusLabel(k)}</span> <span class="n">${s.counts[k]}</span></button>`)}
        </div>
        <p class="tiny muted" style="margin-top:10px">상태는 아래 목록에서 바로 바꿀 수 있습니다. 기본 목록은 app/catalog.py 에 있고, 화면에서 고친 항목은 '화면에서 수정'으로 표시되어 그대로 유지됩니다.</p>
      </div>
      <div class="row" style="margin-bottom:12px">
        <div class="tabs" id="case-mode">
          <button class="${mode === "case" ? "on" : ""}" data-mode="case">사례별</button>
          <button class="${mode === "board" ? "on" : ""}" data-mode="board">상태별 보드</button>
        </div>
        <span class="spacer"></span>
        <button class="btn sm" id="add-feature">기능 추가</button>
      </div>
      ${mode === "board" ? html`
        <div class="board">${ORDER.map((k) => {
          const list = all.filter((f) => f.status === k);
          return html`<div class="board-col"><h3><span class="badge ${BADGE[k]}">${statusLabel(k)}</span><span class="muted">${list.length}</span></h3>
            ${list.map((f) => html`<div class="board-card" data-edit="${f.id}" role="button" tabindex="0">
              <div>${f.title}</div>
              <div class="case">${[refById()[f.parent]?.data.no, refById()[f.parent]?.title.split(" — ")[0], f.data.roadmap].filter(Boolean).join(" · ")}</div></div>`)}
          </div>`;
        })}</div>` : html`
        <div class="stack">${refs.map((r) => {
          const list = shown(featuresOf(r.id));
          if (filter && !list.length) return "";
          return html`<div class="card case-card" id="case-${r.id}">
            <div class="card-head">
              ${r.data.no ? html`<span class="badge info">${r.data.no}</span>` : ""}
              <h2 style="min-width:0">${r.title}</h2>
              <span class="badge muted">${r.category}</span>
              <div class="right small">${r.data.url ? ext(r.data.url, "사례") : ""}${(r.data.links || []).slice(0, 2).map((u) => ext(u))}</div>
            </div>
            ${r.data.takeaway ? html`<div class="takeaway">가져온 점: ${r.data.takeaway}</div>` : ""}
            <div style="margin-bottom:6px">${stackbar(featuresOf(r.id))}</div>
            ${list.map(featureRow)}
          </div>`;
        })}</div>`}`;
  }

  function featureRow(f) {
    return html`<div class="feature ${f.status}">
      <div><select class="status-select ${f.status}" data-status-of="${f.id}" aria-label="상태">
        ${ORDER.map((k) => html`<option value="${k}" ${k === f.status ? "selected" : ""}>${statusLabel(k)}</option>`)}
      </select></div>
      <div style="min-width:0">
        <div class="title"><b>${f.title}</b> ${f.data.roadmap ? html`<a class="badge info" href="#/admin?tab=roadmap" title="구현 단계">${f.data.roadmap}</a>` : ""} ${sourceBadge(f)}</div>
        ${f.data.how ? html`<div class="how">적용: ${f.data.how}</div>` : ""}
        ${f.data.better ? html`<div class="better">개선: ${f.data.better}</div>` : ""}
        ${f.data.note ? html`<div class="note">${f.data.note}</div>` : ""}
      </div>
      <div class="row">
        <button class="btn ghost sm" data-edit="${f.id}">편집</button>
        ${f.source === "user" && f.seed ? html`<button class="btn ghost sm" data-reset="${f.id}" title="app/catalog.py 의 기본 내용으로">기본값</button>` : ""}
      </div>
    </div>`;
  }

  // ── 기술 스택 ──
  // ── 기능 지도 ──
  function mapView() {
    const techOf = (k) => cat.stack.filter((s) => (s.data.stages || ["base"]).includes(k));
    const cur = cat.flow.find((f) => f.key === stage) || cat.flow[0];
    const steps = cat.flow.filter((f) => f.key !== "base");
    const base = cat.flow.find((f) => f.key === "base");
    const step = (f, no) => html`<button type="button" class="flow-step ${f.key === cur.key ? "on" : ""}" data-stage="${f.key}" aria-pressed="${f.key === cur.key}">
        <span class="flow-head">${no ? html`<span class="flow-no">${no}</span>` : ""}${icon(f.icon)}</span>
        <b>${f.title}</b><span class="tiny muted">${f.runs}</span>
        <span class="flag tiny ${f.ai ? "ready" : "muted"}">${f.ai ? "AI 선택" : "AI 쓰지 않음"}</span>
        <span class="tiny faint">기술 ${techOf(f.key).length}개</span></button>`;
    const tech = techOf(cur.key);
    return html`
      <p class="muted small" style="margin-bottom:14px">자료가 흘러가는 순서대로 단계마다 하는 일 · 도는 곳 · 쓰는 기술입니다. 단계를 누르면 아래에 자세히 나옵니다.
        AI 는 '선택'으로 표시한 곳에서 사용자가 누를 때만 쓰고, 나머지는 이 PC 에서 규칙과 계산으로 처리합니다.</p>
      <div class="flow">${steps.map((f, i) => step(f, i + 1))}</div>
      ${base ? html`<div class="flow flow-base">${step(base, 0)}</div>` : ""}
      <div class="card" style="margin-top:18px">
        <div class="card-head"><h2>${cur.title}</h2><span class="badge outline">${cur.runs}</span>
          <span class="badge ${cur.ai ? "info" : "muted"}">${cur.ai ? `AI: ${cur.ai}` : "AI 쓰지 않음"}</span>
          <span class="spacer"></span>${demoId != null ? cur.screens.map(([path, label]) => html`<a class="btn sm" href="#/p/${demoId}${path}">${label} 화면 →</a>`) : ""}</div>
        <ul class="flow-does">${cur.does.map((d) => html`<li>${d}</li>`)}</ul>
        <h3 style="margin:18px 0 10px">쓰는 기술 ${tech.length}개</h3>
        <div class="tech-grid">${tech.map((s) => html`<div class="tech">
          <div class="row" style="gap:6px"><b>${s.title}</b><span class="spacer"></span>${s.version ? html`<span class="mono tiny faint">${s.version}</span>` : ""}</div>
          <div class="small">${s.data.role}</div>
          ${s.data.license || s.data.where ? html`<div class="tiny faint">${[s.data.license, s.data.where].filter(Boolean).join(" · ")}</div>` : ""}
        </div>`)}</div>
      </div>`;
  }

  function stackView() {
    const cats = [...cat.stack_categories, ...new Set(cat.stack.map((s) => s.category).filter((c) => !cat.stack_categories.includes(c)))];
    const refs = refById();
    return html`
      <div class="row" style="margin-bottom:12px">
        <span class="muted small">버전은 지금 설치된 패키지에서 읽습니다. 항목을 누르면 고칠 수 있습니다.</span>
        <span class="spacer"></span><button class="btn sm" id="add-stack">기술 추가</button>
      </div>
      <div class="table-wrap"><table class="tbl">
        <thead><tr><th>이름</th><th>역할</th><th>버전</th><th>라이선스</th><th>적용 위치</th><th>상태</th></tr></thead>
        <tbody>${cats.map((c) => {
          const items = cat.stack.filter((s) => s.category === c);
          if (!items.length) return "";
          return html`<tr><td colspan="6" style="background:var(--pearl);font-weight:700;font-size:13px">${c}</td></tr>
            ${items.map((s) => html`<tr class="clickable" data-edit="${s.id}">
              <td style="min-width:160px"><b>${s.title}</b> ${sourceBadge(s)}
                ${s.data.why ? html`<div class="why">${s.data.why}</div>` : ""}
                ${(s.data.refs || []).length ? html`<div class="chips" style="margin-top:4px">${s.data.refs.map((r) => html`<a class="badge outline" data-goref="${r}" href="#/admin?tab=refs">${refs[r]?.title?.split(" — ")[0] || r}</a>`)}</div>` : ""}</td>
              <td class="small" style="min-width:180px">${s.data.role}</td>
              <td class="mono small nowrap">${s.version || ""}</td>
              <td class="small">${s.data.license || ""}</td>
              <td class="mono tiny" style="min-width:140px">${s.data.where || ""}</td>
              <td><span class="badge ${BADGE[s.status] || "muted"}">${cat.stack_status[s.status] || s.status}</span></td>
            </tr>`)}`;
        })}</tbody>
      </table></div>`;
  }

  // ── 참고 자료 ──
  function refsView() {
    const cats = [...cat.ref_categories, ...new Set(cat.refs.map((r) => r.category).filter((c) => !cat.ref_categories.includes(c)))];
    return html`
      <div class="row" style="margin-bottom:12px">
        <span class="muted small">구현할 때 참고한 사례·오픈소스·표준·모델·기법입니다. 사례에서 가져온 기능의 적용 상태는 [사례 적용]에서 관리합니다.</span>
        <span class="spacer"></span><button class="btn sm" id="add-ref">참고 자료 추가</button>
      </div>
      ${cats.map((c) => {
        const items = cat.refs.filter((r) => r.category === c);
        if (!items.length) return "";
        return html`<div class="cat-title">${c} · ${items.length}</div>
          <div class="ref-grid">${items.map((r) => {
            const feats = featuresOf(r.id);
            return html`<div class="card ref-card" id="${r.id}">
              <div class="row">${r.data.no ? html`<span class="badge info">${r.data.no}</span>` : ""}<h3 style="min-width:0">${r.title}</h3>${sourceBadge(r)}<span class="spacer"></span>
                <button class="btn ghost sm" data-edit="${r.id}">편집</button></div>
              ${r.data.org || r.data.license ? html`<div class="tiny faint">${[r.data.org, r.data.license].filter(Boolean).join(" · ")}</div>` : ""}
              <div class="summary">${r.data.summary}</div>
              ${r.data.takeaway ? html`<div class="takeaway">가져온 점: ${r.data.takeaway}</div>` : ""}
              ${feats.length ? html`<div class="chips" style="margin-top:8px">
                ${ORDER.map((k) => { const n = feats.filter((f) => f.status === k).length; return n ? html`<span class="badge ${BADGE[k]}">${statusLabel(k)} ${n}</span>` : ""; })}
                <a class="small" href="#/admin?tab=cases" data-gocase="${r.id}">적용 현황 →</a></div>` : ""}
              <div class="links">${r.data.url ? ext(r.data.url) : ""}${(r.data.links || []).map((u) => ext(u))}</div>
            </div>`;
          })}</div>`;
      })}`;
  }

  // ── 편집 ──
  function field(label, id, value = "", { area = false, hint = "" } = {}) {
    return html`<div class="field"><label for="${id}">${label}</label>
      ${area ? html`<textarea class="input" id="${id}" rows="3">${value}</textarea>` : html`<input class="input" id="${id}" value="${value}">`}
      ${hint ? html`<span class="tiny faint">${hint}</span>` : ""}</div>`;
  }
  const select = (label, id, options, value) => html`<div class="field"><label for="${id}">${label}</label>
    <select class="select input" id="${id}">${options.map(([k, l]) => html`<option value="${k}" ${k === value ? "selected" : ""}>${l}</option>`)}</select></div>`;

  function editor(kind, item = null) {
    const isNew = !item;
    const d = item?.data || {};
    const title = { feature: "기능", stack: "기술", ref: "참고 자료" }[kind];
    modal(`${title} ${isNew ? "추가" : "편집"}`, (body, close) => {
      let fields;
      if (kind === "feature") {
        fields = html`
          ${isNew ? select("참고 사례", "f-parent", cat.refs.map((r) => [r.id, r.title]), "ref.kordoc") : ""}
          ${field("기능 이름", "f-title", item?.title)}
          ${field("이 프로젝트에 적용하는 방식", "f-how", d.how, { area: true })}
          ${select("상태", "f-status", ORDER.map((k) => [k, statusLabel(k)]), item?.status || "todo")}
          ${field("구현 단계 ID", "f-roadmap", d.roadmap, { hint: "예: S2-7 (docs/roadmap.yaml)" })}
          ${field("개선점(더 나은 기술)", "f-better", d.better)}
          ${field("메모", "f-note", d.note)}`;
      } else if (kind === "stack") {
        fields = html`
          ${select("분류", "f-category", cat.stack_categories.map((c) => [c, c]), item?.category || cat.stack_categories[0])}
          ${field("이름", "f-title", item?.title)}
          ${field("역할", "f-role", d.role)}
          ${field("파이썬 패키지 이름", "f-package", d.package, { hint: "적으면 설치된 버전을 자동으로 보여 줍니다." })}
          ${field("라이선스", "f-license", d.license)}
          ${field("적용 위치", "f-where", d.where)}
          ${field("고른 이유", "f-why", d.why, { area: true })}
          ${field("주소", "f-url", d.url)}
          ${select("상태", "f-status", Object.entries(cat.stack_status), item?.status || "using")}`;
      } else {
        fields = html`
          ${select("분류", "f-category", cat.ref_categories.map((c) => [c, c]), item?.category || cat.ref_categories[0])}
          ${field("제목", "f-title", item?.title)}
          ${field("요약", "f-summary", d.summary, { area: true })}
          ${field("가져온 점", "f-takeaway", d.takeaway, { area: true })}
          ${field("주소", "f-url", d.url)}
          ${field("추가 주소", "f-links", (d.links || []).join("\n"), { area: true, hint: "한 줄에 하나" })}
          ${field("기관·작성자", "f-org", d.org)}
          ${field("라이선스", "f-license", d.license)}`;
      }
      mount(body, html`<form class="stack" id="cat-form">${fields}
        <div class="foot">
          ${!isNew && !item.seed ? html`<button type="button" class="btn danger" id="f-delete">삭제</button><span class="spacer"></span>` : ""}
          <button type="button" class="btn" id="f-cancel">취소</button><button class="btn primary">저장</button></div></form>`);
      const v = (id) => ($(`#${id}`, body)?.value ?? "").trim();
      $("#f-cancel", body).onclick = close;
      const del = $("#f-delete", body);
      if (del) del.onclick = async () => {
        if (!confirm("이 항목을 지울까요?")) return;
        try { await api.del(`/admin/catalog/${encodeURIComponent(item.id)}`); close(); toast("지웠습니다."); reload(); } catch (err) { toast(err.message, true); }
      };
      $("#cat-form", body).onsubmit = async (e) => {
        e.preventDefault();
        let payload;
        if (kind === "feature") {
          payload = { title: v("f-title"), status: v("f-status"), data: { how: v("f-how"), roadmap: v("f-roadmap"), better: v("f-better"), note: v("f-note") } };
          if (isNew) Object.assign(payload, { kind, parent: v("f-parent") });
        } else if (kind === "stack") {
          payload = { title: v("f-title"), category: v("f-category"), status: v("f-status"),
            data: { role: v("f-role"), package: v("f-package"), license: v("f-license"), where: v("f-where"), why: v("f-why"), url: v("f-url") } };
          if (isNew) payload.kind = kind;
        } else {
          payload = { title: v("f-title"), category: v("f-category"),
            data: { summary: v("f-summary"), takeaway: v("f-takeaway"), url: v("f-url"), links: v("f-links").split("\n").map((x) => x.trim()).filter(Boolean), org: v("f-org"), license: v("f-license") } };
          if (isNew) payload.kind = kind;
        }
        try {
          if (isNew) await api.post("/admin/catalog", payload);
          else await api.patch(`/admin/catalog/${encodeURIComponent(item.id)}`, payload);
          close();
          toast("저장했습니다.");
          reload();
        } catch (err) { toast(err.message, true); }
      };
    }, { wide: false });
  }

  function find(id) {
    return [...cat.features, ...cat.stack, ...cat.refs].find((x) => x.id === id);
  }

  function draw() {
    mount(box, view === "map" ? mapView() : view === "cases" ? casesView() : view === "stack" ? stackView() : refsView());
    $$("[data-stage]", box).forEach((b) => (b.onclick = () => { stage = b.dataset.stage; draw(); }));
    $$("[data-status]", box).forEach((b) => (b.onclick = () => { filter = b.dataset.status; draw(); }));
    $$("#case-mode button", box).forEach((b) => (b.onclick = () => {
      mode = b.dataset.mode;
      try { localStorage.setItem(MODE_KEY, mode); } catch { /* 무시 */ }
      draw();
    }));
    $$("[data-status-of]", box).forEach((sel) => (sel.onchange = async () => {
      try {
        const updated = await api.patch(`/admin/catalog/${encodeURIComponent(sel.dataset.statusOf)}`, { status: sel.value });
        toast(`'${updated.title}' → ${statusLabel(updated.status)}`);
        reload();
      } catch (err) { toast(err.message, true); }
    }));
    $$("[data-edit]", box).forEach((el) => {
      const open = (e) => {
        if (e.target.closest("a, select, button:not([data-edit])")) return;
        const item = find(el.dataset.edit);
        if (item) editor(item.kind, item);
      };
      el.onclick = open;
      el.onkeydown = (e) => { if (e.key === "Enter") open(e); };
    });
    $$("[data-reset]", box).forEach((b) => (b.onclick = async () => {
      try { await api.post(`/admin/catalog/${encodeURIComponent(b.dataset.reset)}/reset`); toast("기본값으로 되돌렸습니다."); reload(); } catch (err) { toast(err.message, true); }
    }));
    $$("[data-goref]", box).forEach((a) => (a.onclick = (e) => { e.preventDefault(); e.stopPropagation(); goTab("refs", a.dataset.goref); }));
    $$("[data-gocase]", box).forEach((a) => (a.onclick = (e) => { e.preventDefault(); goTab("cases", `case-${a.dataset.gocase}`); }));
    const add = { "add-feature": "feature", "add-stack": "stack", "add-ref": "ref" };
    Object.entries(add).forEach(([id, kind]) => { const b = $(`#${id}`, box); if (b) b.onclick = () => editor(kind); });
  }

  draw();
}
