"""테스트용 합성 문서 생성기 (실제 업무자료 없이 형식별 추출을 검증한다)."""
from __future__ import annotations

import zipfile
from email.message import EmailMessage
from pathlib import Path

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HS = "http://www.hancom.co.kr/hwpml/2011/section"


def _hp_para(text: str) -> str:
    return f'<hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p>'


def make_hwpx(path: Path, paragraphs: list[str], table: list[list[str]] | None = None) -> Path:
    body = "".join(_hp_para(p) for p in paragraphs)
    if table:
        rows = []
        for r, row in enumerate(table):
            cells = "".join(
                f'<hp:tc><hp:subList>{_hp_para(c)}</hp:subList>'
                f'<hp:cellAddr colAddr="{c_i}" rowAddr="{r}"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>'
                for c_i, c in enumerate(row)
            )
            rows.append(f"<hp:tr>{cells}</hp:tr>")
        tbl = f'<hp:tbl rowCnt="{len(table)}" colCnt="{len(table[0])}">{"".join(rows)}</hp:tbl>'
        body += f"<hp:p><hp:run>{tbl}</hp:run></hp:p>"
    section = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hs="{HS}" xmlns:hp="{HP}">{body}</hs:sec>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mimetype", "application/hwp+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("Contents/section0.xml", section)
    return path


def make_docx(path: Path) -> Path:
    import docx

    d = docx.Document()
    d.add_heading("2026년 디지털 역량강화 교육 추진계획", level=1)
    d.add_paragraph("교육은 매년 3월과 9월에 실시하며, 신청 마감은 2026. 2. 27.까지입니다.")
    t = d.add_table(rows=3, cols=3)
    for r, row in enumerate([["구분", "일정", "담당"], ["상반기", "3월 중", "김민수 주무관"], ["하반기", "9월 중", "이서연 주무관"]]):
        for c, val in enumerate(row):
            t.cell(r, c).text = val
    d.save(str(path))
    return path


def make_xlsx(path: Path) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "연락처"
    ws.append(["협업 연락처"])
    ws.append([])
    ws.append(["기관", "성명", "직위", "전화", "이메일"])
    ws.append(["○○교육원", "박지훈", "팀장", "044-201-1234", "park@example.go.kr"])
    ws.append(["△△시청", "최유진", "주무관", "02-2133-5678", "choi@example.go.kr"])
    ws2 = wb.create_sheet("예산")
    ws2.append(["항목", "예산(원)", "집행(원)"])
    ws2.append(["강사료", 12000000, 4500000])
    wb.save(str(path))
    return path


def make_pdf(path: Path) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("HYSMyeongJo-Medium"))
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("HYSMyeongJo-Medium", 12)
    c.drawString(72, 780, "회의록: 교육장 대관 협의")
    c.drawString(72, 760, "○ 시청 대강당 대관은 회신 대기 중이며 10월 31일까지 확정 필요")
    c.showPage()
    c.setFont("HYSMyeongJo-Medium", 12)
    c.drawString(72, 780, "○ 다음 회의는 11월 5일 예정")
    c.save()
    return path


def make_eml(path: Path, attachment: Path | None = None) -> Path:
    msg = EmailMessage()
    msg["From"] = "박지훈 <park@example.go.kr>"
    msg["To"] = "김민수 <kim@example.go.kr>"
    msg["Subject"] = "[회신] 교육장 대관 일정 문의"
    msg["Date"] = "Tue, 14 Oct 2026 10:00:00 +0900"
    msg.set_content("안녕하세요.\n\n대강당 대관은 10월 31일까지 회신드리겠습니다.\n\n박지훈 드림")
    if attachment:
        msg.add_attachment(attachment.read_bytes(), maintype="application",
                           subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename="연락처.xlsx")
    path.write_bytes(bytes(msg))
    return path
