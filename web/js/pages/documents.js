// ① 자료 투입·문서: 폴더째 올리기(선택·끌어놓기·ZIP) → 처리 진행률 → 문서 목록
import { api, waitJob } from "../api.js";
import { $, $$, fmtBadge, fmtBytes, fmtNum, html, mount, progressBar, splitPath, statusBadge, toast } from "../ui.js";

const SUPPORTED = new Set(["hwp", "hwpx", "pdf", "xlsx", "xlsm", "xls", "csv", "docx", "txt", "md", "eml", "zip"]);
const BATCH_BYTES = 16 * 1024 * 1024;
const BATCH_FILES = 40;

export async function render(main, { project, refreshNav }) {
  const pid = project.id;
  let picked = [];
  let filter = "all";
  let docs = [];
  let stopped = false;

  mount(main, html`
    <div class="page-head">
      <div>
        <h1>자료 투입 · 문서</h1>
        <p class="sub">업무 폴더를 통째로 올리면 하위 파일(HWP·HWPX·PDF·엑셀·워드·텍스트·메일)을 추출하고, 개인정보를 찾고, 검색용 벡터를 만듭니다.</p>
      </div>
      <div class="actions">
        <a class="btn" href="/api/projects/${pid}/markdown?deid=true" title="표·제목을 살린 마크다운(개인정보 가림) — 다른 AI 도구에 넣거나 후임자가 읽기 좋게">마크다운 ZIP(비식별)</a>
        <button class="btn" id="reprocess" title="모든 문서를 처음부터 다시 추출합니다">전체 다시 처리</button>
        <button class="btn danger" id="delete-project">프로젝트 삭제</button>
      </div>
    </div>
    <div id="stats"></div>
    <div class="card" style="margin-bottom:16px">
      <div class="dropzone" id="dropzone">
        <div class="big">업무 폴더를 여기에 끌어다 놓으세요</div>
        <div class="muted small">하위 폴더까지 모두 읽습니다 · ZIP 도 됩니다 · 원본 파일은 바뀌지 않습니다(읽기 전용)</div>
        <div class="row">
          <button class="btn primary" id="pick-folder">폴더 선택</button>
          <button class="btn" id="pick-files">파일 선택(ZIP 포함)</button>
        </div>
        <input type="file" id="folder-input" webkitdirectory directory multiple hidden>
        <input type="file" id="file-input" multiple hidden>
        <div id="pick-summary" class="pick-summary"></div>
      </div>
      <div id="job" style="margin-top:12px"></div>
    </div>
    <div class="card">
      <div class="card-head">
        <h2>문서</h2>
        <div class="tabs" id="doc-tabs"></div>
        <div class="right"><input class="input" id="doc-filter" placeholder="파일 이름으로 거르기" style="width:220px"></div>
      </div>
      <div id="doc-table"></div>
    </div>`);

  const showPicked = () => {
    const box = $("#pick-summary");
    if (!picked.length) return mount(box, "");
    const byExt = {};
    let size = 0;
    for (const { file, path } of picked) {
      const ext = (path.split(".").pop() || "").toLowerCase();
      byExt[ext] = (byExt[ext] || 0) + 1;
      size += file.size;
    }
    const supported = picked.filter(({ path }) => SUPPORTED.has((path.split(".").pop() || "").toLowerCase())).length;
    const root = picked[0].path.split("/")[0];
    mount(box, html`
      <hr class="sep">
      <div class="row"><b>${picked.length}개 파일</b><span class="muted">· ${fmtBytes(size)}</span>
        ${picked.some((p) => p.path.includes("/")) ? html`<span class="muted">· 최상위 폴더 '${root}'</span>` : ""}</div>
      <div class="chips" style="margin-top:8px">
        ${Object.entries(byExt).sort((a, b) => b[1] - a[1]).map(([ext, n]) => html`<span class="badge ${SUPPORTED.has(ext) ? "fmt fmt-" + ext : "muted"}">${ext || "확장자 없음"} ${n}</span>`)}
      </div>
      <p class="small muted" style="margin-top:8px">처리 대상 ${supported}개 · 나머지(이미지·임시파일·산출물 폴더 등)는 목록에 '제외'로 남깁니다.</p>
      <div class="row" style="margin-top:10px">
        <button class="btn primary" id="do-upload">올리고 처리 시작</button>
        <button class="btn ghost" id="cancel-pick">취소</button>
      </div>`);
    $("#do-upload").onclick = () => upload();
    $("#cancel-pick").onclick = () => { picked = []; showPicked(); };
  };

  const setPicked = (list) => {
    picked = list.filter(({ file }) => file.size >= 0);
    if (!picked.length) toast("올릴 파일이 없습니다.", true);
    showPicked();
  };

  // 폴더·파일 선택
  $("#pick-folder").onclick = () => $("#folder-input").click();
  $("#pick-files").onclick = () => $("#file-input").click();
  $("#folder-input").onchange = (e) => setPicked([...e.target.files].map((f) => ({ file: f, path: f.webkitRelativePath || f.name })));
  $("#file-input").onchange = (e) => setPicked([...e.target.files].map((f) => ({ file: f, path: f.name })));

  // 끌어놓기(폴더 포함)
  const dz = $("#dropzone");
  dz.ondragover = (e) => { e.preventDefault(); dz.classList.add("over"); };
  dz.ondragleave = () => dz.classList.remove("over");
  dz.ondrop = async (e) => {
    e.preventDefault();
    dz.classList.remove("over");
    // DataTransfer 항목은 이벤트가 끝나면 사라지므로 먼저 entry 로 바꿔 둔다.
    const entries = [...e.dataTransfer.items].filter((i) => i.kind === "file").map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
    const files = entries.length ? await walkEntries(entries) : [...e.dataTransfer.files].map((f) => ({ file: f, path: f.name }));
    setPicked(files);
  };

  async function upload() {
    const batches = [];
    let cur = [], bytes = 0;
    for (const item of picked) {
      if (cur.length && (bytes + item.file.size > BATCH_BYTES || cur.length >= BATCH_FILES)) {
        batches.push(cur);
        cur = []; bytes = 0;
      }
      cur.push(item);
      bytes += item.file.size;
    }
    if (cur.length) batches.push(cur);
    const total = picked.reduce((s, p) => s + p.file.size, 0) || 1;
    let sent = 0;
    const sum = { added: 0, updated: 0, unchanged: 0, skipped: 0, too_big: [] };
    mount($("#pick-summary"), "");
    try {
      for (const [i, batch] of batches.entries()) {
        const form = new FormData();
        for (const { file, path } of batch) {
          form.append("files", file, file.name);
          form.append("paths", path);
        }
        const batchBytes = batch.reduce((s, p) => s + p.file.size, 0);
        const r = await api.upload(`/projects/${pid}/files`, form, (p) => showJob({
          status: "running", progress: (sent + p * batchBytes) / total * 0.98,
          message: `파일 올리는 중 (${i + 1}/${batches.length}묶음)`,
        }, "업로드"));
        sent += batchBytes;
        for (const k of ["added", "updated", "unchanged", "skipped"]) sum[k] += r[k];
        sum.too_big.push(...r.too_big);
      }
      picked = [];
      toast(`새 문서 ${sum.added} · 바뀐 문서 ${sum.updated} · 같은 문서 ${sum.unchanged} · 제외 ${sum.skipped}`);
      if (sum.too_big.length) toast(`크기 제한으로 건너뜀: ${sum.too_big.join(", ")}`, true);
      const { job } = await api.post(`/projects/${pid}/process`);
      await follow(job);
    } catch (err) {
      toast(err.message, true);
      showJob(null);
    }
  }

  function showJob(job, title = "처리") {
    const box = $("#job");
    if (!box) return;
    if (!job) return mount(box, "");
    const done = job.status === "done";
    mount(box, html`
      <div class="job">
        <div class="row"><b>${title}</b>${statusBadge(job.status)}<span class="spacer"></span><span class="small muted">${Math.round((job.progress || 0) * 100)}%</span></div>
        ${progressBar(job.progress, done)}
        <div class="msg">${job.message}</div>
      </div>`);
  }

  async function follow(job) {
    showJob(job);
    const final = await waitJob(job.id, (j) => (stopped ? false : showJob(j)), 700);
    if (stopped) return;
    if (final.status === "failed") toast(`처리 실패: ${final.message}`, true);
    else toast(final.message || "처리 완료");
    await loadDocs();
    refreshNav();
  }

  async function loadDocs() {
    const [p, list] = await Promise.all([api.get(`/projects/${pid}`), api.get(`/projects/${pid}/documents`)]);
    docs = list;
    renderStats(p.stats);
    renderTable();
    return p;
  }

  function renderStats(s) {
    mount($("#stats"), html`
      <div class="stats">
        <div class="stat"><div class="label">문서</div><div class="value">${fmtNum(s.documents)}</div>
          <div class="detail">처리 ${s.done} · 제외 ${s.skipped} · 실패 ${s.failed}${s.pending ? ` · 대기 ${s.pending}` : ""}</div></div>
        <div class="stat"><div class="label">검색 청크</div><div class="value">${fmtNum(s.chunks)}</div><div class="detail">문단·표 행을 묶은 검색 단위</div></div>
        <div class="stat"><div class="label">벡터</div><div class="value">${fmtNum(s.vectors)}</div><div class="detail">${s.chunks ? Math.round(100 * s.vectors / s.chunks) : 0}% 계산됨</div></div>
        <div class="stat"><div class="label">개인정보</div><div class="value">${fmtNum(s.pii)}</div><div class="detail"><a href="#/p/${pid}/pii">검토하기 →</a></div></div>
      </div>`);
  }

  function renderTable() {
    const counts = { all: docs.length, done: 0, failed: 0, skipped: 0, pending: 0 };
    docs.forEach((d) => (counts[d.status] = (counts[d.status] || 0) + 1));
    const tabs = [["all", "전체"], ["done", "완료"], ["failed", "실패"], ["skipped", "제외"], ["pending", "대기"]];
    mount($("#doc-tabs"), html`${tabs.filter(([k]) => k === "all" || counts[k]).map(([k, label]) =>
      html`<button class="${filter === k ? "on" : ""}" data-tab="${k}">${label} ${counts[k]}</button>`)}`);
    $$("#doc-tabs button").forEach((b) => (b.onclick = () => { filter = b.dataset.tab; renderTable(); }));
    const q = ($("#doc-filter")?.value || "").trim().toLowerCase();
    const rows = docs.filter((d) => (filter === "all" || d.status === filter) && (!q || d.rel_path.toLowerCase().includes(q)));
    if (!docs.length) return mount($("#doc-table"), html`<div class="empty">아직 올린 자료가 없습니다. 위에서 업무 폴더를 올리세요.</div>`);
    mount($("#doc-table"), html`
      <div class="table-wrap"><table class="tbl">
        <thead><tr><th>파일</th><th>형식</th><th>상태</th><th class="num">추출 단위</th><th class="num">개인정보</th><th class="num">크기</th></tr></thead>
        <tbody>${rows.map((d) => {
          const [dir, name] = splitPath(d.rel_path);
          const clickable = d.status === "done";
          return html`<tr class="${clickable ? "clickable" : ""}" data-did="${clickable ? d.id : ""}">
            <td><div class="filename">${name}</div><div class="path">${dir}</div>
              ${d.error ? html`<div class="small" style="color:var(--fail)">${d.error}</div>` : ""}
              ${d.warnings.length ? html`<div class="small" style="color:var(--warn)">${d.warnings.join(" · ")}</div>` : ""}</td>
            <td>${fmtBadge(d.ext)}</td>
            <td>${statusBadge(d.status)}</td>
            <td class="num">${d.segment_count ? fmtNum(d.segment_count) : ""}</td>
            <td class="num">${d.pii_count ? html`<span class="badge warn">${d.pii_count}</span>` : ""}</td>
            <td class="num">${fmtBytes(d.size)}</td>
          </tr>`;
        })}</tbody>
      </table></div>`);
    $$("#doc-table tr[data-did]").forEach((tr) => {
      if (tr.dataset.did) tr.onclick = () => (location.hash = `#/p/${pid}/doc/${tr.dataset.did}`);
    });
  }

  $("#doc-filter").oninput = () => renderTable();
  $("#reprocess").onclick = async () => {
    if (!confirm("모든 문서를 처음부터 다시 추출합니다. 계속할까요?")) return;
    try {
      const { job } = await api.post(`/projects/${pid}/reprocess`);
      await follow(job);
    } catch (err) { toast(err.message, true); }
  };
  $("#delete-project").onclick = async () => {
    if (!confirm(`'${project.name}' 프로젝트와 올린 자료를 모두 지웁니다. 되돌릴 수 없습니다. 계속할까요?`)) return;
    try {
      await api.del(`/projects/${pid}`);
      toast("삭제했습니다.");
      location.hash = "#/";
    } catch (err) { toast(err.message, true); }
  };

  const p = await loadDocs();
  if (p.job) follow(p.job);
  return () => { stopped = true; };
}

async function walkEntries(entries) {
  const out = [];
  async function walk(entry, prefix) {
    if (entry.isFile) {
      const file = await new Promise((res, rej) => entry.file(res, rej));
      out.push({ file, path: prefix + file.name });
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise((res, rej) => reader.readEntries(res, rej));
        if (!batch.length) break;
        for (const e of batch) await walk(e, `${prefix}${entry.name}/`);
      }
    }
  }
  for (const e of entries) await walk(e, "");
  return out;
}
