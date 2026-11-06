// ③ 개인정보: 탐지 결과 검토(오탐 제외·직접 지정) → 비식별 방식 → 미리보기 → 내려받기
import { api } from "../api.js";
import { $, $$, esc, fmtBadge, fmtDate, fmtNum, html, modal, mount, raw, splitPath, toast, pageChip } from "../ui.js";

export async function render(main, { project, refreshNav }) {
  const pid = project.id;
  let data;
  let typeFilter = "";
  let showValues = false;

  async function load() {
    data = await api.get(`/projects/${pid}/pii`);
    draw();
  }

  function draw() {
    const typesFound = data.types.filter((t) => t.count);
    mount(main, html`
      <div class="page-head">
        <div>
          ${pageChip("pii")}<h1>개인정보 탐지 · 비식별화</h1>
          <p class="sub">이 PC 에서 14종을 찾았습니다. 잘못 찾은 값은 빼고 놓친 값은 지정하세요. 초안에는 주민번호·계좌·카드 번호를 남기지 않고, 외부 AI 로는 가린 글만 보냅니다. 자료를 다른 사람에게 줄 때는 가린 사본을 내려받으세요.</p>
        </div>
        <div class="actions">
          <a class="btn" href="/api/projects/${pid}/pii/export" title="다른 사람에게 자료를 줄 때만 필요합니다. 인수인계서를 만드는 데는 필요 없습니다">가린 사본 전체 내려받기(ZIP)</a>
        </div>
      </div>
      <div class="stats">
        <div class="stat"><div class="label">탐지 건수</div><div class="value">${fmtNum(data.total)}</div><div class="detail">문서 ${data.documents.filter((d) => d.count).length}개에서</div></div>
        <div class="stat"><div class="label">서로 다른 값</div><div class="value">${fmtNum(data.values.length)}</div><div class="detail">같은 값은 한 줄로 묶음</div></div>
        <div class="stat"><div class="label">검토 기록</div><div class="value">${fmtNum(data.rules.length)}</div><div class="detail">제외 ${data.rules.filter((r) => r.action === "exclude").length} · 지정 ${data.rules.filter((r) => r.action === "include").length}</div></div>
        <div class="stat"><div class="label">유형</div><div class="value">${typesFound.length}<span class="small muted"> / 14</span></div><div class="detail">발견된 유형 수</div></div>
      </div>

      <div class="card" style="margin-bottom:16px">
        <div class="card-head">
          <h2>1. 탐지 값 검토</h2>
          <div class="right">
            <label class="check small"><input type="checkbox" id="show-values" ${showValues ? "checked" : ""}> 원래 값 보기</label>
            <input class="input" id="value-filter" placeholder="값 거르기" style="width:160px;height:32px">
          </div>
        </div>
        <div class="chips" id="type-chips" style="margin-bottom:12px">
          <button class="chip ${typeFilter ? "" : "on"}" data-type="">전체 <span class="n">${data.total}</span></button>
          ${typesFound.map((t) => html`<button class="chip ${typeFilter === t.type ? "on" : ""}" data-type="${t.type}"><span class="swatch pii-${t.type}"></span>${t.label} <span class="n">${t.count}</span></button>`)}
        </div>
        <div id="values"></div>
      </div>

      <div class="grid-2" style="margin-bottom:16px">
        <div class="card">
          <div class="card-head"><h2>2. 놓친 값 직접 지정</h2></div>
          <form class="stack" id="include-form">
            <div class="row">
              <select class="select input" id="inc-type" style="width:150px">${data.types.map((t) => html`<option value="${t.type}">${t.label}</option>`)}</select>
              <input class="input" id="inc-value" placeholder="예: 홍길동, 010-0000-0000" style="flex:1" maxlength="300" required>
              <button class="btn primary">지정</button>
            </div>
            <p class="tiny muted">지정한 값은 프로젝트의 모든 문서에서 찾아 개인정보로 처리합니다. 원문 보기에서 글자를 끌어 선택해도 지정할 수 있습니다.</p>
          </form>
          <hr class="sep">
          <h3 style="margin-bottom:8px">검토 기록</h3>
          ${data.rules.length ? html`<div class="table-wrap"><table class="tbl">
            <thead><tr><th>처리</th><th>유형</th><th>값</th><th>날짜</th><th></th></tr></thead>
            <tbody>${data.rules.map((r) => html`<tr>
              <td>${r.action === "exclude" ? html`<span class="badge muted">개인정보 아님</span>` : html`<span class="badge warn">개인정보 지정</span>`}</td>
              <td>${r.label}</td><td class="mono">${showValues ? r.value : r.masked}</td><td class="tiny nowrap">${fmtDate(r.created_at)}</td>
              <td><button class="btn sm ghost" data-undo="${r.id}">되돌리기</button></td></tr>`)}</tbody></table></div>`
            : html`<p class="small muted">아직 없습니다.</p>`}
        </div>
        <div class="card">
          <div class="card-head"><h2>3. 비식별 방식</h2><div class="right"><button class="btn sm primary" id="save-policy">저장</button></div></div>
          <div class="table-wrap"><table class="tbl">
            <thead><tr><th>유형</th><th>방식</th><th>예시</th></tr></thead>
            <tbody>${data.types.map((t) => html`<tr>
              <td class="nowrap"><span class="swatch pii-${t.type}"></span>${t.label} ${t.count ? html`<span class="faint tiny">${t.count}</span>` : ""}</td>
              <td><select class="select input" data-policy="${t.type}" style="height:30px">
                ${Object.entries(data.methods).map(([k, l]) => html`<option value="${k}" ${data.policy[t.type] === k ? "selected" : ""}>${l}</option>`)}
              </select></td>
              <td class="tiny muted">${example(t.type, data.policy[t.type], t.label)}</td></tr>`)}</tbody>
          </table></div>
        </div>
      </div>

      <div class="card">
        <div class="card-head"><h2>4. 문서별 비식별본</h2><span class="muted small">엑셀·CSV 는 같은 형식, PDF 는 검게 칠한 PDF, 한글·워드·ODT·PPTX 는 한글(HWPX), 그 밖은 텍스트로 만듭니다. 파일 이름의 이름·번호도 바꿉니다.</span></div>
        <div class="table-wrap"><table class="tbl">
          <thead><tr><th>문서</th><th>형식</th><th class="num">개인정보</th><th></th></tr></thead>
          <tbody>${data.documents.map((d) => {
            const [dir, name] = splitPath(d.rel_path);
            return html`<tr>
              <td><div class="filename">${name}</div><div class="path">${dir}</div></td>
              <td>${fmtBadge(d.ext)}</td>
              <td class="num">${d.count ? html`<span class="badge warn">${d.count}</span>` : html`<span class="faint">0</span>`}</td>
              <td class="right-align nowrap">
                <button class="btn sm" data-preview="${d.id}">미리보기</button>
                <a class="btn sm" href="/api/documents/${d.id}/deidentified">내려받기</a>
              </td></tr>`;
          })}</tbody>
        </table></div>
      </div>
      <div class="next-step" style="margin-top:20px"><div><b>다 살펴봤으면</b><span class="muted"> — 다음은 인수인계서 초안입니다.</span></div>
        <a class="btn primary" href="#/p/${pid}/handover">인수인계서로 →</a></div>`);
    drawValues();
    bind();
  }

  function drawValues() {
    const q = ($("#value-filter")?.value || "").trim();
    const rows = data.values.filter((v) => (!typeFilter || v.type === typeFilter) && (!q || v.value.includes(q) || v.masked.includes(q)));
    const method = { rule: "규칙", name_pass: "이름 재탐지", manual: "사람 지정" };
    mount($("#values"), rows.length ? html`
      <div class="table-wrap" style="max-height:440px;overflow:auto"><table class="tbl">
        <thead><tr><th>유형</th><th>값</th><th class="num">건수</th><th class="num">문서</th><th>탐지 방법</th><th></th></tr></thead>
        <tbody>${rows.map((v) => html`<tr>
          <td class="nowrap"><span class="badge pii-${v.type}">${v.label}</span></td>
          <td class="mono">${showValues ? v.value : v.masked}</td>
          <td class="num">${v.count}</td><td class="num">${v.documents}</td>
          <td class="tiny muted">${v.methods.map((m) => method[m] || m).join(", ")}</td>
          <td class="right-align"><button class="btn sm danger" data-exclude="${v.sample_id}" title="이 값을 프로젝트 전체에서 개인정보로 보지 않습니다">개인정보 아님</button></td>
        </tr>`)}</tbody></table></div>` : html`<div class="empty">해당하는 값이 없습니다.</div>`);
    $$("[data-exclude]").forEach((b) => (b.onclick = () => rule({ action: "exclude", finding_id: Number(b.dataset.exclude) })));
  }

  async function rule(payload) {
    try {
      data = await api.post(`/projects/${pid}/pii/rules`, payload);
      toast("반영했습니다(프로젝트 전체 다시 탐지).");
      draw();
      refreshNav();
    } catch (err) { toast(err.message, true); }
  }

  function bind() {
    $$("#type-chips .chip").forEach((c) => (c.onclick = () => {
      typeFilter = c.dataset.type;
      $$("#type-chips .chip").forEach((x) => x.classList.toggle("on", x === c));
      drawValues();
    }));
    $("#value-filter").oninput = () => drawValues();
    $("#show-values").onchange = (e) => { showValues = e.target.checked; draw(); };
    $("#include-form").onsubmit = (e) => {
      e.preventDefault();
      rule({ action: "include", pii_type: $("#inc-type").value, value: $("#inc-value").value });
    };
    $$("[data-undo]").forEach((b) => (b.onclick = async () => {
      try {
        data = await api.del(`/projects/${pid}/pii/rules/${b.dataset.undo}`);
        toast("되돌렸습니다.");
        draw();
        refreshNav();
      } catch (err) { toast(err.message, true); }
    }));
    $("#save-policy").onclick = async () => {
      const policy = {};
      $$("[data-policy]").forEach((s) => (policy[s.dataset.policy] = s.value));
      try {
        data = await api.put(`/projects/${pid}/pii/policy`, { policy });
        toast("비식별 방식을 저장했습니다.");
        draw();
      } catch (err) { toast(err.message, true); }
    };
    $$("[data-preview]").forEach((b) => (b.onclick = () => preview(Number(b.dataset.preview))));
  }

  async function preview(did) {
    const doc = await api.get(`/documents/${did}?deid=true`);
    modal(`미리보기 — ${doc.filename}`, (body, close) => {
      const marked = (s) => {
        let out = "", pos = 0;
        for (const m of s.pii) {
          if (m.start < pos) continue;
          out += esc(s.text.slice(pos, m.start)) + `<mark class="pii pii-${m.type}">${esc(s.text.slice(m.start, m.end))}</mark>`;
          pos = m.end;
        }
        return out + esc(s.text.slice(pos));
      };
      const segs = doc.segments.filter((s) => s.pii.length);
      mount(body, html`
        <p class="small muted" style="margin-bottom:10px">개인정보가 있는 ${segs.length}개 단위만 보여 줍니다(전체 ${doc.segments.length}개).</p>
        <div class="compare">
          <div class="col"><h3>원문</h3>${segs.map((s) => html`<div class="line"><span class="tiny faint">${s.label}</span><br>${raw(marked(s))}</div>`)}</div>
          <div class="col"><h3>비식별</h3>${segs.map((s) => html`<div class="line"><span class="tiny faint">${s.label}</span><br>${raw(esc(s.deid_text).replace(/\[[^\[\]]{1,12}\]/g, (m) => `<span class="deid-token">${m}</span>`))}</div>`)}</div>
        </div>
        <div class="foot"><a class="btn" href="#/p/${pid}/doc/${did}">원문 보기 화면으로</a><a class="btn primary" href="/api/documents/${did}/deidentified">내려받기</a><button class="btn" id="pv-close">닫기</button></div>`);
      $("#pv-close", body).onclick = close;
      body.querySelector('a[href^="#"]').addEventListener("click", close);
    }, { wide: true });
  }

  await load();
}

function example(type, method, label) {
  const sample = { PERSON: "홍길동", MOBILE: "010-0000-1234", PHONE: "031-000-1234", EMAIL: "hong@example.kr", RRN: "900101-1******",
    FRN: "900101-5******", ACCOUNT: "123-456-7890", CARD: "1234-5678-9012-3456", PASSPORT: "M12345678", DRIVER: "11-22-333333-44",
    BIZNO: "123-45-67890", CAR: "12가 3456", IP: "10.0.0.1", ADDRESS: "서울특별시 ○○구 ○○로 12" }[type] || "";
  return { keep: sample, redact: `[${label}]`, pseudonym: type === "PERSON" ? "[인물1]" : `[${label}1]`,
    mask: { PERSON: "홍*동", MOBILE: "010-****-1234", PHONE: "031-***-1234", EMAIL: "h***@example.kr" }[type] || "일부를 *로" }[method] || "";
}
