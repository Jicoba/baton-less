"""후임자 질의응답 · 후임자 맞춤형 업무매뉴얼.

- 질문 살피기(intent.py, 규칙): 무엇을 묻는지 가리고, 업무 전체를 묻는 질문('앞으로 해야 할 일')은 자료의 표현으로 넓혀 여러 번 찾는다.
- 근거: 게시된(없으면 지금) 인수인계서 항목 + 원문 하이브리드(의미+키워드) 검색 결과. 답의 문장마다 근거 번호([E1])를 받아 출처로 잇는다.
- 질문 낱말이 자료에 그대로 없어도 근거가 있으면 AI 가 뜻을 읽고 판단한다(없으면 없다고 답하게 하고, 답의 숫자·날짜·이름은 근거와 대조).
  AI 없이는 뜻을 판단할 수 없으므로 낱말이 거의 안 겹치면 '찾을 수 없음'으로 답한다(엉뚱한 문장을 답처럼 보이지 않게).
- AI 를 쓸 수 없으면 질문과 가장 많이 겹치는 근거 문장을 그대로 보여 준다(답을 지어내지 않는다).
- 주민등록번호·계좌·카드 같은 민감한 값은 답과 기록에 남지 않게 근거에서 미리 가린다(이름·연락처는 인수인계에 필요해 둔다).
- 답마다 어떻게 찾았는지(의도·검색어 수·근거 수·AI 호출 여부·상태)를 trace 로 남긴다(질문 글은 trace 에 넣지 않는다).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import re

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .. import llm, skills
from ..embed import get_embedder
from ..models import Document, HandoverQuestion, Project, QALog
from ..pii import Deidentifier
from ..pii.service import detector
from ..rerank import rerank
from ..search import search, tokens
from ..settings import get_settings
from . import store
from .draft import FLAG_LABELS, evidence_budget, superseded_drafts
from . import lexicon
from .intent import LOW_MATCH, LOW_MATCH_PLAIN, Intent, analyze, expand, words
from .questions import evidence_for
from .classify import KIND_LABELS, ensure_kinds
from .verify import best_quote, overlap, similar, split_sentences, unsupported_facts, unsupported_terms

_logger = logging.getLogger(__name__)  # answer()·_log() 의 log 인자(기록 여부)와 이름이 겹치지 않게

NOT_FOUND = "자료에서 찾을 수 없습니다."
MIN_COVERAGE = 0.34      # 질문의 핵심 낱말 중 근거에 나오는 비율 — 이보다 낮으면 비슷한 말로 한 번 더 찾고, AI 없이는 '찾을 수 없음'
QA_LOCAL_CHARS = 2000    # 이 PC 모델에 보낼 근거 글자 수(CPU 입력 읽기 시간)
PROMPT_VERSION = "qa-3"  # 근거 고르기·지시 방식(trace 에 남겨 나중에 답을 비교한다 — 사전은 trace.lex 의 버전)
_UNCERTAIN = re.compile(r"것\s*같|\?\)|미정|불확실")
_EVID_MARK = re.compile(r"[\[(]\s*E\d+(?:\s*[,·]\s*E?\d+)*\s*[\])]|\bE\d+\b")
_EV_KIND = {"handover": "인수인계서", "interview": "전임자 답변"}
ASK_PREDECESSOR = " 전임자 질문함에 물어보세요."
SENSITIVE = ("RRN", "FRN", "PASSPORT", "DRIVER", "CARD", "ACCOUNT")

SYSTEM_QA = """당신은 공공기관 업무 인수인계 자료를 근거로 후임자의 질문에 답하는 보조자입니다.
1. [근거]에 있는 내용만으로 답합니다. 근거에 없으면 found 를 false 로 두고 "자료에서 찾을 수 없습니다"라고 답한 뒤,
   누구에게 확인하면 좋을지 근거에 있으면 안내합니다.
2. 답의 문장마다 근거 번호를 [E1] 처럼 붙이고, evidence 배열에도 쓴 번호를 넣습니다.
3. 인수인계서(근거 종류 '인수인계서')와 원문이 다르면 둘 다 알려 줍니다.
4. 개인메모에서만 나온 내용은 '(개인 메모 기준)'이라고 밝힙니다. '(표시: 불확실…)'이 붙은 근거보다 공식문서·표의 값을 먼저 씁니다.
5. 후임자가 바로 할 일을 중심으로 간결하게 답합니다.
출력은 JSON 하나입니다."""

SYSTEM_QA_PLAIN = """당신은 공공기관 업무 인수인계 자료를 근거로 후임자의 질문에 답하는 보조자입니다.
[근거]에 있는 내용만으로 짧게 답하고, 문장마다 근거 번호를 [E1] 처럼 붙입니다.
근거에 없으면 "자료에서 찾을 수 없습니다"라고만 답합니다. 개인메모에서만 나온 내용은 '(개인 메모 기준)'이라고 밝힙니다."""

QA_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}},
                   "found": {"type": "boolean"}},
    "required": ["answer", "evidence", "found"],
    "additionalProperties": False,
}


def _mask_sensitive(text: str) -> str:
    det = detector()
    deid = Deidentifier({t: "redact" for t in SENSITIVE} | {t: "keep" for t in det.enabled if t not in SENSITIVE})
    return deid.apply(text, [m for m in det.detect(text) if m.type in SENSITIVE])


def _months(data: dict) -> set[int]:
    out = set()
    for m in data.get("months") or [data.get("month")]:
        try:
            if 1 <= int(m) <= 12:
                out.add(int(m))
        except (TypeError, ValueError):
            continue
    return out


def _intent_bonus(intent: Intent, sec_key: str, text: str, data: dict, asked: set[int], today: dt.date) -> float:
    """업무 전체를 묻는 질문: 의도에 맞는 섹션(현안·일정·업무…)과 사전의 자료 표현('예정·회신 대기'…)을 먼저,
    끝났다고 적힌 일은 뒤로(카테고리의 skip_done). 정기 업무를 물으면 되풀이하는 일정을 먼저."""
    lex = lexicon.get()
    cat = lex.category(intent.key)
    if cat is None:
        return 0.0
    score = cat.sections.get(sec_key, 0.0)
    score += sum(c.sections.get(sec_key, 0.0) * 0.5 for k in intent.secondary if (c := lex.category(k)))
    if cat.doc is not None and cat.doc.search(text):
        score += 0.15
    if cat.skip_done and lex.is_done(text):
        score -= 0.3
    if intent.key == "periodic" and sec_key == "schedule":
        score += 0.3 if (data.get("recurrence") or "once") != "once" else -0.15
    months = _months(data)
    if sec_key == "schedule" and months and not asked and intent.key in ("future_tasks", "schedule"):
        once = (data.get("recurrence") or "once") == "once"
        day = data.get("day") if isinstance(data.get("day"), int) else 0
        if once and (max(months) < today.month or (max(months) == today.month and 0 < day < today.day)):
            score -= 0.2  # 올해(이번 달 포함) 이미 지난 한 번뿐인 일
        else:  # 이번 달부터 가까운 달 먼저(해마다 하는 일의 지난달은 다음 해의 일)
            ahead = min((m - today.month) % 12 for m in months)
            score += (0.3, 0.25, 0.15)[ahead] if ahead <= 2 else 0.05 if ahead <= 5 else -0.1
    return score


def _handover_evidence(content: dict | None, question: str, limit: int = 6, intent: Intent | None = None) -> list[dict]:
    if not content:
        return []
    asked = intent.months if intent else {int(m) for m in re.findall(r"(\d{1,2})\s*월", question) if 1 <= int(m) <= 12}
    broad = bool(intent and intent.broad)
    today = dt.date.today()
    cands = []
    for sec in content.get("sections", []):
        for it in sec.get("items", []):
            if "missing" in (it.get("flags") or []):
                continue
            score = overlap(question, f"{sec['title']} {it['text']}")
            data = it.get("data") or {}
            months = _months(data)
            if broad:  # 주제 낱말이 없어 겹침이 0 에 가깝다 — 의도로 고른다
                score += _intent_bonus(intent, sec["key"], it["text"], data, asked, today)
            if asked and sec["key"] == "schedule" and asked & months:
                score += 0.6  # '11월에 할 일' → 11월 일정 항목 먼저
            if it.get("review") == "confirmed":
                score += 0.05
            if "uncertain" in (it.get("flags") or []):  # '~것 같음' 같은 불확실한 항목은 확인된 자료 뒤로
                score *= 0.5
            if score > 0:
                cands.append((score, sec, it))
    cands.sort(key=lambda x: -x[0])
    # 업무 전체를 묻는 질문: 한 섹션(예: 일정)이 자리를 다 차지하지 않게 섹션마다 몫을 둔다(현안·일정·업무가 고루 들어오게)
    cap = max(2, -(-limit * 2 // 5)) if broad else limit
    picked, per_sec = [], {}
    for cand in cands:
        if per_sec.get(cand[1]["key"], 0) < cap:
            per_sec[cand[1]["key"]] = per_sec.get(cand[1]["key"], 0) + 1
            picked.append(cand)
            if len(picked) >= limit:
                break
    out = []
    for score, sec, it in picked:
        c = (it.get("citations") or [{}])[0]
        when = (it.get("data") or {}).get("display", "") if sec["key"] == "schedule" else ""
        # 표시(불확실·개인메모 근거·충돌)를 함께 줘 AI 가 공식 자료의 값을 먼저 쓰게 한다
        marks = ", ".join(FLAG_LABELS[f] for f in it.get("flags") or [] if f in FLAG_LABELS and f != "missing")
        out.append({"kind": "handover", "text": f"[{sec['title']}] {when + ' — ' if when else ''}{it['text']}"
                                                + (f" (표시: {marks})" if marks else ""),
                    "label": f"인수인계서 · {sec['title']}", "score": score, "document_id": c.get("document_id"),
                    "chunk_id": c.get("chunk_id"), "seg": c.get("seg", 0), "rel_path": c.get("rel_path", ""),
                    "doc_kind": "handover"})
    return out


def _citation(ev: dict, statement: str) -> dict:
    return {"eid": ev["eid"], "label": ev["label"], "document_id": ev.get("document_id"), "chunk_id": ev.get("chunk_id"),
            "seg": ev.get("seg", 0), "rel_path": ev.get("rel_path", ""), "quote": best_quote(statement, ev["text"]),
            "kind": ev["kind"]}


def _bare(line: str) -> str:
    """'[섹션] 문장 (표시: …)' 에서 문장만."""
    return re.sub(r"\s*\(표시: [^)]*\)$", "", re.sub(r"^\[[^\]]+\]\s*|^\d{1,2}[.)]\s*", "", line))


BROAD_LINES = 8    # 업무 전체를 묻는 질문에 AI 없이 보여 줄 줄 수(구체적인 질문은 4)
PER_GROUP = {"handover": 4, "source": 3}  # 그중 한 섹션(인수인계서) · 한 문서(원문)에서 가져올 줄 수 — 여러 자료에 흩어진 일을 고루 보이게


def _extractive(question: str, evidence: list[dict], notice: str = "", intent: Intent | None = None) -> dict:
    """AI 없이: 질문과 가장 많이 겹치는 근거 문장을 보여 준다(업무 전체를 묻는 질문은 의도로 고른 인수인계서 항목부터).

    업무 전체를 묻는 질문은 사전의 자료 표현이 든 문장을 먼저, 완료로 적힌 일은 뒤로 하고(카테고리의 skip_done),
    고른 문장을 상태 표현(진행·회신 대기 · 확인 필요 · 정기 · 예정…)으로 묶어 보인다 — 상태는 문장에 적힌 표현으로만 정한다."""
    lex = lexicon.get()
    qt = set(tokens(question))
    asked = {str(m) for m in intent.months} if intent else set(re.findall(r"(\d{1,2})\s*월", question))
    broad = bool(intent and intent.broad)
    cat = lex.category(intent.key) if broad else None
    skip_done = bool(cat and cat.skip_done)
    scored = []
    for ev in evidence:
        for line in ([ev["text"]] if ev["kind"] in ("handover", "interview") else split_sentences(ev["text"])):
            if len(line) < 6 or (" | " in line and ":" not in line):  # 표 머리행은 답이 아니다
                continue
            if len(re.sub(r"^[\W\d_]+", "", _bare(line))) < 8:  # '□ 유의사항' 같은 소제목
                continue
            s = len(qt & set(tokens(line))) / (len(qt) or 1)
            done = skip_done and lex.is_done(line)
            if ev["kind"] in ("handover", "interview"):  # 업무 전체 질문은 의도로 매긴 순서(가까운 기한 먼저)를 살린다
                s += 0.1 + min(ev.get("score", 0), 2.0 if broad else 1.0) * 0.5
            elif cat is not None and cat.doc is not None and cat.doc.search(line) and not done:
                s += 0.2
            if done:
                s -= 0.25
            if "불확실" in line or _UNCERTAIN.search(line):  # 확인된 자료를 먼저
                s -= 0.3
            if asked and any(re.search(rf"(?<!\d){m}\s*월|(?<![\d.]){m}\.\s?\d{{1,2}}\.", line) for m in asked):
                s += 0.3
            scored.append((s, line, ev))
    scored.sort(key=lambda x: -x[0])
    # 할 일을 묻는 업무 전체 질문: 사전의 자료 표현이나 상태 표현이 든 문장만 고른다(직위·문서 번호 같은 줄은 뺀다).
    # 그런 문장이 셋도 안 되면 그대로 둔다. 업무 요약은 담당 사무처럼 표현이 없는 문장이 답이다
    if cat is not None and cat.id != "summary":
        def signal(line: str) -> bool:
            bare = _bare(line)
            st = lex.status_of(bare)
            return bool((cat.doc is not None and cat.doc.search(bare)) or (st and st.id != "done"))
        first = [x for x in scored if signal(x[1])]
        if len(first) >= 3:
            scored = first
    picked, per = [], {}
    for s, line, ev in scored:
        if s <= 0 or any(similar(_bare(line), _bare(x)) >= 0.8 for x, _ in picked):  # 같은 문장(출처만 다름)은 한 번
            continue
        if broad:
            group = ev["label"] if ev["kind"] == "handover" else ev.get("document_id") or ev["label"]
            if per.get(group, 0) >= PER_GROUP["handover" if ev["kind"] == "handover" else "source"]:
                continue
            per[group] = per.get(group, 0) + 1
        picked.append((line, ev))
        if len(picked) >= (BROAD_LINES if broad else 4):
            break
    if not picked:
        return {"answer": NOT_FOUND + ASK_PREDECESSOR, "citations": [], "mode": "rules", "found": False, "model": "", "notice": notice}
    head = (f"AI 를 쓰지 않는 설정이라 '{intent.label}'에 해당하는 인수인계서 항목과 근거 문장을 모아 보여 드립니다"
            "(끝났는지는 근거에서 확인하세요)." if broad else "AI 를 쓰지 않는 설정이라 관련 근거 문장을 그대로 보여 드립니다.")
    body = [f"• {line} [{ev['eid']}]" for line, ev in picked]
    if broad:
        groups: dict[str, list] = {}
        for line, ev in picked:
            st = lex.status_of(_bare(line))
            groups.setdefault(st.id if st else "", []).append((line, ev))
        if len(groups) >= 2:  # 상태가 섞여 있을 때만 묶는다(완료로 적힌 일은 맨 뒤)
            names = {st.id: st.label for st in lex.statuses}
            order = [st.id for st in lex.statuses if st.id != "done"] + ["", "done"]
            picked, body = [], []
            for gid in (g for g in order if g in groups):
                body.append(f"【{names.get(gid, '그 밖')}】")
                body += [f"• {line} [{ev['eid']}]" for line, ev in groups[gid]]
                picked += groups[gid]
    cites = [_citation(ev, line) | {"quote": line[:240]} for line, ev in picked]
    answer = head + "\n" + "\n".join(body)
    return {"answer": answer, "citations": cites, "mode": "rules", "found": True, "model": "", "notice": notice}


def coverage(question: str, texts: list[str]) -> float:
    """질문의 핵심 낱말(조사·어미·의문사·부탁하는 말을 뺀 것) 가운데 근거 글에 나오는 비율. 낱말이 없으면 1."""
    found, ws = _word_hits(question, texts)
    return len(found) / len(ws) if ws else 1.0


def _word_hits(question: str, texts: list[str]) -> tuple[list[str], list[str]]:
    ws = words(question)
    joined = re.sub(r"\s+", "", " ".join(texts))
    return [w for w in ws if w in joined], ws


def is_local(profile: str | None) -> bool:
    prof = get_settings().llm.profiles.get(profile or "")
    return prof is not None and prof.provider == "local"


def focus(text: str, question: str, limit: int) -> str:
    """긴 근거에서 질문과 겹치는 문장을 원래 순서대로 limit 글자 안에서 남긴다(이 PC 모델의 짧은 문맥용)."""
    if len(text) <= limit:
        return text
    parts = split_sentences(text)
    ranked = sorted(range(len(parts)), key=lambda i: -overlap(question, parts[i]))
    keep, total = set(), 0
    for i in ranked:
        if total + len(parts[i]) > limit and keep:
            continue
        keep.add(i)
        total += len(parts[i]) + 1
    return "\n".join(parts[i] for i in sorted(keep))[:limit]


def _renumber(evidence: list[dict]) -> list[dict]:
    return [ev | {"eid": f"E{i + 1}"} for i, ev in enumerate(evidence)]


def fit_evidence(question: str, evidence: list[dict], max_chars: int, max_count: int, share: int = 3) -> list[dict]:
    """근거를 글자 수·개수 한도 안으로 줄인다. 인수인계서 항목은 근거 몫의 1/share 까지(업무 전체를 묻는 질문은 1/2 —
    정리된 현안·일정이 주된 근거다), 원문은 질문과 가까운 문장만."""
    handover = [ev for ev in evidence if ev["kind"] in ("handover", "interview")]
    sources = [ev for ev in evidence if ev["kind"] not in ("handover", "interview")]
    per_source = max(300, min(1100, max_chars // 4))
    out, total = [], 0
    for ev in handover:
        if total + len(ev["text"]) > max_chars // share or len(out) >= max(1, max_count // share):
            break
        out.append(ev)
        total += len(ev["text"])
    for ev in sources:
        text = focus(ev["text"], question, per_source)
        if (total + len(text) > max_chars and len(out) > len(handover) // 2 + 1) or len(out) >= max_count:
            break
        out.append(ev | {"text": text})
        total += len(text)
    return _renumber(out)


def _plain_answers(profile: str | None) -> bool:
    """작은 모델(draft_format: lines)은 JSON 대신 '답 [E1]' 평문으로 받는다(형식을 자주 깨뜨린다)."""
    prof = get_settings().llm.profiles.get(profile or "")
    return prof is not None and prof.draft_format == "lines"


_ANSWER_FIELD = re.compile(r'"answer"\s*:\s*"((?:[^"\\]|\\.)*)', re.S)


def plain_text(text: str) -> str:
    """줄 글로 받은 답. 작은 모델이 가끔 ```json {"answer": "…"} 으로 감싸 보내면(잘려 끝나도) 답 글만 꺼낸다."""
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```\s*$", "", (text or "").strip())
    if not t.startswith("{") or '"answer"' not in t[:40]:
        return t
    try:
        data = json.loads(t)
        if isinstance(data, dict) and isinstance(data.get("answer"), str):
            return data["answer"].strip()
    except ValueError:
        pass
    m = _ANSWER_FIELD.search(t)
    if not m:
        return t
    raw = m.group(1).replace("\n", "\\n")  # 모델이 글 안에 날 줄 바꿈을 넣기도 한다
    try:
        return json.loads(f'"{raw}"').strip()
    except ValueError:
        return m.group(1).strip()


def _qa_prompt(question: str, evidence: list[dict], plain: bool = False, guide: str = "", listy: bool = False) -> str:
    if plain:  # 작은 모델은 근거 머리글(파일·위치)을 답에 베껴 쓰므로 내용만 준다
        block = "\n".join(f"[{ev['eid']}] {ev['text']}" for ev in evidence)
    else:
        block = "\n\n".join(f"[{ev['eid']}] ({_EV_KIND.get(ev['kind']) or KIND_LABELS.get(ev['doc_kind'], '미분류')}) "
                            f"{ev['label']}\n{ev['text']}" for ev in evidence)
    if plain:
        tail = ("위 [근거]만으로 줄마다 하나씩(8줄 안) 답하고, 줄마다 [E1] 처럼 근거 번호를 붙이세요." if listy
                else "위 [근거]만으로 두세 문장으로 답하고, 문장마다 [E1] 처럼 근거 번호를 붙이세요.")
    else:
        tail = "위 [근거]만으로, 지정한 JSON 형식 하나로 답하세요."
    how = f"[답하는 방식]\n{guide}\n\n" if guide else ""
    return f"[질문]\n{question}\n\n{how}[근거]\n{block}\n\n{tail}"


def _gather(db: Session, project_id: int, queries: list[str], drafts: set[int], limit: int = 8,
            rerank_for: str = "") -> tuple[list, dict]:
    """검색어마다 하이브리드 검색(의미+키워드, RRF)을 하고 순위를 다시 RRF 로 합친다. 원 질문의 순위를 넓힌 검색어보다 무겁게 본다.

    rerank_for(원 질문)를 주면 합친 후보를 넓게(search.rerank.candidates) 뽑아 재정렬 모델로 다시 매긴 뒤 limit 개만 쓴다.
    업무 전체를 묻는 질문은 주지 않는다 — 막연한 질문 하나로 매기면 넓혀 찾은 여러 갈래의 근거가 한쪽으로 쏠린다."""
    emb = get_embedder()
    pool = max(limit, get_settings().search.rerank.candidates) if rerank_for else limit
    fused: dict[int, list] = {}
    notice = ""
    for qi, q in enumerate(queries):
        try:
            res = search(db, project_id, q, emb, mode="hybrid", limit=max(12, pool))
        except ValueError:  # 연산자만 남은 질의 등
            continue
        notice = notice or res.notice
        weight = 1.0 if qi == 0 else 0.6
        for rank, hit in enumerate(h for h in res.hits if h.document_id not in drafts):
            row = fused.setdefault(hit.chunk_id, [0.0, hit])
            row[0] += weight / (60 + rank + 1)
    hits = [h for _, h in sorted(fused.values(), key=lambda x: -x[0])[:pool]]
    info: dict = {}
    if rerank_for:
        hits, info = rerank(rerank_for, hits)
    hits = hits[:limit]
    return hits, {"vector": sum("vector" in h.via for h in hits), "keyword": sum("keyword" in h.via for h in hits),
                  "search_notice": notice, "rerank": bool(info.get("used"))}


def _source_evidence(hits: list, kinds: dict) -> list[dict]:
    return [{"kind": "source", "text": _mask_sensitive(hit.text[:1100]), "label": f"{hit.filename} · {hit.label}",
             "document_id": hit.document_id, "chunk_id": hit.chunk_id, "seg": hit.seg_start,
             "rel_path": hit.rel_path, "doc_kind": kinds.get(hit.document_id, "unknown")} for hit in hits]


def answer(db: Session, project: Project, question: str, profile: str | None = None, log: bool = True,
           progress=None) -> dict:
    """후임자 질문에 자료를 근거로 답한다. profile: 쓸 LLM(None: 기능별 설정, 'none': AI 없이).
    log=False 면 질문 기록(qa_logs)에 남기지 않는다(기능 시험실). progress(비율, 글): 작업으로 돌 때 진행 표시.

    상태(trace.status): NO_RESULTS 근거 0건(AI 를 부르지 않음) · LOW_RELEVANCE 질문 낱말이 자료에 거의 없음 ·
    INSUFFICIENT_EVIDENCE AI 가 근거를 읽고 답을 찾지 못함 · EVIDENCE_FOUND 근거로 답함 · GENERATION_ERROR AI 호출 실패 ·
    AI_UNAVAILABLE 고른 AI 를 쓸 수 없음."""
    step = progress or (lambda p, m: None)
    step(0.1, "질문을 살피고 근거를 찾는 중")
    h = store.get(db, project.id)
    content, basis = store.published_content(db, h)
    kinds = ensure_kinds(db, project.id)
    # 최종본이 따로 있는 초안은 근거로 쓰지 않는다(값이 최종본과 달라 틀린 답이 섞이고, 같은 글을 두 번 보내게 된다)
    drafts = superseded_drafts(db.scalars(select(Document).where(Document.project_id == project.id, Document.status == "done")))
    it = analyze(question)
    # 업무 전체를 묻는 질문('앞으로 해야 할 일')은 자료가 쓰는 표현으로 넓혀 여러 번 찾는다
    queries = expand(question, it) if it.broad else [question]
    hits, found_by = _gather(db, project.id, queries, drafts, rerank_for="" if it.broad else question)
    # 근거: 인수인계서 항목 · 전임자 질문함에서 답했지만 아직 반영하지 않은 답 · 원문 검색 결과
    handover = _handover_evidence(content, question, 10 if it.broad else 5, it)
    interview = evidence_for(db, project.id, question)
    sources = _source_evidence(hits, kinds)
    texts = [ev["text"] for ev in handover + interview + sources]
    cov = 1.0 if it.broad else coverage(question, texts)
    retried = False
    if not it.broad and (not texts or cov < MIN_COVERAGE):
        # 질문 낱말이 자료에 거의 없으면 비슷한 말(업무 용어 사전)로 한 번만 더 찾는다 — 표현이 달라 놓친 근거를 줍는다
        present, ws = _word_hits(question, texts)
        more = expand(question, it, [w for w in ws if w not in present])
        if len(more) > 1:
            retried = True
            seen = {h.chunk_id for h in hits}
            extra, more_by = _gather(db, project.id, more[1:], drafts, limit=6, rerank_for=question)
            new = [h for h in extra if h.chunk_id not in seen][:4]
            sources += _source_evidence(new, kinds)
            found_by = {k: found_by[k] + sum(k in h.via for h in new) for k in ("vector", "keyword")} | {
                "search_notice": found_by["search_notice"] or more_by["search_notice"], "rerank": found_by["rerank"]}
            queries += more[1:]
            texts = [ev["text"] for ev in handover + interview + sources]
            cov = coverage(question, texts)
    evidence = handover + interview + sources
    for i, ev in enumerate(evidence):
        ev["eid"] = f"E{i + 1}"
    lexical = it.broad or cov >= MIN_COVERAGE  # 질문 낱말이 근거에 충분히 나온다(아니면 AI 가 뜻으로 판단하게 한다)
    profile = llm.task_key("qa") if profile is None else profile
    ref = "" if profile == "none" else f"{profile}:{llm.model_name(profile)}"  # 고른 AI(쓰지 못해도 무엇을 골랐는지 남긴다)
    lex = lexicon.get()
    used = skills.pick("qa", question)  # 작성 규칙(질문에 '보고서' 같은 낱말이 있거나 질의응답에 늘 쓰는 규칙)
    trace = {"v": PROMPT_VERSION, "lex": lex.version, "intent": it.key, "intent_label": it.label, "broad": it.broad,
             "queries": len(queries), "retry": retried, **({"skills": [s.slug for s in used]} if used else {}),
             "handover": len(handover), "interview": len(interview), "sources": len(sources),
             "vector": found_by["vector"], "keyword": found_by["keyword"], "rerank": found_by["rerank"],
             "coverage": round(cov, 2), "llm": False}
    if found_by.get("search_notice"):
        trace["search_notice"] = found_by["search_notice"]
    if not evidence:
        # 근거가 하나도 없으면 AI 를 부르지 않는다(읽을 것이 없다) — mode skip: AI 를 골랐지만 부르지 않음
        result = {"answer": NOT_FOUND + " 올린 자료와 인수인계서에서 질문과 관련된 내용을 찾지 못했습니다." + ASK_PREDECESSOR,
                  "citations": [], "mode": "skip" if ref else "rules", "found": False, "model": ref}
        return _log(db, project.id, question, result, basis, log, trace | {"status": "NO_RESULTS"})

    notice, status = "", ""
    if profile != "none":
        local = is_local(profile)
        cat = lex.category(it.key)  # 질문 유형별 정리 방식(사전의 guide) — 업무 전체 질문이거나 주제가 있어도 쓰는 유형일 때
        guide = cat.guide_text() if cat and (it.broad or cat.guide_with_topic) else ""
        if guide and it.key not in ("summary", "person"):  # '앞으로' · '이번 달'의 기준(근거의 날짜를 바꾸지는 않는다)
            guide += (f"\n- 기준일(오늘)은 {dt.date.today():%Y-%m-%d} 입니다. 순서를 정하는 데만 쓰고 답에 적지 않으며, 근거에 없는 날짜·기간을 만들지 않습니다."
                      " 이미 지난 일은 해마다 하는 일일 때만 '다음 해'라고 밝혀 뒤에 적습니다.")
        # 답은 짧다 — 이 PC 모델은 출력 몫을 줄여 근거를 더 읽는다(할 일 목록처럼 여러 줄인 답은 조금 더)
        out_tokens = (800 if guide else 600) if local else 1500
        if any(s.keywords for s in used):  # '보고서 초안을 써 줘' 같은 요청 — 답이 길다
            out_tokens = 1200 if local else 3000
        chars, count = evidence_budget(profile, out_tokens)
        if local:  # CPU 는 입력을 읽는 데 오래 걸린다 — 질문에 가까운 근거만
            chars, count = min(chars, QA_LOCAL_CHARS), min(count, 8)
        system = skills.system(SYSTEM_QA_PLAIN if _plain_answers(profile) else SYSTEM_QA, "qa", profile, question)[0]
        if used:  # 규칙 글도 문맥을 쓴다
            chars = max(chars - skills.extra_chars("qa", profile, question), 600)
        sent = fit_evidence(question, evidence, chars, count, share=2 if it.broad else 3)
        plain = _plain_answers(profile)
        listy = bool(guide)  # 할 일 목록처럼 여러 줄로 답하는 질문
        if not lexical:  # 낱말은 안 겹치지만 근거는 있다 — 같은 뜻인지 AI 가 먼저 판단하게 한다
            guide = "\n".join(x for x in (guide, LOW_MATCH_PLAIN if plain else LOW_MATCH) if x)
        step(0.35, f"{llm.model_label(ref)} 이(가) 근거 {len(sent)}개를 읽고 답을 쓰는 중")
        trace["llm"], trace["sent"] = True, len(sent)
        for attempt in range(3):
            try:
                res = llm.generate(_qa_prompt(question, sent, plain, guide, listy), system=system,
                                   schema=None if plain else QA_SCHEMA, profile=profile, task="질의응답",
                                   project_id=project.id, max_tokens=out_tokens)
                if plain:
                    text = plain_text(res.text)
                    res.data = {"answer": text, "evidence": [], "found": not text.startswith(NOT_FOUND[:9])}
            except llm.LLMUnavailable as e:
                notice, status = str(e), "AI_UNAVAILABLE"
                break
            except llm.LLMError as e:
                if attempt < 2 and "너무 깁니다" in str(e) and len(sent) > 2:  # 이 PC 모델 문맥을 넘으면 근거를 반으로
                    sent = _renumber(sent[:max(2, len(sent) // 2)])
                    continue
                notice, status = f"AI 호출에 실패해 근거 문장을 보여 드립니다: {e}", "GENERATION_ERROR"
                break
            if isinstance(res.data, dict) and str(res.data.get("answer", "")).strip():
                ans = _mask_sensitive(str(res.data["answer"]))
                ids = [str(e).strip("[] ") for e in res.data.get("evidence") or []] + re.findall(r"\[(E\d+)\]", ans)
                by_id = {ev["eid"]: ev for ev in sent}
                cited = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
                found = bool(res.data.get("found", True)) and not ans.startswith(NOT_FOUND[:9])
                note = res.notice
                if found and not lexical:  # 뜻으로 고른 근거 — 사람이 출처를 열어 보게 알린다
                    note = " ".join(x for x in (note, "질문의 낱말이 자료에 그대로 나오지 않아 뜻이 가까운 자료로 답했습니다. 근거를 열어 확인하세요.") if x)
                result = {"answer": ans, "found": found, "mode": "llm",
                          "model": f"{res.profile}:{res.model}", "citations": [_citation(ev, ans) for ev in cited],
                          "notice": note, "elapsed_ms": res.elapsed_ms}
                texts = [ev["text"] for ev in sent]
                plain_ans = _EVID_MARK.sub("", ans)  # 근거 번호([E14])의 숫자는 답의 값이 아니다
                if missing := unsupported_facts(plain_ans, texts) + unsupported_terms(plain_ans, texts):  # 근거에 없는 숫자·날짜·이름
                    result["unverified"] = list(dict.fromkeys(missing))[:5]
                status = "EVIDENCE_FOUND" if found else "LOW_RELEVANCE" if not lexical else "INSUFFICIENT_EVIDENCE"
                return _log(db, project.id, question, result, basis, log, trace | {"status": status, "found": found})
            notice, status = "AI 응답에 답이 없어 근거 문장을 보여 드립니다.", "GENERATION_ERROR"
            break
    if lexical:
        result = _extractive(question, evidence, notice, it)
    else:  # AI 없이는 뜻이 같은지 판단할 수 없다 — 낱말이 거의 안 겹치는 문장을 답처럼 보이지 않는다
        result = {"answer": NOT_FOUND + " 질문의 낱말이 자료에 거의 나오지 않습니다."
                  + ("" if ref else " AI 를 연결하면 표현이 다른 자료까지 뜻으로 읽고 답합니다.") + ASK_PREDECESSOR,
                  "citations": [], "mode": "rules", "found": False, "model": "", "notice": notice}
    if ref:  # AI 를 골랐는데 쓰지 못함(연결 실패 등) — 규칙 발췌로 대신했음을 남긴다
        result |= {"mode": "fallback", "model": ref,
                   "answer": result["answer"].replace("AI 를 쓰지 않는 설정이라", "AI 답을 받지 못해", 1)}
    status = status or ("LOW_RELEVANCE" if not lexical else "EVIDENCE_FOUND" if result["found"] else "INSUFFICIENT_EVIDENCE")
    return _log(db, project.id, question, result, basis, log, trace | {"status": status, "found": result["found"]})


def _log(db: Session, project_id: int, question: str, result: dict, basis: str, log: bool = True,
         trace: dict | None = None) -> dict:
    trace = trace or {}
    trace.setdefault("found", result.get("found", True))
    if trace.get("skills") and result.get("found", True) and result.get("answer"):
        # 작성 규칙의 고쳐 쓰기(개조식 끝맺음 · 날짜 표기 …) — 근거 대조(unverified)를 마친 뒤, 보이는 답에만
        result = result | {"answer": skills.fix_by(result["answer"], trace["skills"])}
    _logger.info("질의응답 %s", json.dumps(trace | {"mode": result.get("mode", "rules")}, ensure_ascii=False))  # 질문 글은 남기지 않는다
    result = result | {"model_label": llm.model_label(result.get("model", "")), "trace": trace}
    if not log:
        return result | {"id": None, "basis": basis, "question": question}
    row = QALog(project_id=project_id, question=question[:2000], answer=result["answer"], citations=result["citations"],
                model=result.get("model", ""), mode=result.get("mode", "rules"), basis=basis,
                unverified=result.get("unverified") or [], trace=trace)
    db.add(row)
    db.commit()
    return result | {"id": row.id, "basis": basis, "question": question, "created_at": row.created_at}


def history(db: Session, project_id: int, limit: int = 30, before: int | None = None) -> list[dict]:
    """질문 기록(새것부터 limit 개). before 를 주면 그 번호보다 앞의 기록(화면의 '이전 기록 더 보기')."""
    stmt = select(QALog).where(QALog.project_id == project_id)
    if before:
        stmt = stmt.where(QALog.id < before)
    rows = db.scalars(stmt.order_by(QALog.id.desc()).limit(limit)).all()
    return [{"id": r.id, "question": r.question, "answer": r.answer, "citations": r.citations, "mode": r.mode,
             "model": r.model, "model_label": llm.model_label(r.model), "basis": r.basis, "feedback": r.feedback, "unverified": r.unverified or [],
             "found": (r.trace or {}).get("found", not r.answer.startswith(NOT_FOUND)), "trace": r.trace or {},
             "created_at": r.created_at} for r in rows]


def history_stats(db: Session, project_id: int, older_days: int = 30) -> dict:
    """질문 기록 수 · older_days 일이 지난 기록 수(기록 정리 창)."""
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=older_days)
    where = QALog.project_id == project_id
    return {"total": db.scalar(select(func.count(QALog.id)).where(where)) or 0,
            "older": db.scalar(select(func.count(QALog.id)).where(where, QALog.created_at < cutoff)) or 0,
            "older_days": older_days}


def delete_history(db: Session, project_id: int, ids: list[int] | None = None, older_days: int | None = None) -> int:
    """질문 기록을 지운다(지운 수). ids 를 주면 그 기록만, older_days 를 주면 그 날 수가 지난 기록만, 둘 다 없으면 모두.
    전임자 질문함에 넣은 질문은 질문 글을 따로 가지고 있어 그대로 남는다(기록과의 연결만 끊는다)."""
    where = [QALog.project_id == project_id]
    if ids is not None:
        where.append(QALog.id.in_(ids))
    if older_days is not None:
        where.append(QALog.created_at < dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=older_days))
    gone = list(db.scalars(select(QALog.id).where(*where)))
    if not gone:
        return 0
    db.execute(update(HandoverQuestion).where(HandoverQuestion.qa_log_id.in_(gone)).values(qa_log_id=None))
    db.execute(delete(QALog).where(QALog.id.in_(gone)))
    db.commit()
    return len(gone)


# ───────────────────────── 업무매뉴얼 ─────────────────────────

SYSTEM_MANUAL = """당신은 후임자를 위한 업무매뉴얼을 만드는 보조자입니다.
[근거]의 인수인계서 항목만 써서 후임자가 첫 주와 달마다 무엇을 해야 하는지 정리합니다.
[후임자 상황]에 맞게 설명의 깊이를 조절합니다(처음 맡는 사람이면 용어·절차를 풀어 쓰고, 경력자면 핵심만).
할 일마다 title(무엇을 하는지 15자 안팎)과 text(어떻게 하는지 1~3문장)를 씁니다. 첫 주 할 일은 하는 순서대로 적습니다.
항목마다 근거 번호(E1 …)를 넣고, 근거에 없는 내용은 만들지 않습니다. 출력은 JSON 하나입니다."""

_STEP = {"type": "object", "properties": {"title": {"type": "string"}, "text": {"type": "string"},
                                          "evidence": {"type": "array", "items": {"type": "string"}}},
         "required": ["title", "text", "evidence"], "additionalProperties": False}
MANUAL_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "first_week": {"type": "array", "items": _STEP},
        "monthly": {"type": "array", "items": {
            "type": "object", "properties": {"month": {"type": "integer"}, "tasks": {"type": "array", "items": _STEP}},
            "required": ["month", "tasks"], "additionalProperties": False}},
        "faq": {"type": "array", "items": {
            "type": "object", "properties": {"q": {"type": "string"}, "a": {"type": "string"},
                                              "evidence": {"type": "array", "items": {"type": "string"}}},
            "required": ["q", "a", "evidence"], "additionalProperties": False}},
    },
    "required": ["summary", "first_week", "monthly", "faq"],
    "additionalProperties": False,
}
# 이 PC 모델용: 달마다 할 일은 규칙(일정 섹션)으로 만들고, AI 는 요약·첫 주·자주 묻는 것만 쓴다(짧은 문맥·느린 생성)
SYSTEM_MANUAL_LOCAL = """당신은 후임자를 위한 업무매뉴얼을 만드는 보조자입니다.
[근거]의 인수인계서 항목만 써서 요약, 후임자가 첫 주에 할 일, 자주 묻는 것을 정리합니다(달마다 할 일은 따로 만듭니다).
[후임자 상황]에 맞게 설명의 깊이를 조절합니다. 할 일마다 title(짧은 제목)과 text(어떻게 하는지)를 씁니다.
항목마다 근거 번호(E1 …)를 넣고, 근거에 없는 내용은 만들지 않습니다."""
MANUAL_LOCAL_SCHEMA = {
    "type": "object",
    "properties": {k: v for k, v in MANUAL_SCHEMA["properties"].items() if k != "monthly"},
    "required": ["summary", "first_week", "faq"],
    "additionalProperties": False,
}
MANUAL_LOCAL_SECTIONS = ("issues", "overview", "tips", "contacts", "tasks", "directives")  # 이 PC 모델에 먼저 줄 섹션
LEVELS = {"new": "이 업무를 처음 맡는 신규 직원", "similar": "비슷한 업무 경험이 있는 직원", "expert": "같은 업무를 해 본 경력자"}


def _ref(it: dict) -> dict:
    c = (it.get("citations") or [{}])[0]
    return {"document_id": c.get("document_id"), "seg": c.get("seg", 0), "rel_path": c.get("rel_path", ""),
            "label": c.get("label", ""), "quote": c.get("quote", ""), "kind": c.get("kind", "")}


def manual(db: Session, project: Project, level: str = "new", note: str = "", profile: str | None = None) -> dict:
    """인수인계서 항목으로 첫 주 할 일 · 달마다 할 일 · 자주 묻는 것을 만든다(AI 가 없으면 항목을 묶어 만든다)."""
    h = store.get(db, project.id)
    content, basis = store.published_content(db, h)
    if not content or not content.get("sections"):
        raise ValueError("인수인계서 초안을 먼저 만들어 주세요.")
    items = [(sec, it) for sec in content["sections"] for it in sec.get("items", []) if "missing" not in it.get("flags", [])]
    profile = llm.task_key("manual") if profile is None else profile
    local = is_local(profile)
    if local:
        order = {k: i for i, k in enumerate(MANUAL_LOCAL_SECTIONS)}
        items = sorted((x for x in items if x[0]["key"] in order), key=lambda x: order[x[0]["key"]])
    evidence = [{"eid": f"E{i + 1}", "sec": sec, "item": it, "text": f"[{sec['title']}] "
                 f"{((it.get('data') or {}).get('display', '') + ' — ') if sec['key'] == 'schedule' and (it.get('data') or {}).get('display') else ''}"
                 f"{it['text']}"} for i, (sec, it) in enumerate(items[:120])]
    # 생각도 한도에 든다 — 항목이 많으면 4000 으로는 답이 잘리고, Opus 는 8000 에서도 잘렸다(측정: 데모 133항목). 상용 API 는 프로필 한도(16000)
    prof = get_settings().llm.profiles.get(profile)
    max_tokens = 1500 if local else max(8000, prof.max_tokens if prof else 0)
    if local:  # 문맥에 들어가는 만큼만(앞 섹션부터)
        chars, kept, total = evidence_budget(profile, max_tokens)[0], [], 0
        for e in evidence:
            if kept and total + len(e["text"]) > chars:
                break
            kept.append(e)
            total += len(e["text"])
        evidence = kept
    by_id = {e["eid"]: e for e in evidence}
    who = LEVELS.get(level, LEVELS["new"]) + (f" · {note.strip()[:300]}" if note.strip() else "")
    notice = ""
    if profile != "none":
        system, _used = skills.system(SYSTEM_MANUAL_LOCAL if local else SYSTEM_MANUAL, "manual", profile, note)
        prompt = (f"[업무]\n{(h.info or {}).get('task') or project.name}\n\n[후임자 상황]\n{who}\n\n[근거: 인수인계서 항목]\n"
                  + "\n".join(f"[{e['eid']}] {e['text']}" for e in evidence))
        try:
            res = llm.generate(prompt, system=system,
                               schema=MANUAL_LOCAL_SCHEMA if local else MANUAL_SCHEMA, profile=profile, task="업무매뉴얼",
                               project_id=project.id, max_tokens=max_tokens)
            d = res.data if isinstance(res.data, dict) else {}

            def refs(ids):
                out, seen = [], set()  # 근거 번호가 달라도 같은 곳을 가리키면 한 번만 보인다
                for i in ids or []:
                    if i in by_id:
                        r = _ref(by_id[i]["item"]) | {"eid": i, "text": by_id[i]["text"]}
                        place = (r["document_id"], r["label"])
                        if place not in seen:
                            seen.add(place)
                            out.append(r)
                return out

            if d.get("first_week") or d.get("monthly"):
                out = {"mode": "llm", "model": f"{res.profile}:{res.model}", "model_label": llm.model_label(f"{res.profile}:{res.model}"),
                       "basis": basis, "level": level, "who": who,
                       "summary": d.get("summary", ""),
                       "first_week": [{"title": s.get("title", ""), "text": s.get("text", ""), "refs": refs(s.get("evidence"))}
                                      for s in d.get("first_week", [])],
                       "monthly": [{"month": m.get("month"), "tasks": [{"title": t.get("title", ""), "text": t.get("text", ""),
                                                                        "refs": refs(t.get("evidence"))} for t in m.get("tasks", [])]}
                                   for m in sorted(d.get("monthly") or [], key=lambda x: x.get("month") or 13)],
                       "faq": [{"q": f.get("q", ""), "a": f.get("a", ""), "refs": refs(f.get("evidence"))} for f in d.get("faq", [])]}
                if local:  # 달마다 할 일은 일정 섹션 그대로(규칙)
                    out["monthly"] = _rules_manual(content, basis, level, who, "")["monthly"]
                return out
            notice = "AI 응답이 비어 인수인계서 항목으로 만들었습니다."
        except llm.LLMUnavailable as e:
            notice = str(e)
        except llm.LLMError as e:
            notice = f"AI 호출에 실패해 인수인계서 항목으로 만들었습니다: {e}"
    return _rules_manual(content, basis, level, who, notice)


def _rules_manual(content: dict, basis: str, level: str, who: str, notice: str) -> dict:
    secs = {s["key"]: s for s in content["sections"]}

    def pick(key: str, n: int) -> list[dict]:
        return [it for it in secs.get(key, {}).get("items", []) if "missing" not in it.get("flags", [])][:n]

    def steps(title: str, key: str, n: int) -> list[dict]:
        return [{"title": title, "text": it["text"], "refs": [_ref(it)]} for it in pick(key, n)]

    first_week = steps("진행 중인 현안 확인", "issues", 5) + steps("관계자 인사·연락처 확인", "contacts", 4)
    first_week += steps("주요 문서 위치 확인", "documents", 3 if level != "expert" else 1)
    if level == "new":
        first_week += steps("업무 개요 읽기", "overview", 3)
    monthly: dict[int, list] = {}
    for it in secs.get("schedule", {}).get("items", []):
        d = it.get("data") or {}
        for m in d.get("months") or [d.get("month")]:
            if m:
                monthly.setdefault(int(m), []).append({"title": d.get("display", ""), "text": it["text"], "refs": [_ref(it)]})
    faq = [{"q": "꼭 챙길 점은 무엇인가요?", "a": it["text"], "refs": [_ref(it)]} for it in pick("tips", 5)]
    return {"mode": "rules", "model": "", "basis": basis, "level": level, "who": who, "notice": notice,
            "summary": "AI 를 쓰지 않아 인수인계서 항목을 그대로 묶어 첫 주 할 일과 달마다 할 일을 만들었습니다.",
            "first_week": first_week, "monthly": [{"month": m, "tasks": monthly[m]} for m in sorted(monthly)], "faq": faq}
