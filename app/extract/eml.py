"""메일(EML) 추출: 머리글(보낸 사람·받는 사람·날짜·제목), 본문, 지원 형식 첨부파일."""
from __future__ import annotations

import email
import html
import re
from email import policy
from pathlib import PurePath

from .base import ExtractResult, Segment, clean_text

_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(p|div|br|tr|li|h[1-6]|table)[^>]*>", re.I)


def html_to_text(raw: str) -> str:
    raw = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", raw, flags=re.S | re.I)
    raw = _BLOCK.sub("\n", raw)
    return clean_text(html.unescape(_TAG.sub("", raw)))


def extract_eml(data: bytes) -> ExtractResult:
    from . import SUPPORTED, extract  # 순환 참조 방지

    msg = email.message_from_bytes(data, policy=policy.default)
    segments: list[Segment] = []
    warnings: list[str] = []
    headers = {}
    for key, label in (("From", "보낸 사람"), ("To", "받는 사람"), ("Cc", "참조"), ("Date", "날짜"), ("Subject", "제목")):
        value = msg.get(key)
        if value:
            headers[key.lower()] = str(value)
            segments.append(Segment(text=f"{label}: {value}", kind="email_header", loc={"header": key}, label=f"메일 {label}"))

    body = msg.get_body(preferencelist=("plain", "html"))
    if body is not None:
        content = body.get_content()
        text = html_to_text(content) if body.get_content_type() == "text/html" else clean_text(content)
        for i, para in enumerate(p for p in re.split(r"\n\s*\n", text) if p.strip()):
            segments.append(Segment(text=clean_text(para), kind="paragraph", loc={"body_para": i + 1}, label=f"메일 본문 {i + 1}"))

    attachments = []
    for part in msg.iter_attachments():
        name = part.get_filename() or "첨부"
        attachments.append(name)
        ext = PurePath(name).suffix.lower().lstrip(".")
        if ext not in SUPPORTED or ext == "eml":
            continue
        sub = extract(part.get_payload(decode=True) or b"", name)
        if sub.error:
            warnings.append(f"첨부 '{name}': {sub.error}")
            continue
        for seg in sub.result.segments:
            segments.append(Segment(
                text=seg.text, kind=seg.kind,
                loc={"attachment": name, **seg.loc},
                label=f"첨부({name}) {seg.label}".strip(),
            ))
    meta = {"title": headers.get("subject", ""), **headers, "attachments": attachments}
    return ExtractResult(segments=segments, meta=meta, warnings=warnings)
