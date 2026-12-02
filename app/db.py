"""DB 연결. DATABASE_URL 이 없으면 내장 PostgreSQL(pgserver, pgvector 포함)을 data/pg 에 띄운다."""
from __future__ import annotations

import json
import logging
import time
from typing import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .models import Base
from .settings import get_settings

log = logging.getLogger(__name__)

_engine: Engine | None = None
_SessionLocal: sessionmaker | None = None
_embedded = None  # pgserver 인스턴스(프로세스가 끝나면 함께 멈춘다)
DB_MODE = {"mode": "", "url": ""}


class DatabaseUnavailable(RuntimeError):
    pass


def _normalize(url: str) -> str:
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def _patch_pgserver_output() -> None:
    """pgserver 는 initdb·pg_ctl 출력을 시스템 인코딩으로 엄격하게 읽어, 경로에 한글이 있으면(예: 사용자 폴더가
    'C:/Users/홍길동') 출력이 섞여 멈춘다. 출력은 기록용이므로 읽지 못하는 글자는 바꿔 읽게 한다."""
    import locale
    import tempfile
    import types
    from pathlib import Path

    from pgserver import _commands, utils

    def temporary_file(mode="w+", *args, **kwargs):
        kwargs.setdefault("errors", "replace")
        return tempfile.TemporaryFile(mode, *args, **kwargs)

    def read_from_pgdata(cls, pgdata):
        # postmaster.pid 의 경로 줄은 시스템 인코딩(예: CP949)으로 쓰인다. 파이썬 UTF-8 모드에서도 읽히게 한다.
        pid_file = Path(pgdata) / "postmaster.pid"
        if not pid_file.exists():
            return None
        try:
            info = cls(pid_file.read_bytes().decode(locale.getencoding(), errors="replace").splitlines())
        except (AssertionError, ValueError):  # 켜는 도중 강제로 꺼져 줄 수가 모자란 파일
            return None
        try:  # 재부팅 뒤 같은 번호를 다른 프로그램이 쓰면 '켜져 있다'고 착각해 연결만 기다린다
            if info.process is not None and "postgres" not in info.process.name().lower():
                info.process = None
        except Exception:  # noqa: BLE001 — 프로세스가 그새 사라짐
            info.process = None
        return info

    _commands.tempfile = types.SimpleNamespace(TemporaryFile=temporary_file)
    utils.PostmasterInfo.read_from_pgdata = classmethod(read_from_pgdata)


def _patch_pg_ctl() -> None:
    """윈도: postgres 를 앱 창(콘솔)에서 떼어 놓고 복구할 시간을 준다.
    - 같은 콘솔이면 창 X 때 CTRL_CLOSE 로 함께 죽고, 콘솔만 사라지면 새 연결마다 0xC0000142 로 죽는다.
    - pgserver 의 pg_ctl 제한(10초)은 비정상 종료 뒤 복구보다 짧다(복구가 data/pg/log 공유 위반으로 30초 재시도)."""
    import subprocess
    import sys

    if sys.platform != "win32":
        return
    from pgserver import postgres_server

    original = postgres_server.pg_ctl

    def pg_ctl(args, **kwargs):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        if "timeout" in kwargs:
            kwargs["timeout"] = 120
        return original(args, **kwargs)

    postgres_server.pg_ctl = pg_ctl


def _use_ascii_pg_install() -> None:
    """Windows 에서 PostgreSQL 실행 파일 경로에 한글이 있으면(예: 'C:/Users/교육원/...') initdb 가 share 폴더 경로를
    시스템 인코딩(CP949)으로 UTF-8 DB 에 넘겨 'invalid byte sequence for encoding "UTF8"' 로 실패한다.
    실행 파일 묶음(약 40MB)을 영문 경로에 한 번 복사해 그쪽을 쓰게 한다. 데이터 폴더(data/pg)는 한글 경로여도 된다."""
    import os
    import shutil
    import sys
    from importlib.metadata import version
    from pathlib import Path

    from pgserver import _commands

    src = Path(_commands.POSTGRES_BIN_PATH).parent
    if sys.platform != "win32" or str(src).isascii():
        return
    name = f"pginstall-{version('pgserver')}"
    bases = [os.environ.get("ProgramData", ""), os.environ.get("PUBLIC", ""), Path(sys.executable).anchor]
    for base in bases:
        if not base or not str(base).isascii():
            continue
        dst = Path(base) / "baton-less" / name
        if (dst / "bin" / "initdb.exe").exists():
            break
        try:
            tmp = dst.with_name(f"{name}.tmp{os.getpid()}")
            shutil.copytree(src, tmp, dirs_exist_ok=True)
            tmp.replace(dst)
            break
        except OSError as e:
            log.warning("PostgreSQL 실행 파일을 %s 에 복사하지 못함: %s", dst, e)
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        log.warning("PostgreSQL 실행 파일을 둘 영문 경로를 찾지 못했습니다. 프로젝트를 영문 경로(예: C:/baton-less)로 옮기세요.")
        return
    log.info("PostgreSQL 실행 파일 경로(한글 경로 우회): %s", dst)
    _commands.POSTGRES_BIN_PATH = dst / "bin"


def _start_embedded() -> str:
    global _embedded
    try:
        import pgserver
        _patch_pgserver_output()
        _patch_pg_ctl()
        _use_ascii_pg_install()
    except ImportError as e:
        raise DatabaseUnavailable(
            "내장 PostgreSQL(pgserver)을 쓸 수 없는 환경입니다. .env 에 DATABASE_URL 을 지정하거나 "
            "docker compose 로 실행하세요."
        ) from e
    pgdata = get_settings().data_path / "pg"
    pgdata.mkdir(parents=True, exist_ok=True)
    # pgserver 는 이 DB 를 쓰는 프로세스 목록이 비어야 종료 때 postgres 를 멈춘다. 창을 닫는 식으로 앱이 비정상
    # 종료되면 죽은 프로세스 번호가 남아 그 뒤로 멈추지 않으므로, 시작할 때 살아 있는 번호만 남긴다.
    handles = pgdata / ".handle_pids.json"
    if handles.exists():
        try:
            import psutil
            alive = [pid for pid in json.loads(handles.read_text()) if psutil.pid_exists(pid)]
            handles.write_text(json.dumps(alive))
        except (ValueError, OSError, TypeError):
            handles.unlink(missing_ok=True)
    log.info("내장 PostgreSQL 시작: %s", pgdata)
    _embedded = pgserver.get_server(pgdata, cleanup_mode="stop")
    return _embedded.get_uri()


def database_url() -> str:
    if DB_MODE["url"]:
        return DB_MODE["url"]
    configured = get_settings().database.url.strip()
    if configured:
        DB_MODE.update(mode="external", url=_normalize(configured))
    else:
        DB_MODE.update(mode="embedded", url=_normalize(_start_embedded()))
    return DB_MODE["url"]


def get_engine() -> Engine:
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_engine(database_url(), pool_pre_ping=True, pool_size=10, max_overflow=10,
                                connect_args={"connect_timeout": 10})  # psycopg 기본 130초면 시작 재시도 30번이 1시간을 넘는다
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def SessionLocal() -> Session:
    get_engine()
    return _SessionLocal()


def get_db() -> Iterator[Session]:
    """FastAPI 의존성."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(retries: int = 30) -> None:
    """DB 가 준비될 때까지 기다린 뒤 pgvector 확장과 테이블을 만든다."""
    engine = get_engine()
    for attempt in range(retries):
        try:
            with engine.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            break
        except Exception as e:
            if attempt == retries - 1:
                raise
            log.info("DB 연결 대기 중... (%s)", e.__class__.__name__)
            time.sleep(2)
    Base.metadata.create_all(engine)
    ensure_columns(engine)


# 기존 테이블에 나중에 더한 열(create_all 은 있는 테이블을 바꾸지 않는다). 열을 더할 때 여기에 한 줄을 보탠다.
ADDED_COLUMNS = [
    ("projects", "owner", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("projects", "section_plan", "JSONB NOT NULL DEFAULT '{}'::jsonb"),
    ("projects", "doc_style", "JSONB NOT NULL DEFAULT '{}'::jsonb"),
    ("qa_logs", "unverified", "JSONB NOT NULL DEFAULT '[]'::jsonb"),
    ("qa_logs", "trace", "JSONB NOT NULL DEFAULT '{}'::jsonb"),
    ("handover_revisions", "usage", "JSONB NOT NULL DEFAULT '{}'::jsonb"),
    ("document_files", "converted", "BYTEA"),
    ("llm_calls", "cached_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("jobs", "meta", "JSONB NOT NULL DEFAULT '{}'::jsonb"),
    ("jobs", "hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
]
ADDED_INDEXES = ["CREATE INDEX IF NOT EXISTS ix_projects_owner ON projects (owner)"]
# 열 넓히기(integer → bigint): 2GB 가 넘는 파일(외장 디스크의 동영상 등)도 '제외' 목록에 크기를 남긴다.
WIDENED_COLUMNS = [("documents", "size", "BIGINT")]
# 더는 쓰지 않는 테이블: 예전 판이 외부 API 응답(가명처리된 글)을 담아 두던 곳 — 남겨 둘 까닭이 없어 지운다.
DROPPED_TABLES = ["llm_cache"]


def ensure_columns(engine) -> None:
    with engine.begin() as conn:
        for table, column, ddl in ADDED_COLUMNS:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}"))
        for ddl in ADDED_INDEXES:
            conn.execute(text(ddl))
        for table, column, ddl in WIDENED_COLUMNS:
            kind = conn.execute(text("SELECT data_type FROM information_schema.columns "
                                     "WHERE table_name = :t AND column_name = :c"), {"t": table, "c": column}).scalar()
            if kind == "integer":
                conn.execute(text(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE {ddl}"))
        for table in DROPPED_TABLES:
            conn.execute(text(f"DROP TABLE IF EXISTS {table}"))


def db_info() -> dict:
    """관리자 화면용 DB 정보."""
    with get_engine().connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar()
        vector = conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()
    return {"mode": DB_MODE["mode"], "postgres": version, "pgvector": vector}
