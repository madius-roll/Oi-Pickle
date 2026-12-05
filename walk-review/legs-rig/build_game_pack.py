"""out/ 의 프레임을 index.html 에 넣을 WALK8_PACK 한 줄(JS)로 만든다.
게임 방향 순서(앱 DIR): 0=남동(SE) 1=남서(SW) 2=북서(NW) 3=북동(NE)
 - front_* 는 왼쪽 아래(SW)를, back_* 는 왼쪽 위(NW)를 본다 → SE, NE 는 좌우 반전.
출력: out/walk8_pack.js
"""
import base64, io, json
from pathlib import Path
from PIL import Image, ImageOps

HERE = Path(__file__).parent
OUT = HERE / 'out'


def enc(im):
    buf = io.BytesIO()
    im.save(buf, 'WEBP', lossless=True)
    return 'data:image/webp;base64,' + base64.b64encode(buf.getvalue()).decode()


def load(name, mirror):
    im = Image.open(OUT / name).convert('RGBA')
    return enc(ImageOps.mirror(im) if mirror else im)


DIRS = [('front', True), ('front', False), ('back', False), ('back', True)]   # SE, SW, NW, NE
pack = {'gemini': {
    'walk': [[load(f'{v}_{i}.png', m) for i in range(8)] for v, m in DIRS],
    'stand': [load(f'{v}_stand.png', m) for v, m in DIRS],
}}
# 앉은 그림 (../sit-rig/make_sit.py). 대기·작업·필기 모두 같은 그림을 쓴다
SIT = HERE.parent / 'sit-rig' / 'out'
if (SIT / 'front_sit.png').exists():
    pack['gemini']['sit'] = [enc(ImageOps.mirror(im) if m else im)
                             for v, m in DIRS for im in [Image.open(SIT / f'{v}_sit.png').convert('RGBA')]]
line = '    const WALK8_PACK = ' + json.dumps(pack, separators=(',', ':')) + ';\n'
(OUT / 'walk8_pack.js').write_text(line, encoding='utf-8')
print('bytes', len(line))
