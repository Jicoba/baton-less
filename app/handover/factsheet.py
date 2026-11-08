"""사실표(Fact Sheet): 상용 API 비용을 줄이면서 출처를 지키는 초안 1차 정리.

  1. 섹션마다 넓게 찾은 근거를 경량 모델(Haiku 등 — 플래그십의 수십 분의 1 값)에 주고 쓸 사실만 뽑는다.
  2. 뽑은 사실을 규칙으로 원문과 대조해, 원문에 없는 숫자·날짜·이름이 든 사실은 플래그십에 넘기기 전에 버린다.
  3. 플래그십은 원문 대신 그 섹션의 사실표만 읽고 인수인계서 문체로 쓴다. 섹션마다 같은 앞부분(작성 규칙 · 문체 본보기 · 인계 정보)은
     시스템 지시에 두어 프롬프트 캐싱으로 나눠 읽는다.

사실표 전체를 시스템 지시에 넣어 캐시로 나눠 읽는 방식(sheet_scope: whole)은 기본이 아니다 — 측정: 다른 묶음의 사실이 섞여
출처 일치가 떨어지고(100% → 97.8%), 캐시 쓰기 값(1.25배) 때문에 첫 실행 비용도 줄지 않는다.

출처는 끊기지 않는다: 사실마다 근거 번호(E…)가 달리고, 플래그십 문장도 그 번호를 옮긴다. 최종 문장은 사실표가 아니라 원문 청크로
다시 대조한다(draft.ai_items). 경량 모델이 실패한 섹션은 원문을 플래그십에 바로 보낸다(draft.build_section).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace

from .. import llm
from ..settings import HandoverSectionCfg, get_settings
from .verify import unsupported_facts, unsupported_terms

log = logging.getLogger(__name__)

FACT_TOKENS = 8000  # 경량 모델 출력 한도(생각 포함) — 4000 에서는 근거가 많은 섹션의 사실표가 잘렸다(측정). 경량 모델 출력은 값이 싸다
MAX_FACTS = 30

SYSTEM_FACTS = """당신은 공공기관 인수인계 자료에서 사실을 뽑는 보조자입니다. 뽑은 사실은 다른 작성자가 인수인계서를 쓸 때 원문 대신 읽습니다.
1. [근거]에 적힌 내용만 뽑습니다. 추측이나 해석을 더하지 않습니다.
2. [작성할 항목]에 쓸 만한 사실을 한 문장씩 적습니다. 날짜·금액·숫자·이름·기관명은 원문 표기 그대로 적습니다.
3. 사실마다 근거 번호(E1, E2 …)를 evidence 에 넣습니다. 여러 근거를 합쳤으면 모두 넣습니다.
4. 근거끼리 날짜·숫자·담당자가 다르면 합치지 말고 각각 적습니다.
5. 관련 사실이 없으면 facts 를 비웁니다. 항목과 상관없는 사실은 뽑지 않습니다.
출력은 지정한 JSON 하나만 씁니다."""

FACTS_SCHEMA = {
    "type": "object",
    "properties": {"facts": {"type": "array", "items": {
        "type": "object",
        "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}},
        "required": ["text", "evidence"], "additionalProperties": False}}},
    "required": ["facts"],
    "additionalProperties": False,
}

SYSTEM_WRITE = """당신은 공공기관 인수인계서를 쓰는 작성자입니다. [사실표]는 자료에서 뽑아 원문과 대조한 사실입니다. 다음 규칙을 지킵니다.
1. [사실표]에 있는 내용만 씁니다. 사실표에 없는 사실·숫자·날짜·이름을 만들지 않습니다.
2. 항목마다 사실에 달린 근거 번호(E1, E2 …)를 evidence 배열에 그대로 옮깁니다. 여러 사실을 합친 항목은 모두 넣습니다.
3. 후임자가 바로 일을 이어갈 수 있게 '무엇을, 언제까지, 누구와' 중심의 짧은 개조식 문장으로 씁니다.
   문장은 '~함', '~임', '~필요', '~예정'처럼 끝냅니다. 한 항목은 한두 문장입니다.
4. '(개인메모)'가 붙은 사실에서만 나온 내용은 문장 끝에 '(개인 메모)'를 붙이고 certainty 를 low 로 둡니다.
5. 사실끼리 날짜·숫자·담당자가 서로 다르면 두 값을 모두 적고 certainty 를 low 로 둡니다.
6. 같은 내용은 하나로 합칩니다. 쓸 사실이 없으면 items 를 비우고 missing 에 무엇이 부족한지 한 문장으로 적습니다.
7. 형식에 month·day·recurrence 칸이 있으면(일정) 시기를 그 칸에 숫자로 씁니다(모르면 0).
8. 사실을 그대로 옮기지 말고 후임자가 읽기 쉽게 합치고 다듬되, 날짜·금액·숫자·이름·기관명은 사실표 표기 그대로 씁니다.

[문체 본보기] 내용을 옮겨 쓰지 말고 문체만 따릅니다.
좋은 문장:
- 강사 섭외 회신 대기 중 → 위탁사 담당자에게 기한 안에 확정 여부 확인 필요
- 매년 상반기 교육계획 결재 후 교육생 모집 공고 예정
- 디지털혁신과: 예산·계약 담당 / 위탁운영사: 강사·교재·출결 운영
- 대관은 두 달 전에 가예약해야 함 — 공문에는 없는 절차임 (개인 메모)
피할 문장:
- '교육 운영 업무를 담당하고 있습니다'처럼 서술형으로 끝나는 문장
- '원활한 운영을 위해 노력함'처럼 사실 없이 꾸미는 말
- '관련 문서를 참고 바람'처럼 무엇을 할지 알 수 없는 말

출력은 지정한 JSON 하나만 씁니다."""

_ID = re.compile(r"E\d+")


@dataclass
class Fact:
    text: str
    ids: list[str]        # 사실표 전체에서 하나인 근거 번호
    memo: bool = False    # 개인메모에서만 나온 사실


@dataclass
class SheetSection:
    title: str
    facts: list[Fact] = field(default_factory=list)
    failed: bool = False  # 경량 모델 호출 실패(이 섹션은 원문을 바로 보낸다)
    dropped: int = 0      # 원문 대조에서 버린 사실 수


@dataclass
class FactSheet:
    info_text: str
    evidence: list = field(default_factory=list)   # 사실표 전체의 근거(draft.Evidence)
    sections: dict[str, SheetSection] = field(default_factory=dict)

    def block(self, key: str) -> str:
        sec = self.sections[key]
        rows = [f"- {'(개인메모) ' if f.memo else ''}{f.text} [{','.join(f.ids)}]" for f in sec.facts]
        return f"## {sec.title}\n" + "\n".join(rows)

    def text(self) -> str:
        return "\n\n".join(self.block(k) for k, sec in self.sections.items() if sec.facts)

    def system(self) -> str:
        """시스템 지시. 섹션들이 같은 글자로 나눠 읽어야 캐시에 맞으므로 섹션마다 달라지는 내용을 넣지 않는다."""
        base = f"{SYSTEM_WRITE}\n\n[인수인계 정보]\n{self.info_text}"
        return f"{base}\n\n[사실표]\n{self.text()}" if whole_sheet() else base


def enabled(profile: str | None) -> bool:
    """사실표를 쓰는가. auto: 상용 API(사용료가 드는 모델)만 — 이 PC 모델·LLM 서버는 입력을 줄일 까닭이 적고 두 번 부르면 느리다."""
    mode = get_settings().handover.factsheet
    if mode == "off" or profile in (None, "none"):
        return False
    prof = get_settings().llm.profiles.get(profile)
    if prof is None or prof.provider == "none" or prof.draft_format == "lines" or not light_for(profile):
        return False  # 작은 모델(줄 형식)은 사실표 형식을 따르지 못한다 — 측정: JSON 을 자주 깨뜨린다
    return mode == "on" or prof.kind == "api"


def whole_sheet() -> bool:
    """사실표 전체를 시스템 지시에 넣는가(비교 측정용, 기본은 그 섹션 묶음만 메시지로 — 맨 위 설명)."""
    return get_settings().handover.sheet_scope == "whole"


def light_for(profile: str) -> str:
    """사실을 뽑을 모델: 화면·설정에서 고른 facts 모델 > 그 AI 의 경량 짝. 없거나 같으면 빈 글(사실표 없이 원문을 보낸다)."""
    s = get_settings().llm
    if llm.task_source("facts") in ("screen", "config"):
        key = llm.task_key("facts")
    else:
        key = s.profiles[profile].light
        if not key and s.profiles[profile].kind != "api":  # auto 가 아닌 on 으로 켠 LLM 서버: 짝이 없으면 자기 자신으로
            key = profile
    if key not in s.profiles or s.profiles[key].provider == "none":
        return ""
    return "" if key == profile and s.profiles[profile].kind == "api" else key


def _prompt(title: str, guide: str, evidence: list) -> str:
    body = "\n\n".join(f"{ev.header()}\n{ev.text}" for ev in evidence)
    return (f"[작성할 항목] {title}\n{guide}\n\n[근거]\n{body}\n\n"
            f"위 [근거]에서 이 항목에 쓸 사실을 많아야 {MAX_FACTS}개, 지정한 JSON 형식으로 답하세요.")


def _facts_of(data: dict, local: list) -> tuple[list[tuple[str, list]], int]:
    """응답을 (문장, 근거들)로. 근거 번호가 틀렸거나 원문에 없는 값이 든 사실은 버린다."""
    by_id = {ev.eid: ev for ev in local}
    out, dropped = [], 0
    for raw in (data or {}).get("facts") or []:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        ids = [m for e in raw.get("evidence") or [] for m in _ID.findall(str(e))] + _ID.findall(text)
        text = re.sub(r"\s*[\[(]\s*E\d+(?:\s*,\s*E\d+)*\s*[\])]", "", text).strip()
        cited = [by_id[i] for i in dict.fromkeys(ids) if i in by_id]
        if not text or not cited:
            dropped += 1
            continue
        texts = [ev.text for ev in cited]
        if unsupported_facts(text, texts) or unsupported_terms(text, texts):
            dropped += 1
            continue
        out.append((text, cited))
    return out, dropped


def _extract(ctx, sec: HandoverSectionCfg, profile: str, light: str) -> tuple[list[tuple[str, list]], list, bool, int]:
    """섹션 하나의 사실을 뽑는다 → (사실, 근거, 실패했는지, 버린 수)."""
    from ..db import SessionLocal
    from . import draft

    cfg = get_settings().handover
    chars, count = cfg.facts_chars, cfg.facts_count
    prof = get_settings().llm.profiles[light]
    if prof.kind != "api":  # 이 PC 모델·LLM 서버는 문맥 길이가 정해져 있다
        chars, count = draft.evidence_budget(light, FACT_TOKENS)
    db = SessionLocal()
    try:
        local = draft.gather(replace(ctx, db=db), sec, chars, count)
    finally:
        db.close()
    if sec.builder == "cue" and sec.cues:  # 직접 보낼 때와 같은 규칙: 단서 낱말이 든 근거만(없으면 AI 가 지어내지 않게 부르지 않는다)
        cue = re.compile("|".join(re.escape(c).replace(r"\ ", r"\s*") for c in sec.cues))
        local = [e for e in local if cue.search(e.text)]
    if not local:
        return [], [], False, 0
    try:
        res = llm.generate(_prompt(sec.title, sec.guide, local), system=SYSTEM_FACTS, schema=FACTS_SCHEMA, profile=light,
                           task=f"사실표·{sec.title}", project_id=ctx.project.id, max_tokens=FACT_TOKENS)
    except llm.LLMError as e:  # 경량 모델이 안 되면 이 섹션은 원문을 플래그십에 바로 보낸다
        log.warning("섹션 %s 사실표 실패: %s", sec.key, e)
        return [], local, True, 0
    facts, dropped = _facts_of(res.data if isinstance(res.data, dict) else {}, local)
    return facts[:MAX_FACTS], local, False, dropped


def build(ctx, sections: list[HandoverSectionCfg], profile: str, info_text: str, progress=None) -> FactSheet:
    """섹션별로 사실을 뽑아 한 장으로 모은다. 근거 번호는 청크마다 하나로 다시 매긴다(섹션끼리 겹치는 청크는 같은 번호)."""
    progress = progress or (lambda p, m: None)
    light = light_for(profile)
    sheet = FactSheet(info_text=info_text)
    if not light:
        return sheet
    done = [0]

    def run(sec: HandoverSectionCfg):
        out = _extract(ctx, sec, profile, light)
        done[0] += 1
        progress(0.08 + 0.2 * done[0] / max(len(sections), 1), f"사실 뽑는 중 ({done[0]}/{len(sections)}): {sec.title}")
        return out

    # 외부 API 는 함께, 이 PC·LLM 서버의 경량 모델은 한 번에 하나씩
    results = llm.pool_map(run, sections, 4 if get_settings().llm.profiles[light].kind == "api" else 1)

    numbers: dict[int, str] = {}
    for sec, (facts, local, failed, dropped) in zip(sections, results):
        # 뽑은 사실이 대조에서 모두 걸렸으면 경량 모델을 믿을 수 없다 — 원문을 플래그십에 바로 보낸다
        part = SheetSection(sec.title, failed=failed or (dropped > 0 and not facts), dropped=dropped)
        for text, cited in facts:
            ids = []
            for ev in cited:
                if ev.chunk_id not in numbers:
                    numbers[ev.chunk_id] = f"E{len(numbers) + 1}"
                    sheet.evidence.append(replace(ev, eid=numbers[ev.chunk_id]))
                ids.append(numbers[ev.chunk_id])
            part.facts.append(Fact(text, ids, memo=all(ev.kind == "memo" for ev in cited)))
        sheet.sections[sec.key] = part
    total = sum(len(s.facts) for s in sheet.sections.values())
    log.info("사실표: 섹션 %d개 · 사실 %d개 · 근거 %d개 · 버림 %d개 (%s)", len(sections), total, len(sheet.evidence),
             sum(s.dropped for s in sheet.sections.values()), light)
    return sheet


def write_prompt(sheet: FactSheet, sec: HandoverSectionCfg, hints: list[dict]) -> str:
    """섹션마다 달라지는 부분(캐시 뒤에 붙는다)."""
    whole = whole_sheet()
    parts = [f"[작성할 항목] {sec.title}\n{sec.guide}".strip()]
    if not whole:
        parts.append(f"[사실표]\n{sheet.block(sec.key)}")
    if hints:
        rows = [f"- {(h['data'].get('display') or '')}: {h['text'][:80]}" for h in hints]
        parts.append("[자동 추출 참고(규칙 기반 — 사실표의 근거 번호와 함께 확인할 것)]\n" + "\n".join(rows))
    parts.append(f"[사실표]의 '{sec.title}' 묶음을 중심으로 이 항목만 쓰세요. 다른 묶음의 사실은 이 항목과 직접 관련될 때만 씁니다. "
                 "지정한 JSON 형식 하나로 답하세요." if whole else "위 [사실표]만으로 이 항목을 쓰세요. 지정한 JSON 형식 하나로 답하세요.")
    return "\n\n".join(parts)


