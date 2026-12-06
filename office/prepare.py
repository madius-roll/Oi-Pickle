"""Fetch a byte-pinned Oi-Pickle document for the owner's local practice."""
import hashlib
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
COMMIT = "1e9656d36d27d4586cecca94d6b5fa43a80071a2"
DIGEST = "6abc64a245620f52b154d982d2c2682b00f83eb0c482667ec1fa5d53fbd6460f"
UPSTREAM = HERE / "runtime" / "upstream.html"
URL = f"https://raw.githubusercontent.com/madius-roll/Oi-Pickle/{COMMIT}/index.html"


def verify(data):
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("원본 SHA-256이 다릅니다. 기존 파일을 보관하고 새 실습 폴더에서 다시 준비하세요.")
    return data


def prepare():
    if UPSTREAM.exists():
        verify(UPSTREAM.read_bytes())
    else:
        checked_out = HERE.parent / "index.html"
        if checked_out.is_file():
            data = verify(checked_out.read_bytes().replace(b"\r\n", b"\n"))
        else:
            with urlopen(URL, timeout=60) as response:
                data = verify(response.read(3_000_000))
        UPSTREAM.parent.mkdir(parents=True, exist_ok=True)
        with UPSTREAM.open("xb") as output:
            output.write(data)
    print("원본 준비 완료", UPSTREAM)


if __name__ == "__main__":
    prepare()
