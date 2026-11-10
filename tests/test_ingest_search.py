"""업로드 경로 정리·ZIP·청크·검색 토큰(DB 없이)."""
import io
import zipfile

from app.ingest import excluded_reason, expand_zip, make_chunks, safe_rel_path
from app.models import Segment
from app.roadmap import cp949_zip_entry
from app.search import build_tsquery, tokens
from app.settings import get_settings


def test_safe_rel_path_blocks_traversal():
    assert safe_rel_path("../../etc/passwd") == "etc/passwd"
    assert safe_rel_path("C:\\업무\\..\\계획.hwp") == "C:/업무/계획.hwp"
    assert safe_rel_path("/") == "unnamed"


def test_excluded_reason():
    s = get_settings()
    assert excluded_reason("폴더/~$결과보고.docx", s) == "임시·시스템 파일"
    assert excluded_reason("폴더/outputs/이전.txt", s).startswith("제외 폴더")
    assert excluded_reason("폴더/영상.mp4", s).startswith("지원하지 않는 형식")
    assert excluded_reason("폴더/포스터.png", s) == "그림 파일(OCR 꺼짐)"  # 시험은 OCR 꺼짐
    assert excluded_reason("폴더/01_계획/계획.hwp", s) == ""


def test_expand_zip_cp949_names():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(cp949_zip_entry("업무/회의록.txt"), "내용")
        zf.writestr("업무/메모.md", "UTF-8 이름")
    names = [n for n, _ in expand_zip(buf.getvalue(), "올린폴더")]
    assert names == ["올린폴더/업무/회의록.txt", "올린폴더/업무/메모.md"]


def _seg(ord_, text, kind="paragraph", **loc):
    return Segment(ord=ord_, text=text, kind=kind, loc=loc, label=f"{loc.get('page', '')}쪽" if "page" in loc else f"문단 {ord_}")


def test_chunks_split_on_heading_page_and_size():
    segs = [_seg(0, "제목", "heading"), _seg(1, "가" * 300, page=1), _seg(2, "나" * 300, page=1),
            _seg(3, "다" * 300, page=1), _seg(4, "라", page=2)]
    chunks = make_chunks(segs, chunk_chars=700)
    groups = [[s.ord for s in c] for c, _ in chunks]
    assert groups == [[0], [1, 2], [3], [4]]
    assert all(h == "제목" for _, h in chunks[1:])


def test_short_caption_joins_following_table():
    segs = [_seg(0, "본문 문단입니다. " * 6), _seg(1, "□ 추진 일정"), _seg(2, "시기: 1월 | 내용: 계획 수립", "table_row", table=1),
            _seg(3, "시기: 2월 | 내용: 모집", "table_row", table=1)]
    groups = [[s.ord for s in c] for c, _ in make_chunks(segs, chunk_chars=60)]
    assert groups == [[0], [1, 2, 3]]


def test_demo_snapshot_matches_mock_files():
    """데모 스냅샷은 파일 SHA-256 이 같을 때만 쓰인다. 모의데이터나 줄끝(CRLF)이 바뀌면 스냅샷을 다시 만들어야 한다."""
    import gzip
    import hashlib
    import json

    from app.demo import MOCK_DIR, SNAPSHOT

    snap = {d["rel_path"]: d["sha256"] for d in json.loads(gzip.decompress(SNAPSHOT.read_bytes()))["documents"]}
    assert len(snap) == 18  # 스캔 공문·포스터는 OCR 로 읽은 결과(OCR 모델이 없는 PC 에서도 데모에서 보임)
    for rel, digest in snap.items():
        assert hashlib.sha256((MOCK_DIR / rel).read_bytes()).hexdigest() == digest, f"스냅샷과 다름: {rel}"
    # 표 행에는 칸 값(cells)이 있어야 마크다운·HWPX·칸 단위 비교가 표를 다시 짤 수 있다(추출 규칙이 바뀌면 다시 만든다).
    segs = [s for d in json.loads(gzip.decompress(SNAPSHOT.read_bytes()))["documents"] for s in d["segments"]]
    assert all(isinstance(loc.get("cells"), list) for kind, _, loc, _ in segs if kind == "table_row")


def test_korean_bigram_tokens():
    t = tokens("회신대기 중인 대관 신청")
    assert "회신대기" in t and "회신" in t and "대기" in t and "대관" in t
    assert build_tsquery("및 등") is None
    assert "회신" in build_tsquery("회신을 기다림")


def test_outline_heading_path():
    """공문서 항목 기호(Ⅰ. □ 1. 가.)로 제목 경로를 쌓고, 큰 제목(□)에서 청크를 나눈다. 긴 문장·'관련:' 줄은 본문."""
    from app.ingest import make_chunks, outline_level
    from app.models import Segment

    def seg(i, text, kind="paragraph"):
        return Segment(ord=i, kind=kind, text=text, loc={}, label=f"문단 {i}")

    segs = [seg(0, "추진계획", "heading"), seg(1, "□ 추진 목적"), seg(2, "○ 공무원 역량을 강화함"),
            seg(3, "□ 추진 일정"), seg(4, "1. 상반기"), seg(5, "가. 모집"), seg(6, "○ 2. 2.~2. 13. 모집 공고"),
            seg(7, "1. 관련: 추진계획(디지털혁신과-152)")]
    assert outline_level(segs[1]) == (2, "추진 목적") and outline_level(segs[2]) is None
    assert outline_level(segs[7]) is None  # 내용이 붙은 줄은 제목이 아니다
    chunks = make_chunks(segs, 400)
    heads = [h for _, h in chunks]
    assert heads == ["추진계획", "추진계획 > 추진 목적", "추진계획 > 추진 일정"]
    assert [s.ord for s in chunks[2][0]] == [3, 4, 5, 6, 7]


def test_excluded_reason_drive_system_folders():
    """외장 디스크·USB 의 휴지통·볼륨 정보 폴더는 대소문자와 상관없이 뺀다."""
    s = get_settings()
    assert excluded_reason("$RECYCLE.BIN/S-1-5/보고.hwp", s).startswith("제외 폴더")
    assert excluded_reason("E드라이브/system volume information/a.txt", s).startswith("제외 폴더")


def test_expand_zip_limits_unpacked_size():
    """압축 폭탄: 풀린 크기 합이 한도를 넘으면 읽기 전에 멈추고, 한 파일 한도를 넘는 파일은 읽지 않는다."""
    import pytest

    from app.ingest import ZipTooLarge
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("a.txt", b"0" * 5_000_000)
        zf.writestr("b.txt", b"small")
    data = buf.getvalue()
    assert len(data) < 100_000
    with pytest.raises(ZipTooLarge):
        expand_zip(data, max_total=1_000_000)
    entries = dict(expand_zip(data, max_total=1_000_000, max_file=1_000_000))
    assert entries == {"a.txt": None, "b.txt": b"small"}
