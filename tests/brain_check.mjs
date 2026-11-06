// tests/test_brain.py 가 부른다: API 응답(JSON 파일)으로 그래프·배치를 계산해 결과를 JSON 으로 내보낸다.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const pages = resolve(dirname(fileURLToPath(import.meta.url)), "../web/js/pages");
const M = await import(pathToFileURL(resolve(pages, "brain_model.js")));
const L = await import(pathToFileURL(resolve(pages, "brain_layout.js")));

const inputs = JSON.parse(readFileSync(process.argv[2], "utf8"));
const g = M.buildGraph(inputs);

function overlaps(view, layout) {
  const boxes = [];
  for (const n of view.nodes) {
    const p = layout.pos.get(n.id);
    if (!p || n.type === "document") continue; // 문서는 컨테이너 칸 안에 놓인다
    const m = layout.metrics.get(n.id);
    boxes.push({ id: n.id, x0: p.x + m.x0, x1: p.x + m.x1, y0: p.y + m.y0, y1: p.y + m.y1 });
  }
  for (const r of layout.rects.values()) boxes.push({ id: r.id, x0: r.x - r.w / 2, x1: r.x + r.w / 2, y0: r.y - r.h / 2, y1: r.y + r.h / 2 });
  const hits = [];
  for (let i = 0; i < boxes.length; i += 1) {
    for (let j = i + 1; j < boxes.length; j += 1) {
      const a = boxes[i];
      const b = boxes[j];
      if (a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1) hits.push([a.id, b.id]);
    }
  }
  return hits;
}

const opts = (extra = {}) => ({ pid: null, scope: "core", hiddenTypes: new Set(["person", "keyword"]), hiddenRels: new Set(), hiddenExts: new Set(), hiddenKinds: new Set(), expanded: new Map(), ...extra });
const describe = (view) => {
  const a = L.layoutView(view);
  const b = L.layoutView(view);
  return {
    nodes: view.nodes.length,
    types: [...new Set(view.nodes.map((n) => n.type))].sort(),
    same: JSON.stringify([...a.pos]) === JSON.stringify([...b.pos]) && JSON.stringify([...a.rects].map(([k, r]) => [k, r.x, r.y])) === JSON.stringify([...b.rects].map(([k, r]) => [k, r.x, r.y])),
    overlaps: overlaps(view, a),
    dangling: view.edges.filter((e) => !view.nodes.some((n) => n.id === e.a) || !view.nodes.some((n) => n.id === e.b)).length,
    placed: view.nodes.filter((n) => n.type !== "folder" || view.mode === "focus").every((n) => a.pos.has(n.id)),
  };
};

const firstDoc = [...g.nodes.values()].find((n) => n.type === "document" && (g.adj.get(n.id) || []).length > 1);
const out = {
  nodes: [...g.nodes.values()].map((n) => ({ id: n.id, type: n.type, label: n.label, full: n.full, parent: n.parent, status: n.status, state: n.state })),
  edges: g.edges.map((e) => ({ a: e.a, b: e.b, rel: e.rel, reason: e.reason, weight: e.weight })),
  summary: M.summarize(g, null),
  core: describe(M.computeView(g, opts())),
  full: describe(M.computeView(g, opts({ scope: "full", hiddenTypes: new Set() }))),
  focus: describe(M.computeView(g, opts({ focus: { id: firstDoc?.id, depth: 2 } }))),
  noDocFilter: M.computeView(g, opts({ hiddenExts: new Set(Object.keys(M.summarize(g, null).exts)) })).nodes.filter((n) => n.type === "document").length,
  search: M.searchNodes(g, firstDoc?.label || "", null, 5).map((n) => n.id),
  firstDoc: firstDoc?.id,
  links: (() => { const l = M.docLinks(g, firstDoc.id); return { topics: l.topics.map((n) => n.type), tasks: l.tasks.map((n) => n.type), persons: l.persons.map((n) => n.type), related: l.related.map((r) => r.node.type) }; })(),
};

// 큰 자료: 문서 3,000 · 폴더 200 — 자동으로 접고 빨리 계산한다
const docs = [];
for (let i = 0; i < 3000; i += 1) {
  docs.push({ id: 900000 + i, project_id: 9, rel_path: `r/폴더${i % 200}/문서_${i}.pdf`, filename: `문서_${i}.pdf`, ext: "pdf", size: 100 + i, status: "done", meta: {}, processed_at: "2026-11-01T00:00:00Z" });
}
const bigGraph = M.buildGraph([{ project: { id: 9, name: "큰 프로젝트", stats: {} }, documents: docs, handover: { exists: false } }]);
const t0 = performance.now();
const bigView = M.computeView(bigGraph, opts());
const bigLayout = L.layoutView(bigView);
out.big = { ms: performance.now() - t0, autoCollapsed: bigView.autoCollapsed, docs: bigView.nodes.filter((n) => n.type === "document").length, width: bigLayout.bounds.x1 - bigLayout.bounds.x0 };

console.log(JSON.stringify(out));
