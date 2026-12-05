"""Gemini 기준 서기 그림(앞 3/4 + 뒤 3/4)을 초록 배경 제거 후 게임 크기(높이 92)로 줄인다.
출력: src/ref_front.png, src/ref_back.png
"""
from pathlib import Path
from PIL import Image

HERE = Path(__file__).parent
im = Image.open(HERE / 'src' / 'gemini_ref_stand_34.png').convert('RGBA')
w, h = im.size
px = im.load()
# 크로마키: 초록이 강하면 투명, 가장자리는 초록 번짐 제거
for y in range(h):
    for x in range(w):
        r, g, b, a = px[x, y]
        m = max(r, b)
        if g > 150 and g - m > 70:
            px[x, y] = (0, 0, 0, 0)
        elif g > m:
            k = min(1.0, (g - m) / 70)
            px[x, y] = (r, m, b, int(255 * (1 - k * 0.85)))

TARGET_H = 92
for name, x0, x1 in (('front', 0, w // 2), ('back', w // 2, w - 260)):   # 오른쪽 아래 워터마크 제외
    part = im.crop((x0, 0, x1, h))
    bb = part.getbbox()
    part = part.crop(bb)
    s = TARGET_H / part.height
    small = part.convert('RGBa').resize((max(1, round(part.width * s)), TARGET_H), Image.LANCZOS).convert('RGBA')
    small.save(HERE / 'src' / f'ref_{name}.png')
    print(name, bb, small.size)
