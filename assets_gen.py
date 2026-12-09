# -*- coding: utf-8 -*-
"""
草地宠物逐帧动画素材生成器 —— 纯 Pillow 程序化绘制，不依赖任何外部图片。

运行： python assets_gen.py
产物：
    assets/skins/<key>/<动作>_<帧号>.png   程序化皮肤 × 10 动作 × 8 帧 (240x240 RGBA)
    assets/skins/<key>/icon.png            每套皮肤的预览图
    assets/skins/<key>/sheet.png           每套皮肤的切片贴图总览（10 行 × 8 帧）
    assets/<动作>_<帧号>.png               经典奶牛 cow 的兼容副本
    assets/cow.ico / preview.png / sheet.png   原有产物（cow 皮肤）
"""
from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw, ImageFont

from actions import ACTIONS, FRAMES
from skins import SKIN_KEYS, SKIN_MAP
import import_skin

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")

SIZE = 240          # 最终画布边长
S = 3               # 超采样倍数（抗锯齿）

# v2.4.3：外部导入的切片贴图皮肤由 import_skin.py 生成，
# 绝不能被下面的程序化渲染覆盖（否则 3D 奶牛会变回矢量画风）。
IMPORTED_SKINS = {import_skin.SKIN_KEY}
PROCEDURAL_KEYS = [k for k in SKIN_KEYS if k not in IMPORTED_SKINS]

# ---------- 兼容旧引用的默认（经典奶牛）颜色常量 ----------
# 绘制一律从模块级 PAL 读取，这些常量仅为保留历史接口而存在。
INK = (62, 55, 70, 255)
WHITE = (255, 253, 249, 255)
SHADE = (232, 230, 238, 255)
SPOT = (66, 60, 76, 255)
PINK = (255, 181, 193, 255)
PINK_DARK = (226, 122, 148, 255)
HORN = (250, 209, 126, 255)
GRASS_D = (70, 146, 82, 255)
GRASS_M = (126, 199, 106, 255)
GRASS_L = (174, 224, 136, 255)
HOOF = (78, 70, 88, 255)
RED = (186, 82, 96, 255)


# ---------- 颜色小工具 ----------
def _c(hexstr, a=255):
    """'#RRGGBB' -> (R, G, B, a)。"""
    h = hexstr.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


def _lighten(c, t, alpha=None):
    """向白色混合 t(0..1)，可指定 alpha。"""
    r, g, b = c[0], c[1], c[2]
    a = c[3] if len(c) > 3 else 255
    return (int(r + (255 - r) * t), int(g + (255 - g) * t),
            int(b + (255 - b) * t), a if alpha is None else alpha)


def _darken(c, t, alpha=None):
    """整体压暗 t(0..1)。"""
    r, g, b = c[0], c[1], c[2]
    a = c[3] if len(c) > 3 else 255
    return (int(r * (1 - t)), int(g * (1 - t)), int(b * (1 - t)),
            a if alpha is None else alpha)


def _with_alpha(c, a):
    return c[0], c[1], c[2], a


# ---------- 程序化皮肤配色 + 形态参数 ----------
_INK = (62, 55, 70, 255)          # 所有皮肤统一深色描边，保持画风一致
_BLUSH = (255, 168, 182, 255)     # 腮红位置与色调各皮肤保持一致
_GRASS = dict(                    # 草地底座所有皮肤共用
    grass_d=GRASS_D, grass_m=GRASS_M, grass_l=GRASS_L,
)

SKIN_PALETTES = {
    # 经典奶牛：黑白花斑、小牛角、圆耳、穗状尾
    "cow": dict(
        ink=_INK, body=WHITE, shade=SHADE, spot=SPOT,
        inner_ear=PINK, blush=_BLUSH, horn=HORN, hoof=HOOF,
        nose=PINK, nose_dark=PINK_DARK, mouth_open=RED,
        belly=(241, 239, 245, 255), body_shadow=(224, 221, 230, 255),
        ears="round", horns=True, spots=True, eye_patch=False,
        stripes=False, tail="tuft",
        **_GRASS,
    ),
    # 橘猫团子：橘白、尖耳、条纹、长尾
    "cat": dict(
        ink=_INK, body=_c("#F6B26B"), shade=_c("#DE9A55"), spot=_c("#C97B3C"),
        inner_ear=_c("#F6B6C2"), blush=_BLUSH, horn=None, hoof=_c("#8A6244"),
        nose=_c("#FFE3D2"), nose_dark=_c("#C87E86"), mouth_open=_c("#BA5260"),
        belly=_c("#FFF3E0"),
        ears="pointy", horns=False, spots=False, eye_patch=False,
        stripes=True, tail="long",
        **_GRASS,
    ),
    # 熊猫团子：白 + 深灰黑、圆耳、黑眼圈、黑色四肢、无尾
    "panda": dict(
        ink=_INK, body=_c("#FDFBF7"), shade=_c("#3F3A44"), spot=_c("#3F3A44"),
        inner_ear=_c("#5A5562"), blush=_BLUSH, horn=None, hoof=_c("#3F3A44"),
        nose=_c("#F4EEF0"), nose_dark=_c("#3F3A44"), mouth_open=_c("#8A3E4C"),
        belly=_c("#FFFFFF"), leg=_c("#3F3A44"), ear_fill=_c("#3F3A44"),
        ears="round", horns=False, spots=False, eye_patch=True,
        stripes=False, tail="none",
        **_GRASS,
    ),
    # 垂耳兔：奶油白 + 粉、长垂耳、团子卷尾
    "bunny": dict(
        ink=_INK, body=_c("#FFF7F2"), shade=_c("#F0E2DC"), spot=_c("#F4B8C8"),
        inner_ear=_c("#F4B8C8"), blush=_BLUSH, horn=None, hoof=_c("#E2B6C4"),
        nose=_c("#FFE6EE"), nose_dark=_c("#D98AA6"), mouth_open=_c("#C86A82"),
        belly=_c("#FFFFFF"),
        ears="long", horns=False, spots=False, eye_patch=False,
        stripes=False, tail="curl",
        **_GRASS,
    ),
    # 柴犬豆豆：焦糖棕 + 奶白肚皮、尖耳、卷尾
    "shiba": dict(
        ink=_INK, body=_c("#D99A5B"), shade=_c("#C1843F"), spot=_c("#B4712F"),
        inner_ear=_c("#F2BBA0"), blush=_BLUSH, horn=None, hoof=_c("#8A5A34"),
        nose=_c("#FFF0E2"), nose_dark=_c("#B87A62"), mouth_open=_c("#B04A58"),
        belly=_c("#FFF2E0"),
        ears="pointy", horns=False, spots=False, eye_patch=False,
        stripes=True, tail="curl",
        **_GRASS,
    ),
    # 小恐龙：薄荷绿 + 浅黄肚皮、小圆耳、背刺、长尾
    "dino": dict(
        ink=_INK, body=_c("#8FD3B6"), shade=_c("#6FB89A"), spot=_c("#5FA98C"),
        inner_ear=_c("#C6EBD9"), blush=_BLUSH, horn=None, hoof=_c("#5C9E86"),
        nose=_c("#EAF2D0"), nose_dark=_c("#8AA47C"), mouth_open=_c("#B0566A"),
        belly=_c("#F3F0C8"), spikes=True, small_ears=True,
        ears="round", horns=False, spots=False, eye_patch=False,
        stripes=False, tail="long",
        **_GRASS,
    ),
}

# 当前生效的调色板（由 set_skin 切换）
PAL = {}


def set_skin(key):
    """在生成每套皮肤前切换 PAL；补齐基于 body 的派生色。"""
    global PAL
    pal = dict(SKIN_PALETTES[key])
    body = pal["body"]
    # 可选字段的默认值
    pal.setdefault("belly", _lighten(body, 0.12))
    pal.setdefault("body_shadow", _darken(body, 0.10))
    pal.setdefault("leg", body)
    pal.setdefault("ear_fill", body)
    pal.setdefault("spikes", False)
    pal.setdefault("small_ears", False)
    # 派生色（避免换肤后出现不协调的灰白硬编码块）
    pal["highlight"] = _lighten(body, 0.55, 175)
    pal["blush_soft"] = _with_alpha(pal["blush"], 130)
    pal["tongue"] = _lighten(pal["mouth_open"], 0.42)
    pal["eye_dark"] = pal["ink"]
    PAL = pal
    return PAL


set_skin("cow")   # 模块加载后默认画经典奶牛


# ---------- 基础绘图辅助 ----------
def sc(v):
    return int(round(v * S))


def B(x1, y1, x2, y2):
    return (sc(x1), sc(y1), sc(x2), sc(y2))


def P(x, y):
    return (sc(x), sc(y))


def W(v):
    return max(1, sc(v))


def layer():
    return Image.new("RGBA", (SIZE * S, SIZE * S), (0, 0, 0, 0))


def load_font(size, bold=True):
    names = (
        ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc",
         "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/arialbd.ttf"]
        if bold else
        ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
         "C:/Windows/Fonts/arial.ttf"]
    )
    for fp in names:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, sc(size))
            except Exception:
                pass
    return ImageFont.load_default()


def heart(d, cx, cy, r, color, alpha=255):
    """画一个心形。"""
    c = color[:3] + (alpha,)
    d.ellipse(B(cx - r, cy - r * 0.72, cx, cy + r * 0.28), fill=c)
    d.ellipse(B(cx, cy - r * 0.72, cx + r, cy + r * 0.28), fill=c)
    d.polygon([P(cx - r * 0.97, cy + r * 0.02), P(cx + r * 0.97, cy + r * 0.02),
               P(cx, cy + r * 1.15)], fill=c)


def star(d, cx, cy, r, color=(255, 226, 120, 255)):
    """四角闪光星。"""
    d.polygon([P(cx, cy - r), P(cx + r * 0.26, cy - r * 0.26),
               P(cx + r, cy), P(cx + r * 0.26, cy + r * 0.26),
               P(cx, cy + r), P(cx - r * 0.26, cy + r * 0.26),
               P(cx - r, cy), P(cx - r * 0.26, cy - r * 0.26)], fill=color)


def note(d, cx, cy, r, color=(120, 108, 210, 255)):
    """八分音符。"""
    d.ellipse(B(cx - r, cy - r * 0.5, cx + r * 0.45, cy + r * 0.5), fill=color)
    d.rounded_rectangle(B(cx + r * 0.25, cy - r * 2.4, cx + r * 0.55, cy + r * 0.1),
                        radius=sc(r * 0.14), fill=color)
    d.polygon([P(cx + r * 0.5, cy - r * 2.4), P(cx + r * 1.5, cy - r * 1.7),
               P(cx + r * 0.5, cy - r * 1.2)], fill=color)


def grass_tuft(d, cx, base_y, h, color=None):
    """一簇草叶。"""
    if color is None:
        color = PAL["grass_m"]
    for k, (dx, tilt, hh) in enumerate(((-5, -0.55, 0.72), (0, 0, 1.0), (5, 0.55, 0.8))):
        d.line([P(cx + dx * 0.35, base_y),
                P(cx + dx * 0.35 + tilt * h * 0.42, base_y - h * hh)],
               fill=color, width=W(2.4))


def _stroke(d, pts, width, inner_col, outline_col=None):
    """带深色描边的折线（用于尾巴）。"""
    oc = outline_col or PAL["ink"]
    xy = [P(*q) for q in pts]
    d.line(xy, fill=oc, width=W(width + 2), joint="curve")
    d.line(xy, fill=inner_col, width=W(width), joint="curve")


def _spike(d, x, base_y, h, half):
    """一枚小三角背刺。"""
    d.polygon([P(x, base_y - h), P(x - half, base_y), P(x + half, base_y)],
              fill=PAL["spot"])
    d.line([P(x, base_y - h), P(x - half, base_y)], fill=PAL["ink"], width=W(1.5))
    d.line([P(x, base_y - h), P(x + half, base_y)], fill=PAL["ink"], width=W(1.5))


def _floppy_ear(img, cx, cy, angle, w, h):
    """在独立小图层画长耳，旋转后贴回，避免整画布旋转。"""
    ear = Image.new("RGBA", (sc(w), sc(h)), (0, 0, 0, 0))
    ed = ImageDraw.Draw(ear, "RGBA")
    ed.ellipse(B(1, 1, w - 1, h - 1), fill=PAL["ear_fill"],
               outline=PAL["ink"], width=W(2.6))
    ed.ellipse(B(7, 7, w - 7, h - 7), fill=PAL["inner_ear"])
    ear = ear.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    img.alpha_composite(ear, (sc(cx) - ear.width // 2, sc(cy) - ear.height // 2))


# ---------- 各部件 ----------
def draw_grass(img, p):
    """草地底座 + 地面阴影（所有皮肤共用，始终固定，不随宠物运动）。"""
    d = ImageDraw.Draw(img, "RGBA")
    k = p.get("shadow", 1.0)
    sw = 74 * k
    d.ellipse(B(120 - sw, 208 - 8 * k, 120 + sw, 208 + 8 * k),
              fill=(38, 62, 44, int(46 * k)))
    d.ellipse(B(34, 194, 206, 222), fill=PAL["grass_d"],
              outline=(54, 118, 66, 255), width=W(2))
    d.ellipse(B(34, 188, 206, 215), fill=PAL["grass_m"],
              outline=(60, 132, 70, 255), width=W(2.2))
    d.ellipse(B(52, 191, 186, 205), fill=(146, 211, 116, 255))
    for cx, h in ((48, 15), (62, 11), (180, 14), (194, 10), (168, 9)):
        grass_tuft(d, cx, 200, h)
    # 小花
    for cx, cy, col in ((58, 194, (255, 244, 176, 255)), (178, 196, (255, 250, 250, 255))):
        for ang in (0, 72, 144, 216, 288):
            a = math.radians(ang)
            d.ellipse(B(cx + math.cos(a) * 4 - 2.4, cy + math.sin(a) * 4 - 2.4,
                        cx + math.cos(a) * 4 + 2.4, cy + math.sin(a) * 4 + 2.4), fill=col)
        d.ellipse(B(cx - 2, cy - 2, cx + 2, cy + 2), fill=(250, 192, 82, 255))


def draw_leg(d, x, y_top, off, phase, front=False, raise_leg=False):
    """单条腿，phase 控制前后摆动。"""
    swing = math.sin(phase + off)
    lift = max(0.0, math.cos(phase + off))
    dx = swing * (7 if front else 6)
    dy = -lift * (5 if front else 3)
    if raise_leg:
        dx, dy = 7, -16
    col = PAL["leg"] if front else PAL["shade"]
    ink = PAL["ink"]
    x0 = x + dx
    top = y_top + dy * 0.35
    bottom = 204 + dy
    if raise_leg:
        # 抬起的前蹄：斜着的短腿
        d.polygon([P(x0 - 9, top + 4), P(x0 + 9, top + 2),
                   P(x0 + 18, top + 20), P(x0 + 3, top + 25)],
                  fill=col, outline=ink, width=W(1.8))
        d.ellipse(B(x0 + 6, top + 17, x0 + 23, top + 30),
                  fill=PAL["hoof"], outline=ink, width=W(1.6))
        return
    d.rounded_rectangle(B(x0 - 10, top, x0 + 10, bottom), radius=sc(7),
                        fill=col, outline=ink, width=W(2.2))
    d.rounded_rectangle(B(x0 - 11, bottom - 12, x0 + 11, bottom + 2), radius=sc(5),
                        fill=PAL["hoof"], outline=ink, width=W(1.8))


def _draw_tail(d, p):
    """按 PAL['tail'] 画不同尾巴：tuft / curl / long / none。"""
    dy = p["body_dy"]
    wag = p["tail"]
    body = PAL["body"]
    x0, y0 = 176, 140 + dy
    kind = PAL["tail"]
    if kind == "none":
        # 熊猫：小圆尾突
        d.ellipse(B(172, 134 + dy, 186, 150 + dy),
                  fill=PAL["spot"], outline=PAL["ink"], width=W(1.8))
        return
    if kind == "curl":
        # 卷尾 / 团子尾：向右上方卷一圈
        pts = [(x0, y0), (196, 138 + dy + wag * 0.15),
               (210, 126 + wag * 0.25), (208, 110 + wag * 0.3),
               (196, 106 + wag * 0.3)]
        _stroke(d, pts, 6, body)
        d.ellipse(B(190, 100 + wag * 0.3, 204, 114 + wag * 0.3),
                  fill=body, outline=PAL["ink"], width=W(1.8))
        return
    if kind == "long":
        # 长尾：猫加环纹，恐龙加尾刺
        pts = [(x0, y0), (194, 138 + dy + wag * 0.15),
               (210, 128 + wag * 0.35), (218, 112 + wag * 0.55),
               (214, 98 + wag * 0.6)]
        _stroke(d, pts, 7, body)
        if PAL["spikes"]:
            for k in range(2):
                _spike(d, 206 - k * 10, 122 + wag * 0.3 - k * 8, 10, 5)
        else:
            for k in range(2):
                d.line([P(200 - k * 8, 132 + wag * 0.2),
                        P(206 - k * 8, 126 + wag * 0.25)],
                       fill=PAL["spot"], width=W(3.4))
        tipx, tipy = 214, 98 + wag * 0.6
        d.ellipse(B(tipx - 6, tipy - 6, tipx + 6, tipy + 6),
                  fill=body, outline=PAL["ink"], width=W(1.6))
        return
    # tuft：经典奶牛的穗状尾
    tip_x, tip_y = 202 + wag * 0.28, 132 + wag * 0.72
    pts = [(x0, y0), (192, 140 + dy + wag * 0.2),
           (tip_x - 4, tip_y - 8), (tip_x, tip_y)]
    _stroke(d, pts, 2.2, body)
    d.ellipse(B(tip_x - 8, tip_y - 6, tip_x + 8, tip_y + 10),
              fill=PAL["spot"], outline=PAL["ink"], width=W(1.8))


def draw_cow(img, p):
    """身体、腿、尾巴、花纹（不含头）。"""
    d = ImageDraw.Draw(img, "RGBA")
    dy = p["body_dy"]
    ph = p["leg_phase"]
    ink = PAL["ink"]
    body = PAL["body"]

    # 尾巴
    _draw_tail(d, p)

    # 后腿
    draw_leg(d, 80, 164 + dy, math.pi, ph, front=False)
    draw_leg(d, 160, 164 + dy, 0, ph, front=False)

    # 身体
    d.ellipse(B(56, 104 + dy, 184, 190 + dy), fill=body, outline=ink, width=W(3.2))
    d.ellipse(B(72, 142 + dy, 168, 183 + dy), fill=PAL["belly"])

    # 花纹：斑点 / 熊猫肩斑 / 条纹 / 恐龙肩刺
    if PAL["spots"]:
        d.ellipse(B(60, 112 + dy, 92, 142 + dy), fill=PAL["spot"])
        d.ellipse(B(78, 108 + dy, 100, 126 + dy), fill=PAL["spot"])
        d.ellipse(B(150, 110 + dy, 178, 136 + dy), fill=PAL["spot"])
        d.ellipse(B(162, 126 + dy, 180, 152 + dy), fill=PAL["spot"])
    elif PAL["eye_patch"]:
        d.ellipse(B(72, 118 + dy, 102, 154 + dy), fill=PAL["spot"])
        d.ellipse(B(138, 118 + dy, 168, 154 + dy), fill=PAL["spot"])
    elif PAL["stripes"]:
        for x, y in ((78, 120), (98, 114), (118, 112), (138, 114)):
            d.line([P(x, y + dy), P(x + 5, y + 18 + dy)],
                   fill=PAL["spot"], width=W(4))
    if PAL["spikes"]:
        for x, by, h, hw in ((74, 122, 14, 7), (166, 122, 14, 7)):
            _spike(d, x, by + dy, h, hw)

    # 身体暗部小斑 + 高光（均从 body 派生，避免灰白硬块）
    d.ellipse(B(96, 162 + dy, 116, 180 + dy), fill=PAL["body_shadow"])
    d.ellipse(B(108, 114 + dy, 132, 124 + dy), fill=PAL["highlight"])

    # 前腿
    draw_leg(d, 104, 168 + dy, math.pi, ph, front=True, raise_leg=p["front_raise"])
    draw_leg(d, 140, 168 + dy, 0, ph, front=True)

    # 脖子（连接头与身体）
    d.rounded_rectangle(B(98, 118 + dy, 142, 164 + dy + p["head_dy"] * 0.4),
                        radius=sc(16), fill=body, outline=ink, width=W(2.6))


def draw_head(img, p):
    """头部（单独图层，方便做低头/歪头动画）。"""
    d = ImageDraw.Draw(img, "RGBA")
    ink = PAL["ink"]
    body = PAL["body"]

    # 角（仅奶牛）
    if PAL["horns"] and PAL["horn"]:
        d.polygon([P(90, 58), P(82, 30), P(106, 46), P(104, 60)],
                  fill=PAL["horn"], outline=ink, width=W(1.8))
        d.polygon([P(150, 58), P(158, 30), P(134, 46), P(136, 60)],
                  fill=PAL["horn"], outline=ink, width=W(1.8))

    # 耳朵：round / pointy / long
    ears = PAL["ears"]
    ear_fill = PAL["ear_fill"]
    inner = PAL["inner_ear"]
    if ears == "pointy":
        for tri, itri in (
            ([(56, 96), (62, 40), (100, 72)], [(67, 88), (71, 52), (93, 72)]),
            ([(184, 96), (178, 40), (140, 72)], [(173, 88), (169, 52), (147, 72)]),
        ):
            d.polygon([P(*q) for q in tri], fill=ear_fill, outline=ink, width=W(2.6))
            d.polygon([P(*q) for q in itri], fill=inner)
    elif ears == "long":
        _floppy_ear(img, 72, 84, -24, 28, 74)
        _floppy_ear(img, 168, 84, 24, 28, 74)
    else:  # round
        if PAL["small_ears"]:
            boxes = (B(62, 74, 88, 98), B(152, 74, 178, 98))
            inners = (B(67, 79, 83, 95), B(157, 79, 173, 95))
        else:
            boxes = (B(54, 72, 92, 102), B(148, 72, 186, 102))
            inners = (B(60, 79, 85, 98), B(155, 79, 180, 98))
        for bx, ib in zip(boxes, inners):
            d.ellipse(bx, fill=ear_fill, outline=ink, width=W(2.8))
            d.ellipse(ib, fill=inner)

    # 脸
    d.ellipse(B(72, 46, 168, 144), fill=body, outline=ink, width=W(3.2))

    # 额头装饰：奶牛斑 / 条纹 / 恐龙头冠 / 兔呆毛
    if PAL["spots"]:
        d.ellipse(B(75, 49, 105, 80), fill=PAL["spot"])
        d.ellipse(B(92, 47, 112, 62), fill=PAL["spot"])
        d.ellipse(B(110, 40, 124, 58), fill=PAL["spot"])
        d.ellipse(B(120, 36, 132, 54), fill=PAL["spot"])
    elif PAL["stripes"]:
        for x in (104, 120, 136):
            d.line([P(x, 52), P(x + (x - 120) * 0.06, 74)],
                   fill=PAL["spot"], width=W(3.6))
    elif PAL["spikes"]:
        for x, h in ((98, 14), (112, 18), (128, 18), (142, 14)):
            _spike(d, x, 52, h, 8)
    elif ears == "long":
        d.ellipse(B(114, 42, 122, 56), fill=PAL["spot"])
        d.ellipse(B(120, 38, 128, 52), fill=PAL["spot"])

    # 黑眼圈（熊猫）
    if PAL["eye_patch"]:
        for ex in (101, 139):
            d.ellipse(B(ex - 17, 74, ex + 17, 116), fill=PAL["spot"])

    # 眼睛（位置所有皮肤一致；熊猫在深色眼圈上用浅色）
    eye = p["eye"]
    patch = PAL["eye_patch"]
    line_col = (250, 250, 252, 255) if patch else ink
    for ex in (101, 139):
        if eye in ("closed", "happy"):
            y0 = 88 if eye == "closed" else 86
            d.arc(B(ex - 10, y0, ex + 10, 106), 195, 345,
                  fill=line_col, width=W(2.6))
        elif patch:
            d.ellipse(B(ex - 9, 86, ex + 9, 109), fill=(250, 250, 252, 255))
            d.ellipse(B(ex - 5, 90, ex + 5, 105), fill=ink)
            d.ellipse(B(ex - 3, 91, ex - 0.5, 96), fill=(255, 255, 255, 255))
        else:
            d.ellipse(B(ex - 9, 86, ex + 9, 109), fill=PAL["eye_dark"])
            d.ellipse(B(ex - 6, 89, ex - 0.5, 96), fill=(255, 255, 255, 255))
            d.ellipse(B(ex + 3, 101, ex + 5.5, 104), fill=(255, 255, 255, 190))

    # 腮红（位置不变）
    d.ellipse(B(80, 108, 98, 120), fill=PAL["blush_soft"])
    d.ellipse(B(142, 108, 160, 120), fill=PAL["blush_soft"])

    # 口鼻
    d.ellipse(B(96, 104, 144, 138), fill=PAL["nose"], outline=ink, width=W(2.4))
    d.ellipse(B(106, 115, 113, 123), fill=PAL["nose_dark"])
    d.ellipse(B(127, 115, 134, 123), fill=PAL["nose_dark"])
    mouth = p["mouth"]
    if mouth == "open":
        d.ellipse(B(108, 124, 132, 140), fill=PAL["mouth_open"],
                  outline=ink, width=W(1.8))
        d.ellipse(B(113, 133, 127, 139), fill=PAL["tongue"])
    elif mouth == "chew":
        d.arc(B(110, 122, 124, 136), 20, 160, fill=ink, width=W(1.8))
        d.arc(B(124, 122, 138, 136), 20, 160, fill=ink, width=W(1.8))
    elif mouth == "small":
        d.arc(B(114, 123, 126, 133), 20, 160, fill=ink, width=W(1.8))
    else:
        d.arc(B(108, 120, 134, 140), 15, 165, fill=ink, width=W(2.2))

    # 嘴角叼着的草
    if "grass" in p["fx"]:
        d.line([P(136, 130), P(158, 116), P(170, 112)],
               fill=PAL["grass_d"], width=W(3))
        d.line([P(136, 132), P(154, 134), P(164, 140)],
               fill=PAL["grass_m"], width=W(2.6))
        d.polygon([P(158, 116), P(172, 104), P(170, 118)], fill=PAL["grass_l"])


def draw_fx(img, p, fonts):
    """动作特效层。"""
    d = ImageDraw.Draw(img, "RGBA")
    fx = p["fx"]
    i, n = p["index"], FRAMES
    t = i / n * 2 * math.pi

    if "zzz" in fx:
        for k in range(3):
            phase = (i / n + k / 3) % 1.0
            x = 166 + phase * 26
            y = 84 - phase * 56
            a = int(235 * (1 - phase * 0.65))
            d.text(P(x, y), "z", font=fonts["z" + str(k)], fill=(96, 108, 172, a))

    if "note" in fx:
        note(d, 192 + math.sin(t) * 5, 74 + math.cos(t * 2) * 9, 9,
             (128, 112, 216, 235))
        note(d, 46 + math.cos(t) * 5, 66 - math.sin(t * 2) * 8, 7,
             (238, 142, 168, 220))

    if "heart" in fx:
        for k in range(2):
            phase = (i / n + k / 2) % 1.0
            heart(d, 176 + math.sin(t + k) * 8 + phase * 10,
                  104 - phase * 62, 9 + phase * 3, (250, 118, 142), int(240 * (1 - phase * 0.55)))
            heart(d, 58 - math.sin(t + k) * 6 - phase * 8,
                  108 - phase * 48, 6 + phase * 2, (250, 150, 168), int(210 * (1 - phase * 0.5)))

    if "star" in fx:
        star(d, 190, 52 + math.sin(t) * 6, 9, (255, 220, 108, 240))
        star(d, 48, 96 - math.cos(t) * 5, 6, (255, 232, 146, 220))

    if "sweat" in fx:
        for k, (sx, sy) in enumerate(((176, 78), (190, 96))):
            off = math.sin(t + k) * 3
            d.polygon([P(sx + off, sy - 9), P(sx + 5 + off, sy + 2),
                       P(sx + off, sy + 6), P(sx - 5 + off, sy + 2)],
                      fill=(142, 206, 240, 225))

    if "sound" in fx:
        for r in (16, 24, 32):
            a = int(200 - (r - 16) * 5)
            d.arc(B(150 - r, 88 - r, 150 + r, 88 + r), -52, 52,
                  fill=(120, 176, 132, a), width=W(2.6))
            d.arc(B(90 - r, 88 - r, 90 + r, 88 + r), 128, 232,
                  fill=(120, 176, 132, a), width=W(2.6))


# ---------- 帧参数 ----------
def base_params():
    return dict(body_dy=0.0, tilt=0.0, head_dx=0.0, head_dy=0.0, head_tilt=0.0,
                eye="open", mouth="smile", leg_phase=0.0, tail=0.0,
                front_raise=False, squash=1.0, hop=0.0, shadow=1.0,
                fx=(), index=0)


def frame_params(key, i):
    """生成某一动作第 i 帧的绘制参数。"""
    p = base_params()
    p["index"] = i
    n = FRAMES
    t = i / n * 2 * math.pi

    if key == "idle":
        p["body_dy"] = math.sin(t) * 1.6
        p["tail"] = math.sin(t) * 9
        p["leg_phase"] = 0
        if i == 5:
            p["eye"] = "closed"
        if i in (2, 3):
            p["fx"] = ("star",)

    elif key == "walk":
        p["leg_phase"] = t
        p["body_dy"] = -abs(math.sin(t)) * 2.2
        p["head_dx"] = math.sin(t) * 2
        p["tail"] = math.sin(t) * 13

    elif key == "run":
        p["leg_phase"] = t * 2
        p["body_dy"] = -abs(math.sin(t * 2)) * 6
        p["tilt"] = -7
        p["head_tilt"] = 5
        p["tail"] = math.sin(t * 2) * 20
        p["fx"] = ("sweat",)
        p["mouth"] = "open" if i % 4 in (1, 2) else "smile"

    elif key == "graze":
        p["head_dy"] = 16 + (1 - math.cos(t)) * 4
        p["head_tilt"] = 14
        p["body_dy"] = math.sin(t) * 1.2
        p["tail"] = math.sin(t) * 7
        p["mouth"] = "chew" if i % 2 == 0 else "small"
        p["fx"] = ("grass",)
        p["eye"] = "happy" if i in (2, 3, 6, 7) else "open"

    elif key == "dance":
        p["tilt"] = math.sin(t) * 12
        p["body_dy"] = -abs(math.sin(t * 2)) * 5
        p["head_tilt"] = -math.sin(t) * 9
        p["head_dx"] = math.sin(t) * 3
        p["tail"] = math.sin(t * 2) * 22
        p["leg_phase"] = t
        p["eye"] = "happy"
        p["mouth"] = "open" if i % 2 == 0 else "smile"
        p["fx"] = ("note", "star")

    elif key == "happy":
        p["body_dy"] = -abs(math.sin(t * 2)) * 11
        p["tilt"] = math.sin(t * 2) * 5
        p["tail"] = math.sin(t * 2) * 18
        p["eye"] = "happy"
        p["mouth"] = "open"
        p["fx"] = ("heart", "star")

    elif key == "moo":
        p["body_dy"] = -1.5
        p["head_dy"] = -3
        p["head_tilt"] = -4 * math.sin(t)
        p["tail"] = math.sin(t) * 6
        p["mouth"] = "open" if i not in (0, 7) else "smile"
        p["fx"] = ("sound",) if i not in (0, 7) else ()

    elif key == "wave":
        p["front_raise"] = i not in (0, 7)
        p["tail"] = math.sin(t * 2) * 26
        p["tilt"] = math.sin(t) * 4
        p["head_tilt"] = -math.sin(t) * 4
        p["body_dy"] = math.sin(t) * 1.5
        p["eye"] = "closed" if i == 4 else "open"
        p["fx"] = ("star",)

    elif key == "jump":
        hops = (0, 12, 24, 32, 28, 14, 0, 0)
        p["hop"] = hops[i]
        p["shadow"] = 1.0 - hops[i] / 70.0
        p["body_dy"] = -hops[i] * 0.12
        p["tail"] = -hops[i] * 0.28
        p["squash"] = 0.93 if i == 6 else (1.05 if i in (2, 3) else 1.0)
        p["eye"] = "happy"
        p["mouth"] = "open"
        if i == 6:
            p["fx"] = ("star",)

    elif key == "sleep":
        p["body_dy"] = math.sin(t) * 1.5
        p["head_dy"] = 7
        p["head_tilt"] = 6
        p["eye"] = "closed"
        p["mouth"] = "small"
        p["tail"] = math.sin(t) * 3
        p["fx"] = ("zzz",)

    return p


def render(p, fonts):
    img = layer()
    draw_grass(img, p)

    cow = layer()
    draw_cow(cow, p)

    head = layer()
    draw_head(head, p)
    if p["head_tilt"]:
        head = head.rotate(-p["head_tilt"], resample=Image.Resampling.BICUBIC,
                           expand=False, center=P(120, 96))
    hx, hy = p["head_dx"], p["head_dy"]
    if hx or hy:
        shifted = layer()
        shifted.paste(head, (sc(hx), sc(hy)), head)
        head = shifted
    cow.alpha_composite(head)

    # 整体倾斜（以脚底为轴）
    if p["tilt"]:
        cow = cow.rotate(-p["tilt"], resample=Image.Resampling.BICUBIC,
                         expand=False, center=P(120, 198))
    # 跳跃 / 压扁
    if p["squash"] != 1.0 or p["hop"]:
        w, h = cow.size
        nh = int(h * p["squash"])
        cow = cow.resize((w, nh), Image.Resampling.LANCZOS)
        img.alpha_composite(cow, (0, SIZE * S - nh - sc(p["hop"])))
    else:
        img.alpha_composite(cow)

    draw_fx(img, p, fonts)
    return img.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


# ---------- 切片贴图总览 ----------
SHEET_LABEL_W = 80                       # 左侧中文动作名列宽
SHEET_CW, SHEET_CH = 100, 118           # 每帧单元
SHEET_FRAME = 90                        # 帧缩略图边长
SHEET_LABEL_PX = 18                     # 动作名字号（实际像素）


def _build_sheet(skin_dir):
    """按动作分行、每行 8 帧的切片贴图总览（左侧标注中文动作名）。"""
    n = len(ACTIONS)
    W_, H_ = SHEET_LABEL_W + SHEET_CW * FRAMES, SHEET_CH * n
    sheet = Image.new("RGB", (W_, H_), (247, 249, 245))
    sd = ImageDraw.Draw(sheet)
    # 标签列底色 + 浅网格线
    sd.rectangle((0, 0, SHEET_LABEL_W, H_), fill=(238, 243, 234))
    grid = (220, 227, 216)
    for c in range(FRAMES + 1):
        x = SHEET_LABEL_W + c * SHEET_CW
        sd.line([(x, 0), (x, H_)], fill=grid, width=1)
    for r in range(1, n):
        sd.line([(0, r * SHEET_CH), (W_, r * SHEET_CH)], fill=grid, width=1)

    # 逐帧缩略图
    ox, oy = (SHEET_CW - SHEET_FRAME) // 2, (SHEET_CH - SHEET_FRAME) // 2
    for r, a in enumerate(ACTIONS):
        for c in range(FRAMES):
            fp = os.path.join(skin_dir, f'{a["key"]}_{c:02d}.png')
            im = Image.open(fp).convert("RGBA").resize(
                (SHEET_FRAME, SHEET_FRAME), Image.Resampling.LANCZOS)
            sheet.paste(im, (SHEET_LABEL_W + c * SHEET_CW + ox, r * SHEET_CH + oy), im)

    # 行首中文动作名（load_font 保证中文不出现方块）
    lf = load_font(SHEET_LABEL_PX / S, True)
    nf = load_font(12 / S, True)
    for r, a in enumerate(ACTIONS):
        bb = sd.textbbox((0, 0), a["name"], font=lf, anchor="lt")
        th = bb[3]
        ty = r * SHEET_CH + (SHEET_CH - th) // 2 - 8
        sd.text((10, ty), a["name"], font=lf, fill=(70, 80, 68), anchor="lt")
        sd.text((10, ty + th + 8), f'{FRAMES} 帧', font=nf,
                fill=(150, 158, 146), anchor="lt")

    sheet.save(os.path.join(skin_dir, "sheet.png"), optimize=True)
    return W_, H_


def build():
    os.makedirs(ASSETS, exist_ok=True)
    fonts = {"z0": load_font(14, True), "z1": load_font(19, True),
             "z2": load_font(25, True), "cn": load_font(15, True)}
    print(f"开始生成程序化皮肤素材：{len(PROCEDURAL_KEYS)} 套 × "
          f"{len(ACTIONS)} 动作 × {FRAMES} 帧")

    total = 0
    for si, key in enumerate(PROCEDURAL_KEYS, 1):
        set_skin(key)
        label = SKIN_MAP[key]["name"]
        skin_dir = os.path.join(ASSETS, "skins", key)
        os.makedirs(skin_dir, exist_ok=True)
        for a in ACTIONS:
            for i in range(FRAMES):
                p = frame_params(a["key"], i)
                im = render(p, fonts)
                im.save(os.path.join(skin_dir, f'{a["key"]}_{i:02d}.png'), optimize=True)
                if key == "cow":
                    im.save(os.path.join(ASSETS, f'{a["key"]}_{i:02d}.png'), optimize=True)
                total += 1
        print(f'  [{si}/{len(PROCEDURAL_KEYS)}] {label}({key})：'
              f'{len(ACTIONS)} 动作 × {FRAMES} 帧 = {len(ACTIONS) * FRAMES} 帧')

        # 每套皮肤：预览图 + 切片总览
        icon_src = render(frame_params("happy", 2), fonts)
        icon_src.save(os.path.join(skin_dir, "icon.png"), optimize=True)
        sw, sh = _build_sheet(skin_dir)
        print(f'       icon.png + 切片总览 sheet.png ({sw}×{sh})')

        # 经典奶牛：保留旧路径兼容产物
        if key == "cow":
            icon_src.save(os.path.join(ASSETS, "cow.ico"),
                          sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                 (64, 64), (128, 128), (256, 256)])
            Image.open(os.path.join(skin_dir, "idle_00.png")).save(
                os.path.join(ASSETS, "preview.png"), optimize=True)
            old = Image.new("RGBA", (SIZE * 5, SIZE * 2), (248, 250, 244, 255))
            od = ImageDraw.Draw(old)
            for idx, a in enumerate(ACTIONS):
                im = Image.open(os.path.join(ASSETS, f'{a["key"]}_02.png'))
                x, y = (idx % 5) * SIZE, (idx // 5) * SIZE
                old.alpha_composite(im, (x, y))
                od.text((x + 8, y + 6), a["name"], font=fonts["cn"],
                        fill=(70, 78, 70, 255))
            old.convert("RGB").save(os.path.join(ASSETS, "sheet.png"), optimize=True)
            print("       兼容副本：assets/<动作>_<帧>.png + cow.ico + preview.png + sheet.png")

    set_skin("cow")
    print(f"完成：{len(PROCEDURAL_KEYS)} 套程序化皮肤 / 共 {total} 帧 + "
          f"{len(PROCEDURAL_KEYS)} 张切片总览拼版 -> {ASSETS}")

    # v2.4.3：外部切片贴图皮肤（3D 草地牛）。源 zip 不在时沿用已生成的帧，
    # 保证在任意机器上重新打包都不会丢这套外观。
    imported_ok = import_skin.build()
    if imported_ok:
        print(f"完成：外部导入皮肤 +1 套（{import_skin.SKIN_KEY}）")


if __name__ == "__main__":
    build()
