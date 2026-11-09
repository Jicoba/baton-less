"""DB 테이블 (PostgreSQL + pgvector). 원본 파일·추출 결과·벡터·개인정보 검토 상태를 한 DB 에서 관리한다."""
from __future__ import annotations

import datetime as dt

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger, Boolean, Computed, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Project(Base):
    """자료 묶음(한 사람의 업무 폴더)."""
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    pii_policy: Mapped[dict] = mapped_column(JSONB, default=dict)  # 유형별 비식별 방식(비어 있으면 config 기본값)
    section_plan: Mapped[dict] = mapped_column(JSONB, default=dict)  # 인수인계서 섹션 구성(app/handover/plan.py, 비어 있으면 표준 서식 + 추천)
    doc_style: Mapped[dict] = mapped_column(JSONB, default=dict)  # 한글 파일 서식(app/handover/doc_style.py, 비어 있으면 기본 서식)
    owner: Mapped[str] = mapped_column(String(64), default="", index=True)  # 웹 체험판 작업공간(app/workspace.py), 비면 공용
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("project_id", "rel_path"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    rel_path: Mapped[str] = mapped_column(String(1000))  # 올린 폴더 기준 경로(출처 표시)
    filename: Mapped[str] = mapped_column(String(300))
    ext: Mapped[str] = mapped_column(String(10))
    size: Mapped[int] = mapped_column(BigInteger, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | failed | skipped
    error: Mapped[str] = mapped_column(Text, default="")
    warnings: Mapped[list] = mapped_column(JSONB, default=list)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)
    title: Mapped[str] = mapped_column(String(500), default="")
    segment_count: Mapped[int] = mapped_column(Integer, default=0)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    pii_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    processed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentFile(Base):
    """원본 파일 바이트. 한 번 저장한 뒤 수정하지 않는다(읽기 전용)."""
    __tablename__ = "document_files"
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    # HWP 를 HWPX 로 바꾼 변환본(app/convert). 추출·원문 미리보기·내려받기에 쓴다. 원본(data)은 그대로 둔다.
    converted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class Segment(Base):
    """추출 단위(문단·표 행·시트 행)와 원문 위치(쪽·표·셀)."""
    __tablename__ = "segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    ord: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20), default="paragraph")
    text: Mapped[str] = mapped_column(Text)
    loc: Mapped[dict] = mapped_column(JSONB, default=dict)
    label: Mapped[str] = mapped_column(String(200), default="")


class Chunk(Base):
    """검색 단위. 연속된 Segment 를 묶고 키워드 색인(tsvector)과 벡터(pgvector)를 둔다."""
    __tablename__ = "chunks"
    __table_args__ = (Index("ix_chunks_search_tsv", "search_tsv", postgresql_using="gin"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    ord: Mapped[int] = mapped_column(Integer)
    seg_start: Mapped[int] = mapped_column(Integer)  # Segment.ord 범위
    seg_end: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(String(300), default="")
    heading: Mapped[str] = mapped_column(String(500), default="")
    search_text: Mapped[str] = mapped_column(Text, default="")
    search_tsv = mapped_column(TSVECTOR, Computed("to_tsvector('simple', search_text)", persisted=True))
    embedding = mapped_column(Vector(), nullable=True)  # 모델마다 차원이 달라 차원을 고정하지 않는다
    embed_model: Mapped[str] = mapped_column(String(200), default="")


class PIIFinding(Base):
    """개인정보 탐지 결과(문장 안 위치). 값 자체는 저장하지 않고 Segment 원문의 위치로 가리킨다."""
    __tablename__ = "pii_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    segment_id: Mapped[int] = mapped_column(ForeignKey("segments.id", ondelete="CASCADE"), index=True)
    pii_type: Mapped[str] = mapped_column(String(20))
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    value_masked: Mapped[str] = mapped_column(String(300))
    confidence: Mapped[float] = mapped_column(Float, default=0.9)
    method: Mapped[str] = mapped_column(String(20), default="rule")  # rule | name_pass | manual


class PIIRule(Base):
    """사람이 검토한 결과: 이 값은 개인정보가 아님(exclude) / 개인정보로 처리(include)."""
    __tablename__ = "pii_rules"
    __table_args__ = (UniqueConstraint("project_id", "pii_type", "value"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    pii_type: Mapped[str] = mapped_column(String(20))
    value: Mapped[str] = mapped_column(String(300))
    action: Mapped[str] = mapped_column(String(10))  # exclude | include
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Handover(Base):
    """인수인계서(프로젝트마다 하나). 지금 내용(content)과 검토 상태를 두고, 바뀔 때마다 HandoverRevision 에 버전을 남긴다.

    content = {"sections": [{"key", "title", "generated_by", "notice", "review", "items": [항목…]}]}
    항목 = {"id", "text", "origin": rule|llm|user, "certainty", "flags", "review": draft|edited|confirmed, "data",
            "citations": [{"document_id", "chunk_id", "seg", "label", "rel_path", "quote", "kind"}]}
    """
    __tablename__ = "handovers"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), unique=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | in_review | approved | published | acknowledged
    version_no: Mapped[int] = mapped_column(Integer, default=0)
    published_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    info: Mapped[dict] = mapped_column(JSONB, default=dict)      # 기관·부서·담당 업무·전임자·후임자·인계일
    content: Mapped[dict] = mapped_column(JSONB, default=dict)
    generated_with: Mapped[str] = mapped_column(String(300), default="")
    approved_by: Mapped[str] = mapped_column(String(100), default="")
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class HandoverRevision(Base):
    """인수인계서 버전. 생성·저장·승인·게시·복원 때마다 그때의 내용 전체를 남긴다(비교·복원의 기준)."""
    __tablename__ = "handover_revisions"
    __table_args__ = (UniqueConstraint("handover_id", "version_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    handover_id: Mapped[int] = mapped_column(ForeignKey("handovers.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(20))  # generate | save | approve | publish | reopen | restore
    status: Mapped[str] = mapped_column(String(20), default="")
    author: Mapped[str] = mapped_column(String(100), default="")
    comment: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[dict] = mapped_column(JSONB, default=dict)
    usage: Mapped[dict] = mapped_column(JSONB, default=dict)  # AI 로 만든 버전: 호출 수·토큰·어림 사용료·걸린 초(버전 비교에 보인다)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class ManualVersion(Base):
    """후임자 업무매뉴얼 버전. 만들 때마다 내용 전체를 남겨 모델·상황별 결과를 비교하고 파일로 받는다.

    content = {"summary", "first_week": [단계], "monthly": [{"month", "tasks": [단계]}], "faq": [{"q", "a", "refs"}]}
    단계 = {"title", "text", "refs": [{"document_id", "seg", "rel_path", "label", "quote", "eid", "text"}]}
    """
    __tablename__ = "manual_versions"
    __table_args__ = (UniqueConstraint("project_id", "version_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    level: Mapped[str] = mapped_column(String(20), default="new")  # new | similar | expert
    who: Mapped[str] = mapped_column(String(400), default="")      # 후임자 상황(덧붙인 말 포함)
    mode: Mapped[str] = mapped_column(String(20), default="rules")  # llm | rules
    model: Mapped[str] = mapped_column(String(200), default="")     # 'profile:model' (규칙이면 비움)
    basis: Mapped[str] = mapped_column(String(100), default="")     # 근거로 쓴 인수인계서 버전
    notice: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[dict] = mapped_column(JSONB, default=dict)
    usage: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HandoverAck(Base):
    """후임자의 인수 확인(게시한 버전의 섹션마다). 다시 게시하면 새 버전 기준으로 처음부터 확인한다."""
    __tablename__ = "handover_acks"
    __table_args__ = (UniqueConstraint("handover_id", "version_no", "section_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    handover_id: Mapped[int] = mapped_column(ForeignKey("handovers.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    section_key: Mapped[str] = mapped_column(String(40))
    by: Mapped[str] = mapped_column(String(100), default="")
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class QALog(Base):
    """후임자 질의응답 기록(질문·답·근거). 답이 도움이 되었는지 표시(feedback)를 받는다."""
    __tablename__ = "qa_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text, default="")
    citations: Mapped[list] = mapped_column(JSONB, default=list)
    mode: Mapped[str] = mapped_column(String(20), default="rules")  # llm | rules | skip(AI 를 부르지 않음) | fallback(AI 실패)
    model: Mapped[str] = mapped_column(String(200), default="")
    basis: Mapped[str] = mapped_column(String(100), default="")     # 근거로 쓴 인수인계서 버전
    feedback: Mapped[str] = mapped_column(String(10), default="")   # up | down
    unverified: Mapped[list] = mapped_column(JSONB, default=list)   # AI 답에 있으나 근거에서 확인되지 않는 값
    # 어떻게 찾았는지(질문 의도·검색어 수·근거 수·AI 호출 여부·상태 NO_RESULTS|LOW_RELEVANCE|…) — 질문 글·DB 번호는 넣지 않는다
    trace: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class HandoverQuestion(Base):
    """전임자 질문함: 초안의 빈 곳(누락·충돌·불확실 등)이나 후임자가 자료로 답을 얻지 못한 질문을 전임자에게 묻고,
    답을 인수인계서에 반영한다(app/handover/questions.py)."""
    __tablename__ = "handover_questions"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(200), default="")         # 같은 빈 곳이면 다시 만들지 않는 열쇠(예: conflict:schedule:…)
    source: Mapped[str] = mapped_column(String(20), default="auto")   # auto(초안의 빈 곳) | successor(후임자)
    section_key: Mapped[str] = mapped_column(String(40), default="")
    item_id: Mapped[str] = mapped_column(String(20), default="")      # 관련 항목(있으면 답을 그 항목에 반영)
    question: Mapped[str] = mapped_column(Text)
    context: Mapped[str] = mapped_column(Text, default="")            # 관련 문장(항목 글·충돌 내용)
    answer: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open")   # open | answered | applied | dismissed
    asked_by: Mapped[str] = mapped_column(String(100), default="")
    answered_by: Mapped[str] = mapped_column(String(100), default="")
    qa_log_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    answered_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CatalogItem(Base):
    """관리자 화면의 기술 스택(stack) · 참고 자료(ref) · 기능 적용 현황(feature).

    기본 목록은 app/catalog.py 가 앱 시작 때 채우고 갱신한다. 화면에서 고치거나 추가한 항목은 source=user 로 남는다.
    """
    __tablename__ = "catalog_items"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)  # 예: stack.fastapi · ref.example · feat.example.diff
    kind: Mapped[str] = mapped_column(String(20), index=True)       # stack | ref | feature
    parent: Mapped[str] = mapped_column(String(120), default="")     # feature → 참고 자료 id
    category: Mapped[str] = mapped_column(String(100), default="")
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="")      # feature: todo|ready|doing|done|skip · stack: using|planned|dev
    data: Mapped[dict] = mapped_column(JSONB, default=dict)          # 설명·주소·라이선스·적용 위치 등 나머지 내용
    sort: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(10), default="seed")  # seed(기본 목록) | user(화면에서 추가·수정)
    seed_hash: Mapped[str] = mapped_column(String(64), default="")
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AppSetting(Base):
    """화면에서 바꾼 운영 설정(예: 임베딩 모델 선택)과 이 PC 에서 잰 값. config.yaml 기본값 위에 덮어쓴다."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class LLMCall(Base):
    """AI(LLM) 호출 기록 — 관리자 화면 표시와 외부 API 시간당 한도에 쓴다. 보낸 글과 답은 저장하지 않는다."""
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    profile: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(200), default="")
    task: Mapped[str] = mapped_column(String(100), default="")
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    external: Mapped[bool] = mapped_column(Boolean, default=False)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str] = mapped_column(Text, default="")
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    pii_replaced: Mapped[int] = mapped_column(Integer, default=0)  # 가명으로 바꿔 보낸 개인정보 수
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0)       # 입력 중 프롬프트 캐시에서 읽은 토큰
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0)  # 입력 중 프롬프트 캐시에 쓴 토큰
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)  # 어림 사용료(가격을 모르는 모델은 비움)
    from_cache: Mapped[bool] = mapped_column(Boolean, default=False)      # 저장한 응답을 재사용(호출하지 않음)


class LLMCache(Base):
    """상용 API 응답 저장(app/llm/cache.py). 키는 가명처리한 요청의 해시, 글도 가명처리된 그대로 — 꺼낼 때 되돌린다."""
    __tablename__ = "llm_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    profile: Mapped[str] = mapped_column(String(100), default="")
    model: Mapped[str] = mapped_column(String(200), default="")
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict | list | None] = mapped_column(JSONB, nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)


class Job(Base):
    """백그라운드 작업(자료 처리·벡터 재계산 등)의 진행 상태."""
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | done | failed
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str] = mapped_column(Text, default="")
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)  # 작업 현황에 보일 대상(질문 · 문서 · 섹션 등)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # 작업 현황 목록에서 지움(결과 화면 주소는 그대로 열린다)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
