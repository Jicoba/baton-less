"""제공 키 만들기(운영자용): 이 PC 의 .env 에 있는 상용 API 키를 암호화해 app/provided_keys.json 에 두고, 여는 코드를 만든다.

    uv run python scripts/seal_keys.py                       # 마지막 날 2026-12-05, 코드는 화면에 한 번 보임
    uv run python scripts/seal_keys.py --until 2026-12-31 --code-file "<저장소 밖 경로>"

- 다시 만들면 저장소 맨 위 제공키_코드.txt 의 코드와 마지막 날도 새 값으로 고친다.
- 다시 만들면 새 코드가 생기고 예전 코드는 열지 못한다. 키를 바꿨으면 다시 만든다.
- 키 사용을 끝내려면 API 콘솔에서 그 키를 지운다(파일의 마지막 날은 앱이 지키는 기한일 뿐이다).
"""
from __future__ import annotations

import argparse
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import keybox  # noqa: E402
from app.settings import ROOT_DIR, load_dotenv  # noqa: E402

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 헷갈리는 0·O·1·I 를 뺐다(32자 → 한 글자 5비트, 20자 = 100비트)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--until", default="2026-12-05", help="쓸 수 있는 마지막 날(한국 시각, YYYY-MM-DD)")
    ap.add_argument("--code-file", default="", help="코드를 화면 대신 이 파일에 쓴다(저장소 밖 · 로컬 전용 폴더)")
    ap.add_argument("--no-credit", default="", help="크레딧이 떨어진 키 이름(쉼표로, 예: ANTHROPIC_API_KEY,GEMINI_API_KEY) — 화면에 '크레딧 없음'으로 보이고 부르지 않는다")
    a = ap.parse_args()
    import os

    os.environ.pop(keybox.CODE_ENV, None)
    for name in keybox.NAMES:
        os.environ.pop(name, None)  # 제공 키가 아니라 .env 에 적힌 값만 쓴다
    load_dotenv(ROOT_DIR / ".env")
    keys = {n: os.environ[n] for n in keybox.NAMES if os.environ.get(n)}
    if not keys:
        sys.exit(".env 에 ANTHROPIC_API_KEY · OPENAI_API_KEY · GEMINI_API_KEY 가 없습니다.")
    raw = "".join(secrets.choice(ALPHABET) for _ in range(20))
    code = "-".join(raw[i:i + 5] for i in range(0, 20, 5))
    blob = keybox.seal(keys, code, a.until)
    assert keybox.open_blob(blob, code) == keys  # 만든 것을 바로 열어 본다
    dry = [n.strip() for n in a.no_credit.split(",") if n.strip() in keys]
    if dry:
        blob["no_credit"] = dry  # 암호 밖의 안내용 표시(충전하면 파일에서 지운다)
    import json

    keybox.FILE.write_text(json.dumps(blob, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"  {keybox.FILE.relative_to(ROOT_DIR)} 를 만들었습니다 — {', '.join(sorted(keys))} · {a.until} 까지")
    if a.code_file:
        Path(a.code_file).write_text(code + "\n", encoding="utf-8")
        print(f"  코드는 {a.code_file} 에 썼습니다(저장소에 올리지 마세요).")
    else:
        print(f"\n  코드: {code}\n\n  이 코드는 다시 보이지 않습니다. 받는 사람에게 따로 알리세요(저장소에 적지 않음).")


if __name__ == "__main__":
    main()
