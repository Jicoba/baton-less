"""PP-OCRv5 추론: 글자 줄 찾기(검출, DB) → 줄마다 글자 읽기(인식, CTC). ONNX Runtime + numpy + Pillow.

OpenCV 를 쓰지 않으려고 검출 후처리의 '윤곽선 + 최소 회전 사각형'을 '축 정렬 덩어리 상자'로 근사한다
(행 단위 구간을 합집합 찾기로 묶음). 업무 문서처럼 가로로 쓴 글에는 차이가 거의 없다(kordoc 와 같은 근사).
상자 점수는 덩어리에 속한 칸만의 평균 확률이다 — 스캔이 조금 기울면 긴 줄의 축 정렬 상자에 빈칸이 많이 섞여
상자 전체 평균이 기준 아래로 떨어지기 때문(0.6° 기울인 합성 공문에서 7줄 중 2줄을 놓쳤음).
앞처리 값은 PaddleOCR 기본값: 검출은 BGR · ImageNet 평균/표준편차, 인식은 높이 48 · (x/255-0.5)/0.5.
"""
from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

DET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)  # BGR 순서로 적용
DET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
DET_THRESH = 0.3        # 글자 확률 지도를 0/1 로 나누는 값
BOX_THRESH = 0.6        # 상자 안 평균 확률이 이보다 낮으면 버림
UNCLIP_RATIO = 1.5      # 검출 지도는 글자보다 조금 안쪽이라 넓혀서 자른다
MIN_BOX = 3
MAX_BOXES = 3000
REC_HEIGHT = 48
REC_MIN_WIDTH = 320
REC_MAX_WIDTH = 2400
REC_BATCH = 8
TEXT_SCORE = 0.5        # 읽은 줄의 평균 확신이 이보다 낮으면 버림
MAX_PIXELS = 24_000_000  # 너무 큰 그림은 줄여서 읽는다


@dataclass
class Line:
    text: str
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 (넣은 그림 기준 픽셀)
    score: float


def components(mask: np.ndarray, score_map: np.ndarray | None = None) -> np.ndarray:
    """0/1 지도에서 8-연결 덩어리마다 상자(x0, y0, x1, y1 — 끝 포함)를 돌려준다.
    score_map 을 주면 다섯째 열에 덩어리 칸들의 평균 값을 붙인다(float 배열)."""
    h, w = mask.shape
    pad = np.zeros((h, w + 2), dtype=np.int8)
    pad[:, 1:-1] = mask
    d = np.diff(pad, axis=1)
    ys, xs0 = np.nonzero(d == 1)   # 구간 시작(행 우선 순서)
    _, xs1 = np.nonzero(d == -1)   # 구간 끝(다음 칸, 열린 끝)
    n = len(ys)
    if not n:
        return np.zeros((0, 4 if score_map is None else 5))
    row_start = np.searchsorted(ys, np.arange(h + 1)).tolist()
    s, e = xs0.tolist(), xs1.tolist()
    parent = list(range(n))

    def find(i: int) -> int:
        root = i
        while parent[root] != root:
            root = parent[root]
        while parent[i] != root:
            parent[i], i = root, parent[i]
        return root

    for y in range(1, h):
        i, i_end, j, j_end = row_start[y - 1], row_start[y], row_start[y], row_start[y + 1]
        while i < i_end and j < j_end:
            if s[j] <= e[i] and s[i] <= e[j]:  # 위아래·대각선으로 닿음
                a, b = find(i), find(j)
                if a != b:
                    parent[b] = a
            if e[i] < e[j]:
                i += 1
            else:
                j += 1
    roots = np.array([find(k) for k in range(n)])
    _, inv = np.unique(roots, return_inverse=True)
    k = inv.max() + 1
    box = np.empty((k, 4), dtype=np.int64)
    box[:, 0], box[:, 1] = w, h
    box[:, 2], box[:, 3] = -1, -1
    np.minimum.at(box[:, 0], inv, xs0)
    np.minimum.at(box[:, 1], inv, ys)
    np.maximum.at(box[:, 2], inv, xs1 - 1)
    np.maximum.at(box[:, 3], inv, ys)
    if score_map is None:
        return box
    cum = np.zeros((h, w + 1), dtype=np.float64)
    np.cumsum(score_map, axis=1, out=cum[:, 1:])
    sums, counts = np.zeros(k), np.zeros(k)
    np.add.at(sums, inv, cum[ys, xs1] - cum[ys, xs0])
    np.add.at(counts, inv, xs1 - xs0)
    return np.column_stack([box, sums / np.maximum(counts, 1)])


def reading_lines(lines: list[Line]) -> list[str]:
    """찾은 줄을 읽는 순서(위 → 아래, 같은 높이는 왼쪽 → 오른쪽)로 이어 글 줄로 만든다. 멀리 떨어진 칸은 두 칸 띄움.
    줄 사이가 벌어진 곳과 칸이 떨어진 줄(표·포스터의 '항목  값') 앞뒤에는 빈 줄을 넣어 문단을 나눈다."""
    rows: list[list[Line]] = []
    for ln in sorted(lines, key=lambda x: (x.box[1] + x.box[3]) / 2):
        cy = (ln.box[1] + ln.box[3]) / 2
        if rows:
            last = rows[-1]
            top, bottom = min(x.box[1] for x in last), max(x.box[3] for x in last)
            if top <= cy <= bottom:
                last.append(ln)
                continue
        rows.append([ln])
    out: list[str] = []
    prev_bottom, prev_split = None, False
    for row in rows:
        row.sort(key=lambda x: x.box[0])
        height = max(1, sum(x.box[3] - x.box[1] for x in row) / len(row))
        text, split = row[0].text, False
        for prev, cur in zip(row, row[1:]):
            far = cur.box[0] - prev.box[2] > height * 1.5
            split |= far
            text += ("  " if far else " ") + cur.text
        top = min(x.box[1] for x in row)
        if out and (split or prev_split or (prev_bottom is not None and top - prev_bottom > height * 0.5)):
            out.append("")
        out.append(text.strip())
        prev_bottom, prev_split = max(x.box[3] for x in row), split
    return out


def load_dict(path: Path) -> list[str]:
    """인식 모델의 글자 목록(inference.yml 의 PostProcess.character_dict). 모든 값을 글자 그대로 읽는다."""
    import yaml

    data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)  # '0'·'~' 같은 글자를 숫자·null 로 바꾸지 않게
    chars = (data.get("PostProcess") or {}).get("character_dict") or []
    if not chars:
        raise ValueError(f"글자 목록이 없습니다: {path}")
    return [str(c) for c in chars]


class OcrEngine:
    """검출 + 인식 세션 한 쌍. 세션은 여러 작업이 함께 써도 되지만 run 은 잠금으로 한 번에 하나씩."""

    def __init__(self, det_path: Path, rec_path: Path, dict_path: Path, det_side: int = 960, cuda: bool = False):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.log_severity_level = 3
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if cuda else ["CPUExecutionProvider"]
        self.det = ort.InferenceSession(str(det_path), opts, providers=providers)
        self.rec = ort.InferenceSession(str(rec_path), opts, providers=providers)
        self.device = "cuda" if "CUDAExecutionProvider" in self.det.get_providers() else "cpu"
        self.det_side = det_side
        chars = load_dict(dict_path)
        classes = int(self.rec.get_outputs()[0].shape[-1] or 0)
        # 0 = blank, 그다음 글자 목록, 모델이 하나 더 크면 마지막은 띄어쓰기
        self.classes = ["", *chars, " "] if classes in (0, len(chars) + 2) else ["", *chars]
        self._lock = threading.Lock()

    # ── 검출 ──
    def detect(self, img: Image.Image) -> list[tuple[int, int, int, int]]:
        w, h = img.size
        ratio = self.det_side / max(w, h)
        nw, nh = (max(32, int(round(v * ratio / 32)) * 32) for v in (w, h))
        arr = np.asarray(img.resize((nw, nh), Image.BILINEAR), dtype=np.float32)[:, :, ::-1] / 255.0
        arr = ((arr - DET_MEAN) / DET_STD).transpose(2, 0, 1)[None].astype(np.float32)
        with self._lock:
            pred = self.det.run(None, {self.det.get_inputs()[0].name: arr})[0][0, 0]
        rx, ry = nw / w, nh / h
        boxes = []
        for x0, y0, x1, y1, score in components(pred > DET_THRESH, pred)[:MAX_BOXES]:
            bw, bh = x1 - x0 + 1, y1 - y0 + 1
            if min(bw, bh) < MIN_BOX or score < BOX_THRESH:
                continue
            d = bw * bh * UNCLIP_RATIO / (2 * (bw + bh))
            box = (max(0, int((x0 - d) / rx)), max(0, int((y0 - d) / ry)),
                   min(w, int(math.ceil((x1 + 1 + d) / rx))), min(h, int(math.ceil((y1 + 1 + d) / ry))))
            if box[2] - box[0] >= MIN_BOX and box[3] - box[1] >= MIN_BOX:
                boxes.append(box)
        return boxes

    # ── 인식 ──
    def recognize(self, crops: list[Image.Image]) -> list[tuple[str, float]]:
        widths = [min(REC_MAX_WIDTH, max(1, math.ceil(REC_HEIGHT * c.width / max(c.height, 1)))) for c in crops]
        out: list[tuple[str, float]] = [("", 0.0)] * len(crops)
        order = sorted(range(len(crops)), key=lambda i: widths[i])
        for b in range(0, len(order), REC_BATCH):
            idx = order[b:b + REC_BATCH]
            width = max(REC_MIN_WIDTH, max(widths[i] for i in idx))
            batch = np.zeros((len(idx), 3, REC_HEIGHT, width), dtype=np.float32)
            for k, i in enumerate(idx):
                a = np.asarray(crops[i].resize((widths[i], REC_HEIGHT), Image.BILINEAR), dtype=np.float32)[:, :, ::-1]
                batch[k, :, :, :widths[i]] = ((a / 255.0 - 0.5) / 0.5).transpose(2, 0, 1)
            with self._lock:
                probs = self.rec.run(None, {self.rec.get_inputs()[0].name: batch})[0]
            best, conf = probs.argmax(axis=2), probs.max(axis=2)
            for k, i in enumerate(idx):
                sel = best[k]
                keep = np.ones_like(sel, dtype=bool)
                keep[1:] = sel[1:] != sel[:-1]
                keep &= sel != 0
                text = "".join(self.classes[c] if c < len(self.classes) else "" for c in sel[keep])
                out[i] = (text, float(conf[k][keep].mean()) if keep.any() else 0.0)
        return out

    def read(self, img: Image.Image) -> list[Line]:
        img = img.convert("RGB")
        if img.width * img.height > MAX_PIXELS:
            scale = math.sqrt(MAX_PIXELS / (img.width * img.height))
            img = img.resize((int(img.width * scale), int(img.height * scale)), Image.BILINEAR)
        if min(img.size) < 16:
            return []
        boxes = self.detect(img)
        crops = []
        for x0, y0, x1, y1 in boxes:
            c = img.crop((x0, y0, x1, y1))
            crops.append(c.rotate(90, expand=True) if c.height >= c.width * 1.5 else c)  # 세로로 긴 줄은 눕혀 읽음
        lines = []
        for box, (text, score) in zip(boxes, self.recognize(crops) if crops else []):
            if text.strip() and score >= TEXT_SCORE:
                lines.append(Line(text.strip(), box, score))
        return lines
