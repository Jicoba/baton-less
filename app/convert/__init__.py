"""HWP 5.0 → HWPX 변환. HWP 는 HWPX 로 바꿔 추출·원문 미리보기·내려받기를 한 가지 경로(HWPX)로 처리한다.

  builtin  직접 구현한 HWP 5.0 해석(app/extract/hwp) → python-hwpx 로 HWPX 를 만든다. 문단·줄바꿈·표·칸 합치기를 옮기고
           글꼴·정렬·그림 같은 서식은 옮기지 않는다. 모든 PC(리눅스·웹 체험판 포함)에서 돌고 빠르다(기본).
  hancom   한컴오피스 한글이 설치된 Windows 에서 COM 자동화로 저장(서식까지 그대로). 파일마다 몇 초 걸린다.
  auto     한컴오피스가 있으면 hancom, 없으면 builtin
  off      변환하지 않고 HWP 를 바로 추출(예전 방식)
변환에 실패하면(배포용·암호·손상 문서 등) 부르는 쪽이 HWP 직접 추출로 넘어간다. 원본 HWP 는 바꾸지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

METHODS = ("builtin", "hancom", "auto", "off")
METHOD_LABELS = {"builtin": "내장 변환기(구조)", "hancom": "한컴오피스(서식 포함)"}


class ConvertError(Exception):
    pass


@dataclass
class Conversion:
    data: bytes
    method: str
    warnings: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)   # 원본 HWP 의 메타(판 · 제목 · 작성자) — 변환본 추출 메타에 더한다


def hwp_to_hwpx(data: bytes, method: str = "builtin") -> Conversion:
    """HWP 바이트 → HWPX 바이트. method: builtin | hancom | auto."""
    from . import hancom
    from .hwp2hwpx import convert as builtin

    if method not in METHODS or method == "off":
        raise ConvertError(f"알 수 없는 변환 방식입니다: {method}")
    if method == "auto":
        method = "hancom" if hancom.available() else "builtin"
    if method == "hancom":
        try:
            return Conversion(hancom.convert(data), "hancom")
        except ConvertError as e:
            conv = builtin(data)
            conv.warnings.insert(0, f"한컴오피스 변환 실패로 내장 변환기를 썼습니다: {e}")
            return conv
    return builtin(data)
