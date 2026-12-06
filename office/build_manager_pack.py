"""Cut a 12-pose green-screen sheet into the manager sprite pack used by the office.

Input : office/private/manager_sheet.png  (6 columns x 2 rows, flat #00FF00 background)
Output: office/private/manager_pack.json  (embedded into the page by office.py)

Sheet layout (same as assets/0N_*_sheet_12poses.png, checked against the pickle sheet):
  row 1: stand front, stand back, walk1 front, walk2 front, walk1 back, walk2 back
  row 2: sit_idle front, sit_idle back, sit_work front, sit_work back, sit_write front, sit_write back
"front" looks to the lower left, "back" to the upper left. The game wants four directions
SE, SW, NW, NE, so SE and NE are mirrored copies (same rule as walk-review/legs-rig/build_game_pack.py).
The private folder is ignored by Git: the manager art is a copyrighted character, keep it out of the public repo.
"""
import argparse
import base64
import io
import json
from pathlib import Path

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
# pose -> (row, front column, back column), 0-based
CELLS = {
    "stand": (0, 0, 1), "walk1": (0, 2, 4), "walk2": (0, 3, 5),
    "sit_idle": (1, 0, 1), "sit_work": (1, 2, 3), "sit_write": (1, 4, 5),
}
HEIGHT = 92          # every existing sprite is cropped to its body and scaled to 92 px tall
DIRECTIONS = [("front", True), ("front", False), ("back", False), ("back", True)]  # SE SW NW NE


def key_out_green(image):
    """Make the flat green background transparent and remove green fringe on the edges."""
    image = image.convert("RGBA")
    pixels = image.load()
    for y in range(image.height):
        for x in range(image.width):
            r, g, b, a = pixels[x, y]
            if g > 150 and g > r + 60 and g > b + 60:
                pixels[x, y] = (0, 0, 0, 0)
            elif g > max(r, b) + 12:  # despill: pull stray green toward the other channels
                pixels[x, y] = (r, max(r, b) + 12, b, a)
    return image


def encode(image):
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", lossless=True)
    return "data:image/webp;base64," + base64.b64encode(buffer.getvalue()).decode()


def cut(sheet, column, row):
    cell_w, cell_h = sheet.width // 6, sheet.height // 2
    cell = sheet.crop((column * cell_w, row * cell_h, (column + 1) * cell_w, (row + 1) * cell_h))
    cell = key_out_green(cell)
    box = cell.getchannel("A").point(lambda v: 255 if v > 40 else 0).getbbox()
    if not box:
        raise SystemExit(f"{row + 1}행 {column + 1}열 칸이 비어 있습니다. 시트 배치를 확인하세요.")
    if box[0] <= 1 or box[1] <= 1 or box[2] >= cell.width - 1 or box[3] >= cell.height - 1:
        print(f"경고: {row + 1}행 {column + 1}열 캐릭터가 칸 가장자리에 닿았습니다. 잘렸을 수 있어요.")
    body = cell.crop(box)
    width = max(1, round(body.width * HEIGHT / body.height))
    return body.resize((width, HEIGHT), Image.LANCZOS)


def build(sheet_path, out_path):
    sheet = Image.open(sheet_path).convert("RGB")
    pack = {}
    for pose, (row, front, back) in CELLS.items():
        views = {"front": cut(sheet, front, row), "back": cut(sheet, back, row)}
        pack[pose] = [encode(ImageOps.mirror(views[v]) if mirror else views[v]) for v, mirror in DIRECTIONS]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(pack, separators=(",", ":")), encoding="utf-8")
    print("관리자 아바타 팩 생성 완료:", out_path, f"({out_path.stat().st_size // 1024} KB)")
    print("서버를 다시 시작하면 화면에 반영됩니다.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sheet", type=Path, default=HERE / "private" / "manager_sheet.png")
    parser.add_argument("--out", type=Path, default=HERE / "private" / "manager_pack.json")
    args = parser.parse_args()
    if not args.sheet.is_file():
        raise SystemExit(f"시트 파일이 없습니다: {args.sheet}")
    build(args.sheet, args.out)
