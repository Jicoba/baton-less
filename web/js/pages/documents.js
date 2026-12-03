// ① 자료 투입·문서: 폴더째 올리기(선택·끌어놓기·ZIP) → 처리 진행률 → 문서 목록
import { api, waitJob } from "../api.js";
import { aiLock, capabilities } from "../ai.js";
import { packageDialog } from "../handoff.js";
import { featurePreview } from "../explain.js";
import { jobTitle } from "../jobs.js";
import { openPreview } from "../preview.js";
import { $, $$, fmtBadge, fmtBytes, fmtNum, html, icon, modal, mount, progressBar, splitPath, stackBar, statusBadge, toast, pageChip, docIcon, toneOf } from "../ui.js";
import { go } from "../nav.js";

const MB = 1024 * 1024;
const KINDS = { official: ["info", "공식문서"], memo: ["warn", "개인메모"], reference: ["ready", "참고자료"], email: ["muted", "업무메일"],
  external: ["outline", "외부자료"], unknown: ["muted", "미분류"] };
const BATCH_BYTES = 16 * 1024 * 1024;
const BATCH_FILES = 40;
const SKIP_BATCH = 1000;
const MANY_FILES = 1000; // 이보다 많으면 처리 시간이 길다고 미리 알린다
const FEW_DOCS = 12; // 이보다 많으면 문서 카드에서 첫 폴더만 펼쳐 둔다

// 서버(config.yaml ingest)와 같은 규칙으로 미리 거른다 — 지원하지 않는 파일은 내용을 보내지 않는다.
const globRe = (pat) => new RegExp(`^${pat.replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".")}$`, "i");
function skipReason(path, size, rules) {
  const parts = path.split("/");
  const dirs = new Set(rules.exclude_dirs.map((d) => d.toLowerCase()));
  const dir = parts.slice(0, -1).find((d) => dirs.has(d.toLowerCase()));
  if (dir) return `제외 폴더(${dir})`;
  const name = parts.at(-1);
  if (rules.exclude_files.some((pat) => globRe(pat).test(name))) return "임시·시스템 파일";
  const ext = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
  if (!rules.extensions.includes(ext)) return ext ? `지원하지 않는 형식(.${ext})` : "확장자 없음";
  const limit = ext === "zip" ? rules.max_upload_mb : rules.max_file_mb;
  if (size > limit * MB) return `크기 제한(${limit}MB) 초과`;
  return "";
}
const reasonGroup = (r) => r.replace(/\(.*\)/, "").trim();
// 장치를 빼거나 권한이 없으면 읽기에서 실패한다(외장 디스크·USB).
const readable = async (file) => { try { await file.slice(0, 1).arrayBuffer(); return true; } catch { return false; } };

export async function render(main, { project, refreshNav, saved, keepView }) {
  const pid = project.id;
  let picked = [];
  let filter = saved?.filter || "all";  // 문서 표의 상태 탭(뒤로 오면 보던 탭)
  keepView?.(() => ({ filter }));
  let docs = [];
  let stopped = false;

  mount(main, html`
    <div class="page-head">
      <div>
        ${pageChip("documents")}<h1>자료</h1>
        <p class="sub">업무 폴더를 통째로 올리면 하위 파일(한글·PDF·엑셀·워드·ODT·PPTX·텍스트·메일·그림)의 내용을 읽고, 개인정보를 찾고, 검색을 준비합니다.</p>
      </div>
      <div class="actions">
        <button class="btn" id="move-pkg" title="원본·인수인계서(버전 기록)·질의응답·질문함을 한 파일(.baton.zip)로 — 후임자 PC 의 [전임자에게 받은 파일 열기]로 엽니다" data-result="담을 것을 고르는 창이 열리고, 확인하면 .baton.zip 한 파일을 내려받습니다">다른 PC 로 옮기기</button>
        <a class="btn" href="/api/projects/${pid}/markdown?deid=true" title="표·제목을 살린 글 파일(.md, 개인정보 가림) — 다른 AI 도구에 넣거나 읽기 좋게" data-result="문서마다 개인정보를 가린 .md 파일이 든 ZIP 을 바로 내려받습니다">개인정보 가린 글 묶음(ZIP)</a>
        <button class="btn" id="reprocess" title="모든 문서를 처음부터 다시 추출합니다" data-result="추출 · 분류 · 개인정보 찾기 · 검색 준비를 새로 합니다(원본은 그대로)">전체 다시 처리</button>
        <button class="btn danger" id="delete-project">프로젝트 삭제</button>
      </div>
    </div>
    <div id="next-step"></div>
    <div id="stats"></div>
    <div class="card" style="margin-bottom:20px">
      <div class="dropzone" id="dropzone">
        ${icon("upload", "drop-ico")}
        <div class="big">업무 폴더를 여기에 끌어다 놓으세요</div>
        <div class="muted small">하위 폴더까지 모두 읽습니다 · ZIP 도 됩니다 · USB·외장 디스크도 됩니다(드라이브 전체보다 업무 폴더를 고르세요) · 원본 파일은 바뀌지 않습니다(읽기 전용)</div>
        <div class="tiny faint" style="margin-top:2px">지원하는 형식만 보내고 나머지는 목록에만 남깁니다 · 내용 읽기·개인정보 찾기·검색 준비는 이 PC 에서 AI 없이 합니다(AI 는 초안·질의응답에서 누를 때만)</div>
        <div class="tiny faint" id="limits" style="margin-top:4px"></div>
        <div class="row">
          <button class="btn primary" id="pick-folder" data-result="고른 폴더의 파일 수 · 형식 · 제외할 파일 요약이 먼저 나오고, [올리고 처리 시작]을 눌러야 올라갑니다">폴더 선택</button>
          <button class="btn" id="pick-files" data-result="고른 파일(ZIP 은 풀어서)의 요약이 먼저 나옵니다">파일 선택(ZIP 포함)</button>
          <button class="btn ghost" id="pick-docsys" title="기관 문서관리시스템 API 에서 기록물을 골라 가져옵니다(연계 구조 — 모의 시스템)">문서시스템에서 가져오기</button>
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
        <div class="tabs" id="doc-view" role="group" aria-label="보기 방식"></div>
        <div class="right"><button class="btn sm" id="classify-ai" title="규칙 분류가 '미분류'이거나 확신이 낮은 문서만 AI 가 다시 판정합니다(사람이 정한 분류는 그대로)" data-result="문서 카드의 성격 표시(공식문서 · 개인메모 · 참고자료 · 메일)가 고쳐집니다">${icon("spark")}AI 로 분류 보정</button>
          <input class="input" id="doc-filter" placeholder="파일 이름으로 거르기" style="width:220px"></div>
      </div>
      <div id="classify-note"></div>
      <div id="doc-table"></div>
    </div>`);

  let rules = null;
  let skipped = [];

  const showPicked = () => {
    const box = $("#pick-summary");
    if (!picked.length && !skipped.length) return mount(box, "");
    const sum = (list) => list.reduce((n, p) => n + p.file.size, 0);
    const size = sum(picked), skippedSize = sum(skipped);
    const byExt = {}, byReason = {}, byDir = {};
    for (const { file, path } of picked) {
      const ext = (path.split(".").pop() || "").toLowerCase();
      byExt[ext] = (byExt[ext] || 0) + 1;
      const dir = path.split("/").slice(0, -1).slice(0, 2).join("/") || "(맨 위)";
      byDir[dir] = byDir[dir] || { n: 0, size: 0 };
      byDir[dir].n += 1;
      byDir[dir].size += file.size;
    }
    for (const { reason } of skipped) byReason[reasonGroup(reason)] = (byReason[reasonGroup(reason)] || 0) + 1;
    const bigDirs = Object.entries(byDir).sort((x, y) => y[1].size - x[1].size).slice(0, 5);
    const first = (picked[0] || skipped[0]).path;
    const root = first.includes("/") ? first.split("/")[0] : "";
    // 막을 일: 프로젝트 총량 · 파일 수 · 디스크 여유
    const stops = [];
    if (rules.max_project_mb && rules.stored_mb + size / MB > rules.max_project_mb) {
      stops.push(`이 프로젝트에 더 저장할 수 있는 양은 ${fmtNum(Math.max(0, Math.floor(rules.max_project_mb - rules.stored_mb)))}MB 입니다(한도 ${fmtNum(rules.max_project_mb)}MB). 하위 폴더만 고르거나 설치한 분에게 한도를 늘려 달라고 하세요.`);
    }
    if (rules.max_files && rules.files + picked.length > rules.max_files) {
      stops.push(`이 서버는 프로젝트 하나에 파일 ${fmtNum(rules.max_files)}개까지 처리합니다(지금 ${fmtNum(rules.files)}개).`);
    }
    if (rules.disk_free_mb != null && rules.disk_free_mb - size / MB < rules.disk_reserve_mb) {
      stops.push(`디스크 여유가 부족합니다(남은 ${fmtNum(rules.disk_free_mb)}MB). 저장한 뒤에도 ${fmtNum(rules.disk_reserve_mb)}MB 는 남아야 합니다.`);
    }
    const many = picked.length > MANY_FILES;
    mount(box, html`
      <hr class="sep">
      <div class="row"><b>올릴 파일 ${fmtNum(picked.length)}개</b><span class="muted">· ${fmtBytes(size)}</span>
        ${root ? html`<span class="muted">· 최상위 폴더 '${root}'</span>` : ""}</div>
      <div class="chips" style="margin-top:8px">
        ${Object.entries(byExt).sort((x, y) => y[1] - x[1]).map(([ext, n]) => html`<span class="badge fmt fmt-${ext}">${ext} ${fmtNum(n)}</span>`)}
      </div>
      ${skipped.length ? html`<p class="small muted" style="margin-top:8px">제외 ${fmtNum(skipped.length)}개 · ${fmtBytes(skippedSize)} — 내용은 보내지 않고 문서 목록에 '제외'로만 남깁니다:
        ${Object.entries(byReason).sort((x, y) => y[1] - x[1]).map(([r, n]) => `${r} ${fmtNum(n)}`).join(" · ")}</p>` : ""}
      ${picked.length > 50 && bigDirs.length > 1 ? html`<details class="small" style="margin-top:6px"><summary class="muted">용량이 큰 폴더</summary>
        <ul class="tiny">${bigDirs.map(([d, v]) => html`<li>${d} — ${fmtNum(v.n)}개 · ${fmtBytes(v.size)}</li>`)}</ul></details>` : ""}
      ${stops.map((m) => html`<div class="notice fail small" style="margin-top:8px">${m}</div>`)}
      ${!stops.length && many ? html`<div class="notice warn small" style="margin-top:8px">파일이 ${fmtNum(picked.length)}개라 추출·검색 준비에 시간이 오래 걸립니다. 인수인계에 필요한 하위 폴더만 골라도 됩니다.</div>` : ""}
      <div class="row" style="margin-top:10px">
        <button class="btn primary" id="do-upload" ${stops.length ? "disabled" : ""}>${picked.length ? "올리고 처리 시작" : "제외 목록만 남기기"}</button>
        <button class="btn ghost" id="cancel-pick">취소</button>
      </div>`);
    $("#do-upload").onclick = () => upload();
    $("#cancel-pick").onclick = () => { picked = []; skipped = []; showPicked(); };
  };

  const setPicked = async (list) => {
    if (list.some(({ path }) => path.toLowerCase().endsWith(".baton.zip"))) {
      return toast("이 파일은 전임자가 보낸 옮기기 파일입니다. [프로젝트] 화면의 [전임자에게 받은 파일 열기]로 여세요.", true);
    }
    try {
      rules = await api.get(`/projects/${pid}/upload-rules`);
    } catch (err) { return toast(err.message, true); }
    picked = [];
    skipped = [];
    for (const item of list) {
      const reason = skipReason(item.path, item.file.size, rules);
      if (reason) skipped.push({ ...item, reason });
      else picked.push(item);
    }
    if (!picked.length && !skipped.length) toast("올릴 파일이 없습니다.", true);
    else if (!picked.length) toast("처리할 수 있는 형식의 파일이 없습니다(제외 목록만 남길 수 있음).", true);
    showPicked();
    if (picked.length) {  // 요약과 [올리고 처리 시작]이 화면 아래에 나타나므로 그리로 데려간다
      $("#pick-summary").scrollIntoView({ block: "center", behavior: "smooth" });
      toast(`파일 ${fmtNum(picked.length)}개를 골랐습니다. [올리고 처리 시작]을 눌러 주세요.`);
    }
  };

  // 폴더·파일 선택
  $("#move-pkg").onclick = () => packageDialog(pid, project.stats?.pii);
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

  function send(batch, onProgress) {
    const form = new FormData();
    for (const { file, path } of batch) {
      form.append("files", file, file.name);
      form.append("paths", path);
    }
    return api.upload(`/projects/${pid}/files`, form, onProgress);
  }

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
    const empty = { added: 0, updated: 0, unchanged: 0, skipped: 0, too_big: [] };
    const sum = { ...empty, too_big: [] };
    const unreadable = [];
    mount($("#pick-summary"), "");
    try {
      for (const [i, batch] of batches.entries()) {
        const batchBytes = batch.reduce((s, p) => s + p.file.size, 0);
        const onProgress = (p) => showJob({
          status: "running", progress: (sent + p * batchBytes) / total * 0.95,
          message: `파일 올리는 중 (${i + 1}/${batches.length}묶음)`,
        }, "업로드");
        let r;
        try {
          r = await send(batch, onProgress);
        } catch (err) {
          if (err.status !== 0) throw err; // 서버가 거절(한도 등) — 그대로 알린다
          // 연결 오류: 읽지 못하는 파일(장치 분리·권한) 때문인지 보고, 그 파일만 빼고 한 번 더 보낸다.
          const ok = [];
          for (const item of batch) (await readable(item.file) ? ok : unreadable).push(item);
          if (ok.length === batch.length) throw err;
          r = ok.length ? await send(ok, onProgress) : empty;
        }
        sent += batchBytes;
        for (const k of ["added", "updated", "unchanged", "skipped"]) sum[k] += r[k];
        sum.too_big.push(...r.too_big);
      }
      // 보내지 않은 파일은 목록에만 남긴다(제외 사유와 함께).
      const listOnly = [...skipped.map((x) => ({ path: x.path, size: x.file.size, reason: x.reason })),
        ...unreadable.map((x) => ({ path: x.path, size: x.file.size, reason: "읽지 못함(장치 분리·권한)" }))];
      for (let k = 0; k < listOnly.length; k += SKIP_BATCH) {
        showJob({ status: "running", progress: 0.96, message: `제외 목록 남기는 중 (${fmtNum(Math.min(k + SKIP_BATCH, listOnly.length))}/${fmtNum(listOnly.length)})` }, "업로드");
        const r = await api.post(`/projects/${pid}/skipped`, { files: listOnly.slice(k, k + SKIP_BATCH) });
        sum.skipped += r.skipped;
      }
      const sentAny = picked.length > unreadable.length;
      picked = [];
      skipped = [];
      toast(`새 문서 ${sum.added} · 바뀐 문서 ${sum.updated} · 같은 문서 ${sum.unchanged} · 제외 ${sum.skipped}`);
      if (sum.too_big.length) toast(`크기 제한으로 건너뜀: ${sum.too_big.join(", ")}`, true);
      if (unreadable.length) {
        const names = unreadable.slice(0, 5).map((x) => x.path.split("/").pop()).join(", ");
        toast(`읽지 못해 건너뜀 ${unreadable.length}개(장치를 뺐거나 권한 없음): ${names}${unreadable.length > 5 ? " …" : ""}`, true);
      }
      if (!sentAny) {
        showJob(null);
        await loadDocs();
        return;
      }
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
    const title = job.kind === "ingest" ? "처리" : jobTitle(job);  // 이 프로젝트에서 도는 다른 작업(초안·AI 분류 등)도 그 이름으로
    showJob(job, title);
    const final = await waitJob(job.id, (j) => (stopped ? false : showJob(j, title)), 700);
    if (stopped) return;
    if (final.status === "failed") toast(`처리 실패: ${final.message}`, true);
    else toast(final.message || "처리 완료");
    await loadDocs();
    refreshNav();
    $("#next-step")?.firstElementChild?.scrollIntoView({ block: "center", behavior: "smooth" });  // 끝났으면 다음 할 일로
  }

  async function loadDocs() {
    const [p, list, caps] = await Promise.all([api.get(`/projects/${pid}`), api.get(`/projects/${pid}/documents`), capabilities().catch(() => null)]);
    docs = list;
    $("#dropzone")?.classList.toggle("compact", docs.length > 0); // 자료가 있으면 올리기 칸을 줄여 문서 카드를 먼저 보인다
    renderStats(p.stats);
    // 처음 쓰는 사람에게 다음 할 일: 자료 처리가 끝났고 초안이 없으면 인수인계서로 이끈다
    const next = $("#next-step");
    if (next) mount(next, p.stats.done && !p.handover && !p.job ? html`<div class="next-step">
      <div><b>자료 준비가 끝났습니다</b><span class="muted"> — 문서 ${fmtNum(p.stats.done)}개를 읽었습니다.${p.stats.pii ? ` 개인정보 ${fmtNum(p.stats.pii)}건을 찾았으니 잘못 찾은 것이 있는지 살펴본 뒤 초안을 만드세요.` : ""} 초안은 AI 없이 몇 초면 됩니다.</span></div>
      <div class="row" style="gap:8px">${p.stats.pii ? html`<a class="btn" href="/p/${pid}/pii">개인정보 살펴보기</a>` : ""}<a class="btn primary" href="/p/${pid}/handover">인수인계서 초안 만들기 →</a></div></div>` : "");
    renderTable();
    const btn = $("#classify-ai");
    if (btn && caps && !caps.features.classify.available) {
      btn.disabled = true;
      btn.title = `AI 연결 필요 — ${caps.features.classify.reason}`;
      mount(btn, html`${icon("lock")}AI 로 분류 보정`);
    }
    return p;
  }

  async function classifyAI() {
    try {
      const r = await api.post(`/projects/${pid}/classify-ai`, {});
      showJob(r.job, "AI 분류");
      const final = await waitJob(r.job.id, (j) => (stopped ? false : showJob(j, "AI 분류")), 900);
      if (stopped) return;
      mount($("#job"), "");
      const c = final.result?.classify;
      toast(final.message, final.status !== "done");
      if (c) mount($("#classify-note"), html`<div class="notice small" style="margin-bottom:12px">AI 가 ${c.checked}개 문서를 판정해 ${c.changed.length}개를 바꿨습니다.
        ${c.changed.slice(0, 6).map((x) => html`<div class="tiny">· ${x.filename}: ${x.before} → <b>${x.after}</b> — ${x.reason}</div>`)}
        <div class="tiny muted" style="margin-top:4px">바뀐 분류가 틀리면 표에서 눌러 바로잡으세요(사람이 정한 값은 다시 처리해도 남습니다).</div></div>`);
      await loadDocs();
    } catch (err) {
      if (err.status === 409) {
        const caps = await capabilities(true);
        mount($("#classify-note"), html`<div style="margin-bottom:12px">${aiLock(caps, "classify")}</div>`);
      }
      toast(err.message, true);
    }
  }

  const FMT = [["hwp", "HWP"], ["hwpx", "HWPX"], ["pdf", "PDF"], ["xlsx", "엑셀"], ["docx", "워드"], ["eml", "메일"], ["txt", "텍스트"], ["etc", "그 밖"]];
  const FMT_OF = { xls: "xlsx", xlsm: "xlsx", csv: "xlsx", md: "txt", odt: "docx", pptx: "etc" };
  const KIND_CLS = { official: "c1", reference: "c8", email: "c2", memo: "c7", external: "c4", unknown: "c6" };

  function renderStats(s) {
    const done = docs.filter((d) => d.status === "done");
    const byFmt = {};
    done.forEach((d) => { const k = FMT_OF[d.ext] || (FMT.some(([f]) => f === d.ext) ? d.ext : "etc"); byFmt[k] = (byFmt[k] || 0) + 1; });
    const byKind = {};
    done.forEach((d) => { const k = d.meta?.kind || "unknown"; byKind[k] = (byKind[k] || 0) + 1; });
    const hwp = done.filter((d) => d.ext === "hwp").length;
    const converted = done.filter((d) => d.meta?.converted === "hwpx").length;
    mount($("#stats"), html`
      <div class="bento doc-bento">
        <div class="card span-5 metric-card">
          <div class="metric-top"><span class="label">문서</span><span class="value">${fmtNum(s.documents)}</span>
            <span class="detail">처리 ${s.done} · 제외 ${s.skipped} · 실패 ${s.failed}${s.pending ? ` · 대기 ${s.pending}` : ""}</span></div>
          ${done.length ? stackBar(FMT.map(([k, label], i) => ({ label, value: byFmt[k] || 0, cls: `c${i + 1}` }))) : ""}
        </div>
        <div class="card span-4 metric-card">
          <div class="metric-top"><span class="label">성격</span><span class="detail">초안에서 근거의 무게가 다릅니다</span></div>
          ${done.length ? stackBar(Object.entries(KINDS).map(([k, [, label]]) => ({ label, value: byKind[k] || 0, cls: KIND_CLS[k] }))) : html`<span class="small muted">처리가 끝나면 보입니다.</span>`}
        </div>
        <div class="span-3 metric-side">
          <a class="stat metric-link" href="/p/${pid}/pii"><span class="label">개인정보</span><span class="value">${fmtNum(s.pii)}<small>건</small></span><span class="detail">검토하기 →</span></a>
          <div class="stat"><span class="label">찾아볼 수 있는 내용</span><span class="value">${fmtNum(s.chunks)}</span>
            <span class="detail">검색 준비 ${s.chunks ? Math.round(100 * s.vectors / s.chunks) : 0}%${hwp ? ` · 한글 ${converted >= hwp ? "모두 변환" : `변환 ${converted}/${hwp}`}` : ""}</span></div>
        </div>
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
    if (!docs.length) return mount($("#doc-table"), html`<div class="empty-fx"><div class="lead-in"><div class="big">아직 올린 자료가 없습니다</div>
      <p>위에서 업무 폴더를 고르거나 끌어다 놓으세요. 올리면 이렇게 문서마다 형식과 성격이 붙고, 개인정보 찾기와 검색 준비가 이 PC 에서 이어집니다.</p></div>
      ${featurePreview("documents")}</div>`);
    const viewNow = docView();
    mount($("#doc-view"), html`<button class="${viewNow === "cards" ? "on" : ""}" data-view="cards">카드</button><button class="${viewNow === "table" ? "on" : ""}" data-view="table">표</button>`);
    $$("#doc-view button").forEach((b) => (b.onclick = () => {
      try { localStorage.setItem("baton.docView", b.dataset.view); } catch { /* 이번 화면만 */ }
      chosenView = b.dataset.view;
      renderTable();
    }));
    if (viewNow === "cards") {
      mount($("#doc-table"), rows.length ? html`<div class="doc-sections">${folderSections(rows)}</div>` : html`<div class="empty">맞는 문서가 없습니다.</div>`);
      const folds = $$("#doc-table details.doc-section");
      const foldBtn = $("#doc-fold");
      const syncFold = () => { if (foldBtn) foldBtn.textContent = folds.every((d) => d.open) ? "모두 접기" : "모두 펼치기"; };
      syncFold();
      if (foldBtn) foldBtn.onclick = () => { const open = !folds.every((d) => d.open); folds.forEach((d) => (d.open = open)); };
      folds.forEach((d) => (d.ontoggle = () => {  // 처음 그릴 때 펼친 구역도 한 번 불린다
        if (rows.length < docs.length) return;  // 거르는 동안 펼친 것은 기억하지 않는다
        d.open ? openFolders.add(d.dataset.folder) : openFolders.delete(d.dataset.folder);
        syncFold();
      }));
      $$("#doc-table .doc-card[data-did]").forEach((c) => {
        c.onclick = (e) => {
          if (e.target.closest(".kind-select, button, a")) return;
          go(`/p/${pid}/doc/${c.dataset.did}`);
        };
        c.onkeydown = (e) => { if (e.key === "Enter" && e.target === c) go(`/p/${pid}/doc/${c.dataset.did}`); };
      });
      $$("#doc-table [data-preview]").forEach((b) => (b.onclick = () => {
        const d = docs.find((x) => x.id === Number(b.dataset.preview));
        openPreview({ id: d.id, ext: d.ext, name: d.filename, pid });
      }));
      bindKindSelects();
      return;
    }
    mount($("#doc-table"), html`
      <div class="table-wrap"><table class="tbl">
        <thead><tr><th>파일</th><th>형식</th><th title="공식문서·개인메모 등 — 눌러서 바꿀 수 있습니다">성격</th><th>상태</th><th class="num">읽은 내용</th><th class="num">개인정보</th><th class="num">크기</th></tr></thead>
        <tbody>${rows.map((d) => {
          const [dir, name] = splitPath(d.rel_path);
          const clickable = d.status === "done";
          return html`<tr class="${clickable ? "clickable" : ""}" data-did="${clickable ? d.id : ""}">
            <td><div class="filename">${name}</div><div class="path">${dir}</div>
              ${d.meta?.source_doc_no ? html`<div class="tiny muted">문서시스템 · ${d.meta.source_doc_no} · ${d.meta.source_dept || ""} ${d.meta.source_date || ""}</div>` : ""}
              ${d.error ? html`<div class="small" style="color:var(--fail)">${d.error}</div>` : ""}
              ${d.warnings.filter((w) => !w.includes("내장 변환기로 구조")).length ? html`<div class="small" style="color:var(--warn)">${d.warnings.filter((w) => !w.includes("내장 변환기로 구조")).join(" · ")}</div>` : ""}</td>
            <td>${fmtBadge(d.ext)}${d.meta?.converted === "hwpx" ? html`<div class="tiny faint" style="margin-top:4px" title="${d.meta.convert_method === "hancom" ? "한컴오피스로 서식까지 변환" : "내장 변환기로 문단·표 구조 변환"}">→ HWPX</div>` : ""}</td>
            <td>${d.status === "done" ? kindCell(d) : ""}${d.meta?.kind_by === "ai" ? html`<div class="tiny faint" style="margin-top:4px">AI 판정</div>` : ""}</td>
            <td>${statusBadge(d.status)}</td>
            <td class="num">${d.segment_count ? fmtNum(d.segment_count) : ""}</td>
            <td class="num">${d.pii_count ? html`<span class="badge warn">${d.pii_count}</span>` : ""}</td>
            <td class="num">${fmtBytes(d.size)}</td>
          </tr>`;
        })}</tbody>
      </table></div>`);
    $$("#doc-table tr[data-did]").forEach((tr) => {
      if (tr.dataset.did) tr.onclick = (e) => { if (!e.target.closest(".kind-select")) go(`/p/${pid}/doc/${tr.dataset.did}`); };
    });
    bindKindSelects();
  }

  // 문서 수가 많으면 표가 기본, 적으면 카드가 기본(고른 것은 기억)
  let chosenView = null;
  function docView() {
    if (chosenView) return chosenView;
    try { chosenView = localStorage.getItem("baton.docView"); } catch { /* 저장 못 씀 */ }
    return chosenView || (docs.length <= 60 ? "cards" : "table");
  }

  // 펼친 폴더: 거르기·분류 변경으로 다시 그려도 사용자가 고른 대로 둔다
  const openFolders = new Set();
  const seenFolders = new Set();

  // 폴더마다 색 구역으로 묶는다(Brain 의 폴더 묶음과 같은 색). 모든 문서가 같은 첫 폴더 아래면 그 층은 이름에서 뺀다
  function folderSections(rows) {
    const firsts = new Set(docs.map((d) => (d.rel_path.includes("/") ? d.rel_path.split("/")[0] : "")));
    const strip = firsts.size === 1 && !firsts.has("");
    const label = (dir) => (strip ? dir.split("/").slice(1).join("/") : dir);
    const groups = new Map();
    for (const d of rows) {
      const dir = label(splitPath(d.rel_path)[0]);
      if (!groups.has(dir)) groups.set(dir, []);
      groups.get(dir).push(d);
    }
    // 거르는 중이면 맞는 문서가 바로 보이게 모두 펼친다(펼침 기억은 그대로). 처음 보는 폴더는 문서가 많으면 첫 폴더만 펼친다
    const narrowed = rows.length < docs.length;
    if (!narrowed) for (const dir of groups.keys()) {
      if (seenFolders.has(dir)) continue;
      seenFolders.add(dir);
      if (docs.length <= FEW_DOCS || seenFolders.size === 1) openFolders.add(dir);
    }
    return html`${groups.size > 1 && !narrowed ? html`<div class="doc-fold-row"><button type="button" class="link-btn tiny" id="doc-fold">모두 펼치기</button></div>` : ""}
      ${[...groups.entries()].map(([dir, list]) => html`<details class="doc-section tone-${dir ? toneOf(dir.split("/")[0]) : 0}" data-folder="${dir}" ${narrowed || openFolders.has(dir) ? "open" : ""}>
        <summary class="sec-label"><span class="sec-chip" title="${dir || "최상위"}">${dir || "최상위"}</span><span class="n">${fmtNum(list.length)}</span></summary>
        <div class="doc-grid">${list.map(docCard)}</div></details>`)}`;
  }

  function docCard(d) {
    const name = splitPath(d.rel_path)[1];
    const done = d.status === "done";
    const warnings = d.warnings.filter((w) => !w.includes("내장 변환기로 구조"));
    return html`<article class="doc-card" ${done ? html`data-did="${d.id}" tabindex="0"` : ""}>
      ${docIcon(d.ext)}
      <div class="doc-card-body">
        <div class="filename" title="${d.rel_path}">${name}</div>
        <div class="doc-card-meta"><span>${fmtBytes(d.size)}</span>${d.segment_count ? html`<span>내용 ${fmtNum(d.segment_count)}</span>` : ""}${d.meta?.converted === "hwpx" ? html`<span>→ HWPX</span>` : ""}${d.pii_count ? html`<span class="flag warn">개인정보 ${d.pii_count}</span>` : ""}</div>
        ${d.error ? html`<div class="small" style="color:var(--fail)">${d.error}</div>` : ""}
        ${warnings.length ? html`<div class="tiny" style="color:var(--warn)">${warnings.join(" · ")}</div>` : ""}
      </div>
      <div class="doc-card-foot">${done ? kindCell(d) : statusBadge(d.status)}
        ${done ? html`<span class="doc-card-actions"><button class="btn ghost sm" data-preview="${d.id}">미리보기</button><a class="btn ghost sm" href="/p/${pid}/brain?node=d%3A${d.id}">관계 보기</a></span>` : ""}</div>
    </article>`;
  }

  function bindKindSelects() {
    $$("#doc-table .kind-select").forEach((sel) => (sel.onchange = async () => {
      try {
        const r = await api.patch(`/documents/${sel.dataset.did}/kind`, { kind: sel.value });
        const d = docs.find((x) => x.id === Number(sel.dataset.did));
        if (d) d.meta = { ...d.meta, kind: r.kind, kind_by: "user", kind_reason: "사람이 지정" };
        toast(`문서 성격을 '${r.label}'(으)로 바꿨습니다. 초안을 다시 만들면 반영됩니다.`);
        renderTable();
      } catch (err) { toast(err.message, true); }
    }));
  }

  function kindCell(d) {
    const k = d.meta?.kind || "unknown";
    const [cls] = KINDS[k] || KINDS.unknown;
    return html`<select class="status-select kind-select badge ${cls}" data-did="${d.id}" title="${d.meta?.kind_reason || ""}" aria-label="문서 성격">
      ${Object.entries(KINDS).map(([key, [, label]]) => html`<option value="${key}" ${key === k ? "selected" : ""}>${label}</option>`)}</select>`;
  }

  $("#pick-docsys").onclick = () => docsysDialog();
  $("#classify-ai").onclick = () => classifyAI();

  async function docsysDialog() {
    let list;
    try { list = await api.get("/connectors"); } catch (err) { return toast(err.message, true); }
    const ready = list.filter((c) => c.status.state === "ready");
    if (!ready.length) return toast("연결된 문서시스템이 없습니다(config.yaml 의 connectors).", true);
    modal("문서시스템에서 가져오기", (body, close) => {
      let key = ready[0].key;
      let docs = [];
      mount(body, html`<div class="stack" style="gap:10px">
        <div class="small muted">폴더를 올리는 대신 문서관리시스템 API 에서 기록물(문서번호·생산부서·생산일자·기록물철)을 골라 가져옵니다.
          가져온 문서는 폴더 투입과 똑같이 추출·개인정보·검색·인수인계서에 쓰이고, 출처에 문서번호가 함께 남습니다.</div>
        <div class="row">
          <select class="select input" id="ds-key" style="max-width:280px">${ready.map((c) => html`<option value="${c.key}">${c.label}</option>`)}</select>
          <input class="input" id="ds-q" placeholder="제목·문서번호·부서로 찾기" style="flex:1;min-width:160px">
          <button class="btn" id="ds-find">찾기</button>
        </div>
        <div id="ds-list"></div>
        <div class="foot"><button class="btn" id="ds-cancel">취소</button><button class="btn primary" id="ds-import">가져오기</button></div>
      </div>`);
      const load = async () => {
        const box = $("#ds-list", body);
        mount(box, html`<div class="muted small">불러오는 중…</div>`);
        try {
          const r = await api.get(`/connectors/${encodeURIComponent(key)}/documents?q=${encodeURIComponent($("#ds-q", body).value)}`);
          docs = r.documents;
          mount(box, docs.length ? html`<div class="table-wrap"><table class="tbl"><thead><tr>
              <th><input type="checkbox" id="ds-all" checked aria-label="모두 고르기"></th><th>문서번호</th><th>제목</th><th>부서</th><th>생산일자</th><th>기록물철</th></tr></thead>
            <tbody>${docs.map((d, i) => html`<tr><td><input type="checkbox" data-ds="${i}" checked aria-label="고르기"></td><td class="small nowrap">${d.doc_no}</td>
              <td class="small">${d.title}<div class="tiny faint">${d.kind} · ${d.filename}</div></td><td class="small">${d.dept}</td>
              <td class="small nowrap">${d.date}</td><td class="small">${d.folder}</td></tr>`)}</tbody></table></div>`
            : html`<div class="muted small">맞는 문서가 없습니다.</div>`);
          const all = $("#ds-all", body);
          if (all) all.onchange = () => $$("[data-ds]", body).forEach((c) => (c.checked = all.checked));
        } catch (err) { mount(box, html`<div class="notice fail">${err.message}</div>`); }
      };
      $("#ds-key", body).onchange = (e) => { key = e.target.value; load(); };
      $("#ds-find", body).onclick = load;
      $("#ds-q", body).onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); load(); } };
      $("#ds-cancel", body).onclick = close;
      $("#ds-import", body).onclick = async () => {
        const ids = $$("[data-ds]", body).filter((c) => c.checked).map((c) => docs[Number(c.dataset.ds)].id);
        if (!ids.length) return toast("가져올 문서를 고르세요.", true);
        try {
          const r = await api.post(`/projects/${pid}/import`, { connector: key, ids });
          close();
          toast(`가져옴: 새 문서 ${r.added} · 바뀐 문서 ${r.updated} · 같은 문서 ${r.unchanged}`);
          await follow(r.job);
        } catch (err) { toast(err.message, true); }
      };
      load();
    }, { wide: true });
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
      go("/");
    } catch (err) { toast(err.message, true); }
  };

  const p = await loadDocs();
  if (p.job) follow(p.job);
  api.get("/session").then((s) => {
    const l = s.limits || {};
    const parts = [`파일 1개 ${l.max_file_mb}MB`, `한 번에 ${l.max_upload_mb}MB`];
    if (l.max_project_mb) parts.push(`프로젝트당 ${fmtNum(l.max_project_mb)}MB`);
    if (l.max_files) parts.push(`프로젝트당 ${l.max_files}개`);
    const el = $("#limits");
    if (el) el.textContent = `이 ${l.max_files ? "서버" : "PC"}의 처리 한도: ${parts.join(" · ")} (설치한 분이 바꿀 수 있습니다)`;
  }).catch(() => {});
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
