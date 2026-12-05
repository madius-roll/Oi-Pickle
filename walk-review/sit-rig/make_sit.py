"""Gemini 캐릭터 앉은 그림 만들기 (걷기와 같은 방식: 상체는 Gemini 3/4 그림, 다리는 리그).

Gemini 웹에서 앉은 자세 그림 요청이 계속 거절되어(2026-12-05) 다리만 코드로 그린다.
사용법: python make_sit.py
입력: ../legs-rig/src/ref_front.png, ref_back.png
출력: out/front_sit.png, out/back_sit.png, out/preview_x6.png
"""
import math, sys
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / 'legs-rig'))
import make_walk as mw   # 색과 선 그리기, VIEWS 를 그대로 쓴다

OUT = HERE / 'out'
OUT.mkdir(exist_ok=True)
SS, W, H = mw.SS, mw.W, mw.H
GROUND = 91.0
LAP_Y = 68          # 예전 앉은 그림의 무릎(치마 끝) 줄. 게임의 의자 높이 보정값이 여기에 맞춰져 있다
THIGH = 14.0        # 허벅지 길이(진행 방향, px)
SPREAD = 2.6        # 두 다리 사이 반 간격(px)


def shoe(d, ank, ang):
    cx = ank[0] + math.cos(ang) * 2.2
    cy = ank[1] + 1.4 + math.sin(ang) * 1.0
    rx, ry = 4.0, 2.2
    for grow, col in ((0.9, mw.SHOE_OUT), (0.0, mw.SHOE)):
        d.ellipse([(cx - rx - grow) * SS, (cy - ry - grow) * SS, (cx + rx + grow) * SS, (cy + ry + grow) * SS], fill=col)
    d.ellipse([(cx - 2.0) * SS, (cy - 1.5) * SS, (cx + 0.6) * SS, (cy - 0.4) * SS], fill=mw.SHOE_HI)


def frame(view):
    v = mw.VIEWS[view]
    src = Image.open(mw.SRC / v['file']).convert('RGBA')
    hem = v['hem']
    dy = LAP_Y - hem                       # 상체를 내려 무릎 높이를 맞춘다
    ox = round(W / 2 - v['cx'])
    hip = (v['cx'] + ox, hem - mw.HIP_IN + dy)
    fx, fy = v['fx'], v['fy']
    n = math.hypot(fx, fy)
    ux, uy = fx / n, fy / n                # 화면에서 앞쪽(진행 방향) 단위 벡터
    big = Image.new('RGBA', (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    # 옆 방향(화면) = 앞쪽에 수직
    sx, sy = -uy, ux
    for side in (1, -1):                   # 먼 다리 먼저
        top = (hip[0] + sx * SPREAD * side, hip[1] + sy * SPREAD * side * 0.4)
        knee = (top[0] + ux * THIGH, top[1] + uy * THIGH * 0.9 + 3.0)
        ank = (knee[0] + 0.4, GROUND - mw.FOOT)
        mid = (knee[0] + (ank[0] - knee[0]) * 0.5, knee[1] + (ank[1] - knee[1]) * 0.5)
        for pas in (0, 1):
            mw.line(d, top, knee, 5.6, mw.SKIN, mw.SKIN_OUT, pas)
            mw.line(d, knee, mid, 4.8, mw.SKIN, mw.SKIN_OUT, pas)
            mw.line(d, mid, ank, 4.6, mw.SOCK, mw.SOCK_OUT, pas)
        shoe(d, ank, math.atan2(fy, fx))
    legs = big.resize((W, H), Image.LANCZOS)
    px = legs.load()
    for y in range(H):
        for x in range(W):
            r, g, b, a = px[x, y]
            px[x, y] = (r, g, b, 0 if a < 70 else (255 if a > 170 else a))
    canvas = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    upper = src.crop((0, 0, src.width, hem))
    if view == 'front':
        # 앞모습: 허벅지 뿌리는 치마가 덮고, 무릎부터 아래가 치마 앞으로 나온다
        canvas.alpha_composite(upper, (ox, dy))
        canvas.alpha_composite(legs)
        # 치마 앞자락을 다시 얹어 허벅지 윗부분을 가린다
        skirt = src.crop((0, hem - 9, src.width, hem))
        canvas.alpha_composite(skirt, (ox, dy + hem - 9))
    else:
        canvas.alpha_composite(legs)
        canvas.alpha_composite(upper, (ox, dy))
    return canvas


def main():
    fr = {v: frame(v) for v in ('front', 'back')}
    for v, im in fr.items():
        im.save(OUT / f'{v}_sit.png')
    k = 6
    prev = Image.new('RGBA', (W * 4 * k, H * k), (42, 40, 54, 255))
    row = Image.new('RGBA', (W * 4, H), (0, 0, 0, 0))
    row.alpha_composite(fr['front'], (0, 0))
    row.alpha_composite(fr['back'], (W, 0))
    row.alpha_composite(Image.open(mw.OUT / 'front_stand.png'), (W * 2, 0))
    row.alpha_composite(Image.open(mw.OUT / 'back_stand.png'), (W * 3, 0))
    prev.alpha_composite(row.resize((W * 4 * k, H * k), Image.NEAREST))
    prev.save(OUT / 'preview_x6.png')
    print('ok')


if __name__ == '__main__':
    main()
