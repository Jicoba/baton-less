"""처음 실행 때 모델을 이 폴더 안에 미리 받아 둔다: 인터넷이 되는 PC 에서 run.bat 한 번이면 폴더째 옮겨도 인터넷 없이 켜지게.
실행 파일 하나(Baton-less.exe)로 켰으면 그 옆의 자료 폴더(Baton-less-data)에 받는다 — 실행 파일과 그 폴더를 함께 옮기면 된다.

뒤에서 받으므로 화면은 그동안에도 쓸 수 있다. 창을 닫으면 다음 실행 때 이어서 받고, 메모리·디스크가 모자라면 그 모델은 건너뛴다.
run.bat · run.sh · Baton-less.exe 로 켰을 때만 돈다(웹 체험판·컨테이너·시험에서는 돌지 않는다). 끄려면 .env 의 PREPARE_MODELS=false.

지금 어떻게 실행 중인지(run_status)도 여기서 만든다 — 검은 창과 화면 [설정 → 이 PC · 앱]이 같은 글을 보여 준다.
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
from dataclasses import dataclass
from typing import Callable

from . import hf, llm, ocr
from .embed import OnnxEmbedder, get_embedder
from .embed_catalog import memory
from .llm.local import LocalLLM, runtime_info
from .settings import DESKTOP, FROZEN, HOME_DIR, LAUNCHER, ROOT_DIR, get_settings

log = logging.getLogger(__name__)

RESERVE_GB = 3  # 받고 나서도 이만큼은 디스크에 남긴다
Progress = Callable[[float, str], None]


@dataclass
class Item:
    key: str
    label: str
    mb: int
    required: bool                  # 없으면 검색·스캔 읽기가 안 되는 것(AI 모델은 아님)
    fetch: Callable[[Progress], None]
    state: str = "todo"             # todo | doing | done | skip | fail
    note: str = ""
    progress: float = 0.0


_items: list[Item] = []
_thread: threading.Thread | None = None


def _embed_item() -> Item | None:
    emb = get_embedder()
    if not isinstance(emb, OnnxEmbedder) or emb.is_downloaded():
        return None

    return Item("embed", "검색 모델", emb.profile.info.download_mb or 130, True, emb.download)


def _ocr_item() -> Item | None:
    setting = ocr.setting()
    if setting == "off":
        return None
    name = "accurate" if setting == "accurate" else "fast"
    keys = ocr.ENGINES[name][:2]
    if all(ocr.downloaded(k) for k in keys):
        return None
    return Item("ocr", "스캔 글자 읽기(OCR) 모델", sum(ocr.MODELS[k].mb for k in keys), True, lambda p: ocr.download(name, p))


def _rerank_item() -> Item | None:
    """검색 순위 모델(없어도 검색은 된다 — 질의응답 근거·자료 찾기 순위가 좋아진다)."""
    from .rerank import get_reranker

    rr = get_reranker()
    if not rr.allowed() or rr.is_downloaded():
        return None
    return Item("rerank", "검색 순위 모델", rr.cfg.download_mb, False, rr.download)


def _llm_item(key: str) -> Item | None:
    prof = get_settings().llm.profiles.get(key)
    if prof is None or prof.provider != "local":
        return None
    m = llm.get_llm(key)
    if not isinstance(m, LocalLLM) or m.is_downloaded():
        return None

    item = Item(f"llm:{key}", (prof.label or key).replace(" (이 PC)", ""), prof.info.download_mb or 1000, False, m.download)
    pc_gb = memory()["pc_class"]
    if prof.info.min_ram_gb > pc_gb:
        item.state, item.note = "skip", f"이 PC 메모리({pc_gb}GB)로는 돌리기 어려움"
    return item


def plan() -> list[Item]:
    """받을 것: 검색 모델 · OCR 먼저, 그다음 검색 순위 모델 · 이 PC 에서 돌릴 AI(작은 것부터). 이미 있는 것은 뺀다."""
    found = [_embed_item(), _ocr_item(), _rerank_item(), *(_llm_item(k) for k in get_settings().llm.prepare)]
    return [i for i in found if i]


def _disk_free_gb() -> float:
    path = get_settings().models_path
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free / 2**30


def _say(text: str) -> None:
    print(f"  {text}", flush=True)


def run_items(items: list[Item], say: Callable[[str], None] = _say) -> None:
    """차례로 받는다. 하나가 실패해도 나머지는 계속한다(화면을 쓰는 데는 지장이 없다)."""
    told = False
    for it in items:
        if not told and not it.required and any(i.required for i in items) and all(i.state == "done" for i in items if i.required):
            told = True
            rest = " · ".join(i.label for i in items if not i.required and i.state != "skip")
            say(f"[모델 준비] 검색·글자 읽기 모델은 다 받았습니다. 이어서 받습니다: {rest}.")
        if it.state == "skip":
            say(f"[안내] {it.label} 은(는) 받지 않습니다 — {it.note}.")
            continue
        if _disk_free_gb() - it.mb / 1024 < RESERVE_GB:
            it.state, it.note = "skip", f"디스크 여유가 모자람({_disk_free_gb():.0f}GB)"
            say(f"[안내] {it.label} 은(는) 받지 않습니다 — {it.note}.")
            continue
        it.state = "doing"
        say(f"[모델 준비] {it.label} 받는 중({it.mb:,}MB) — 그동안 화면을 그대로 쓰면 됩니다.")
        marks = {25, 50, 75}

        def progress(frac: float, _msg: str, it: Item = it, marks: set = marks) -> None:
            it.progress = frac
            passed = [m for m in marks if frac * 100 >= m]
            if passed:  # 이어 받을 때는 한꺼번에 지나간다 — 가장 큰 값만 알린다
                marks.difference_update(passed)
                say(f"[모델 준비] {it.label} {max(passed)}%")
        try:
            it.fetch(progress)
            it.state, it.progress = "done", 1.0
        except (hf.DownloadError, llm.LLMError, OSError, Exception) as e:  # noqa: BLE001 — 앱은 계속 돈다
            it.state, it.note = "fail", str(e)[:200]
            log.warning("모델을 받지 못함: %s — %s", it.label, e)
            say(f"[안내] {it.label} 을(를) 받지 못했습니다. 화면을 쓰는 데는 지장이 없고, 다음에 켤 때 다시 시도합니다.")
    missing = [it.label for it in items if it.required and it.state != "done"]
    if not missing and folder_ready():
        say("")
        if FROZEN:
            say(f"[준비 끝] 이제 {LAUNCHER} 와 옆의 {HOME_DIR.name} 폴더만으로 인터넷 없이 켜집니다.")
            say(f"          인터넷이 없는 PC 로 옮기려면 이 창을 닫고 둘을 함께 복사한 뒤, 그 PC 에서 {LAUNCHER} 를 누르세요.")
        else:
            say("[준비 끝] 이제 이 폴더만으로 인터넷 없이 켜집니다.")
            say("          인터넷이 없는 PC 로 옮기려면 이 창을 닫고 폴더째 복사한 뒤, 그 PC 에서 run.bat 을 누르세요.")
        say("")


def start() -> None:
    """뒤에서 받기 시작한다(run.bat · run.sh · Baton-less.exe 로 켰을 때만 부른다)."""
    global _items, _thread
    s = get_settings()
    if s.app.offline or not s.app.prepare_models or (_thread and _thread.is_alive()):
        return
    _items = plan()
    if not _items:
        return
    _thread = threading.Thread(target=run_items, args=(_items,), name="prepare-models", daemon=True)
    _thread.start()


def summary() -> dict:
    """화면 왼쪽 상태 표시용."""
    doing = next((i for i in _items if i.state == "doing"), None)
    waiting = sum(1 for i in _items if i.state == "todo")
    return {"running": bool(doing or (waiting and _thread and _thread.is_alive())), "label": doing.label if doing else "",
            "progress": round(doing.progress, 3) if doing else 0, "waiting": waiting}


def folder_ready() -> bool:
    """실행 도구·파이썬·패키지가 이 폴더 안에 있는가(run.bat 이 다 받으면 표시를 남긴다). 실행 파일 하나면 늘 들어 있다."""
    return FROZEN or (ROOT_DIR / "runtime" / "ready.txt").exists()


def _internet(offline: bool) -> dict:
    why = os.environ.get("BATON_NET", "")
    if offline:
        text = {"forced": f"쓰지 않음 — {LAUNCHER} offline 으로 켰습니다.",
                "blocked": "연결되지 않음 — 그래서 오프라인으로 실행합니다. 모델 내려받기만 쓰지 않고, 나머지 기능은 그대로입니다."
                }.get(why, "쓰지 않음 — 설정(OFFLINE=true)입니다.")
        return {"key": "internet", "label": "인터넷", "ok": why != "blocked", "text": text}
    if why == "partial":
        return {"key": "internet", "label": "인터넷", "ok": True, "text": "일부만 연결됨 — 패키지 저장소는 막혀 있지만 모델 내려받기는 됩니다."}
    return {"key": "internet", "label": "인터넷", "ok": True, "text": "연결됨 — 모델 내려받기를 쓸 수 있습니다. 자료는 외부 AI 회사로 보내지 않습니다."}


def _device() -> dict:
    rt = runtime_info()
    if rt["gpu"]:
        text, ok = "NVIDIA GPU — 이 PC 에서 돌리는 AI 모델이 CPU 보다 빠릅니다.", True
    elif FROZEN:
        text, ok = ("CPU — 실행 파일(Baton-less.exe)은 CPU 로 돕니다. GPU 가 있는 PC 는 [설정 → LLM 서버]로 더 큰 모델을 "
                    "GPU 에서 돌릴 수 있습니다."), True
    elif os.environ.get("BATON_GPU") == "failed":
        text, ok = "CPU — GPU 판 실행 도구를 준비하지 못했습니다. 기능은 같고, 이 PC 에서 돌리는 AI 만 더 오래 걸립니다.", False
    elif os.environ.get("BATON_DEVICE") == "cpu":
        text, ok = f"CPU — {LAUNCHER} cpu 로 켰습니다.", True
    else:
        text, ok = "CPU — NVIDIA GPU 가 없습니다. 기능은 같고, 이 PC 에서 돌리는 AI 만 더 오래 걸립니다.", True
    return {"key": "device", "label": "처리 장치", "ok": ok, "text": text}


def _ai() -> dict:
    from .llm.capabilities import model_state

    key = llm.active_key()
    if key == "none":
        ready = [p.label.replace(" (이 PC)", "") or k for k, p in get_settings().llm.profiles.items()
                 if p.provider == "local" and llm.get_llm(k).is_downloaded()]
        have = f" 이 PC 에 받아 둔 모델({', '.join(ready)})은 고르면 바로 쓸 수 있습니다." if ready else ""
        return {"key": "ai", "label": "글쓰기 AI", "ok": True,
                "text": f"고르지 않음 — 초안·검색·달력·개인정보 찾기는 AI 없이 되고, AI 기능만 잠겨 있습니다. 화면 [설정 → AI]에서 고릅니다.{have}"}
    st = model_state(key)
    name = llm.model_label(f"{key}:{llm.model_name(key)}")
    if st.available:
        return {"key": "ai", "label": "글쓰기 AI", "ok": True, "text": f"{name} 사용 중."}
    return {"key": "ai", "label": "글쓰기 AI", "ok": False, "text": f"{name} 을(를) 쓸 수 없음 — {st.reason}. 화면 [설정 → AI]에서 확인하세요."}


def _folder(offline: bool) -> dict | None:
    if not folder_ready():
        return None  # uv run baton 으로 직접 켠 경우
    label = "자료 폴더" if FROZEN else "이 폴더"
    move = f"{LAUNCHER} 와 옆의 {HOME_DIR.name} 폴더를 함께 옮겨도" if FROZEN else "폴더째 옮겨도"
    need = [i.label for i in (_embed_item(), _ocr_item()) if i]
    if not need:
        where = f" 자료 폴더: {HOME_DIR}" if FROZEN else ""
        return {"key": "folder", "label": label, "ok": True, "text": f"실행에 필요한 것이 모두 들어 있습니다. {move} 인터넷 없이 켜집니다.{where}"}
    if offline:
        return {"key": "folder", "label": label, "ok": False,
                "text": f"{', '.join(need)} 이(가) 없습니다. 인터넷이 되는 PC 에서 {LAUNCHER} 로 {_DONE} 켜 두었다가 다시 옮기세요."}
    if not get_settings().app.prepare_models:
        return {"key": "folder", "label": label, "ok": True, "text": f"{', '.join(need)} 은(는) 처음 쓸 때 받습니다(PREPARE_MODELS=false)."}
    done = "다 받을 때까지 왼쪽 아래에 '모델 받는 중'이 보입니다." if DESKTOP else "다 받으면 창에 [준비 끝]이 나옵니다."
    return {"key": "folder", "label": label, "ok": True, "text": f"{', '.join(need)} 등을 뒤에서 받습니다. {done}"}


# 모델을 다 받을 때까지(앱 창에는 검은 창이 없어 왼쪽 아래 표시로 안다)
_DONE = "왼쪽 아래의 '모델 받는 중'이 사라질 때까지" if DESKTOP else "[준비 끝]이 나올 때까지"


def run_status() -> list[dict]:
    """지금 어떻게 실행 중인지: 인터넷 · 처리 장치 · 글쓰기 AI · 이 폴더 — 까닭과 함께."""
    offline = get_settings().app.offline
    rows = [_internet(offline), _device(), _ai(), _folder(offline)]
    return [r for r in rows if r]


def print_status() -> None:
    print("  ── 지금 실행 상태 ──", flush=True)
    for row in run_status():
        print(f"  · {row['label']}: {row['text']}", flush=True)
    print(flush=True)
