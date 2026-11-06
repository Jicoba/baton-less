// 문서 비교(신구대조): 왼쪽(이전) ↔ 오른쪽(이후)을 문단·표 행 단위로 맞대고, 바뀐 글자와 표 칸을 강조한다
import { api } from "../api.js";
import { $, $$, esc, fmtBadge, html, mount, raw, toast, pageChip } from "../ui.js";

const OP = { change: ["warn", "바뀜"], insert: ["ok", "더해짐"], delete: ["fail", "빠짐"], equal: ["muted", "같음"] };

function spans(list) {
  return list.map(([op, text]) => (op === "eq" ? esc(text) : `<mark class="${op}">${esc(text)}</mark>`)).join("");
}

export async function render(main, { params, query }) {
  const [pid, a, b] = params;
  let deid = query.get("deid") === "1";
  let onlyChanges = query.get("all") !== "1";

  async function load() {
    mount(main, html`<div class="loading">비교하는 중…</div>`);
    try {
      const res = await api.get(`/documents/${a}/compare/${b}?deid=${deid}`);
      draw(res);
    } catch (err) {
      mount(main, html`<div class="notice fail">${err.message} <a href="#/p/${pid}">문서 목록</a></div>`);
    }
  }

  function side(row, key, op) {
    const s = row[key];
    if (!s) return `<div class="side blank" aria-hidden="true"></div>`;
    const body = s.spans ? spans(s.spans) : esc(s.text);
    const cells = key === "right" && row.cells?.length
      ? `<div class="cells-changed">바뀐 칸: ${row.cells.map((c) => `${esc(c.column)} ${esc(c.old || "(빈칸)")} → ${esc(c.new || "(빈칸)")}`).join(" · ")}</div>` : "";
    return `<div class="side ${op}"><span class="loc">${esc(s.label)}</span>${body}${cells}</div>`;
  }

  function draw(res) {
    const c = res.counts;
    const rows = onlyChanges ? res.rows.filter((r) => r.op !== "equal") : res.rows;
    const sync = () => history.replaceState(null, "", `#/p/${pid}/compare/${a}/${b}?deid=${deid ? 1 : 0}&all=${onlyChanges ? 0 : 1}`);
    sync();
    mount(main, html`
      <div class="page-head">
        <div style="min-width:0">
          <div class="small"><a href="#/p/${pid}/doc/${b}">← 문서로</a> · <a href="#/p/${pid}">문서 목록</a></div>
          ${pageChip("compare")}<h1 style="margin-top:6px">문서 비교(신구대조)</h1>
          <p class="sub">문단·표 행을 맞대고 바뀐 글자(<mark class="del">빠진 글자</mark> <mark class="ins">더한 글자</mark>)와 바뀐 표 칸을 보여 줍니다. 비슷한 정도 ${Math.round(res.similarity * 100)}%</p>
        </div>
        <div class="actions">
          <button class="btn" id="swap" title="왼쪽·오른쪽 바꾸기">⇄ 좌우 바꾸기</button>
          <div class="tabs" id="deid-tabs"><button class="${deid ? "" : "on"}" data-v="0">원문</button><button class="${deid ? "on" : ""}" data-v="1">비식별</button></div>
        </div>
      </div>
      <div class="card" style="margin-bottom:12px">
        <div class="row small">
          ${["change", "insert", "delete", "equal"].map((k) => html`<span class="badge ${OP[k][0]}">${OP[k][1]} ${c[k]}</span>`)}
          <span class="spacer"></span>
          <label class="check"><input type="checkbox" id="only-changes" ${onlyChanges ? "checked" : ""}> 바뀐 곳만 보기</label>
        </div>
      </div>
      <div class="diff">
        <div class="side head">${fmtBadge(res.left.ext)} 이전: ${res.left.rel_path}</div>
        <div class="side head">${fmtBadge(res.right.ext)} 이후: ${res.right.rel_path}</div>
        ${raw(rows.map((r) => side(r, "left", r.op) + side(r, "right", r.op)).join(""))}
      </div>
      ${rows.length ? "" : html`<div class="empty">바뀐 곳이 없습니다.</div>`}`);
    $("#swap").onclick = () => { location.hash = `#/p/${pid}/compare/${b}/${a}?deid=${deid ? 1 : 0}`; };
    $$("#deid-tabs button").forEach((btn) => (btn.onclick = () => { deid = btn.dataset.v === "1"; load(); }));
    $("#only-changes").onchange = (e) => { onlyChanges = e.target.checked; draw(res); };
  }

  if (a === b) toast("같은 문서입니다.", true);
  await load();
}
