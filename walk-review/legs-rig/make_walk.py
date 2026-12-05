"""Gemini 캐릭터 걷기 8프레임 만들기 (선택지 1: 상체는 원본 그림, 다리는 리그).

사용법: python make_walk.py
입력: src/ref_front.png, src/ref_back.png (prep_ref.py 로 만든 3/4 서기 그림)
출력: out/front_0..7.png, out/back_0..7.png, out/sheet.png, out/preview_x6.png
"""
import math
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
SRC, OUT = HERE / 'src', HERE / 'out'
OUT.mkdir(exist_ok=True)

SS = 8                     # 슈퍼샘플 배율 (그린 뒤 줄여서 가장자리를 부드럽게)
W, H = 56, 92              # 모든 프레임 같은 크기, 발바닥 = 맨 아래 줄
GROUND = 91.0
D2R = math.pi / 180

SKIN, SKIN_OUT = (253, 214, 198, 255), (120, 88, 92, 255)
SOCK, SOCK_OUT = (236, 244, 253, 255), (110, 116, 150, 255)
SHOE, SHOE_HI, SHOE_OUT = (46, 60, 106, 255), (78, 98, 150, 255), (20, 24, 50, 255)

VIEWS = {
    # file, 치마 끝 줄(이 줄까지 상체), 원본에서 치마 중심 x, 진행 방향의 화면 투영
    'front': dict(file='ref_front.png', hem=65, cx=17.0, fx=-0.62, fy=0.30),
    'back':  dict(file='ref_back.png',  hem=67, cx=18.5, fx=-0.62, fy=-0.26),
}

FOOT = 3.6                 # 발목에서 신발 바닥까지 (px)
HIP_IN = 4                 # 다리는 치마 끝보다 이만큼 위(치마 속)에서 시작


THIGH_AMP = 34   # 보폭 (넓을수록 성큼성큼, 게임 STEPS_PER_TILE 과 같이 조정)


def solve(t, L1, L2):
    if t is None:   # 대기 자세: 두 다리 곧게, 살짝 벌림
        legs = []
        for th in (-3.0, 3.0):
            kx, ky = L1 * math.sin(th * D2R), -L1 * math.cos(th * D2R)
            ax, ay = kx + L2 * math.sin(th * D2R), ky - L2 * math.cos(th * D2R)
            legs.append(dict(kx=kx, ky=ky, ax=ax, ay=ay, pitch=0.0))
        return legs, max(-l['ay'] for l in legs)
    """walk-review.html 의 solve()와 같은 사이클. t=0: 가까운 다리 접지."""
    legs = []
    for off in (0.0, 0.5):
        ph = (t + off) % 1
        thigh = THIGH_AMP * math.cos(2 * math.pi * ph)
        if ph < 0.5:
            knee = 12 * math.sin(math.pi * min(ph / 0.3, 1))
        else:
            knee = 55 * math.sin(math.pi * (ph - 0.5) / 0.5) ** 1.2
        kx, ky = L1 * math.sin(thigh * D2R), -L1 * math.cos(thigh * D2R)
        sh = (thigh - knee) * D2R
        ax, ay = kx + L2 * math.sin(sh), ky - L2 * math.cos(sh)
        pitch = 0.0
        if 0.45 <= ph < 0.62:
            pitch = 35 * math.sin(math.pi * (ph - 0.45) / 0.17)
        if ph > 0.9 or ph < 0.04:
            pitch = -12
        legs.append(dict(kx=kx, ky=ky, ax=ax, ay=ay, pitch=pitch))
    hipH = max(-l['ay'] for l in legs)        # 엉덩이 ~ 가장 낮은 발목
    return legs, hipH


def line(d, a, b, w, fill, out, pas):
    """pas 0 = 윤곽선, 1 = 채우기. 한 다리의 모든 마디를 윤곽 먼저 그려서 무릎에 이음선이 안 생기게 한다."""
    S = lambda p: (p[0] * SS, p[1] * SS)
    width, col = ((w + 1.6, out), (w, fill))[pas]
    d.line([S(a), S(b)], fill=col, width=int(width * SS))
    r = width * SS / 2
    for p in (a, b):
        x, y = S(p)
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)


def draw_leg(d, hip, L, v, hipH, lat):
    fx, fy = v['fx'], v['fy']
    proj = lambda u, h: (hip[0] + lat + u * fx, GROUND - h + u * fy)
    knee = proj(L['kx'], hipH + L['ky'])
    ank = proj(L['ax'], hipH + L['ay'])
    top = (hip[0] + lat, hip[1])
    # 정강이 아래쪽 45%는 양말
    mid = (knee[0] + (ank[0] - knee[0]) * 0.55, knee[1] + (ank[1] - knee[1]) * 0.55)
    for pas in (0, 1):
        line(d, top, knee, 5.4, SKIN, SKIN_OUT, pas)
        line(d, knee, mid, 4.8, SKIN, SKIN_OUT, pas)
        line(d, mid, ank, 4.6, SOCK, SOCK_OUT, pas)
    # 신발: 진행 방향으로 길쭉한 타원
    ang = math.atan2(fy, fx)
    lift = math.sin(L['pitch'] * D2R) * 1.6
    cx = ank[0] + math.cos(ang) * 2.2
    cy = ank[1] + 1.6 + math.sin(ang) * 1.2 - lift
    rx, ry = 4.2, 2.3
    for (grow, col) in ((0.9, SHOE_OUT), (0.0, SHOE)):
        d.ellipse([(cx - rx - grow) * SS, (cy - ry - grow) * SS, (cx + rx + grow) * SS, (cy + ry + grow) * SS], fill=col)
    d.ellipse([(cx - 2.2) * SS, (cy - 1.6) * SS, (cx + 0.6) * SS, (cy - 0.4) * SS], fill=SHOE_HI)


def frame(view, t):
    v = VIEWS[view]
    src = Image.open(SRC / v['file']).convert('RGBA')
    hem = v['hem']
    hip_stand = hem - HIP_IN                 # 원본 그림에서 엉덩이 높이 (y)
    reach = GROUND - FOOT - hip_stand        # 선 자세에서 엉덩이 ~ 발목
    L1, L2 = reach * 0.52, reach * 0.48
    legs, hipH = solve(t, L1, L2)
    hip_y = GROUND - FOOT - hipH             # 다리가 굽으면 엉덩이가 내려간다
    dy = round(hip_y - hip_stand)            # 상체도 같이 (0~2px)
    ox = round(W / 2 - v['cx'])              # 다리 중심을 프레임 가운데로
    upper = src.crop((0, 0, src.width, hem))
    hip = (v['cx'] + ox, hip_y)
    big = Image.new('RGBA', (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    lat = {0: 3.0, 1: -3.0}
    for i in (1, 0):                         # 먼 다리 먼저, 가까운 다리 나중
        draw_leg(d, hip, legs[i], v, GROUND - hip_y, lat[i])
    legs_img = big.resize((W, H), Image.LANCZOS)
    px = legs_img.load()
    for y in range(H):
        for x in range(W):
            r, g, b, a = px[x, y]
            px[x, y] = (r, g, b, 0 if a < 70 else (255 if a > 170 else a))
    canvas = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    canvas.alpha_composite(legs_img)
    canvas.alpha_composite(upper, (ox, dy))
    return canvas


def main():
    frames = {view: [frame(view, i / 8) for i in range(8)] for view in VIEWS}
    sheet = Image.new('RGBA', (W * 8, H * 2), (0, 0, 0, 0))
    for view in VIEWS:
        frame(view, None).save(OUT / f'{view}_stand.png')
    for r, view in enumerate(VIEWS):
        for i, f in enumerate(frames[view]):
            f.save(OUT / f'{view}_{i}.png')
            sheet.alpha_composite(f, (i * W, r * H))
    sheet.save(OUT / 'sheet.png')
    k = 6
    prev = Image.new('RGBA', (W * 8 * k, H * 2 * k), (42, 40, 54, 255))
    prev.alpha_composite(sheet.resize((W * 8 * k, H * 2 * k), Image.NEAREST))
    prev.save(OUT / 'preview_x6.png')
    print('ok', sheet.size)


if __name__ == '__main__':
    main()
