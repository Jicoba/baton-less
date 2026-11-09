"""데모용 합성 모의데이터 생성기.

가상의 '가온시 디지털혁신과' 교육 담당자(전임자 김도윤 주무관)가 남긴 업무 폴더를 만든다.
기관·인물·연락처·계좌·주민등록번호는 모두 지어낸 값이다(실제 업무자료 아님).
일부러 넣은 시험 요소:
  - 날짜 충돌: 대강당 대관 확정 기한 — 공문 10. 31. / 메일 10월 28일
  - 연락처 충돌: 시설관리과 박지훈 주무관 전화 — 공문 031-8000-2314 / 개인메모 031-8000-2341
  - 불확실: 개인메모 '강사료 단가는 작년과 같은 것 같음(시간당 25만원?)' ↔ 엑셀 시간당 200,000원
  - 개인정보: 강사 지급정보 시트의 주민등록번호·계좌번호, 업무분장 HWP 의 비상연락망 휴대전화(모두 합성)
  - 처리 제외: 임시파일(~$), 산출물 폴더(outputs), 그림(PNG — OCR 이 꺼져 있을 때)
  - OCR: 글자 층이 없는 스캔 공문 PDF(대관 결과 알림 — 기울임·잡티·직인), 글자가 있는 포스터 그림(PNG)
  - 버전이 다른 같은 문서: 추진계획(초안) ↔ 추진계획(최종) — 예산·인원·일정·협조 사항이 다름(문서 비교 시험)

HWP(5.0 바이너리)는 공개된 작성 도구가 없어, 한컴오피스 한글이 설치된 Windows 에서만 HWPX 를 한글로 열어
HWP 로 저장해 만든다. 한글이 없으면 저장소에 들어 있는 기존 HWP 파일을 그대로 둔다.
스캔 PDF·포스터는 한글 글꼴(맑은 고딕·나눔고딕·Noto CJK)로 그린다. 글꼴이 없으면 기존 파일을 그대로 둔다.

사용법:  uv run python scripts/make_mock_data.py [--font-dir 나눔고딕_TTF_폴더]
"""
from __future__ import annotations

import argparse
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "demo" / "mock_data" / "가온시_디지털교육_업무폴더"
HWP_PATH = OUT / "01_계획" / "2026_디지털역량팀_업무분장_및_비상연락망.hwp"
SCAN_PATH = OUT / "02_추진" / "[스캔] 교육장_대관_결과_알림.pdf"
POSTER_PATH = OUT / "99_기타" / "교육_포스터_시안.png"

ORG = "가온시"
DEPT = "디지털혁신과"
ME = ("김도윤", "주무관", "031-8000-2287", "kim.dy@gaon.example.kr")


# ─────────────────────────── 형식별 작성 도우미 ───────────────────────────

def write_hwpx(path: Path, blocks: list) -> None:
    """blocks: str(문단) | ("h", 제목) | ("table", [[...], ...])"""
    from hwpx import HwpxDocument

    doc = HwpxDocument.new()
    for b in blocks:
        if isinstance(b, str):
            doc.add_paragraph(b)
        elif b[0] == "h":
            doc.add_heading(b[1], level=1)
        elif b[0] == "table":
            rows = b[1]
            t = doc.add_table(len(rows), max(len(r) for r in rows))
            for r, row in enumerate(rows):
                for c, v in enumerate(row):
                    t.set_cell_text(r, c, v)
            doc.add_paragraph("")
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save_to_path(str(path))


_HWP_COM_SCRIPT = r"""
param([string]$In, [string]$Out)
$hwp = New-Object -ComObject HWPFrame.HwpObject
$null = $hwp.Open($In, "HWPX", "forceopen:true")
$null = $hwp.SaveAs($Out, "HWP", "")
$hwp.Clear(1)
$hwp.Quit()
"""


def _hwp_pids() -> set[int]:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Hwp.exe", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True, encoding="cp949", errors="replace").stdout
    return {int(line.split('","')[1]) for line in out.splitlines() if line.startswith('"Hwp.exe"')}


def hwpx_to_hwp(src: Path, dest: Path, timeout: float = 90) -> bool:
    """한컴오피스 한글(COM 자동화)로 HWPX 를 열어 HWP 5.0 으로 저장한다. Windows + 한글 설치 PC 에서만 동작한다.

    한글은 저장 뒤 확인 창을 띄우고 멈추는 일이 있어, 파일이 다 써지면 이번에 띄운 한글 프로세스만 끝낸다.
    """
    if sys.platform != "win32":
        return False
    work = Path(tempfile.mkdtemp(prefix="hwpconv_"))  # 한글 자동화가 한글 경로를 다루지 못할 때를 피해 영문 경로 사용
    tmp_in, tmp_out, script = work / "in.hwpx", work / "out.hwp", work / "conv.ps1"
    shutil.copyfile(src, tmp_in)
    script.write_text(_HWP_COM_SCRIPT, encoding="utf-8-sig")
    before = _hwp_pids()
    proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                             "-In", str(tmp_in), "-Out", str(tmp_out)], creationflags=0x08000000)
    try:
        deadline, last_size, stable = time.time() + timeout, -1, 0
        while time.time() < deadline and proc.poll() is None:
            size = tmp_out.stat().st_size if tmp_out.exists() else -1
            stable = stable + 1 if size > 0 and size == last_size else 0
            if stable >= 4:
                break
            last_size = size
            time.sleep(0.5)
    finally:
        if proc.poll() is None:
            proc.kill()
        for pid in _hwp_pids() - before:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    ok = tmp_out.exists() and tmp_out.read_bytes()[:8] == bytes.fromhex("d0cf11e0a1b11ae1")
    if ok:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp_out, dest)
    shutil.rmtree(work, ignore_errors=True)
    return ok


def write_docx(path: Path, blocks: list) -> None:
    import docx

    d = docx.Document()
    for b in blocks:
        if isinstance(b, str):
            d.add_paragraph(b)
        elif b[0] == "h":
            d.add_heading(b[1], level=1)
        elif b[0] == "table":
            rows = b[1]
            t = d.add_table(rows=len(rows), cols=max(len(r) for r in rows))
            t.style = "Table Grid"
            for r, row in enumerate(rows):
                for c, v in enumerate(row):
                    t.cell(r, c).text = v
    path.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(path))


class PdfWriter:
    def __init__(self, font_dir: Path | None):
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfbase.ttfonts import TTFont

        if font_dir and (font_dir / "NanumGothic-Regular.ttf").exists():
            pdfmetrics.registerFont(TTFont("Nanum", str(font_dir / "NanumGothic-Regular.ttf")))
            bold = font_dir / "NanumGothic-Bold.ttf"
            pdfmetrics.registerFont(TTFont("NanumB", str(bold if bold.exists() else font_dir / "NanumGothic-Regular.ttf")))
            self.font, self.bold = "Nanum", "NanumB"
        else:  # 글꼴 파일이 없으면 내장 CID 글꼴(뷰어가 글꼴을 대체)
            pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
            self.font = self.bold = "HYSMyeongJo-Medium"

    def write(self, path: Path, pages: list[list]) -> None:
        """pages: [[str | ("h", 제목) | ("table", rows)], ...]"""
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        body = ParagraphStyle("b", fontName=self.font, fontSize=10.5, leading=16)
        head = ParagraphStyle("h", fontName=self.bold, fontSize=15, leading=22, spaceAfter=8)
        cell = ParagraphStyle("c", fontName=self.font, fontSize=9.5, leading=13)
        story = []
        for i, page in enumerate(pages):
            if i:
                story.append(PageBreak())
            for b in page:
                if isinstance(b, str):
                    story.append(Paragraph(b, body))
                    story.append(Spacer(1, 4))
                elif b[0] == "h":
                    story.append(Paragraph(b[1], head))
                elif b[0] == "table":
                    data = [[Paragraph(c, cell) for c in row] for row in b[1]]
                    t = Table(data, repeatRows=1)
                    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEF6")),
                                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
                    story.append(t)
                    story.append(Spacer(1, 8))
        path.parent.mkdir(parents=True, exist_ok=True)
        SimpleDocTemplate(str(path), pagesize=A4, leftMargin=56, rightMargin=56, topMargin=56, bottomMargin=56,
                          title=path.stem, author="가온시 디지털혁신과").build(story)


def write_xlsx(path: Path, sheets: dict[str, list[list]], widths: dict[str, list[int]] | None = None) -> None:
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
        for i, w in enumerate((widths or {}).get(name, []), start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        header_row = next((r for r in range(1, min(ws.max_row, 5) + 1) if sum(1 for c in ws[r] if c.value is not None) >= 3), 1)
        for cell in ws[header_row]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="E8EEF6")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))


def write_eml(path: Path, frm: str, to: str, subject: str, date: str, body: str, attachments: list[Path] = ()) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Date"] = frm, to, subject, date
    msg.set_content(body)
    for a in attachments:
        msg.add_attachment(a.read_bytes(), maintype="application",
                           subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=a.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(msg))


def write_report_request_eml(path: Path) -> None:
    """성과보고 제출 요청 메일(붙임: 성과보고 양식 엑셀)."""
    work = Path(tempfile.mkdtemp(prefix="mock_eml_"))
    form = work / "2026_성과보고_양식.xlsx"
    write_xlsx(form, {"성과보고": [["구분", "교육과정 수", "수료 인원", "만족도", "우수사례"], ["2026년", "", "", "", ""]]})
    write_eml(path, "한서준 <han.sj@nuri-hrd.example.kr>", f"{ME[0]} <{ME[3]}>", "[요청] 2026년 공무원 AI 교육 성과보고 제출 안내",
              "Mon, 12 Oct 2026 09:10:00 +0900",
              "가온시 디지털혁신과 담당자님께\n\n누리도 인재개발원 한서준 연구사입니다. 2026년 시·군 공무원 AI 교육 성과보고를 "
              "붙임 양식에 따라 2026. 12. 5.(토)까지 제출하여 주시기 바랍니다.\n\n올해는 우수사례(업무 자동화 사례) 1건 이상을 "
              "반드시 포함해야 합니다.\n\n한서준 드림 (누리도 인재개발원, 031-9000-1150)", [form])
    shutil.rmtree(work, ignore_errors=True)


KO_FONTS = ("C:/Windows/Fonts/malgun.ttf", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/System/Library/Fonts/AppleSDGothicNeo.ttc")


def korean_font(font_dir: Path | None) -> Path | None:
    cands = ([font_dir / "NanumGothic-Regular.ttf"] if font_dir else []) + [Path(f) for f in KO_FONTS]
    return next((f for f in cands if f.exists()), None)


def write_scan_pdf(path: Path, font: Path, lines: list[tuple[str, float, str]]) -> None:
    """스캔한 공문처럼 글자 층이 없는 그림 PDF(OCR 확인용): 150dpi 회색조, 살짝 기울임·잡티·흐림, 빨간 직인."""
    import datetime as dt
    import random

    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    k = 150 / 72
    img = Image.new("RGB", (int(595 * k), int(842 * k)), "white")
    d = ImageDraw.Draw(img)
    y = 70 * k
    for text, pt, align in lines:
        f = ImageFont.truetype(str(font), int(pt * k))
        if align == "c":
            d.text((img.width / 2, y), text, font=f, fill="black", anchor="ma")
        elif text:
            d.text(((70 if align == "l" else 95) * k, y), text, font=f, fill="black")
        y += pt * k * 1.85
    cx, cy, r = int(430 * k), int(y - 22 * k), int(24 * k)  # 직인(빨간 원 + 글자)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(200, 30, 30), width=int(2.2 * k))
    small = ImageFont.truetype(str(font), int(7 * k))
    for i, part in enumerate(("가온시시설", "관리과장인")):
        d.text((cx, cy - 8 * k + i * 10 * k), part, font=small, fill=(200, 30, 30), anchor="mm")
    img = img.rotate(0.5, resample=Image.BICUBIC, fillcolor="white").filter(ImageFilter.GaussianBlur(0.5))
    rnd = random.Random(7)
    px = img.load()
    for _ in range(img.width * img.height // 400):  # 잡티
        x, yy = rnd.randrange(img.width), rnd.randrange(img.height)
        g = rnd.randrange(120, 200)
        px[x, yy] = (g, g, g)
    path.parent.mkdir(parents=True, exist_ok=True)
    when = dt.datetime(2026, 10, 27, 9, 0, 0).timetuple()  # 다시 만들어도 같은 파일이 되게 날짜를 고정
    img.save(path, "PDF", resolution=150, quality=80, creationDate=when, modDate=when, producer="scanner")


def write_poster_png(path: Path, font: Path) -> None:
    """교육 홍보 포스터 시안(그림 — OCR 로 읽는 글자가 있음)."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 1270), (245, 247, 250))
    d = ImageDraw.Draw(img)
    f = lambda pt: ImageFont.truetype(str(font), pt)  # noqa: E731
    d.rectangle((0, 0, 900, 330), fill=(20, 60, 140))
    d.text((70, 80), "2026 하반기", font=f(44), fill="white")
    d.text((70, 150), "공무원 AI 역량강화 교육", font=f(62), fill="white")
    d.text((70, 250), "생성형 AI, 내 업무에 바로 쓰기", font=f(36), fill=(200, 220, 255))
    rows = [("교육 기간", "2026. 11. 16.(월) ~ 11. 27.(금)"), ("장소", "본관 대강당"),
            ("과정", "AI 기초 · 데이터 분석 · 생성형 AI 활용"), ("신청", "'가온배움' 학습관리시스템"),
            ("주관", "가온시 디지털혁신과")]
    y = 420
    for k, v in rows:
        d.text((70, y), k, font=f(30), fill=(20, 60, 140))
        d.text((260, y), v, font=f(30), fill=(30, 30, 30))
        y += 90
    d.text((70, 1150), "시안 — 확정 전(문구·일정 변경 가능)", font=f(26), fill=(150, 60, 60))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG", optimize=True)


def facility_reply_scan():
    """시설관리과의 대관 결과 회신(스캔본). 전화번호는 넣지 않는다(공문·메모의 번호 충돌 시험을 그대로 두려고)."""
    return [("가 온 시", 22, "c"), ("", 8, "l"),
            ("수신  디지털혁신과장", 10.5, "l"),
            ("제목  하반기 공무원 AI 역량강화 교육장 대관 결과 알림", 11.5, "l"), ("", 8, "l"),
            ("1. 관련: 디지털혁신과 「하반기 공무원 AI 역량강화 교육장 대관 협조 요청」", 10.5, "l"),
            ("2. 위 호와 관련하여 본관 대강당 사용을 아래와 같이 승인합니다.", 10.5, "l"),
            ("가. 사용 기간: 2026. 11. 16.(월) ~ 11. 27.(금), 평일 10일 09:00~18:00", 10.5, "i"),
            ("나. 사용 장소: 본관 대강당(전산교육장은 11. 18.·11. 25. 오후만 사용 가능)", 10.5, "i"),
            ("다. 준비 사항: 사용 전날 17:00까지 좌석 배치도와 장비 사용 목록 제출", 10.5, "i"),
            ("3. 사용 후에는 의자·장비를 원래대로 정리하여 주시기 바랍니다.  끝.", 10.5, "l"), ("", 14, "l"),
            ("가 온 시 시 설 관 리 과 장", 15, "c"), ("", 10, "l"),
            ("시행  시설관리과-2215 (2026. 10. 27.)", 9.5, "l")]


def write_png(path: Path, w: int = 4, h: int = 4) -> None:
    raw = b"".join(b"\x00" + b"\xcc\xdd\xee" * w for _ in range(h))
    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


# ─────────────────────────── 문서 내용 ───────────────────────────

def plan_hwpx():
    return [
        ("h", "2026년 공무원 디지털·AI 역량강화 교육 추진계획"),
        "문서번호 디지털혁신과-152 / 시행일자 2026. 1. 15. / 수신: 내부결재",
        "기안자: 디지털역량팀 김도윤 주무관 / 검토: 서민재 디지털역량팀장 / 결재: 디지털혁신과장",
        "□ 추진 목적",
        "○ 생성형 AI 등 디지털 기술을 행정업무에 활용할 수 있도록 소속 공무원의 실무 역량을 강화함",
        "○ 반복 업무 자동화 사례를 발굴하여 부서 간 확산을 지원함",
        "□ 추진 근거",
        "○ 「가온시 공무원 교육훈련 운영 지침」 제5조(교육 계획 수립) 및 제9조(성과 보고)",
        "○ 「2026년 가온시 디지털 행정 혁신 기본계획」(디지털혁신과-21, 2025. 12. 22.)",
        "□ 사업 개요",
        ("table", [["항목", "내용"],
                   ["사업 기간", "2026. 1. ~ 12."],
                   ["교육 대상", "가온시 소속 공무원 240명(상·하반기 각 120명)"],
                   ["교육 과정", "AI 기초, 데이터 분석 실습, 생성형 AI 업무 활용 실습(3개 과정)"],
                   ["총 예산", "48,000,000원 (강사료 18,000,000원, 위탁운영비 24,000,000원, 교재·운영비 6,000,000원)"],
                   ["운영 방식", "위탁 운영((주)가온에듀) + 직영 관리(디지털혁신과)"]]),
        "□ 추진 일정",
        ("table", [["시기", "주요 내용", "담당"],
                   ["1월", "연간 교육 추진계획 수립(1. 15.)", "디지털혁신과"],
                   ["2월", "상반기 교육생 모집(2. 2.~2. 13.)", "디지털혁신과"],
                   ["3월", "상반기 교육 운영(3. 16.~3. 27.)", "(주)가온에듀"],
                   ["4월", "상반기 만족도 조사 및 결과 분석", "디지털혁신과"],
                   ["6월", "상반기 결과보고 및 정산(6. 30.까지)", "디지털혁신과·기획예산과"],
                   ["7월", "하반기 교육 세부계획 수립", "디지털혁신과"],
                   ["9월", "하반기 교육생 모집(9. 21.~10. 2.)", "디지털혁신과"],
                   ["10월", "교육장(본관 대강당) 대관 확정(10. 31.까지)", "시설관리과"],
                   ["11월", "하반기 교육 운영(11. 16.~11. 27.)", "(주)가온에듀"],
                   ["12월", "성과보고 제출(누리도 인재개발원, 12. 5.까지) 및 하반기 정산", "디지털혁신과"]]),
        "※ 매월 말일까지 교육 실적을 '가온배움' 학습관리시스템에 입력하고, 분기별 실적은 3월·6월·9월·12월 말 과장 보고",
        "□ 추진 체계(역할 분담)",
        ("table", [["기관·부서", "역할"],
                   ["디지털혁신과(디지털역량팀)", "계획 수립·교육생 모집·성과 관리 총괄 주관"],
                   ["(주)가온에듀", "교육 과정 위탁 운영, 강사 섭외 지원, 출결 관리 담당"],
                   ["시설관리과", "본관 대강당·전산교육장 대관 및 시설 지원 담당"],
                   ["정보통신과", "'가온배움' 학습관리시스템 계정 연동·장애 대응 지원"],
                   ["기획예산과", "교육 예산 배정·변경 협의 소관"]]),
        "□ 협조 사항",
        "○ 시설관리과: 교육 기간 중 대강당 우선 배정 협조(담당 박지훈 주무관, 031-8000-2314)",
        "○ 정보통신과: 교육생 계정 일괄 생성 및 연동 점검(담당 최유진 주무관, 031-8000-2471)",
        "붙임 1. 2026년 교육 과정별 운영 계획 1부.  끝.",
    ]


def plan_draft_hwpx():
    """결재 전 초안: 최종본보다 예산·인원이 적고 하반기 일정이 일주일 빠르며, 정보통신과 협조가 빠져 있다."""
    final = plan_hwpx()
    swaps = {
        "문서번호 디지털혁신과-152 / 시행일자 2026. 1. 15. / 수신: 내부결재": "(초안) 작성일 2026. 1. 8. / 결재 전 검토용",
        "가온시 소속 공무원 240명(상·하반기 각 120명)": "가온시 소속 공무원 200명(상·하반기 각 100명)",
        "48,000,000원 (강사료 18,000,000원, 위탁운영비 24,000,000원, 교재·운영비 6,000,000원)":
            "45,000,000원 (강사료 16,000,000원, 위탁운영비 24,000,000원, 교재·운영비 5,000,000원)",
        "하반기 교육생 모집(9. 21.~10. 2.)": "하반기 교육생 모집(9. 14.~9. 25.)",
        "하반기 교육 운영(11. 16.~11. 27.)": "하반기 교육 운영(11. 9.~11. 20.)",
        "성과보고 제출(누리도 인재개발원, 12. 5.까지) 및 하반기 정산": "성과보고 제출(누리도 인재개발원, 12. 10.까지) 및 하반기 정산",
    }

    def swap(v):
        for old, new in swaps.items():
            v = v.replace(old, new)
        return v

    out = []
    for b in final:
        if isinstance(b, str):
            if b.startswith("○ 정보통신과:"):
                continue  # 초안에는 정보통신과 협조가 없었다
            out.append(swap(b))
        elif b[0] == "table":
            out.append(("table", [[swap(c) for c in row] for row in b[1] if row[0] != "정보통신과"]))
        else:
            out.append((b[0], swap(b[1]) + ("(안)" if b[0] == "h" else "")))
    return out


def team_roles_hwp():
    """HWP 로 저장할 업무분장·비상연락망(휴대전화는 배정되지 않는 010-0xxx 대역의 합성 번호)."""
    return [
        ("h", "2026년 디지털역량팀 업무분장 및 비상연락망"),
        "작성: 디지털혁신과 디지털역량팀 / 기준일: 2026. 3. 2. / 변경 시 팀장에게 보고한 뒤 갱신",
        "□ 업무분장",
        ("table", [["성명", "직위", "담당 업무", "대체 근무자"],
                   ["서민재", "팀장", "팀 업무 총괄, 예산·성과 관리", "김도윤"],
                   ["김도윤", "주무관", "공무원 디지털·AI 역량강화 교육 운영, 위탁운영사 관리, 성과보고", "이하늘"],
                   ["이하늘", "주무관", "데이터 분석 실습 과정 운영, '가온배움' 학습관리시스템 관리", "김도윤"],
                   ["정다온", "주무관", "생성형 AI 활용 사례 발굴·확산, 우수사례 공모", "서민재"]]),
        "□ 비상연락망(근무시간 외 긴급 연락용, 외부 공개 금지)",
        ("table", [["성명", "휴대전화", "이메일", "비고"],
                   ["서민재", "010-0412-7781", "seo.mj@gaon.example.kr", ""],
                   ["김도윤", "010-0398-2264", "kim.dy@gaon.example.kr", "11월 인사이동 예정"],
                   ["이하늘", "010-0527-1039", "lee.hn@gaon.example.kr", ""],
                   ["정다온", "010-0661-4402", "jung.do@gaon.example.kr", "육아시간 사용(16:00 퇴근)"]]),
        "□ 유의사항",
        "○ 김도윤 주무관이 전보되면 교육 운영 업무는 이하늘 주무관이 임시로 대행하고, 후임자 배치 후 2주 안에 인수인계를 마친다.",
        "○ 비상연락망은 개인정보이므로 자료를 외부(위탁운영사 등)에 줄 때는 반드시 지우거나 가린다.",
    ]


def facility_request_hwpx():
    return [
        ("h", "하반기 공무원 AI 역량강화 교육장 대관 협조 요청"),
        "문서번호 디지털혁신과-1873 / 시행일자 2026. 9. 30. / 수신: 시설관리과장",
        "1. 관련: 2026년 공무원 디지털·AI 역량강화 교육 추진계획(디지털혁신과-152, 2026. 1. 15.)",
        "2. 하반기 교육을 아래와 같이 운영하고자 하오니 본관 대강당 대관에 협조하여 주시기 바랍니다.",
        ("table", [["구분", "내용"],
                   ["교육 기간", "2026. 11. 16.(월) ~ 11. 27.(금), 평일 09:30~17:30"],
                   ["장소", "본관 대강당(1순위), 전산교육장(2순위)"],
                   ["인원", "120명(과정별 40명)"],
                   ["필요 장비", "빔프로젝터 2대, 무선마이크 4개, 노트북 거치대"]]),
        "3. 대관 가능 여부를 2026. 10. 31.(토)까지 회신하여 주시기 바랍니다. 끝.",
        "담당: 디지털혁신과 김도윤 주무관(031-8000-2287, kim.dy@gaon.example.kr)",
    ]


def result_report_docx():
    return [
        ("h", "2026년 상반기 공무원 AI 역량강화 교육 결과보고"),
        "문서번호 디지털혁신과-901 / 시행일자 2026. 6. 26. / 수신: 내부결재",
        "□ 교육 개요",
        "○ 기간: 2026. 3. 16.~3. 27.(10일간), 장소: 본관 대강당·전산교육장",
        "○ 인원: 신청 131명, 수료 112명(수료율 93.3%)",
        ("table", [["과정", "수료 인원", "만족도(5점)", "비고"],
                   ["AI 기초", "40", "4.6", "-"],
                   ["데이터 분석 실습", "36", "4.3", "실습 PC 사양 개선 요청"],
                   ["생성형 AI 업무 활용", "36", "4.7", "심화 과정 개설 요청 다수"]]),
        "□ 정산 결과",
        "○ 상반기 집행액 22,400,000원, 정산 완료(2026. 6. 26.), 기획예산과 오세린 주무관과 협의 완료",
        "□ 개선 사항",
        "○ 하반기에는 실습 비중을 60% 이상으로 높이고, 생성형 AI 심화 과정을 신설할 예정임",
        "○ 만족도 조사 결과 보고서(세부 분석)는 작성 중이며 하반기 계획에 반영 필요",
        "○ '가온배움' 계정 연동 오류로 출결 자동 집계가 일부 누락됨 → 정보통신과에 보완 요청",
    ]


def budget_xlsx():
    return {
        "예산": [
            ["2026년 교육 예산 집행 현황 (2026. 10. 15. 기준)"],
            [],
            ["항목", "예산(원)", "집행(원)", "잔액(원)", "비고"],
            ["강사료", 18000000, 7200000, 10800000, "시간당 200,000원 기준"],
            ["위탁운영비", 24000000, 12000000, 12000000, "(주)가온에듀, 상·하반기 분할 지급"],
            ["교재·운영비", 6000000, 3200000, 2800000, "교재 인쇄, 다과"],
            ["합계", 48000000, 22400000, 25600000, ""],
        ],
        "월별 업무": [
            ["월", "주요 업무", "담당", "비고"],
            ["1월", "연간 추진계획 수립·결재", "디지털혁신과", "1. 31.까지(지침 제5조)"],
            ["2월", "상반기 교육생 모집 공고", "디지털혁신과", "공고 1. 26."],
            ["3월", "상반기 교육 운영", "가온에듀", "분기 실적 보고(3월 말)"],
            ["4월", "만족도 조사·분석", "디지털혁신과", ""],
            ["6월", "상반기 결과보고·정산", "디지털혁신과", "6. 30.까지"],
            ["7월", "하반기 세부계획 수립", "디지털혁신과", "매년 7월"],
            ["9월", "하반기 교육생 모집", "디지털혁신과", "9. 21.~10. 2."],
            ["10월", "대강당 대관 확정", "시설관리과", "10. 31.까지 회신"],
            ["11월", "하반기 교육 운영, 교육운영위원회 2차 회의(11. 5.)", "가온에듀", ""],
            ["12월", "성과보고 제출·하반기 정산·차년도 계획(안)", "디지털혁신과", "성과보고 12. 5.까지"],
        ],
    }


def instructors_xlsx():
    return {
        "강사 섭외 현황": [
            ["과정", "강사명", "소속", "연락처", "이메일", "계약 상태", "비고"],
            ["AI 기초", "윤가람", "가온대학교", "010-0734-7781", "yoon.gr@univ.example.kr", "계약 완료", "상·하반기 동일"],
            ["데이터 분석 실습", "송지우", "프리랜서", "010-0821-0943", "song.jw@mail.example.com", "계약 완료", ""],
            ["생성형 AI 업무 활용", "문태오", "(주)가온에듀", "010-0915-1265", "moon.to@gaonedu.example.com", "계약 완료", "상반기만"],
            ["생성형 AI 심화(신설)", "미정", "-", "-", "-", "섭외 중", "가온에듀 10. 23.까지 후보 추천 예정"],
        ],
        "강사료 지급정보": [
            ["강사명", "주민등록번호", "은행", "계좌번호", "강의시간", "강사료(원)"],
            ["윤가람", "850315-2234561", "농협", "351-1234-5678-12", 16, 3200000],
            ["송지우", "910722-1567892", "국민", "123401-04-567890", 12, 2400000],
            ["문태오", "880101-1987654", "신한", "110-456-789012", 8, 1600000],
        ],
    }


def survey_csv():
    return "과정,응답자수,만족도,주요 의견\nAI 기초,38,4.6,설명이 쉬움\n데이터 분석 실습,33,4.3,실습 PC 느림\n생성형 AI 업무 활용,35,4.7,심화 과정 희망\n"


def recruit_pdf():
    return [[
        ("h", "2026년 하반기 공무원 AI 역량강화 교육생 모집 공고"),
        "가온시 디지털혁신과에서는 소속 공무원의 디지털·AI 활용 역량을 높이기 위해 하반기 교육생을 아래와 같이 모집합니다.",
        ("table", [["구분", "내용"],
                   ["모집 기간", "2026. 9. 21.(월) ~ 10. 2.(금)"],
                   ["교육 기간", "2026. 11. 16.(월) ~ 11. 27.(금)"],
                   ["모집 인원", "120명(과정별 40명)"],
                   ["신청 방법", "'가온배움' 학습관리시스템에서 신청"],
                   ["문의", "디지털혁신과 김도윤 주무관(031-8000-2287)"]]),
        "※ 교육생 명단은 개인정보가 포함되므로 내부망 공유폴더로만 주고받습니다.",
    ]]


def committee_pdf():
    return [
        [
            ("h", "2026년 2차 교육운영위원회 회의록"),
            "일시: 2026. 8. 25.(화) 14:00 / 장소: 디지털혁신과 회의실",
            "참석자: 서민재 디지털역량팀장, 김도윤 주무관, 정민호 팀장((주)가온에듀), 최유진 주무관(정보통신과), 오세린 주무관(기획예산과)",
            "□ 안건 1. 하반기 교육 운영 계획",
            "○ 하반기 교육은 11. 16.~11. 27.에 운영하기로 결정함. 교육장은 본관 대강당을 1순위로 대관 요청",
            "○ 생성형 AI 심화 과정 신설 확정, 강사는 가온에듀가 후보를 추천하기로 함",
            "□ 안건 2. 학습관리시스템 계정 연동 오류",
            "○ '가온배움' 계정 연동 오류로 출결 자동 집계 누락 발생 → 정보통신과에 보완 요청함(회신 대기 중)",
            "○ 하반기 교육 시작 전까지 조치 필요, 미조치 시 수기 출결로 대체",
        ],
        [
            "□ 안건 3. 2027년 예산",
            "○ 수요 증가에 따라 2027년 교육 예산 증액(60,000,000원)을 검토 중이며, 기획예산과와 협의 필요",
            "○ 증액 여부는 11월 중 결정 예정",
            "□ 다음 회의",
            "○ 3차 교육운영위원회: 2026. 11. 5.(목) 15:00, 하반기 운영 점검 및 2027년 계획 논의",
        ],
    ]


def guideline_pdf():
    return [[
        ("h", "가온시 공무원 교육훈련 운영 지침(발췌)"),
        "제1조(목적) 이 지침은 가온시 소속 공무원의 교육훈련 운영에 필요한 사항을 정함을 목적으로 한다.",
        "제2조(정의) 이 지침에서 '전문교육'이란 직무 수행에 필요한 지식과 기술을 습득하기 위한 교육을 말한다.",
        "제5조(교육 계획 수립) ① 교육 주관부서는 매년 1월 31일까지 연간 교육계획을 수립하여야 한다.",
        "② 교육 계획에는 교육 목적, 대상, 기간, 예산, 성과 측정 방법을 포함하여야 한다.",
        "제7조(위탁 교육) 교육을 위탁하는 경우 위탁기관의 운영 실적을 분기별로 점검하여야 한다.",
        "제9조(성과 보고) 교육 주관부서는 교육 종료 후 30일 이내에 결과를 보고하여야 한다.",
        "제12조(개인정보 보호) 교육생 개인정보는 교육 목적 외로 이용하거나 외부로 전송하여서는 아니 된다.",
    ]]


def vendor_meeting_docx():
    return [
        ("h", "위탁운영사 간담회 결과"),
        "일시: 2026. 10. 14.(수) 10:00 / 참석: 김도윤 주무관, 정민호 팀장((주)가온에듀, 010-0345-6789)",
        "○ 하반기 '생성형 AI 심화' 과정 강사 1명 미확정 → 가온에듀가 10. 23.까지 후보 2명 추천 예정",
        "○ 강사 계약서 날인은 교육 시작 2주 전(11. 2.)까지 완료 필요",
        "○ 교재 인쇄는 11. 6.까지 납품 예정, 수량 130부",
        "○ 위탁운영비 하반기분(12,000,000원)은 교육 종료 후 정산하여 지급함",
    ]


MEMO_TXT = """인수인계 메모 (김도윤, 2026. 10. 20. 작성)

후임자님께 — 공문에 안 남는 것들 위주로 적어 둡니다.

1. 대강당은 매년 9월에 미리 가예약 해두지 않으면 다른 행사와 겹칩니다. 시설관리과 박지훈 주무관(031-8000-2341)에게 전화로 먼저 말하고 공문은 나중에 보내면 됩니다.
2. 대관 회신은 10월 28일까지 준다고 했는데, 안 오면 직접 전화해 보세요.
3. 강사료 단가는 작년과 같은 것 같음(시간당 25만원?) — 기획예산과 오세린 주무관에게 확인 필요.
4. 교육생 명단은 개인정보라 메일로 보내지 말고 내부망 공유폴더(\\\\share\\디지털혁신과\\교육)로만 주고받기.
5. 누리도 인재개발원 성과보고 양식은 매년 바뀝니다. 11월 말쯤 한서준 연구사가 새 양식을 메일로 보내 줍니다.
6. '가온배움' 계정 오류는 정보통신과 최유진 주무관이 담당. 하반기 교육 전까지 안 고쳐지면 출결을 수기로 받아야 함.
7. 가온에듀 정민호 팀장은 오전에 연락이 잘 됩니다. 계약 관련은 꼭 공문으로 남기세요.

꼭 챙길 것: 매월 말일 '가온배움' 실적 입력 (잊으면 분기 보고 숫자가 안 맞음)
"""

TODO_MD = """# 업무 TODO (김도윤)

## 11월 전에
- [ ] 대강당 대관 공문 회신 확인 (10/28까지 준다고 함)
- [ ] 생성형 AI 심화 강사 확정 (가온에듀 추천 10/23)
- [ ] 강사 계약서 날인 받기 (11/2까지)
- [x] 하반기 교육생 모집 마감 (10/2)

## 11~12월
- [ ] 11/5 3차 교육운영위원회 자료 준비
- [ ] 교재 130부 납품 확인 (11/6)
- [ ] 12/5까지 누리도 성과보고 제출
- [ ] 2027년 예산 증액 결과 확인 (11월 중 결정)

## 메모
- 분기 실적 보고: 3월·6월·9월·12월 말
- 만족도 조사 세부 분석 보고서 아직 미완료 → 하반기 계획 반영 필요
"""


# ─────────────────────────── 실행 ───────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font-dir", type=Path, default=None, help="NanumGothic-Regular.ttf 가 있는 폴더(없으면 내장 글꼴)")
    args = ap.parse_args()

    keep_hwp = HWP_PATH.read_bytes() if HWP_PATH.exists() else None  # 한글이 없는 PC 에서 다시 만들 때 보존
    font = korean_font(args.font_dir)
    keep = {p: p.read_bytes() for p in (SCAN_PATH, POSTER_PATH) if p.exists() and not font}  # 한글 글꼴이 없으면 보존
    if OUT.exists():
        shutil.rmtree(OUT)
    pdf = PdfWriter(args.font_dir)

    write_hwpx(OUT / "01_계획" / "2026_디지털AI역량강화_교육_추진계획.hwpx", plan_hwpx())
    write_hwpx(OUT / "01_계획" / "2026_디지털AI역량강화_교육_추진계획(초안).hwpx", plan_draft_hwpx())
    write_xlsx(OUT / "01_계획" / "2026_교육예산_집행현황.xlsx", budget_xlsx(), {"예산": [14, 14, 14, 14, 30], "월별 업무": [8, 40, 14, 24]})
    write_docx(OUT / "02_추진" / "2026_상반기_교육_결과보고.docx", result_report_docx())
    write_hwpx(OUT / "02_추진" / "하반기_교육장_대관_협조요청.hwpx", facility_request_hwpx())
    write_xlsx(OUT / "02_추진" / "강사_섭외_현황.xlsx", instructors_xlsx(),
               {"강사 섭외 현황": [18, 10, 14, 15, 28, 10, 30], "강사료 지급정보": [10, 16, 8, 26, 10, 12]})
    pdf.write(OUT / "02_추진" / "하반기_교육생_모집_공고.pdf", recruit_pdf())
    (OUT / "02_추진" / "상반기_만족도조사_결과.csv").write_text(survey_csv(), encoding="utf-8-sig", newline="\r\n")  # 윈도에서 만든 파일처럼 CRLF
    pdf.write(OUT / "03_회의" / "20260825_2차_교육운영위원회_회의록.pdf", committee_pdf())
    write_docx(OUT / "03_회의" / "20261014_위탁운영사_간담회_결과.docx", vendor_meeting_docx())

    write_eml(OUT / "04_메일" / "[회신] 대강당 대관 일정 문의.eml",
              "박지훈 <park.jh@gaon.example.kr>", f"{ME[0]} <{ME[3]}>", "[회신] 하반기 교육 대강당 대관 일정 문의",
              "Wed, 07 Oct 2026 16:20:00 +0900",
              "김도윤 주무관님, 안녕하세요. 시설관리과 박지훈입니다.\n\n문의하신 11. 16.~11. 27. 본관 대강당 대관 건은 "
              "같은 기간 시 행사 일정과 겹치는지 확인 중입니다.\n\n10월 28일까지 확정 여부를 회신드리겠습니다. "
              "겹칠 경우 전산교육장(40석)으로 대체 가능합니다.\n\n박지훈 드림 (시설관리과, 031-8000-2314)")
    write_report_request_eml(OUT / "04_메일" / "[요청] 2026 공무원 AI교육 성과보고 제출.eml")
    pdf.write(OUT / "05_참고자료" / "가온시_공무원_교육훈련_운영지침(발췌).pdf", guideline_pdf())
    (OUT / "개인메모").mkdir(parents=True, exist_ok=True)
    (OUT / "개인메모" / "인수인계_메모_김도윤.txt").write_text(MEMO_TXT, encoding="utf-8", newline="\r\n")
    (OUT / "개인메모" / "업무_TODO.md").write_text(TODO_MD, encoding="utf-8", newline="\r\n")
    # 처리 제외·미지원 시험용
    if font:
        write_scan_pdf(SCAN_PATH, font, facility_reply_scan())
        write_poster_png(POSTER_PATH, font)
    for path, data in keep.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if not font and not POSTER_PATH.exists():
        write_png(POSTER_PATH)
    (OUT / "99_기타" / "~$교육_결과보고.docx").write_bytes(b"temporary lock file")
    (OUT / "outputs").mkdir(parents=True, exist_ok=True)
    (OUT / "outputs" / "이전_생성본.txt").write_text("이전에 만든 결과물(입력에서 제외되어야 함)", encoding="utf-8")

    # HWP 5.0: HWPX 를 만든 뒤 한글로 변환(한글이 없으면 기존 파일 유지)
    src = Path(tempfile.mkdtemp(prefix="mock_hwp_")) / "roles.hwpx"
    write_hwpx(src, team_roles_hwp())
    if hwpx_to_hwp(src, HWP_PATH):
        print("HWP 생성(한컴오피스 변환):", HWP_PATH.name)
    elif keep_hwp:
        HWP_PATH.parent.mkdir(parents=True, exist_ok=True)
        HWP_PATH.write_bytes(keep_hwp)
        print("한글을 쓸 수 없어 기존 HWP 파일을 유지합니다:", HWP_PATH.name)
    else:
        print("주의: 한글(한컴오피스)이 없어 HWP 모의 파일을 만들지 못했습니다.")
    shutil.rmtree(src.parent, ignore_errors=True)
    files = sorted(p.relative_to(OUT).as_posix() for p in OUT.rglob("*") if p.is_file())
    print(f"모의데이터 {len(files)}개 생성: {OUT}")
    for f in files:
        print("  -", f)


if __name__ == "__main__":
    main()
