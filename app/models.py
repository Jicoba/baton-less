"""DB 테이블 (PostgreSQL + pgvector). 원본 파일·추출 결과·벡터·개인정보 검토 상태를 한 DB 에서 관리한다."""
from __future__ import annotations

import datetime as dt

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean, Computed, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint,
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
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("project_id", "rel_path"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    rel_path: Mapped[str] = mapped_column(String(1000))  # 올린 폴더 기준 경로(출처 표시)
    filename: Mapped[str] = mapped_column(String(300))
    ext: Mapped[str] = mapped_column(String(10))
    size: Mapped[int] = mapped_column(Integer, default=0)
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


class CatalogItem(Base):
    """관리자 화면의 기술 스택(stack) · 참고 자료(ref) · 참고 사례 기능 적용 현황(feature).

    기본 목록은 app/catalog.py 가 앱 시작 때 채우고 갱신한다. 화면에서 고치거나 추가한 항목은 source=user 로 남는다.
    """
    __tablename__ = "catalog_items"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)  # 예: stack.fastapi · ref.kordoc · feat.kordoc.diff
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
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
