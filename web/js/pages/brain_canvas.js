// 지식 그래프 SVG 캔버스: 그리기 · 확대/이동 · 노드 끌기 · 선택 강조 · 말풍선. 데이터 판단은 하지 않는다(brain_model · brain_layout).
import { esc, toneOf } from "../ui.js";
import { rectEdgePoint, textWidth } from "./brain_layout.js";
import { NODE_TYPES } from "./brain_model.js";

const EXT_TAG = { hwp: "HWP", hwpx: "HWP", pdf: "PDF", xlsx: "XLS", xls: "XLS", csv: "CSV", docx: "DOC", doc: "DOC", pptx: "PPT", ppt: "PPT", eml: "EML", msg: "MSG",
  txt: "TXT", md: "MD", odt: "ODT", png: "IMG", jpg: "IMG", jpeg: "IMG", gif: "IMG", tif: "IMG", tiff: "IMG", bmp: "IMG", zip: "ZIP" };
const GLYPH = {
  folder: '<path d="M-9-6h6l2.2 2.4H9V7H-9z"/>',
  person: '<circle cy="-3.2" r="3"/><path d="M-6 6.2c.8-3.2 3-4.6 6-4.6s5.2 1.4 6 4.6"/>',
  hub: '<circle r="4.2"/><circle cx="-12" cy="-8" r="2.6"/><circle cx="12" cy="-8" r="2.6"/><circle cy="14" r="2.6"/><path d="M-3.5-2.4-9.8-6.5M3.5-2.4 9.8-6.5M0 4.2v7.2"/>',
  check: '<path d="m-4.5.2 3 3 6-6.4"/>',
};
const MIN_K = 0.08;
const MAX_K = 2.4;
const TWEEN_MS = 320;
const NO_TWEEN_OVER = 600;
const SPOKES_MAX = 24;

const reduced = () => { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; } };
const ease = (t) => 1 - (1 - t) ** 3;

function labelSvg(lines, y, lh) {
  if (!lines.length) return "";
  return `<text class="lbl" y="${y}">${lines.map((l, i) => `<tspan x="0" dy="${i ? lh : 0}">${esc(l)}</tspan>`).join("")}</text>`;
}

function shapeOf(n, m, view) {
  switch (n.type) {
    case "project":
      return `<circle class="shape" r="30"/><g class="glyph on-dark">${GLYPH.hub}</g>${labelSvg(m.lines, 48, m.lh)}`;
    case "document":
      return `<path class="shape" d="M-10-16H6l7 7v22a3 3 0 0 1-3 3h-20a3 3 0 0 1-3-3v-26a3 3 0 0 1 3-3z"/><path class="fold" d="M6-16v7h7"/>`
        + `<text class="ext" y="6">${esc(EXT_TAG[n.ext] || (n.ext || "?").slice(0, 3).toUpperCase())}</text>${labelSvg(m.lines, 31, m.lh)}`;
    case "folder":
      return `<rect class="shape" x="-17" y="-14" width="34" height="28" rx="7"/><g class="glyph">${GLYPH.folder}</g>${labelSvg(m.lines, 31, m.lh)}`;
    case "task": {
      const inner = n.state === "ok" ? `<g class="glyph tick">${GLYPH.check}</g>` : n.state === "open" ? "" : '<circle class="state" r="3.5"/>';
      return `<rect class="shape" x="-10" y="-10" width="20" height="20" rx="5.5"/>${inner}${labelSvg(m.lines, 25, m.lh)}`;
    }
    case "person":
      return `<circle class="shape" r="13"/><g class="glyph">${GLYPH.person}</g>${labelSvg(m.lines, 28, m.lh)}`;
    default: { // topic · keyword: 알약
      const st = view.state.get(n.id);
      const toggle = st?.canToggle
        ? `<g class="toggle" data-toggle="${esc(n.id)}" transform="translate(${m.w / 2 - 15} 0)"><circle r="10"/><text y="0.5">${st.collapsed ? `+${st.kids}` : "−"}</text></g>` : "";
      return `<rect class="shape" x="${-m.w / 2}" y="${-m.h / 2}" width="${m.w}" height="${m.h}" rx="${m.h / 2}"/>`
        + `<text class="lbl in" x="${-(m.badge || 0) / 2}" y="0.5">${esc(m.lines[0] || "")}</text>${toggle}`;
    }
  }
}

function nodeSvg(n, m, view, isNew) {
  const extra = n.type === "document" ? ` k-${esc(n.kind)} s-${esc(n.status)}` : n.type === "task" ? ` st-${n.state}` : "";
  const hit = m.pill ? "" : `<rect class="hit" x="${m.x0 - 3}" y="${m.y0 - 3}" width="${m.x1 - m.x0 + 6}" height="${m.y1 - m.y0 + 6}"/>`;
  return `<g class="n n-${n.type}${extra}${isNew ? " enter" : ""}" data-id="${esc(n.id)}" role="button" tabindex="0" aria-label="${esc(`${NODE_TYPES[n.type]} ${n.full}`)}">${hit}${shapeOf(n, m, view)}</g>`;
}

// 폴더 묶음: 색 라벨 + 옅은 색 구역(자료 화면의 폴더 구역과 같은 색)
function containerSvg(r, view) {
  const st = r.node ? view.state.get(r.node.id) : null;
  const left = -r.w / 2;
  const top = -r.h / 2;
  const toggle = st?.canToggle
    ? `<g class="toggle" data-toggle="${esc(r.node.id)}" transform="translate(${r.w / 2 - 20} ${top + 20})"><circle r="10"/><text y="0.5">${st.collapsed ? "+" : "−"}</text></g>` : "";
  const count = `<text class="cnt" x="${r.w / 2 - (toggle ? 36 : 14)}" y="${top + 20.5}">${esc(String(r.count ?? ""))}</text>`;
  const key = r.node ? r.node.id : r.id;
  const title = r.node ? `${NODE_TYPES.folder} ${r.node.full}` : "폴더 없는 자료";
  const tone = r.node ? toneOf(r.node.path.split("/")[0]) : 0;
  const chipW = Math.min(r.w - (toggle ? 74 : 44), textWidth(r.label, 12.5) + 34);
  return `<g class="c tone-${tone}${view.hideFolders ? " bare" : ""}" data-c="${esc(r.id)}">
    <rect class="frame" x="${left}" y="${top}" width="${r.w}" height="${r.h}" rx="14"/>
    <g class="head" data-id="${esc(key)}" ${r.node ? 'role="button" tabindex="0"' : ""} aria-label="${esc(title)}">
      <rect class="hit" x="${left}" y="${top}" width="${r.w - (toggle ? 36 : 0)}" height="38"/>
      <rect class="chip" x="${left + 10}" y="${top + 9}" width="${chipW}" height="23" rx="6"/>
      <g class="glyph" transform="translate(${left + 23} ${top + 20.5}) scale(.8)">${GLYPH.folder}</g>
      <text class="name" x="${left + 37}" y="${top + 21}">${esc(r.label)}</text>${count}
    </g>${toggle}</g>`;
}

/** 선의 모양 */
function edgePath(e, P, R) {
  const ra = R.get(e.a);
  const rb = R.get(e.b);
  const pa = ra || P.get(e.a);
  const pb = rb || P.get(e.b);
  if (!pa || !pb) return "";
  const A = ra ? rectEdgePoint(ra, pb.x, pb.y) : pa;
  let B = rb ? rectEdgePoint(rb, pa.x, pa.y) : pb;
  const dx = B.x - A.x;
  const dy = B.y - A.y;
  const len = Math.hypot(dx, dy) || 1;
  if (e.rel === "contains" || e.rel === "belongs_to") return `M${A.x.toFixed(1)} ${A.y.toFixed(1)}L${B.x.toFixed(1)} ${B.y.toFixed(1)}`;
  if (e.rel === "references") B = { x: B.x - (dx / len) * 20, y: B.y - (dy / len) * 20 };
  const bend = Math.min(34, len * 0.09) * (e.id % 2 ? 1 : -1);
  const cx = (A.x + B.x) / 2 - (dy / len) * bend;
  const cy = (A.y + B.y) / 2 + (dx / len) * bend;
  return `M${A.x.toFixed(1)} ${A.y.toFixed(1)}Q${cx.toFixed(1)} ${cy.toFixed(1)} ${B.x.toFixed(1)} ${B.y.toFixed(1)}`;
}

function edgeWidth(e) {
  return (1 + Math.min(0.9, Math.log2(Math.max(1, e.weight)) * 0.3)).toFixed(2);
}

/** 그릴 선: 지도에서 폴더 → 문서 선은 컨테이너로 대신하고, 끈 관계는 뺀다 */
function drawnEdges(view, layout) {
  const out = [];
  const map = view.mode === "map";
  const many = layout.rects.size > SPOKES_MAX;
  const isDoc = (id) => id.startsWith("d:");
  for (const e of view.edges) {
    if (e.hidden) continue;
    if (map && e.rel === "contains" && isDoc(e.b)) continue;
    if (map && e.rel === "belongs_to" && isDoc(e.a)) continue;
    if (map && view.hideFolders && e.rel === "contains") continue;
    if (map && many && e.rel === "contains" && e.a.startsWith("p:")) continue; // 폴더가 많으면 가운데서 뻗는 선은 글자를 가리기만 한다
    out.push(e);
  }
  if (map && !view.hideFolders && !view.hiddenRels?.has("belongs_to")) {
    for (const r of layout.rects.values()) {
      if (!r.node) out.push({ id: out.length + view.edges.length, a: r.parentId, b: r.id, rel: "belongs_to", weight: 1, synthetic: true });
    }
  }
  return out;
}

export function createCanvas(host, handlers) {
  host.innerHTML = `<svg class="bn-svg" role="application" aria-label="지식 그래프. 끌어서 이동, 휠로 확대·축소, 노드를 눌러 상세 보기" tabindex="0">
    <defs><marker id="bn-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 10 5 0 10z" class="arrow"/></marker></defs>
    <g class="world"><g class="l-containers"></g><g class="l-edges"></g><g class="l-nodes"></g></g></svg><div class="bn-tip hidden" role="tooltip"></div>`;
  const svg = host.querySelector("svg");
  const world = svg.querySelector(".world");
  const lContainers = svg.querySelector(".l-containers");
  const lEdges = svg.querySelector(".l-edges");
  const lNodes = svg.querySelector(".l-nodes");
  const tip = host.querySelector(".bn-tip");
  const ctrl = new AbortController();
  const on = (type, fn, opts = {}) => svg.addEventListener(type, fn, { signal: ctrl.signal, ...opts });

  const T = { x: 0, y: 0, k: 1 };
  let insets = { t: 72, r: 24, b: 56, l: 24 };
  let view = null;
  let layout = null;
  let cur = { pos: new Map(), rects: new Map() };
  let nodeEls = new Map();
  let rectEls = new Map();
  let edgeEls = [];
  let edges = [];
  let incident = new Map();     // 노드 → 그린 선 번호
  let neighbors = new Map();    // 노드 → 이웃(그리지 않은 포함 선 포함)
  let rectDocs = new Map();     // 컨테이너 → 안의 문서
  let selected = null;
  let tweenId = 0;
  let viewTween = 0;
  let userMoved = false;
  let lod = "";

  function applyTransform() {
    world.setAttribute("transform", `translate(${T.x.toFixed(2)} ${T.y.toFixed(2)}) scale(${T.k.toFixed(4)})`);
    handlers.onZoom?.(T.k);
    const next = T.k < 0.36 ? "lod2" : T.k < 0.62 ? "lod1" : "";
    if (next !== lod) {
      if (lod) svg.classList.remove(lod);
      if (next) svg.classList.add(next);
      lod = next;
    }
  }

  function clientPoint(e) {
    const r = svg.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }

  function zoomAt(px, py, factor) {
    const k = Math.max(MIN_K, Math.min(MAX_K, T.k * factor));
    if (k === T.k) return;
    T.x = px - ((px - T.x) * k) / T.k;
    T.y = py - ((py - T.y) * k) / T.k;
    T.k = k;
    applyTransform();
  }

  function tweenTransform(tx, ty, tk, ms = TWEEN_MS) {
    const id = ++viewTween;
    if (reduced() || ms <= 0) {
      T.x = tx; T.y = ty; T.k = tk;
      applyTransform();
      return;
    }
    const from = { ...T };
    const start = performance.now();
    const step = (now) => {
      if (id !== viewTween) return;
      const p = Math.min(1, (now - start) / ms);
      const t = ease(p);
      T.x = from.x + (tx - from.x) * t;
      T.y = from.y + (ty - from.y) * t;
      T.k = from.k + (tk - from.k) * t;
      applyTransform();
      if (p < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function currentBounds() {
    let x0 = Infinity;
    let y0 = Infinity;
    let x1 = -Infinity;
    let y1 = -Infinity;
    for (const [id, p] of cur.pos) {
      const m = layout?.metrics.get(id);
      if (!m) continue;
      x0 = Math.min(x0, p.x + m.x0);
      x1 = Math.max(x1, p.x + m.x1);
      y0 = Math.min(y0, p.y + m.y0);
      y1 = Math.max(y1, p.y + m.y1);
    }
    for (const r of cur.rects.values()) {
      x0 = Math.min(x0, r.x - r.w / 2);
      x1 = Math.max(x1, r.x + r.w / 2);
      y0 = Math.min(y0, r.y - r.h / 2);
      y1 = Math.max(y1, r.y + r.h / 2);
    }
    return x0 === Infinity ? null : { x0, y0, x1, y1 };
  }

  function fit(animate = true) {
    const b = layout ? { ...currentBounds() } : null;
    if (!b || b.x0 === undefined) return;
    const W = host.clientWidth;
    const H = host.clientHeight;
    if (!W || !H) return;
    const k = Math.max(MIN_K, Math.min(1.05, (W - insets.l - insets.r) / Math.max(1, b.x1 - b.x0), (H - insets.t - insets.b) / Math.max(1, b.y1 - b.y0)));
    const x = insets.l + (W - insets.l - insets.r - (b.x1 - b.x0) * k) / 2 - b.x0 * k;
    const y = insets.t + (H - insets.t - insets.b - (b.y1 - b.y0) * k) / 2 - b.y0 * k;
    userMoved = false;
    tweenTransform(x, y, k, animate ? TWEEN_MS : 0);
  }

  function centerOn(id, minK = 0.85) {
    const p = layout?.pos.get(id) || layout?.rects.get(id);
    if (!p) return;
    const W = host.clientWidth;
    const H = host.clientHeight;
    const k = Math.max(T.k, Math.min(minK, MAX_K));
    userMoved = true;
    tweenTransform((W + insets.l - insets.r) / 2 - p.x * k, (H + insets.t - insets.b) / 2 - p.y * k, k);
  }

  function placeAll() {
    for (const [id, el] of nodeEls) {
      const p = cur.pos.get(id);
      if (p) el.setAttribute("transform", `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`);
    }
    for (const [id, el] of rectEls) {
      const r = cur.rects.get(id);
      if (r) el.setAttribute("transform", `translate(${r.x.toFixed(1)} ${r.y.toFixed(1)})`);
    }
    edges.forEach((e, i) => edgeEls[i].setAttribute("d", edgePath(e, cur.pos, cur.rects)));
  }

  function animateTo(target, prev) {
    const id = ++tweenId;
    const total = target.pos.size;
    if (!prev || reduced() || total > NO_TWEEN_OVER) {
      cur = target;
      placeAll();
      return;
    }
    const from = { pos: new Map(), rects: new Map() };
    for (const [k, p] of target.pos) from.pos.set(k, prev.pos.get(k) || p);
    for (const [k, r] of target.rects) from.rects.set(k, prev.rects.get(k) || r);
    const frame = { pos: new Map(), rects: new Map() };
    const start = performance.now();
    const step = (now) => {
      if (id !== tweenId) return;
      const p = Math.min(1, (now - start) / TWEEN_MS);
      const t = ease(p);
      for (const [k, b] of target.pos) {
        const a = from.pos.get(k);
        frame.pos.set(k, { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
      }
      for (const [k, b] of target.rects) {
        const a = from.rects.get(k);
        frame.rects.set(k, { ...b, x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
      }
      cur = frame;
      placeAll();
      if (p < 1) requestAnimationFrame(step);
      else { cur = target; placeAll(); }
    };
    cur = from;
    placeAll();
    requestAnimationFrame(step);
  }

  function applySelection() {
    const has = Boolean(selected && (nodeEls.has(selected) || rectEls.has(selected)));
    svg.classList.toggle("has-sel", has);
    const nb = has ? neighbors.get(selected) || new Set() : new Set();
    for (const [id, el] of nodeEls) {
      el.classList.toggle("on", has && id === selected);
      el.classList.toggle("nb", has && nb.has(id));
      el.setAttribute("aria-pressed", String(has && id === selected));
    }
    const hot = new Set(has ? incident.get(selected) || [] : []);
    edgeEls.forEach((el, i) => el.classList.toggle("on", hot.has(i)));
    for (const [id, el] of rectEls) {
      const nid = layout?.rects.get(id)?.node?.id;
      const inside = has && (rectDocs.get(id) || []).some((did) => did === selected || nb.has(did));
      el.classList.toggle("on", has && nid === selected);
      el.classList.toggle("nb", has && (nid === selected || nb.has(nid) || inside));
    }
  }

  let hoverId = null;
  function setHover(id) {
    if (id === hoverId) return;
    hoverId = id;
    svg.classList.toggle("has-hov", Boolean(id));
    edgeEls.forEach((el) => el.classList.remove("hv"));
    if (!id) return;
    for (const i of incident.get(id) || []) edgeEls[i]?.classList.add("hv");
  }

  function showTip(id, x, y) {
    const n = handlers.getNode(id);
    if (!n) return hideTip();
    const sub = [NODE_TYPES[n.type], n.type === "document" ? n.kindLabel : "", n.taskKind || ""].filter(Boolean).join(" · ");
    tip.innerHTML = `<b>${esc(n.full)}</b><span>${esc(sub)}${n.path && n.type === "document" ? `<br>${esc(n.path)}` : ""}</span>`;
    tip.classList.remove("hidden");
    const W = host.clientWidth;
    const H = host.clientHeight;
    tip.style.left = `${Math.min(x + 14, W - tip.offsetWidth - 8)}px`;
    tip.style.top = `${Math.min(y + 16, H - tip.offsetHeight - 8)}px`;
  }
  function hideTip() { tip.classList.add("hidden"); }

  // ── 포인터 ──
  const pointers = new Map();
  let act = null;
  let pinch = null;
  let lastUp = { id: null, t: 0 };

  function moveNode(id, dx, dy) {
    const inMap = view.mode === "map";
    const rectId = inMap ? (id.startsWith("f:") ? id : id.startsWith("root:") ? id : null) : null;
    if (rectId) {
      const r = cur.rects.get(rectId);
      if (!r) return;
      r.x += dx;
      r.y += dy;
      rectEls.get(rectId)?.setAttribute("transform", `translate(${r.x.toFixed(1)} ${r.y.toFixed(1)})`);
      for (const did of rectDocs.get(rectId) || []) {
        const p = cur.pos.get(did);
        if (p) {
          p.x += dx;
          p.y += dy;
          nodeEls.get(did)?.setAttribute("transform", `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`);
        }
      }
      edges.forEach((e, i) => edgeEls[i].setAttribute("d", edgePath(e, cur.pos, cur.rects)));
      return;
    }
    const p = cur.pos.get(id);
    if (!p) return;
    p.x += dx;
    p.y += dy;
    nodeEls.get(id)?.setAttribute("transform", `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`);
    for (const i of incident.get(id) || []) edgeEls[i]?.setAttribute("d", edgePath(edges[i], cur.pos, cur.rects));
  }

  on("pointerdown", (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    hideTip();
    tweenId += 1; viewTween += 1;
    if (cur !== layout && layout) { cur = layout; placeAll(); }
    try { svg.setPointerCapture(e.pointerId); } catch { /* 시험 환경 */ }
    pointers.set(e.pointerId, clientPoint(e));
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { dist: Math.hypot(a.x - b.x, a.y - b.y) };
      act = null;
      return;
    }
    const toggle = e.target.closest?.("[data-toggle]");
    const el = e.target.closest?.("[data-id]");
    const pt = clientPoint(e);
    act = { kind: el ? "node" : "pan", id: el?.dataset.id || null, toggle: toggle?.dataset.toggle || null, sx: pt.x, sy: pt.y, lx: pt.x, ly: pt.y, moved: false, total: { x: 0, y: 0 } };
    if (el) el.classList.add("grab");
  });

  on("pointermove", (e) => {
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, clientPoint(e));
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      zoomAt((a.x + b.x) / 2, (a.y + b.y) / 2, dist / (pinch.dist || 1));
      pinch.dist = dist;
      userMoved = true;
      return;
    }
    if (!act) {
      if (e.pointerType === "mouse") {
        const el = e.target.closest?.("[data-id]");
        const id = el?.dataset.id;
        if (id && !id.startsWith("root:")) {
          const pt = clientPoint(e);
          showTip(id, pt.x, pt.y);
        } else hideTip();
        setHover(id || null);
      }
      return;
    }
    const pt = clientPoint(e);
    if (!act.moved && Math.hypot(pt.x - act.sx, pt.y - act.sy) < 4) return;
    act.moved = true;
    const dx = pt.x - act.lx;
    const dy = pt.y - act.ly;
    act.lx = pt.x;
    act.ly = pt.y;
    if (act.kind === "pan") {
      T.x += dx;
      T.y += dy;
      userMoved = true;
      applyTransform();
      svg.classList.add("panning");
    } else if (act.id) {
      const wx = dx / T.k;
      const wy = dy / T.k;
      act.total.x += wx;
      act.total.y += wy;
      moveNode(act.id, wx, wy);
    }
  });

  function endPointer(e) {
    pointers.delete(e.pointerId);
    if (pinch && pointers.size < 2) pinch = null;
    const a = act;
    act = null;
    svg.classList.remove("panning");
    lNodes.querySelectorAll(".grab").forEach((x) => x.classList.remove("grab"));
    lContainers.querySelectorAll(".grab").forEach((x) => x.classList.remove("grab"));
    if (!a) return;
    if (a.moved) {
      if (a.kind === "node" && a.id) handlers.onPin?.(a.id, a.total.x, a.total.y);
      return;
    }
    if (a.toggle) { handlers.onToggle?.(a.toggle); return; }
    if (a.kind === "pan") { handlers.onSelect?.(null); return; }
    if (a.id?.startsWith("root:")) return;
    const now = performance.now();
    if (lastUp.id === a.id && now - lastUp.t < 340) {
      lastUp = { id: null, t: 0 };
      handlers.onOpen?.(a.id);
      return;
    }
    lastUp = { id: a.id, t: now };
    handlers.onSelect?.(a.id);
  }
  on("pointerup", endPointer);
  on("pointercancel", (e) => { pointers.delete(e.pointerId); act = null; pinch = null; });
  on("pointerleave", () => { if (!act) { hideTip(); setHover(null); } });

  on("wheel", (e) => {
    e.preventDefault();
    const pt = clientPoint(e);
    const delta = e.deltaY * (e.deltaMode === 1 ? 16 : 1);
    zoomAt(pt.x, pt.y, Math.exp(-delta * (e.ctrlKey ? 0.01 : 0.0015)));
    userMoved = true;
    hideTip();
  }, { passive: false });

  on("keydown", (e) => {
    const el = e.target.closest?.("[data-id]");
    if (el && (e.key === "Enter" || e.key === " ")) {
      e.preventDefault();
      if (e.shiftKey) handlers.onOpen?.(el.dataset.id);
      else handlers.onSelect?.(el.dataset.id);
      return;
    }
    const W = host.clientWidth / 2;
    const H = host.clientHeight / 2;
    const step = 60;
    const keys = {
      "+": () => zoomAt(W, H, 1.2), "=": () => zoomAt(W, H, 1.2), "-": () => zoomAt(W, H, 1 / 1.2), 0: () => fit(),
      ArrowLeft: () => { T.x += step; applyTransform(); }, ArrowRight: () => { T.x -= step; applyTransform(); },
      ArrowUp: () => { T.y += step; applyTransform(); }, ArrowDown: () => { T.y -= step; applyTransform(); },
      Escape: () => handlers.onSelect?.(null),
    };
    if (keys[e.key]) {
      e.preventDefault();
      keys[e.key]();
    }
  });
  on("focusin", (e) => {
    const el = e.target.closest?.("[data-id]");
    if (!el || !el.matches(":focus-visible")) return;
    const r = el.getBoundingClientRect();
    const h = host.getBoundingClientRect();
    showTip(el.dataset.id, r.right - h.left, r.bottom - h.top);
  });
  on("focusout", hideTip);

  const resize = new ResizeObserver(() => { if (view && !userMoved) fit(false); });
  resize.observe(host);

  return {
    setInsets(v) { insets = { ...insets, ...v }; },
    setView(nextView, nextLayout, { animate = true, fitView = false } = {}) {
      tweenId += 1;
      const prev = cur.pos.size ? cur : null;
      view = nextView;
      layout = nextLayout;
      edges = drawnEdges(view, layout);
      const prevIds = prev ? prev.pos : new Map();
      lContainers.innerHTML = view.mode === "map" ? [...layout.rects.values()].map((r) => containerSvg(r, view)).join("") : "";
      lEdges.innerHTML = edges.map((e, i) => `<path class="e e-${e.rel}" data-i="${i}" fill="none" stroke-width="${edgeWidth(e)}"${e.rel === "references" ? ' marker-end="url(#bn-arrow)"' : ""}></path>`).join("");
      lNodes.innerHTML = view.nodes
        .filter((n) => layout.pos.has(n.id))
        .map((n) => nodeSvg(n, layout.metrics.get(n.id), view, prev && !prevIds.has(n.id)))
        .join("");
      nodeEls = new Map();
      lNodes.querySelectorAll("[data-id]").forEach((el) => nodeEls.set(el.dataset.id, el));
      rectEls = new Map();
      lContainers.querySelectorAll("[data-c]").forEach((el) => rectEls.set(el.dataset.c, el));
      edgeEls = [...lEdges.querySelectorAll("path")];
      incident = new Map();
      edges.forEach((e, i) => {
        if (!incident.has(e.a)) incident.set(e.a, []);
        if (!incident.has(e.b)) incident.set(e.b, []);
        incident.get(e.a).push(i);
        incident.get(e.b).push(i);
      });
      rectDocs = new Map();
      for (const n of view.nodes) {
        if (n.type !== "document") continue;
        const owner = n.parent?.startsWith("p:") ? `root:${n.pid}` : n.parent;
        if (!rectDocs.has(owner)) rectDocs.set(owner, []);
        rectDocs.get(owner).push(n.id);
      }
      neighbors = new Map();
      for (const e of view.edges) {
        if (e.hidden) continue;
        if (!neighbors.has(e.a)) neighbors.set(e.a, new Set());
        if (!neighbors.has(e.b)) neighbors.set(e.b, new Set());
        neighbors.get(e.a).add(e.b);
        neighbors.get(e.b).add(e.a);
      }
      svg.classList.toggle("dense", edges.length > 90);
      hoverId = null;
      svg.classList.remove("has-hov");
      animateTo({ pos: layout.pos, rects: layout.rects }, prev);
      applySelection();
      if (fitView === true || !prev || (fitView === "auto" && !userMoved)) {
        const target = cur;
        cur = { pos: layout.pos, rects: layout.rects };
        fit(Boolean(prev));
        cur = target;
      }
    },
    select(id) {
      selected = id;
      applySelection();
    },
    fit,
    zoomBy(f) { zoomAt(host.clientWidth / 2, host.clientHeight / 2, f); userMoved = true; },
    centerOn,
    pulse(id) {
      const el = nodeEls.get(id) || lContainers.querySelector(`[data-c="${CSS.escape(id)}"]`);
      if (!el) return;
      el.classList.remove("pulse");
      el.getBoundingClientRect();
      el.classList.add("pulse");
      setTimeout(() => el.classList.remove("pulse"), 1500);
    },
    destroy() {
      ctrl.abort();
      resize.disconnect();
      tweenId += 1;
      viewTween += 1;
    },
  };
}
