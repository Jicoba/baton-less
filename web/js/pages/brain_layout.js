// 지식 그래프 배치: 같은 데이터·같은 필터면 언제나 같은 자리(난수 없음). DOM 을 쓰지 않는다(tests/test_brain.py 가 node 로 돌린다).
// 지도: 프로젝트를 가운데 두고 주제 → 업무 → 키워드 → 관계자를 안쪽 고리에, 폴더(문서를 담은 컨테이너)를 바깥 고리에 놓는다.
// 집중 보기: 고른 노드를 가운데 두고 1칸·2칸 이웃을 고리로 놓는다.

const FONT = { project: 15, topic: 13, keyword: 11.5, task: 11.5, document: 11.5, person: 11.5, folder: 12.5 };
const LINE = { project: 19, topic: 16, keyword: 14, task: 14, document: 14, person: 14, folder: 15 };
const LABEL_W = { project: 180, document: 100, task: 112, person: 92, folder: 118 };
const CELL = { w: 112, h: 86 };  // 컨테이너 안 문서 칸
const PAD = { x: 8, top: 40, bottom: 6 };
const WIDE_X = 1.3;   // 화면이 가로로 넓으므로 고리를 타원으로
const WIDE_Y = 0.92;
const TAU = Math.PI * 2;

/** 글자 폭 추정(한글·한자 1em, 그 밖 0.56em, 공백 0.3em) */
export function textWidth(text, size) {
  let w = 0;
  for (const ch of String(text)) {
    if (ch === " ") w += 0.3;
    else if (ch.charCodeAt(0) > 0x2e7f) w += 1;
    else w += 0.56;
  }
  return w * size;
}

/** 폭에 맞춰 줄을 나눈다. _ · 공백 · - 뒤에서 끊기를 선호하고, 넘치면 마지막 줄을 말줄임한다. */
export function wrapLabel(text, maxWidth, size, maxLines = 2) {
  const chars = [...String(text)];
  const lines = [];
  let i = 0;
  while (i < chars.length && lines.length < maxLines) {
    let w = 0;
    let j = i;
    let lastBreak = -1;
    while (j < chars.length) {
      const cw = textWidth(chars[j], size);
      if (w + cw > maxWidth) break;
      w += cw;
      if ("_ -·,)".includes(chars[j])) lastBreak = j;
      j += 1;
    }
    if (j >= chars.length) {
      lines.push(chars.slice(i).join("").trim());
      i = chars.length;
      break;
    }
    if (lines.length === maxLines - 1) {
      let cut = j;
      while (cut > i && textWidth(chars.slice(i, cut).join("") + "…", size) > maxWidth) cut -= 1;
      lines.push(`${chars.slice(i, cut).join("").replace(/[_\s\-·,]+$/, "")}…`);
      i = chars.length;
      break;
    }
    // 끊을 자리가 줄의 절반보다 앞이면 그냥 폭까지 채운다(비슷한 이름의 파일을 구별하려면 글자가 더 보여야 한다)
    const upto = lastBreak >= i ? textWidth(chars.slice(i, lastBreak + 1).join(""), size) : 0;
    const end = upto >= maxWidth * 0.55 ? lastBreak + 1 : j;
    lines.push(chars.slice(i, end).join("").replace(/_$/, "").trim());
    i = end;
  }
  return lines.filter(Boolean);
}

/** 노드의 모양 크기 · 글자 줄 · 차지하는 상자(가운데 기준) */
function metrics(n, view) {
  const size = FONT[n.type];
  const lh = LINE[n.type];
  if (n.type === "topic" || n.type === "keyword") {
    const lines = wrapLabel(n.label, n.type === "topic" ? 150 : 120, size, 1);
    const st = view.state.get(n.id);
    const badge = st?.canToggle ? 26 : 0;
    const w = textWidth(lines[0] || "", size) + 26 + badge;
    const h = n.type === "topic" ? 30 : 24;
    return { lines, r: h / 2, w, h, badge, x0: -w / 2, x1: w / 2, y0: -h / 2, y1: h / 2, pill: true, size };
  }
  const r = { project: 30, document: 15, task: 10, person: 13, folder: 17 }[n.type];
  const lines = wrapLabel(n.label, LABEL_W[n.type], size, n.type === "document" ? 3 : 2);
  const labelW = Math.max(0, ...lines.map((l) => textWidth(l, size)));
  const half = Math.max(r, labelW / 2);
  const shapeH = n.type === "document" ? 16 : r;
  return { lines, r, w: half * 2, x0: -half, x1: half, y0: -shapeH, y1: shapeH + 5 + lines.length * lh, size, lh };
}

/** 겹치는 상자를 민다. fixed 는 움직이지 않는다. 앞에서부터 차례로 처리해 결과가 늘 같다. */
export function separate(items, { gap = 12, passes = 70 } = {}) {
  for (let pass = 0; pass < passes; pass += 1) {
    let moved = false;
    for (let i = 0; i < items.length; i += 1) {
      const a = items[i];
      for (let j = i + 1; j < items.length; j += 1) {
        const b = items[j];
        const ox = Math.min(a.x + a.x1, b.x + b.x1) - Math.max(a.x + a.x0, b.x + b.x0) + gap;
        if (ox <= 0) continue;
        const oy = Math.min(a.y + a.y1, b.y + b.y1) - Math.max(a.y + a.y0, b.y + b.y0) + gap;
        if (oy <= 0) continue;
        moved = true;
        const wa = a.fixed ? 0 : b.fixed ? 1 : b.mass / (a.mass + b.mass);
        const wb = 1 - wa;
        if (ox < oy) {
          const dir = (a.x + (a.x0 + a.x1) / 2) <= (b.x + (b.x0 + b.x1) / 2) ? 1 : -1;
          if (!a.fixed) a.x -= dir * ox * wa;
          if (!b.fixed) b.x += dir * ox * wb;
        } else {
          const dir = (a.y + (a.y0 + a.y1) / 2) <= (b.y + (b.y0 + b.y1) / 2) ? 1 : -1;
          if (!a.fixed) a.y -= dir * oy * wa;
          if (!b.fixed) b.y += dir * oy * wb;
        }
      }
    }
    if (!moved) break;
  }
}

const angleOf = (x, y) => Math.atan2(y, x);
function circularMean(angles) {
  let sx = 0;
  let sy = 0;
  for (const a of angles) { sx += Math.cos(a); sy += Math.sin(a); }
  return sx === 0 && sy === 0 ? null : Math.atan2(sy, sx);
}

/** 바라는 각도 순서를 지키며 최소 간격만큼 벌린다 */
export function spreadAngles(items, minGap) {
  const n = items.length;
  if (!n) return;
  items.sort((a, b) => a.want - b.want || a.order - b.order);
  const gap = Math.min(minGap, TAU / n);
  const th = items.map((it) => it.want);
  for (let pass = 0; pass < 120; pass += 1) {
    let moved = false;
    for (let i = 0; i < n; i += 1) {
      const j = (i + 1) % n;
      const next = j === 0 ? th[0] + TAU : th[j];
      const lack = gap - (next - th[i]);
      if (lack > 1e-4 && n > 1) {
        th[i] -= lack / 2;
        th[j] += lack / 2;
        moved = true;
      }
    }
    if (!moved) break;
  }
  items.forEach((it, i) => { it.angle = th[i]; });
}

const hashOf = (s) => {
  let h = 0;
  for (let i = 0; i < s.length; i += 1) h = (h * 31 + s.charCodeAt(i)) % 9973;
  return h;
};

function containerSize(n, docs) {
  const label = wrapLabel(n?.label || "폴더 없는 자료", 190, FONT.folder, 1);
  const headW = textWidth(label[0] || "", FONT.folder) + 104; // 색 라벨 + 개수 + 펼침 단추
  if (!docs.length) return { w: Math.max(150, headW), h: 40, cols: 0, label };
  const cols = docs.length <= 3 ? docs.length : docs.length === 4 ? 2 : Math.min(7, Math.ceil(Math.sqrt(docs.length * 1.5)));
  const rows = Math.ceil(docs.length / cols);
  return { w: Math.max(150, headW, cols * CELL.w + PAD.x * 2), h: PAD.top + rows * CELL.h + PAD.bottom, cols, label };
}

/** 프로젝트 하나의 지도(가운데 0,0) */
function layoutProject(p, nodes, view, m) {
  const out = { pos: new Map(), rects: new Map() };
  const folders = nodes.filter((n) => n.type === "folder").sort((a, b) => (a.path < b.path ? -1 : 1));
  const docs = nodes.filter((n) => n.type === "document");
  const docsIn = new Map();
  for (const d of docs) {
    if (!docsIn.has(d.parent)) docsIn.set(d.parent, []);
    docsIn.get(d.parent).push(d);
  }

  // 1) 컨테이너 크기(경로 순서 — 부모 폴더 바로 뒤에 하위 폴더)
  const items = [];
  const rootDocs = docsIn.get(p.id) || [];
  const push = (id, n, parentId, ds) => items.push({ id, node: n, parentId, docs: ds, ...containerSize(n, ds) });
  if (rootDocs.length) push(`root:${p.pid}`, null, p.id, rootDocs);
  for (const f of folders) push(f.id, f, f.parent, docsIn.get(f.id) || []);

  // 2) 안쪽 고리의 크기(개수만으로 정해지므로 각도보다 먼저 계산한다)
  const rings = [];
  let R = 0;
  for (const [type, spacing, minR, step] of [["topic", 142, 128, 0], ["task", 124, 214, 92], ["keyword", 120, 214, 72], ["person", 112, 214, 80]]) {
    const list = nodes.filter((n) => n.type === type);
    if (!list.length) continue;
    const rows = list.length > 28 ? 3 : list.length > 14 ? 2 : 1;
    const radius = Math.max(R ? R + step : minR, (list.length / rows) * spacing / (TAU * 1.05));
    rings.push({ type, list, rows, radius, spacing });
    R = radius + (rows - 1) * 56;
  }

  // 3) 바깥 고리: 컨테이너. 한 고리가 차면 바깥 고리로 넘어간다(폴더가 많아도 지도가 지나치게 커지지 않는다)
  const perimeter = (rad) => TAU * rad * (WIDE_X + WIDE_Y) / 2;
  let ringStart = Math.max(R, 60) + 60;
  let idx = 0;
  while (idx < items.length) {
    const row = [];
    let used = 0;
    let rowH = 0;
    while (idx < items.length) {
      const it = items[idx];
      const h = Math.max(rowH, it.h);
      const need = used + Math.max(it.w, it.h) + 28;
      if (row.length && need > perimeter(ringStart + h / 2)) break;
      row.push(it);
      used = need;
      rowH = h;
      idx += 1;
    }
    const rad = ringStart + rowH / 2;
    const firstPart = ((Math.max(row[0].w, row[0].h) + 28) / used) * TAU;
    let at = -Math.PI / 2 - firstPart / 2;
    for (const it of row) {
      const part = ((Math.max(it.w, it.h) + 28) / used) * TAU;
      it.angle = at + part / 2;
      it.x = Math.cos(it.angle) * rad * WIDE_X;
      it.y = Math.sin(it.angle) * rad * WIDE_Y;
      at += part;
    }
    ringStart = rad + rowH / 2 + 44;
  }

  // 안쪽 노드는 연결된 문서·폴더 쪽으로 기울인다
  const containerAngle = new Map();
  for (const it of items) {
    containerAngle.set(it.id, it.angle);
    for (const d of it.docs) containerAngle.set(d.id, it.angle);
  }
  const around = new Map();
  for (const e of view.edges) {
    if (!around.has(e.a)) around.set(e.a, []);
    if (!around.has(e.b)) around.set(e.b, []);
    around.get(e.a).push(e.b);
    around.get(e.b).push(e.a);
  }
  const wantOf = (n, fallback) => {
    const angles = (around.get(n.id) || []).map((id) => containerAngle.get(id)).filter((a) => a !== undefined);
    const mean = circularMean(angles);
    return mean === null ? fallback : mean;
  };
  for (const { type, list: ringNodes, rows, radius, spacing } of rings) {
    const list = ringNodes.map((n, i) => {
      const up = n.type === "task" ? out.pos.get(n.parent) : null;
      const fallback = up ? angleOf(up.x / WIDE_X, up.y / WIDE_Y) : -Math.PI / 2 + (TAU * i) / ringNodes.length;
      return { n, order: i, want: up ? fallback + ((hashOf(n.id) % 100) / 100) * 0.1 : wantOf(n, fallback) };
    });
    spreadAngles(list, type === "topic" ? (TAU / list.length) * 0.82 : spacing / (radius * 1.1));
    list.forEach((it, i) => {
      const rad = radius + (i % rows) * 56;
      out.pos.set(it.n.id, { x: Math.cos(it.angle) * rad * WIDE_X, y: Math.sin(it.angle) * rad * WIDE_Y });
    });
  }

  // 4) 겹침 제거(프로젝트는 고정, 큰 컨테이너가 덜 움직인다)
  const boxes = [{ id: p.id, x: 0, y: 0, fixed: true, mass: 1e6, ...m.get(p.id) }];
  for (const n of nodes) {
    if (out.pos.has(n.id)) {
      const pt = out.pos.get(n.id);
      const met = m.get(n.id);
      boxes.push({ id: n.id, x: pt.x, y: pt.y, mass: 1, x0: met.x0, x1: met.x1, y0: met.y0, y1: met.y1, semantic: true });
    }
  }
  for (const it of items) {
    boxes.push({ id: it.id, x: it.x, y: it.y, mass: Math.sqrt(it.w * it.h), x0: -it.w / 2, x1: it.w / 2, y0: -it.h / 2, y1: it.h / 2, rect: it });
  }
  separate(boxes, { gap: 14, passes: 90 });
  out.pos.set(p.id, { x: 0, y: 0 });
  for (const b of boxes) {
    if (b.rect) {
      const it = b.rect;
      out.rects.set(it.id, { id: it.id, x: b.x, y: b.y, w: it.w, h: it.h, label: it.label[0] || "", node: it.node, parentId: it.parentId, count: it.node ? it.node.docCount : it.docs.length });
      const left = b.x - it.w / 2 + PAD.x + (it.w - PAD.x * 2 - it.cols * CELL.w) / 2;
      const top = b.y - it.h / 2 + PAD.top;
      it.docs.forEach((d, i) => {
        const col = it.cols ? i % it.cols : 0;
        const row = it.cols ? Math.floor(i / it.cols) : 0;
        out.pos.set(d.id, { x: left + col * CELL.w + CELL.w / 2, y: top + row * CELL.h + 17 });
      });
    } else if (b.semantic) {
      out.pos.set(b.id, { x: b.x, y: b.y });
    }
  }
  return out;
}

function boundsOf(pos, rects, m) {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const [id, pt] of pos) {
    const met = m.get(id);
    if (!met) continue;
    x0 = Math.min(x0, pt.x + met.x0);
    x1 = Math.max(x1, pt.x + met.x1);
    y0 = Math.min(y0, pt.y + met.y0);
    y1 = Math.max(y1, pt.y + met.y1);
  }
  for (const r of rects.values()) {
    x0 = Math.min(x0, r.x - r.w / 2);
    x1 = Math.max(x1, r.x + r.w / 2);
    y0 = Math.min(y0, r.y - r.h / 2);
    y1 = Math.max(y1, r.y + r.h / 2);
  }
  return x0 === Infinity ? { x0: 0, y0: 0, x1: 0, y1: 0 } : { x0, y0, x1, y1 };
}

function layoutMap(view, m) {
  const projects = view.nodes.filter((n) => n.type === "project");
  const parts = projects.map((p) => {
    const nodes = view.nodes.filter((n) => n.pid === p.pid);
    const part = layoutProject(p, nodes, view, m);
    return { p, ...part, bounds: boundsOf(part.pos, part.rects, m) };
  });
  // 여러 프로젝트면 여러 줄로 놓는다(넓이 기준, 순서는 API 순서 그대로)
  const area = parts.reduce((sum, a) => sum + (a.bounds.x1 - a.bounds.x0 + 140) * (a.bounds.y1 - a.bounds.y0 + 140), 0);
  const rowWidth = Math.sqrt(area * 2.2);
  const pos = new Map();
  const rects = new Map();
  let cx = 0;
  let cy = 0;
  let rowH = 0;
  for (const part of parts) {
    const w = part.bounds.x1 - part.bounds.x0 + 140;
    const h = part.bounds.y1 - part.bounds.y0 + 140;
    if (cx > 0 && cx + w > rowWidth) {
      cx = 0;
      cy += rowH;
      rowH = 0;
    }
    const dx = cx - part.bounds.x0 + 70;
    const dy = cy - part.bounds.y0 + 70;
    for (const [id, pt] of part.pos) pos.set(id, { x: pt.x + dx, y: pt.y + dy });
    for (const [id, r] of part.rects) rects.set(id, { ...r, x: r.x + dx, y: r.y + dy });
    cx += w;
    rowH = Math.max(rowH, h);
  }
  return { pos, rects };
}

function layoutFocus(view, m) {
  const pos = new Map();
  const rects = new Map();
  const center = view.focusId;
  if (!center) return { pos, rects };
  pos.set(center, { x: 0, y: 0 });
  const order = { project: 0, topic: 1, task: 2, folder: 3, document: 4, person: 5, keyword: 6 };
  const layer1 = view.nodes.filter((n) => view.hop.get(n.id) === 1).sort((a, b) => order[a.type] - order[b.type] || (a.label < b.label ? -1 : 1));
  const layer2 = view.nodes.filter((n) => view.hop.get(n.id) === 2).sort((a, b) => order[a.type] - order[b.type] || (a.label < b.label ? -1 : 1));
  const R1 = Math.max(170, (layer1.length * 124) / (TAU * 1.08));
  const angle1 = new Map();
  layer1.forEach((n, i) => {
    const th = -Math.PI / 2 + (TAU * i) / Math.max(1, layer1.length);
    angle1.set(n.id, th);
    pos.set(n.id, { x: Math.cos(th) * R1 * WIDE_X, y: Math.sin(th) * R1 * WIDE_Y });
  });
  if (layer2.length) {
    const around = new Map();
    for (const e of view.edges) {
      if (!around.has(e.a)) around.set(e.a, []);
      if (!around.has(e.b)) around.set(e.b, []);
      around.get(e.a).push(e.b);
      around.get(e.b).push(e.a);
    }
    const rows = layer2.length > 30 ? 3 : layer2.length > 16 ? 2 : 1;
    const R2 = Math.max(R1 + 170, ((layer2.length / rows) * 120) / (TAU * 1.05));
    const list = layer2.map((n, i) => {
      const ups = (around.get(n.id) || []).map((id) => angle1.get(id)).filter((a) => a !== undefined);
      return { n, order: i, want: circularMean(ups) ?? -Math.PI / 2 + (TAU * i) / layer2.length };
    });
    spreadAngles(list, (120 * rows) / (R2 * 1.05) / rows);
    list.forEach((it, i) => {
      const rad = R2 + (i % rows) * 70;
      pos.set(it.n.id, { x: Math.cos(it.angle) * rad * WIDE_X, y: Math.sin(it.angle) * rad * WIDE_Y });
    });
  }
  const boxes = [...pos.entries()].map(([id, pt]) => ({ id, x: pt.x, y: pt.y, fixed: id === center, mass: 1, ...pickBox(m.get(id)) }));
  separate(boxes, { gap: 12, passes: 60 });
  for (const b of boxes) pos.set(b.id, { x: b.x, y: b.y });
  return { pos, rects };
}

const pickBox = (met) => ({ x0: met.x0, x1: met.x1, y0: met.y0, y1: met.y1 });

/** view → { pos: 노드 자리, rects: 폴더 컨테이너, metrics, bounds }. pins: {id: {dx, dy}} 끌어 옮긴 자리 */
export function layoutView(view, pins = {}) {
  const m = new Map();
  for (const n of view.nodes) m.set(n.id, metrics(n, view));
  const { pos, rects } = view.mode === "focus" ? layoutFocus(view, m) : layoutMap(view, m);
  // 끌어 옮긴 자리: 컨테이너를 옮기면 안의 문서도 함께 옮긴다
  for (const [id, r] of rects) {
    const pin = pins[id];
    if (pin) {
      r.x += pin.dx;
      r.y += pin.dy;
    }
  }
  for (const n of view.nodes) {
    const pt = pos.get(n.id);
    if (!pt) continue;
    if (view.mode === "map" && n.type === "document") {
      const key = n.parent && n.parent.startsWith("p:") ? `root:${n.pid}` : n.parent;
      const pin = pins[key];
      if (pin) {
        pt.x += pin.dx;
        pt.y += pin.dy;
      }
    }
    const own = pins[n.id];
    if (own && !(view.mode === "map" && n.type === "folder")) {
      pt.x += own.dx;
      pt.y += own.dy;
    }
  }
  return { pos, rects, metrics: m, bounds: boundsOf(pos, rects, m) };
}

/** 점과 컨테이너 테두리의 만나는 곳(선이 상자 안으로 들어가지 않게) */
export function rectEdgePoint(rect, tx, ty) {
  const dx = tx - rect.x;
  const dy = ty - rect.y;
  if (!dx && !dy) return { x: rect.x, y: rect.y };
  const sx = dx ? (rect.w / 2) / Math.abs(dx) : Infinity;
  const sy = dy ? (rect.h / 2) / Math.abs(dy) : Infinity;
  const s = Math.min(sx, sy);
  return { x: rect.x + dx * s, y: rect.y + dy * s };
}
