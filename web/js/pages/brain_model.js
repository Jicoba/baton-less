// 지식 그래프 모델: 기존 API 응답 → 노드·관계, 지금 필터로 보이는 범위 계산. DOM 을 쓰지 않는다(tests/test_brain.py 가 node 로 돌린다).
// 실제 데이터에서 확인되는 것만 만든다. 매핑 근거는 docs/09_지식그래프_구현기록.md

export const NODE_TYPES = {
  project: "프로젝트", folder: "폴더", document: "문서", topic: "주제", task: "업무", person: "관계자", keyword: "키워드",
};
export const REL_TYPES = {
  mentions: ["언급", "인수인계서 항목의 근거로 쓰임"],
  related_to: ["연관", "같은 항목의 근거로 함께 쓰이거나 같은 파일"],
  references: ["참조", "메일이 첨부로 밝힌 파일"],
  shares_topic: ["공통 키워드", "같은 제목·키워드를 쓰는 문서"],
  contains: ["포함", "프로젝트·폴더가 담은 자료"],
  belongs_to: ["소속", "프로젝트·장에 속함"],
};

const NOT_TOPIC = new Set(["contacts", "documents", "folders"]); // 목록 장은 모든 문서를 가리키므로 관계가 아니다
const TASK_KINDS = { tasks: "업무", issues: "현안", schedule: "일정" };
const CO_CITE_MIN = 2;      // 같은 항목의 근거로 이만큼 함께 쓰여야 '연관'
const CO_CITE_MAX_DOCS = 6; // 근거가 이보다 많은 항목은 목록에 가까워 연관으로 치지 않는다
const SHARED_MAX_RATIO = 0.4; // 프로젝트 문서의 이 비율을 넘게 쓰는 낱말은 일반 낱말
const GENERIC_WORDS = new Set(["개요", "목적", "배경", "기타", "참고", "붙임", "결과", "현황", "일정", "내용", "유의사항", "주요내용", "주요 내용",
  "추진 목적", "추진 일정", "추진 근거", "추진 배경", "추진 방향", "사업 개요", "추진 경과", "향후 계획", "검토 의견", "요약", "목차", "서론", "결론"]);
export const AUTO_COLLAPSE_DOCS = 240; // 보이는 문서가 이보다 많으면 큰 폴더부터 접는다
const TOPIC_OPEN_MAX = 12;
export const FOCUS_NEIGHBOR_CAP = 80;  // 집중 보기에서 한 노드 둘레에 그리는 수

const uniq = (xs) => [...new Set(xs)];

/** 파일 이름에서 확장자를 뺀다 */
export function stem(name) {
  const i = name.lastIndexOf(".");
  return i > 0 ? name.slice(0, i) : name;
}

/** 장 제목의 괄호 설명을 줄인다: '시기별 할 일(연간 일정)' → '시기별 할 일' */
function topicLabel(title) {
  return title.replace(/\s*\([^)]*\)\s*$/, "").replace(/^업무 관련 /, "").trim() || title;
}

/** 항목 글의 머리말·꼬리를 덜어 노드 이름으로: '현재 상태: …' · '… · 디지털혁신과' · '…(1. 15.)' */
function taskLabel(text) {
  return text.replace(/^(업무명|현재 상태|할 일\(미완료\)|할 일|다음 조치)\s*[:：]\s*/, "")
    .split(/\s+[·—]\s+/)[0].replace(/\([^)]*\d[^)]*\)/g, "").trim() || text;
}

function taskState(item) {
  if (item.review === "confirmed") return "ok";
  const flags = item.flags || [];
  if (flags.includes("conflict")) return "fail";
  if (flags.some((f) => ["unverified", "uncertain", "memo_only"].includes(f))) return "warn";
  if ((item.citations || []).some((c) => c.stale)) return "warn";
  return "open";
}

/** 문서 속성에서 최종 수정일을 찾는다. 없으면 작성일, 그것도 없으면 처리한 날(source 로 구분한다). */
export function docDate(doc) {
  const m = doc.meta || {};
  for (const raw of [m.modifieddate, m.moddate, m.date]) {
    const d = parseDate(raw);
    if (d) return { at: d.toISOString(), source: "modified" };
  }
  for (const raw of [m.created, m.createddate, m.creationdate]) {
    const d = parseDate(raw);
    if (d) return { at: d.toISOString(), source: "created" };
  }
  const at = doc.processed_at || doc.created_at;
  return at ? { at, source: "processed" } : null;
}

function parseDate(raw) {
  if (!raw || typeof raw !== "string") return null;
  const pdf = raw.match(/^D:(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?/); // PDF: D:20261021175807+09'00'
  const text = pdf ? `${pdf[1]}-${pdf[2]}-${pdf[3]}T${pdf[4] || "00"}:${pdf[5] || "00"}:${pdf[6] || "00"}` : raw;
  const d = new Date(text);
  return Number.isNaN(d.getTime()) ? null : d;
}

function keywordsOf(meta) {
  const raw = meta?.keywords;
  if (!raw || typeof raw !== "string") return [];
  return raw.split(/[,;，、]/).map((s) => s.trim()).filter((s) => s.length >= 2 && !s.includes("unspecified"));
}

function headingWord(heading) {
  return String(heading || "").split(">").pop().trim();
}

/** 메일 첨부 이름 목록(문서 속성은 배열 또는 글자로 온다) */
function attachmentsOf(meta) {
  const a = meta?.attachments;
  if (Array.isArray(a)) return a.map(String);
  if (typeof a === "string" && a.trim() && a.trim() !== "[]") {
    return [...a.matchAll(/['"]([^'"]+)['"]/g)].map((m) => m[1]);
  }
  return [];
}

function addNode(g, node) {
  g.nodes.set(node.id, { parent: null, ...node });
  return g.nodes.get(node.id);
}

function addEdge(g, a, b, rel, extra = {}) {
  if (!g.nodes.has(a) || !g.nodes.has(b) || a === b) return null;
  const key = `${a}|${b}|${rel}`;
  const old = g.edgeIndex.get(key);
  if (old) {
    old.weight += extra.weight ?? 1;
    return old;
  }
  const edge = { id: g.edges.length, a, b, rel, weight: extra.weight ?? 1, reason: extra.reason || "" };
  g.edges.push(edge);
  g.edgeIndex.set(key, edge);
  return edge;
}

function addFolders(g, pid, rel, strip) {
  let parent = `p:${pid}`;
  const parts = rel.split("/").slice(0, -1);
  const skip = strip ? 1 : 0;
  let path = "";
  for (let i = skip; i < parts.length; i += 1) {
    path = path ? `${path}/${parts[i]}` : parts[i];
    const id = `f:${pid}:${path}`;
    if (!g.nodes.has(id)) {
      addNode(g, { id, type: "folder", pid, parent, label: parts[i], full: parts.slice(0, i + 1).join("/"), path, depth: i - skip + 1, docCount: 0 });
      addEdge(g, parent, id, "contains");
    }
    parent = id;
  }
  return parent;
}

function addDocuments(g, pid, documents, kindLabels) {
  const firsts = uniq(documents.map((d) => (d.rel_path.includes("/") ? d.rel_path.split("/")[0] : "")));
  const strip = documents.length > 0 && firsts.length === 1 && firsts[0] !== ""; // 모두 같은 첫 폴더 아래면 그 층은 줄인다
  for (const d of documents) {
    const parent = addFolders(g, pid, d.rel_path, strip);
    const id = `d:${d.id}`;
    addNode(g, {
      id, type: "document", pid, parent, label: stem(d.filename), full: d.filename, path: d.rel_path, ext: (d.ext || "").toLowerCase(),
      kind: d.meta?.kind || "unknown", kindLabel: kindLabels?.[d.meta?.kind] || kindLabels?.unknown || "미분류",
      status: d.status, date: docDate(d), doc: d, keywords: keywordsOf(d.meta),
    });
    addEdge(g, parent, id, parent.startsWith("p:") ? "belongs_to" : "contains");
    if (parent.startsWith("p:")) { // belongs_to 는 문서 → 프로젝트 방향
      const edge = g.edgeIndex.get(`${parent}|${id}|belongs_to`);
      edge.a = id; edge.b = parent;
    }
    if (d.status !== "skipped") {
      for (let up = g.nodes.get(parent); up && up.type === "folder"; up = g.nodes.get(up.parent)) up.docCount += 1;
    }
  }
}

function addHandover(g, pid, handover) {
  const known = (c) => c.document_id && g.nodes.has(`d:${c.document_id}`);
  const coCite = new Map();
  const words = new Map(); // 정규화한 낱말 → { word, docs:Set, uses }
  const useWord = (word, docId) => {
    const w = word.replace(/\s+/g, " ").trim();
    if (w.length < 2 || w.length > 40 || GENERIC_WORDS.has(w)) return;
    const key = w.toLowerCase();
    const entry = words.get(key) || { word: w, docs: new Set(), uses: 0 };
    entry.docs.add(docId);
    entry.uses += 1;
    words.set(key, entry);
  };
  const flagLabels = handover?.flag_labels || {};
  for (const sec of handover?.content?.sections || []) {
    const live = (sec.items || []).filter((it) => !(it.flags || []).includes("missing"));
    if (!live.length) continue;
    const isList = NOT_TOPIC.has(sec.key);
    const topicId = `t:${pid}:${sec.key}`;
    if (!isList) {
      addNode(g, { id: topicId, type: "topic", pid, parent: `p:${pid}`, label: topicLabel(sec.title), full: sec.title, section: sec.key,
        review: sec.review, items: live, flagLabels });
      addEdge(g, topicId, `p:${pid}`, "belongs_to");
    }
    for (const it of live) {
      const cites = (it.citations || []).filter(known);
      const docIds = uniq(cites.map((c) => c.document_id));
      if (sec.key === "contacts") {
        const d = it.data || {};
        const id = `h:${pid}:${it.id}`;
        addNode(g, { id, type: "person", pid, label: d.name || d.org || taskLabel(it.text), full: [d.name, d.title, d.org && `· ${d.org}`].filter(Boolean).join(" ") || it.text,
          person: { name: d.name || "", title: d.title || "", org: d.org || "", roles: d.roles || [] }, citations: cites, section: sec.key });
        docIds.forEach((did) => addEdge(g, id, `d:${did}`, "mentions"));
        continue;
      }
      for (const c of cites) if (c.heading) useWord(headingWord(c.heading), c.document_id);
      if (isList) continue;
      if (TASK_KINDS[sec.key]) {
        const id = `i:${pid}:${it.id}`;
        addNode(g, { id, type: "task", pid, parent: topicId, label: taskLabel(it.text), full: it.text, taskKind: TASK_KINDS[sec.key], section: sec.key,
          state: taskState(it), item: it, citations: cites, when: it.data?.display || "", flagLabels });
        addEdge(g, id, topicId, "belongs_to");
        docIds.forEach((did) => addEdge(g, id, `d:${did}`, "mentions"));
      } else {
        docIds.forEach((did) => addEdge(g, topicId, `d:${did}`, "mentions"));
      }
      if (docIds.length >= 2 && docIds.length <= CO_CITE_MAX_DOCS) {
        for (let i = 0; i < docIds.length; i += 1) {
          for (let j = i + 1; j < docIds.length; j += 1) {
            const [x, y] = docIds[i] < docIds[j] ? [docIds[i], docIds[j]] : [docIds[j], docIds[i]];
            coCite.set(`${x}|${y}`, (coCite.get(`${x}|${y}`) || 0) + 1);
          }
        }
      }
    }
  }
  for (const [pair, n] of coCite) {
    if (n < CO_CITE_MIN) continue;
    const [x, y] = pair.split("|");
    addEdge(g, `d:${x}`, `d:${y}`, "related_to", { weight: n, reason: `같은 항목의 근거로 ${n}번 함께 쓰임` });
  }
  return words;
}

function addKeywords(g, pid, words, documents) {
  for (const d of documents) {
    for (const kw of keywordsOf(d.meta)) {
      const key = kw.toLowerCase();
      if (GENERIC_WORDS.has(kw)) continue;
      const entry = words.get(key) || { word: kw, docs: new Set(), uses: 0 };
      entry.docs.add(d.id);
      entry.uses += 1;
      words.set(key, entry);
    }
  }
  const maxShared = Math.max(2, Math.floor(documents.length * SHARED_MAX_RATIO));
  for (const entry of words.values()) {
    if (entry.docs.size > maxShared) continue; // 너무 흔한 낱말은 관계가 아니다
    const id = `k:${pid}:${entry.word.toLowerCase()}`;
    addNode(g, { id, type: "keyword", pid, label: entry.word, full: entry.word, uses: entry.uses, docIds: [...entry.docs] });
    const rel = entry.docs.size >= 2 ? "shares_topic" : "mentions";
    for (const did of entry.docs) {
      addEdge(g, id, `d:${did}`, rel);
      const dn = g.nodes.get(`d:${did}`);
      if (dn && !dn.keywords.includes(entry.word)) dn.keywords.push(entry.word);
    }
  }
}

function addReferences(g, pid, documents) {
  const byName = new Map();
  for (const d of documents) {
    if (d.status !== "skipped") byName.set(d.filename.toLowerCase(), d.id);
  }
  for (const d of documents) {
    const names = attachmentsOf(d.meta);
    if (!names.length) continue;
    const node = g.nodes.get(`d:${d.id}`);
    node.attachments = names.map((name) => {
      const target = byName.get(name.toLowerCase());
      if (target && target !== d.id) addEdge(g, `d:${d.id}`, `d:${target}`, "references", { reason: "메일 첨부 파일" });
      return { name, docId: target && target !== d.id ? target : null };
    });
  }
}

function addSameFiles(g, inputs) {
  const groups = new Map();
  for (const { documents } of inputs) {
    for (const d of documents) {
      if (d.status === "skipped" || !d.size) continue;
      const key = `${d.filename.toLowerCase()}|${d.size}`;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(d.id);
    }
  }
  for (const ids of groups.values()) {
    for (const other of ids.slice(1, 20)) {
      addEdge(g, `d:${ids[0]}`, `d:${other}`, "related_to", { reason: "같은 파일로 보임(이름·크기 일치)" });
    }
  }
}

/** inputs: [{ project, documents, handover, kindLabels }] → 전체 그래프 */
export function buildGraph(inputs) {
  const g = { nodes: new Map(), edges: [], edgeIndex: new Map(), adj: new Map(), projects: [] };
  for (const input of inputs) {
    const { project: p, documents = [], handover, kindLabels } = input;
    addNode(g, { id: `p:${p.id}`, type: "project", pid: p.id, label: p.name, full: p.name, project: p, hasHandover: Boolean(handover?.exists), handover: handover?.exists ? handover : null });
    g.projects.push(p);
    addDocuments(g, p.id, documents, kindLabels);
    const words = handover?.exists ? addHandover(g, p.id, handover) : new Map();
    addKeywords(g, p.id, words, documents);
    addReferences(g, p.id, documents);
  }
  addSameFiles(g, inputs);
  for (const e of g.edges) {
    if (!g.adj.has(e.a)) g.adj.set(e.a, []);
    if (!g.adj.has(e.b)) g.adj.set(e.b, []);
    g.adj.get(e.a).push({ edge: e, other: e.b });
    g.adj.get(e.b).push({ edge: e, other: e.a });
  }
  const kids = new Map();
  for (const n of g.nodes.values()) {
    if (n.parent) kids.set(n.parent, (kids.get(n.parent) || 0) + 1);
  }
  g.kids = kids;
  return g;
}

/** 문서 하나의 연결: 근거로 쓰인 장 · 업무 · 관계자 · 관련 문서(이유와 함께) · 키워드 */
export function docLinks(g, id) {
  const around = g.adj.get(id) || [];
  const of = (type) => around.filter(({ other }) => g.nodes.get(other)?.type === type).map(({ other }) => g.nodes.get(other));
  const tasks = of("task");
  const topics = [...new Map([...of("topic"), ...tasks.map((t) => g.nodes.get(t.parent)).filter(Boolean)].map((t) => [t.id, t])).values()];
  const related = around.filter(({ edge, other }) => g.nodes.get(other)?.type === "document" && (edge.rel === "related_to" || edge.rel === "references"))
    .map(({ edge, other }) => ({ node: g.nodes.get(other), reason: edge.reason }));
  return { topics, tasks, persons: of("person"), related, keywords: g.nodes.get(id)?.keywords || [] };
}

/** 왼쪽 패널의 개수(실제 데이터에 있는 유형만 보인다). skipped 문서는 세지 않는다. */
export function summarize(g, pid = null) {
  const types = {};
  const rels = {};
  const exts = {};
  const kinds = {};
  let skipped = 0;
  const inScope = (n) => pid === null || n.pid === pid;
  for (const n of g.nodes.values()) {
    if (!inScope(n)) continue;
    if (n.type === "document" && n.status === "skipped") { skipped += 1; continue; }
    types[n.type] = (types[n.type] || 0) + 1;
    if (n.type === "document") {
      exts[n.ext] = (exts[n.ext] || 0) + 1;
      kinds[n.kind] = kinds[n.kind] || { label: n.kindLabel, n: 0 };
      kinds[n.kind].n += 1;
    }
  }
  for (const e of g.edges) {
    const a = g.nodes.get(e.a);
    const b = g.nodes.get(e.b);
    if (!inScope(a) && !inScope(b)) continue;
    if ((a.status === "skipped") || (b.status === "skipped")) continue;
    rels[e.rel] = (rels[e.rel] || 0) + 1;
  }
  return { types, rels, exts, kinds, skipped };
}

/** 지금 필터로 보이는 노드·선을 계산한다. 접힌 폴더·장으로 가는 선은 그 폴더·장으로 묶어 잇는다. */
export function computeView(g, o) {
  const inScope = (n) => o.pid === null || o.pid === undefined || n.pid === o.pid;
  const filterOn = Boolean(o.hiddenExts?.size || o.hiddenKinds?.size || o.keywordDocs);
  const focus = o.focus && g.nodes.has(o.focus.id) ? o.focus : null;

  // 1) 필터 통과 여부(접힘과 무관)
  const docOK = (n) => (n.status !== "skipped" || o.showSkipped) && !o.hiddenExts?.has(n.ext) && !o.hiddenKinds?.has(n.kind)
    && (!o.keywordDocs || o.keywordDocs.has(n.doc?.id));
  const pass = (n) => {
    if (!inScope(n)) return false;
    if (n.type === "document") return !o.hiddenTypes?.has("document") && docOK(n);
    if (n.type === "project") return true;
    if (n.type === "folder") return true; // 폴더 끄기는 컨테이너 테두리만 지운다(묶음은 유지)
    return !o.hiddenTypes?.has(n.type);
  };

  // 2) 문서가 많으면 큰 폴더부터 자동으로 접는다
  const auto = new Set();
  if (!focus) {
    const direct = new Map();
    let total = 0;
    for (const n of g.nodes.values()) {
      if (n.type === "document" && pass(n)) {
        total += 1;
        direct.set(n.parent, (direct.get(n.parent) || 0) + 1);
      }
    }
    if (total > AUTO_COLLAPSE_DOCS) {
      const big = [...direct.entries()].filter(([id]) => id.startsWith("f:") && o.expanded?.get(id) !== true).sort((x, y) => y[1] - x[1] || (x[0] < y[0] ? -1 : 1));
      for (const [id, n] of big) {
        if (total <= AUTO_COLLAPSE_DOCS) break;
        auto.add(id);
        total -= n;
      }
    }
  }
  const collapsed = (n) => {
    const explicit = o.expanded?.get(n.id);
    if (explicit !== undefined) return !explicit;
    if (n.type === "topic") return o.scope !== "full" || (g.kids.get(n.id) || 0) > TOPIC_OPEN_MAX; // 항목이 많은 장(연간 일정 등)은 전체 보기에서도 접어 둔다
    return auto.has(n.id);
  };

  // 3) 보임: 필터 통과 + 접힌 조상 없음(집중 보기는 접힘을 따지지 않는다)
  const visibleMemo = new Map();
  const visible = (n) => {
    if (visibleMemo.has(n.id)) return visibleMemo.get(n.id);
    let v = pass(n);
    if (v && !focus && n.parent) {
      const up = g.nodes.get(n.parent);
      v = !collapsed(up) && visible(up);
    }
    visibleMemo.set(n.id, v);
    return v;
  };

  // 4) 선의 끝이 안 보이면 보이는 조상으로 옮긴다(필터로 빠진 문서·관계자·키워드는 버린다)
  const rep = (id) => {
    let n = g.nodes.get(id);
    while (n) {
      if (visible(n)) return n.id;
      if (n.type === "document" && !docOK(n)) return null; // 필터로 빠진 문서로 가는 선은 버린다(문서 끄기·접힘은 폴더로 묶는다)
      if (n.type === "person" || n.type === "keyword") return null;
      n = n.parent ? g.nodes.get(n.parent) : null;
    }
    return null;
  };
  const merged = new Map();
  for (const e of g.edges) {
    const ra = rep(e.a);
    const rb = rep(e.b);
    if (!ra || !rb || ra === rb) continue;
    const key = `${ra}|${rb}|${e.rel}`;
    const old = merged.get(key);
    if (old) {
      old.weight += e.weight;
      old.merged += 1;
    } else {
      merged.set(key, { id: merged.size, a: ra, b: rb, rel: e.rel, weight: e.weight, reason: e.reason, merged: 1, real: ra === e.a && rb === e.b });
    }
  }
  // 끈 관계는 선을 지운다. 포함·소속은 묶음 구조라 남기되 그리지 않는다(hidden).
  const structural = (rel) => rel === "contains" || rel === "belongs_to";
  let edges = [...merged.values()].filter((e) => {
    e.hidden = Boolean(o.hiddenRels?.has(e.rel));
    return !e.hidden || structural(e.rel);
  });

  // 5) 보일 노드
  let nodes = [...g.nodes.values()].filter((n) => visible(n));
  const linked = new Set();
  for (const e of edges) {
    if (structural(e.rel)) continue;
    linked.add(e.a);
    linked.add(e.b);
  }
  // 필터로 비워진 폴더는 뺀다(문서를 끈 것만으로는 빼지 않는다)
  const holdsDocs = new Set();
  for (const n of g.nodes.values()) {
    if (n.type !== "document" || !inScope(n) || !docOK(n)) continue;
    for (let up = g.nodes.get(n.parent); up && !holdsDocs.has(up.id); up = g.nodes.get(up.parent)) holdsDocs.add(up.id);
  }
  nodes = nodes.filter((n) => {
    if (n.type === "person" || n.type === "keyword") return linked.has(n.id);
    if ((n.type === "topic" || n.type === "task") && filterOn) return linked.has(n.id);
    if (n.type === "folder") return holdsDocs.has(n.id);
    return true;
  });
  let keep = new Set(nodes.map((n) => n.id));
  edges = edges.filter((e) => keep.has(e.a) && keep.has(e.b));

  // 6) 집중 보기: 고른 노드에서 depth 칸 안
  const hop = new Map();
  let capped = 0;
  if (focus) {
    const hideFolder = o.hiddenTypes?.has("folder");
    const nearby = new Map();
    for (const e of edges) {
      if (e.hidden || (hideFolder && (e.a.startsWith("f:") || e.b.startsWith("f:")))) continue;
      if (!nearby.has(e.a)) nearby.set(e.a, []);
      if (!nearby.has(e.b)) nearby.set(e.b, []);
      nearby.get(e.a).push(e);
      nearby.get(e.b).push(e);
    }
    const startId = keep.has(focus.id) ? focus.id : null;
    if (startId) {
      hop.set(startId, 0);
      let layer = [startId];
      for (let d = 1; d <= (focus.depth || 1); d += 1) {
        const next = [];
        for (const id of layer) {
          const around = (nearby.get(id) || []).slice().sort((x, y) => y.weight - x.weight || x.id - y.id);
          let used = 0;
          for (const e of around) {
            const other = e.a === id ? e.b : e.a;
            if (hop.has(other)) continue;
            if (used >= FOCUS_NEIGHBOR_CAP) { capped += 1; continue; }
            hop.set(other, d);
            next.push(other);
            used += 1;
          }
        }
        layer = next;
      }
    }
    nodes = nodes.filter((n) => hop.has(n.id));
    keep = new Set(nodes.map((n) => n.id));
    edges = edges.filter((e) => keep.has(e.a) && keep.has(e.b));
  }

  const state = new Map();
  for (const n of nodes) {
    if (n.type === "folder" || n.type === "topic" || n.type === "project") {
      const kids = g.kids.get(n.id) || 0;
      const togglable = n.type === "folder" ? !o.hiddenTypes?.has("document") : n.type === "topic" && !o.hiddenTypes?.has("task");
      state.set(n.id, { collapsed: n.type === "project" ? false : collapsed(n), kids, canToggle: togglable && kids > 0 && !focus });
    }
  }
  return { mode: focus ? "focus" : "map", nodes, edges, state, hop, focusId: focus?.id || null, autoCollapsed: auto.size, capped, hideFolders: Boolean(o.hiddenTypes?.has("folder")), hiddenRels: o.hiddenRels };
}

/** 이름·경로로 찾기(가려진 노드 포함). 이름이 맞는 것 먼저(경로에만 든 문서가 폴더 이름을 밀어내지 않게), 같으면 프로젝트 → 문서 → 주제 → 업무 → 관계자 → 키워드 → 폴더. */
export function searchNodes(g, query, pid = null, limit = 20) {
  const q = query.toLowerCase().trim();
  const terms = q.split(/\s+/).filter(Boolean);
  if (!terms.length) return [];
  const order = { project: 0, document: 1, topic: 2, task: 3, person: 4, keyword: 5, folder: 6 };
  const rank = (label) => (label === q ? 0 : label.startsWith(q) ? 1 : label.includes(q) ? 2 : 3);
  const out = [];
  for (const n of g.nodes.values()) {
    if ((pid !== null && n.pid !== pid) || n.status === "skipped") continue;
    const hay = `${n.label} ${n.full} ${n.path || ""} ${n.doc?.title || ""}`.toLowerCase();
    if (terms.every((t) => hay.includes(t))) out.push({ n, r: rank(n.label.toLowerCase()) });
  }
  out.sort((a, b) => a.r - b.r || order[a.n.type] - order[b.n.type] || (a.n.label < b.n.label ? -1 : 1));
  return out.slice(0, limit).map((x) => x.n);
}

/** 고른 노드를 보이게 하려면 어떤 조상을 펼쳐야 하는가 */
export function ancestorsOf(g, id) {
  const out = [];
  for (let up = g.nodes.get(g.nodes.get(id)?.parent); up; up = g.nodes.get(up.parent)) out.push(up.id);
  return out;
}

/** 최근 수정 자료: 문서 속성에 수정일이 있는 문서 먼저(처리한 날은 올린 날이라 수정일과 섞지 않는다) */
export function recentDocs(g, pid = null, limit = 6) {
  const rank = { modified: 0, created: 1, processed: 2 };
  return [...g.nodes.values()]
    .filter((n) => n.type === "document" && n.status === "done" && (pid === null || n.pid === pid) && n.date)
    .sort((a, b) => rank[a.date.source] - rank[b.date.source] || (a.date.at < b.date.at ? 1 : a.date.at > b.date.at ? -1 : (a.id < b.id ? -1 : 1)))
    .slice(0, limit);
}

/** 키워드 목록(많이 쓰는 순) */
export function keywordList(g, pid = null, limit = 12) {
  return [...g.nodes.values()]
    .filter((n) => n.type === "keyword" && (pid === null || n.pid === pid))
    .sort((a, b) => b.docIds.length - a.docIds.length || b.uses - a.uses || (a.label < b.label ? -1 : 1))
    .slice(0, limit);
}
