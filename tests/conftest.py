"""테스트 환경: 임시 data 폴더(내장 DB)·임베딩 끔·데모 끔. 설정을 읽기 전에 환경변수를 정한다."""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="baton_test_")
os.environ["DATA_DIR"] = _TMP
os.environ["EMBED_ACTIVE"] = os.environ.get("TEST_EMBED_ACTIVE", "none")
os.environ["LOAD_DEMO"] = "false"
os.environ["APP_ACCESS_CODE"] = ""
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
