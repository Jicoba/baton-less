"""공통기반 오픈모델(Gemma · EXAONE)을 이 PC 에서 직접 실행 — ONNX Runtime + tokenizers (CPU, 별도 설치 없음).

- Ollama 같은 프로그램을 따로 설치하지 않는다. 임베딩과 같은 파이썬 라이브러리(onnxruntime · tokenizers)로 돌린다.
- 모델 파일은 처음 쓸 때 Hugging Face 에서 data/models/llm/<프로필>/ 로 자동으로 내려받는다(커밋 고정, app/hf.py).
  인터넷이 막힌 PC 는 같은 파일을 그 폴더에 넣으면 된다(구동안내서).
- onnx-community 가 transformers.js 형식으로 내보낸 디코더 ONNX 를 KV 캐시와 함께 한 토큰씩 돌린다(PyTorch 불필요).
- 대화 형식(chat_format)은 모델 계열별로 이 파일에 둔다: gemma · exaone · chatml.
- CPU 메모리와 속도를 지키려고 입력+출력 토큰을 max_context 로 제한한다. 넘치면 잘라 쓰지 않고 알린다.
- GPU(NVIDIA)가 있는 PC 는 GPU 판 런타임을 덧씌워 실행하면(`uv run --with "onnxruntime-gpu[cuda,cudnn]" baton`)
  CUDA 로 돌린다. KV 캐시를 GPU 메모리에 둔 채 한 토큰씩 생성하고(IOBinding), 문맥은 max_context_gpu 까지 쓴다.
  개발 PC(RTX 4070 Ti SUPER) 실측: EXAONE 2.4B 생성 초당 약 84토큰 · 입력 읽기 초당 약 2,600토큰(CPU 의 7배·30배).
"""
from __future__ import annotations

import gc
import json
import logging
import shutil
import threading
import time
from pathlib import Path

from .. import hf, state
from ..embed import process_rss_mb
from ..settings import get_settings
from .base import LLM, LLMError, LLMResponse, check_shape, parse_json, schema_instruction

log = logging.getLogger(__name__)
MEASURE_PREFIX = "llm.measure:"  # app_settings: 이 PC 실측(불러오기 시간·메모리·생성 속도)
LOGITS_BUDGET = 128 * 2**20      # 입력을 나눠 읽을 때 한 번에 만드는 logits 크기 상한(바이트)
PREFIX_MIN_TOKENS = 32           # 직전 입력과 앞부분이 이만큼 이상 같으면 그 KV 캐시를 다시 쓴다


# ───────────────────────── 대화 형식 ─────────────────────────

def _gemma(messages: list[dict], system: str) -> str:
    # Gemma 는 system 역할이 없어 첫 사용자 말 앞에 붙인다(공식 chat_template 과 같은 방식).
    out = ["<bos>"]
    for i, m in enumerate(messages):
        role = "model" if m["role"] == "assistant" else "user"
        content = m["content"].strip()
        if i == 0 and system:
            content = f"{system.strip()}\n\n{content}"
        out.append(f"<start_of_turn>{role}\n{content}<end_of_turn>\n")
    out.append("<start_of_turn>model\n")
    return "".join(out)


def _exaone(messages: list[dict], system: str) -> str:
    out = [f"[|system|]{system}[|endofturn|]\n"]
    for m in messages:
        if m["role"] == "assistant":
            out.append(f"[|assistant|]{m['content']}[|endofturn|]\n")
        else:
            out.append(f"[|user|]{m['content']}\n")
    out.append("[|assistant|]")
    return "".join(out)


def _chatml(messages: list[dict], system: str) -> str:
    out = [f"<|im_start|>system\n{system}<|im_end|>\n"] if system else []
    out += [f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages]
    out.append("<|im_start|>assistant\n")
    return "".join(out)


CHAT_FORMATS = {
    "gemma": (_gemma, ["<end_of_turn>", "<eos>"]),
    "exaone": (_exaone, ["[|endofturn|]"]),
    "chatml": (_chatml, ["<|im_end|>", "<|endoftext|>"]),
}


# ───────────────────────── 실행 장치 ─────────────────────────

_cuda: dict[str, bool] = {}


def _cuda_available() -> bool:
    """GPU 판 런타임(onnxruntime-gpu)이 깔려 있고 CUDA 를 쓸 수 있는지(llm.local_device 가 cpu 면 늘 False)."""
    device = get_settings().llm.local_device
    if device == "cpu":
        return False
    if "ok" not in _cuda:
        ok = False
        try:
            import onnxruntime as ort

            if "CUDAExecutionProvider" in ort.get_available_providers():
                if hasattr(ort, "preload_dlls"):  # pip 로 받은 CUDA·cuDNN 라이브러리를 먼저 불러 둔다
                    ort.preload_dlls()
                ok = True
        except Exception as e:  # noqa: BLE001 — 드라이버·라이브러리 문제면 CPU 로
            log.warning("CUDA 를 쓸 수 없어 CPU 로 실행합니다: %s", e)
        _cuda["ok"] = ok
    return _cuda["ok"]


def runtime_info() -> dict:
    """관리자 화면 안내: 지금 런타임이 GPU 를 쓸 수 있는지."""
    try:
        import onnxruntime as ort

        providers = ort.get_available_providers()
        version = ort.__version__
    except Exception:  # noqa: BLE001
        providers, version = [], ""
    return {"onnxruntime": version, "gpu": _cuda_available(), "gpu_runtime": "CUDAExecutionProvider" in providers,
            "device_setting": get_settings().llm.local_device}


# ───────────────────────── 모델 ─────────────────────────

class LocalLLM(LLM):
    def __init__(self, key, profile, timeout=300):
        super().__init__(key, profile, timeout)
        self.dir = get_settings().models_path / "llm" / key
        self._load_lock = threading.Lock()
        self._gen_lock = threading.Lock()  # 한 번에 하나만 생성(CPU·메모리 보호)
        self._session = None
        self._tokenizer = None
        self._kv: dict[str, tuple[list[int], object]] = {}  # 입력 이름 → (빈 캐시 모양, dtype)
        self._seq_axis: dict[str, int] = {}  # 입력 이름 → KV 캐시의 길이(토큰) 축
        self._prefix: tuple[list[int], dict] | None = None  # 직전 호출의 입력 토큰과 그때의 KV 캐시(앞부분 다시 쓰기)
        self._outputs: list[str] = []
        self._extra_inputs: set[str] = set()
        self._stop_ids: set[int] = set()
        self._vocab = 0
        self.device = ""  # 불러온 뒤 cpu | cuda
        self._download = {"state": "", "progress": 0.0, "message": ""}

    @property
    def on_gpu(self) -> bool:
        """GPU(CUDA)로 돌고 있거나, 아직 불러오지 않았으면 GPU 로 돌 수 있는지."""
        return self.device == "cuda" or (not self.device and _cuda_available())

    @property
    def context_limit(self) -> int:
        """입력+출력 토큰 상한. GPU 로 돌면(또는 돌 수 있으면) max_context_gpu."""
        return (self.profile.max_context_gpu or self.profile.max_context) if self.on_gpu else self.profile.max_context

    # ── 모델 파일 ──
    @property
    def files(self) -> dict[str, Path]:
        names = [self.profile.tokenizer_file, "generation_config.json", self.profile.file, *self.profile.extra_files]
        return {name: self.dir / Path(name).name for name in names}

    def is_downloaded(self) -> bool:
        return not hf.missing(self.files)

    def downloaded_mb(self) -> float:
        return sum(p.stat().st_size for p in self.files.values() if p.exists()) / 2**20

    @property
    def loaded(self) -> bool:
        return self._session is not None

    def status(self) -> dict:
        if self._session is not None:
            return {"state": "ready", "message": f"사용 가능(불러옴 · {'GPU(CUDA)' if self.device == 'cuda' else 'CPU'})"}
        if self._download["state"] == "downloading":
            return {"state": "downloading", "progress": self._download["progress"], "message": self._download["message"]}
        if self._download["state"] == "error":
            return {"state": "error", "message": self._download["message"]}
        if self.profile.chat_format not in CHAT_FORMATS:
            return {"state": "error", "message": f"알 수 없는 대화 형식(chat_format): {self.profile.chat_format}"}
        if self.is_downloaded():
            return {"state": "ready", "message": "모델 파일 있음(첫 사용 때 불러옴)"}
        if get_settings().app.offline:
            return {"state": "error", "message": f"오프라인 모드: 모델 파일을 {self.dir} 에 넣어야 합니다."}
        return {"state": "missing", "message": "모델 파일 없음(처음 쓸 때 자동으로 내려받음)"}

    def download(self, progress=None) -> None:
        def report(frac: float, msg: str) -> None:
            self._download.update(progress=round(frac, 3), message=msg)
            if progress:
                progress(frac, msg)

        self._download.update(state="downloading", progress=0.0, message="LLM 모델 내려받는 중")
        try:
            hf.download(self.profile.repo, self.profile.revision, self.files, report, "LLM 모델")
            self._download.update(state="", progress=1.0, message="")
        except hf.DownloadError as e:
            self._download.update(state="error", message=str(e))
            raise LLMError(str(e)) from e

    def delete_files(self) -> None:
        self.unload()
        shutil.rmtree(self.dir, ignore_errors=True)
        self._download.update(state="", progress=0.0, message="")

    def ensure_ready(self, progress=None) -> None:
        if self._session is not None:
            return
        with self._load_lock:
            if self._session is not None:
                return
            if self.profile.chat_format not in CHAT_FORMATS:
                raise LLMError(f"알 수 없는 대화 형식(chat_format): {self.profile.chat_format}")
            if not self.is_downloaded():
                self.download(progress)
            self._load()

    def _load(self) -> None:
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        gc.collect()
        rss0, t0 = process_rss_mb(), time.perf_counter()
        tok = Tokenizer.from_file(str(self.files[self.profile.tokenizer_file]))
        tok.no_padding()
        tok.no_truncation()
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        device = "cuda" if _cuda_available() else "cpu"
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if device == "cuda" else ["CPUExecutionProvider"]
        try:
            session = ort.InferenceSession(str(self.files[self.profile.file]), opts, providers=providers)
        except Exception as e:  # noqa: BLE001 — 파일 손상·형식 불일치
            raise LLMError(f"모델을 불러오지 못했습니다({type(e).__name__}): {e}") from e
        if device == "cuda" and "CUDAExecutionProvider" not in session.get_providers():
            device = "cpu"  # GPU 를 쓸 수 없는 모델·드라이버면 CPU 로
        dtypes = {"tensor(float)": np.float32, "tensor(float16)": np.float16}
        kv, axis, extra = {}, {}, set()
        for inp in session.get_inputs():
            if inp.name.startswith("past_key_values."):
                dynamic = [i for i, d in enumerate(inp.shape) if isinstance(d, str) or d is None]
                shape = [(1 if i == 0 else 0) if i in dynamic else d for i, d in enumerate(inp.shape)]
                kv[inp.name] = (shape, dtypes.get(inp.type, np.float32))
                axis[inp.name] = dynamic[-1] if len(dynamic) > 1 else len(shape) - 2  # [배치, 헤드, 토큰, 차원]
            elif inp.name != "input_ids":
                extra.add(inp.name)
        outputs = [o.name for o in session.get_outputs()]
        if not kv or outputs[0] != "logits":
            raise LLMError("KV 캐시를 쓰는 디코더 ONNX(transformers.js 형식)가 아닙니다.")
        vocab = session.get_outputs()[0].shape[-1]
        stop = set()
        gen_cfg = self.files["generation_config.json"]
        try:
            eos = json.loads(gen_cfg.read_text(encoding="utf-8")).get("eos_token_id")
            stop.update(eos if isinstance(eos, list) else [eos] if eos is not None else [])
        except (OSError, ValueError):
            pass
        for s in CHAT_FORMATS[self.profile.chat_format][1]:
            if (tid := tok.token_to_id(s)) is not None:
                stop.add(tid)
        self._kv, self._seq_axis, self._extra_inputs, self._outputs, self._stop_ids = kv, axis, extra, outputs, stop
        self._prefix = None
        self._vocab = vocab if isinstance(vocab, int) else tok.get_vocab_size()
        self._tokenizer, self._session, self.device = tok, session, device
        self.measure.update(load_mb=round(max(process_rss_mb() - rss0, 0)), load_s=round(time.perf_counter() - t0, 1),
                            device=device)
        state.safe_set(MEASURE_PREFIX + self.key, self.measure)
        log.info("LLM 모델 불러옴: %s (%s, +%sMB, %.1f초)", self.key, device, self.measure["load_mb"], self.measure["load_s"])

    def unload(self) -> None:
        with self._load_lock, self._gen_lock:
            self._session = self._tokenizer = self._prefix = None
            self.device = ""
        gc.collect()

    # ── 생성 ──
    def prompt_tokens(self, messages: list[dict], system: str = "") -> list[int]:
        self.ensure_ready()
        render = CHAT_FORMATS[self.profile.chat_format][0]
        return self._tokenizer.encode(render(messages, system), add_special_tokens=False).ids

    def generate(self, messages, system="", schema=None, max_tokens=None) -> LLMResponse:
        if schema is not None:
            system = (system + schema_instruction(schema)).strip()
        ids = self.prompt_tokens(messages, system)
        limit = self.context_limit
        max_new = min(max_tokens or self.profile.max_tokens, limit // 2)
        budget = limit - max_new
        if len(ids) > budget:
            raise LLMError(f"입력이 너무 깁니다({len(ids):,}토큰). 이 PC 모델({self.key})은 {budget:,}토큰까지 읽습니다"
                           f"(config.yaml 의 max_context 로 늘릴 수 있지만 느려지고 메모리를 더 씁니다).")
        with self._gen_lock:
            if self._session is None:  # 기다리는 사이 다른 모델로 바뀐 경우
                raise LLMError("모델을 내렸습니다. 다시 시도하세요.")
            started = time.perf_counter()
            out_ids, prefill_s, finished, reused = self._decode(ids, max_new)
        elapsed = time.perf_counter() - started
        text = self._tokenizer.decode(out_ids, skip_special_tokens=True).strip()
        gen_s = max(elapsed - prefill_s, 1e-6)
        rate_key = "rate_gpu" if self.device == "cuda" else "rate"
        prefill_key = "prefill_rate_gpu" if self.device == "cuda" else "prefill_rate"
        self.measure.update({rate_key: round(len(out_ids) / gen_s, 1),
                             prefill_key: round((len(ids) - reused) / max(prefill_s, 1e-6)),
                             "measured_at": time.strftime("%Y-%m-%d %H:%M")})
        state.safe_set(MEASURE_PREFIX + self.key, self.measure)
        data = check_shape(parse_json(text), schema) if schema is not None else None
        return LLMResponse(
            text=text, data=data, model=self.profile.repo, input_tokens=len(ids), output_tokens=len(out_ids),
            stop_reason="end_turn" if finished else "max_tokens", elapsed_ms=int(elapsed * 1000),
            extra={"prefill_s": round(prefill_s, 2), "tokens_per_s": self.measure[rate_key], "device": self.device,
                   "reused_tokens": reused},
        )

    def _reuse_prefix(self, ids: list[int]) -> tuple[dict, int]:
        """직전 호출의 입력과 앞부분이 같으면 그 길이만큼 KV 캐시를 잘라 돌려준다(같은 지시문·형식 안내를 다시 읽지 않는다).

        돌려주는 값: (시작 KV 캐시, 이미 읽은 토큰 수). 마지막 토큰은 늘 새로 읽어 다음 토큰의 logits 를 얻는다.
        """
        import numpy as np

        empty = {name: np.zeros(shape, dtype=dtype) for name, (shape, dtype) in self._kv.items()}
        if self._prefix is None:
            return empty, 0
        old_ids, old_past = self._prefix
        limit = min(len(old_ids), len(ids) - 1)
        same = next((i for i in range(limit) if old_ids[i] != ids[i]), limit)
        if same < PREFIX_MIN_TOKENS:
            return empty, 0
        past = {}
        for name, val in old_past.items():
            arr = val if isinstance(val, np.ndarray) else val.numpy()
            cut = [slice(None)] * arr.ndim
            cut[self._seq_axis[name]] = slice(0, same)
            past[name] = np.ascontiguousarray(arr[tuple(cut)])
        return past, same

    def _decode(self, ids: list[int], max_new: int) -> tuple[list[int], float, bool, int]:
        """입력을 나눠 읽어 KV 캐시를 채운 뒤(prefill) 한 토큰씩 생성한다. 반복 벌점 외에는 탐욕 선택(결과가 매번 같다).

        KV 캐시는 IOBinding 으로 런타임 값(OrtValue) 그대로 다음 단계에 넘긴다 — GPU 면 GPU 메모리에 둔 채, CPU 면 numpy 로
        바꾸는 복사 없이. 돌려주는 값: (생성 토큰, 입력 읽기 시간, 끝 토큰으로 끝났는지, 다시 쓴 접두 토큰 수)
        """
        import numpy as np

        session = self._session
        kv_device = "cuda" if self.device == "cuda" else "cpu"
        past, pos = self._reuse_prefix(ids)
        reused = pos

        def step(chunk: list[int]):
            nonlocal past, pos
            n = len(chunk)
            io = session.io_binding()
            io.bind_cpu_input("input_ids", np.array([chunk], dtype=np.int64))
            if "attention_mask" in self._extra_inputs:
                io.bind_cpu_input("attention_mask", np.ones((1, pos + n), dtype=np.int64))
            if "position_ids" in self._extra_inputs:
                io.bind_cpu_input("position_ids", np.arange(pos, pos + n, dtype=np.int64)[None])
            for name, val in past.items():  # 빈 캐시·다시 쓰는 접두 캐시는 numpy 배열로 준다(빈 GPU 텐서는 피한다)
                io.bind_cpu_input(name, val) if isinstance(val, np.ndarray) else io.bind_ortvalue_input(name, val)
            io.bind_output(self._outputs[0], "cpu")
            for name in self._outputs[1:]:
                io.bind_output(name, kv_device)
            session.run_with_iobinding(io)
            outs = io.get_outputs()
            past = {name.replace("present", "past_key_values", 1): val for name, val in zip(self._outputs[1:], outs[1:])}
            pos += n
            return outs[0].numpy()[0, -1].astype(np.float32, copy=True)

        chunk = max(16, min(512, LOGITS_BUDGET // (4 * max(self._vocab, 1))))
        t0 = time.perf_counter()
        logits = None
        for i in range(pos, len(ids), chunk):
            logits = step(ids[i:i + chunk])
        prefill_s = time.perf_counter() - t0
        self._prefix = (list(ids), past)  # 생성 전 상태를 남겨 다음 호출이 앞부분을 다시 쓴다

        out: list[int] = []
        penalty = self.profile.repetition_penalty
        deadline = time.monotonic() + self.timeout
        while len(out) < max_new:
            if penalty and penalty != 1.0 and out:
                idx = np.fromiter(set(out), dtype=np.int64)
                vals = logits[idx]
                logits[idx] = np.where(vals > 0, vals / penalty, vals * penalty)
            token = int(np.argmax(logits))
            if token in self._stop_ids:
                return out, prefill_s, True, reused
            out.append(token)
            if time.monotonic() > deadline:
                raise LLMError(f"생성 시간이 {self.timeout}초를 넘었습니다(이 PC 의 CPU 가 느리면 max_tokens 를 줄이세요).")
            logits = step([token])
        return out, prefill_s, False, reused
