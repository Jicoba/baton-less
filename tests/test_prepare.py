"""처음 실행 때 모델 미리 받기 · 지금 실행 상태 · 받다 끊긴 파일 이어 받기."""
import httpx

from app import hf, prepare
from app.settings import get_settings


def _item(key="a", mb=100, required=True, fetch=None, state="todo", note=""):
    return prepare.Item(key, f"모델 {key}", mb, required, fetch or (lambda p: p(1.0, "끝")), state=state, note=note)


def test_run_items_downloads_in_order_and_reports(monkeypatch):
    monkeypatch.setattr(prepare, "_disk_free_gb", lambda: 100.0)
    monkeypatch.setattr(prepare, "folder_ready", lambda: True)
    order, said = [], []
    items = [_item("a", fetch=lambda p: (order.append("a"), p(0.5, ""), p(1.0, ""))), _item("b", required=False, fetch=lambda p: order.append("b"))]
    prepare.run_items(items, said.append)
    assert order == ["a", "b"] and all(i.state == "done" for i in items)
    assert any("50%" in s for s in said), said
    assert any("준비 끝" in s for s in said), said


def test_one_failure_does_not_stop_the_rest_and_no_ready_message(monkeypatch):
    """필수 모델을 못 받으면 '폴더만으로 켜진다'고 말하지 않는다. 그래도 나머지는 받는다."""
    monkeypatch.setattr(prepare, "_disk_free_gb", lambda: 100.0)
    monkeypatch.setattr(prepare, "folder_ready", lambda: True)

    def boom(_):
        raise hf.DownloadError("막힘")
    said = []
    items = [_item("a", fetch=boom), _item("b", required=False)]
    prepare.run_items(items, said.append)
    assert items[0].state == "fail" and items[1].state == "done"
    assert not any("준비 끝" in s for s in said)


def test_skips_when_disk_is_short(monkeypatch):
    monkeypatch.setattr(prepare, "_disk_free_gb", lambda: prepare.RESERVE_GB + 0.5)
    called = []
    item = _item("큰모델", mb=2000, required=False, fetch=lambda p: called.append(1))
    prepare.run_items([item], lambda s: None)
    assert item.state == "skip" and not called and "디스크" in item.note


def test_llm_too_big_for_this_pc_is_skipped(monkeypatch):
    """메모리가 모자란 PC 에는 큰 모델을 받지 않는다."""
    monkeypatch.setattr(prepare, "memory", lambda: {"pc_class": 8})
    exaone = prepare._llm_item("exaone3.5-2.4b")
    assert exaone is None or exaone.state == "skip"  # 이미 받아 둔 PC 면 None
    gemma = prepare._llm_item("gemma3-1b")
    assert gemma is None or gemma.state == "todo"


def test_no_download_when_offline_or_turned_off(monkeypatch):
    called = []
    monkeypatch.setattr(prepare, "plan", lambda: called.append(1) or [])
    monkeypatch.setattr(get_settings().app, "offline", True)
    prepare.start()
    monkeypatch.setattr(get_settings().app, "offline", False)
    monkeypatch.setattr(get_settings().app, "prepare_models", False)
    prepare.start()
    assert not called


def test_prepare_list_names_real_local_models():
    s = get_settings().llm
    assert s.prepare
    for key in s.prepare:
        assert s.profiles[key].provider == "local"


def test_run_status_says_why(monkeypatch):
    """창과 화면에 지금 상태를 까닭과 함께 보인다."""
    monkeypatch.setenv("BATON_NET", "blocked")
    assert "오프라인으로 실행" in prepare._internet(True)["text"]
    monkeypatch.setenv("BATON_NET", "forced")
    assert "run.bat offline" in prepare._internet(True)["text"]
    monkeypatch.setenv("BATON_NET", "partial")
    assert "일부만" in prepare._internet(False)["text"]
    monkeypatch.setenv("BATON_NET", "ok")
    assert "연결됨" in prepare._internet(False)["text"]
    keys = {r["key"] for r in prepare.run_status()}
    assert {"internet", "device", "ai"} <= keys


def test_folder_row_only_when_prepared(monkeypatch):
    monkeypatch.setattr(prepare, "folder_ready", lambda: False)
    assert prepare._folder(False) is None
    monkeypatch.setattr(prepare, "folder_ready", lambda: True)
    monkeypatch.setattr(prepare, "_embed_item", lambda: None)
    monkeypatch.setattr(prepare, "_ocr_item", lambda: None)
    assert "폴더째" in prepare._folder(False)["text"]
    monkeypatch.setattr(prepare, "_ocr_item", lambda: _item("ocr"))
    assert "인터넷이 되는 PC" in prepare._folder(True)["text"]


def test_status_api_has_prepare(client):
    st = client.get("/api/status").json()["prepare"]
    assert set(st) == {"running", "label", "progress", "waiting"}


def test_download_resumes_part_file(monkeypatch, tmp_path):
    """받다 끊긴 .part 는 이어 받는다."""
    body = b"0123456789"

    def handler(request: httpx.Request) -> httpx.Response:
        start = int(request.headers["range"].removeprefix("bytes=").rstrip("-")) if "range" in request.headers else 0
        extra = {"content-range": f"bytes {start}-{len(body) - 1}/{len(body)}"} if start else {}
        return httpx.Response(206 if start else 200, stream=httpx.ByteStream(body[start:]), headers={"content-length": str(len(body) - start)} | extra)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: client.stream(method, url, headers=kw.get("headers")))
    monkeypatch.setattr(hf, "_verify", lambda: True)
    path = tmp_path / "model.onnx"
    part = tmp_path / "model.onnx.c.part"
    part.write_bytes(body[:4])
    (tmp_path / "model.onnx.old.part").write_bytes(b"other revision")  # 다른 판의 조각과 섞이지 않는다
    seen = []
    hf.download("r", "c", {"model.onnx": path}, lambda f, m: seen.append(f))
    assert path.read_bytes() == body and not part.exists()
    assert seen and seen[0] > 0.4  # 4바이트부터 시작


def _fake_server(monkeypatch, handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: client.stream(method, url, headers=kw.get("headers")))
    monkeypatch.setattr(hf, "_verify", lambda: True)


def test_download_asks_for_uncompressed_bytes(monkeypatch, tmp_path):
    """압축해서 받으면 이어 받을 위치가 어긋난다."""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["encoding"] = request.headers.get("accept-encoding")
        return httpx.Response(200, stream=httpx.ByteStream(b"abc"))
    _fake_server(monkeypatch, handler)
    hf.download("r", "c", {"f": tmp_path / "f"})
    assert seen["encoding"] == "identity"


def test_complete_part_is_kept_on_416(monkeypatch, tmp_path):
    """다 받고 이름만 못 바꾼 파일을 지우고 처음부터 받지 않는다."""
    _fake_server(monkeypatch, lambda r: httpx.Response(416, headers={"content-range": "bytes */3"}))
    (tmp_path / "f.c.part").write_bytes(b"abc")
    hf.download("r", "c", {"f": tmp_path / "f"})
    assert (tmp_path / "f").read_bytes() == b"abc"


def test_wrong_offset_is_not_appended(monkeypatch, tmp_path):
    """서버가 다른 위치를 주면 이어 붙이지 않는다."""
    import pytest

    _fake_server(monkeypatch, lambda r: httpx.Response(206, headers={"content-range": "bytes 0-2/3"}, stream=httpx.ByteStream(b"abc")))
    (tmp_path / "f.c.part").write_bytes(b"xy")
    with pytest.raises(hf.DownloadError):
        hf.download("r", "c", {"f": tmp_path / "f"})
    assert not (tmp_path / "f").exists() and not (tmp_path / "f.c.part").exists()


def test_same_file_is_fetched_once_at_a_time(monkeypatch, tmp_path):
    """뒤에서 받는 중에 다른 곳이 같은 파일을 찾아도 한 번만 받는다."""
    import threading
    import time

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        time.sleep(0.2)
        return httpx.Response(200, stream=httpx.ByteStream(b"abc"))
    _fake_server(monkeypatch, handler)
    runs = [threading.Thread(target=hf.download, args=("r", "c", {"f": tmp_path / "f"})) for _ in range(2)]
    for t in runs:
        t.start()
    for t in runs:
        t.join()
    assert len(calls) == 1 and (tmp_path / "f").read_bytes() == b"abc"


def test_progress_counts_bytes_not_files(monkeypatch, tmp_path):
    """큰 파일 하나가 대부분인 모델에서 파일 수로 세면 진행률이 멈춘 듯 보인다."""
    data = {"small": b"a", "big": b"b" * 99}

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=httpx.ByteStream(data[request.url.path.rsplit("/", 1)[1]]),
                              headers={"content-length": str(len(data[request.url.path.rsplit("/", 1)[1]]))})
    _fake_server(monkeypatch, handler)
    monkeypatch.setattr(httpx, "head", lambda url, **kw: httpx.Response(200, headers={"content-length": str(len(data[url.rsplit("/", 1)[1]]))}))
    seen = []
    hf.download("r", "c", {"small": tmp_path / "small", "big": tmp_path / "big"}, lambda f, m: seen.append(round(f, 2)))
    assert seen[0] == 0.01 and seen[-1] == 1.0  # 작은 파일을 다 받아도 1%


def test_progress_falls_back_when_size_unknown(monkeypatch, tmp_path):
    def boom(url, **kw):
        raise httpx.ConnectError("막힘")
    _fake_server(monkeypatch, lambda r: httpx.Response(200, stream=httpx.ByteStream(b"x"), headers={"content-length": "1"}))
    monkeypatch.setattr(httpx, "head", boom)
    seen = []
    hf.download("r", "c", {"a": tmp_path / "a", "b": tmp_path / "b"}, lambda f, m: seen.append(f))
    assert seen == [0.5, 1.0]
