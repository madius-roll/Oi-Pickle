"""Generate a private read-only Oi-Pickle dashboard after preparing the pinned source."""
from office import page
from prepare import HERE, UPSTREAM


if __name__ == "__main__":
    if not UPSTREAM.exists():
        raise SystemExit("먼저 py -3.13 prepare.py 를 실행하세요.")
    output = HERE / "runtime" / "pixel.html"
    data = page(read_only=True)
    output.write_bytes(data)
    print("읽기 전용 화면 생성 완료:", output)
