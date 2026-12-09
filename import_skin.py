# -*- coding: utf-8 -*-
"""
导入外部切片贴图，生成第 7 套宠物外观「3D 草地牛」。

源素材（v2.4.5 起使用 v3 调色修正版）：_incoming/sprite_sheet_v3.zip
    草地牛_贴图/01_发呆/01_发呆_01.png … 10_睡觉/10_睡觉_08.png
    10 个中文动作 × 8 帧，1024×1024 RGBA，另附一张整图 sprite sheet。
    旧版保留为 _incoming/sprite_sheet_v2.zip / _v1.zip，便于对照或回退。

产物：assets/skins/cow3d/
    <action>_<nn>.png   80 帧，统一 240×240 RGBA
    icon.png             外观页 / 聊天头像用的预览图
    sheet.png            10 行 × 8 帧切片总览图

关键点：所有帧使用「完全相同」的仿射变换（1024 → 240 等比），
不逐帧按内容裁剪，否则动画播放时角色会忽大忽小、左右跳动。
源 zip 不存在时只校验已有帧并补齐 icon / sheet，便于任意机器重新打包。
"""
from __future__ import annotations

import io
import os
import sys
import zipfile

from PIL import Image, ImageDraw, ImageFont

from actions import ACTIONS, FRAMES

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")

# 按版本优先挑源包：v3 为当前贴图，v2 / v1 与旧通用名仅作兼容回落。
# 本机没有 _incoming 时（例如拷贝到别的机器打包），沿用已生成的 80 帧。
_SOURCE_CANDIDATES = ("sprite_sheet_v3.zip", "sprite_sheet_v2.zip",
                      "sprite_sheet_v1.zip", "sprite_sheet.zip")


def source_zip() -> str:
    for n in _SOURCE_CANDIDATES:
        p = os.path.join(HERE, "_incoming", n)
        if os.path.exists(p):
            return p
    return os.path.join(HERE, "_incoming", _SOURCE_CANDIDATES[0])


ZIP_PATH = source_zip()
SOURCE_TAG = (os.path.splitext(os.path.basename(ZIP_PATH))[0]
              if os.path.exists(ZIP_PATH) else "built-in")
SKIN_KEY = "cow3d"
OUT_DIR = os.path.join(ASSETS, "skins", SKIN_KEY)
SIZE = 240

# 中文动作名（源素材目录名 / 文件名）→ 程序内部动作 key
ACTION_BY_NAME = {a["name"]: a["key"] for a in ACTIONS}

# 切片总览图样式，与 assets_gen._build_sheet 保持一致
SHEET_LABEL_W = 80
SHEET_CW, SHEET_CH = 100, 118
SHEET_FRAME = 90


def _font(size, bold=True):
    cands = ["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc",
             "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc"]
    for p in cands:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _source_frames(z: zipfile.ZipFile) -> dict[tuple[str, int], Image.Image]:
    """把中文目录 / 文件编号映射成 (动作 key, 0 基帧号)。"""
    out = {}
    for info in z.infolist():
        n = info.filename.replace("\\", "/")
        if not n.lower().endswith(".png") or "sprite_sheet" in n:
            continue
        parts = n.split("/")
        folder, fname = parts[-2], parts[-1]
        if "_" not in folder:
            continue
        label = folder.split("_", 1)[1].strip()
        key = ACTION_BY_NAME.get(label)
        if key is None:
            continue
        stem = os.path.splitext(fname)[0]
        try:
            fno = int(stem.rsplit("_", 1)[1]) - 1      # 01..08 → 00..07
        except (IndexError, ValueError):
            continue
        if not (0 <= fno < FRAMES):
            continue
        out[(key, fno)] = Image.open(io.BytesIO(z.read(info))).convert("RGBA")
    return out


def _make_icon(frame: Image.Image) -> Image.Image:
    """预览图单独按内容裁剪放大（不参与动画，不存在帧间对齐问题）。"""
    bb = frame.getchannel("A").getbbox()
    if not bb:
        return frame.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    pad = 16
    crop = (max(0, bb[0] - pad), max(0, bb[1] - pad),
            min(frame.width, bb[2] + pad), min(frame.height, bb[3] + pad))
    im = frame.crop(crop)
    target = SIZE - 8
    ratio = min(target / im.width, target / im.height)
    im = im.resize((max(1, int(im.width * ratio)),
                    max(1, int(im.height * ratio))), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    canvas.alpha_composite(im, ((SIZE - im.width) // 2, (SIZE - im.height) // 2))
    return canvas


def _build_sheet(skin_dir: str):
    """10 行 × 8 帧总览图，左侧标中文动作名。"""
    n = len(ACTIONS)
    w, h = SHEET_LABEL_W + SHEET_CW * FRAMES, SHEET_CH * n
    sheet = Image.new("RGB", (w, h), (247, 249, 245))
    d = ImageDraw.Draw(sheet)
    d.rectangle((0, 0, SHEET_LABEL_W, h), fill=(238, 243, 234))
    grid = (220, 227, 216)
    for c in range(FRAMES + 1):
        x = SHEET_LABEL_W + c * SHEET_CW
        d.line([(x, 0), (x, h)], fill=grid, width=1)
    for r in range(1, n):
        d.line([(0, r * SHEET_CH), (w, r * SHEET_CH)], fill=grid, width=1)

    ox, oy = (SHEET_CW - SHEET_FRAME) // 2, (SHEET_CH - SHEET_FRAME) // 2
    for r, a in enumerate(ACTIONS):
        for c in range(FRAMES):
            fp = os.path.join(skin_dir, f'{a["key"]}_{c:02d}.png')
            im = Image.open(fp).convert("RGBA").resize(
                (SHEET_FRAME, SHEET_FRAME), Image.Resampling.LANCZOS)
            sheet.paste(im, (SHEET_LABEL_W + c * SHEET_CW + ox,
                             r * SHEET_CH + oy), im)

    lf, nf = _font(18), _font(12)
    for r, a in enumerate(ACTIONS):
        bb = d.textbbox((0, 0), a["name"], font=lf, anchor="lt")
        th = bb[3]
        ty = r * SHEET_CH + (SHEET_CH - th) // 2 - 8
        d.text((10, ty), a["name"], font=lf, fill=(70, 80, 68), anchor="lt")
        d.text((10, ty + th + 8), f"{FRAMES} 帧", font=nf,
               fill=(150, 158, 146), anchor="lt")
    sheet.save(os.path.join(skin_dir, "sheet.png"), optimize=True)
    return w, h


def _expected_frames() -> list[str]:
    return [f'{a["key"]}_{i:02d}.png'
            for a in ACTIONS for i in range(FRAMES)]


def _has_all_frames() -> bool:
    return all(os.path.exists(os.path.join(OUT_DIR, f))
               for f in _expected_frames())


def build(verbose=True):
    os.makedirs(OUT_DIR, exist_ok=True)

    if os.path.exists(ZIP_PATH):
        if verbose:
            print(f"[外部贴图] 解析 {os.path.basename(ZIP_PATH)} …")
        with zipfile.ZipFile(ZIP_PATH) as z:
            frames = _source_frames(z)
        need = {(a["key"], i) for a in ACTIONS for i in range(FRAMES)}
        missing = need - set(frames)
        if missing:
            raise RuntimeError(f"源贴图缺少 {len(missing)} 帧，例如 {sorted(missing)[:3]}")
        icon_src = None
        for (key, i), im in sorted(frames.items()):
            # 所有帧严格使用同一变换，保证动画对齐
            out = im.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
            out.save(os.path.join(OUT_DIR, f"{key}_{i:02d}.png"), optimize=True)
            if (key, i) == ("idle", 0):
                icon_src = out.copy()
        if verbose:
            print(f"[外部贴图] {SKIN_KEY}：{len(frames)} 帧 1024² → {SIZE}² 已写入")
        if icon_src is not None:
            _make_icon(icon_src).save(os.path.join(OUT_DIR, "icon.png"),
                                      optimize=True)
    else:
        if not _has_all_frames():
            if verbose:
                print(f"[外部贴图] 跳过：源 zip 不存在且 {SKIN_KEY} 帧不完整")
            return False
        if verbose:
            print(f"[外部贴图] 源 zip 不存在，沿用已生成的 {SKIN_KEY} 帧")
        ip = os.path.join(OUT_DIR, "icon.png")
        if not os.path.exists(ip):
            _make_icon(Image.open(os.path.join(OUT_DIR, "idle_00.png"))).save(
                ip, optimize=True)

    w, h = _build_sheet(OUT_DIR)
    if verbose:
        print(f"[外部贴图] icon.png + sheet.png ({w}×{h})")
    return True


if __name__ == "__main__":
    ok = build()
    if not ok:
        print("未生成：请先把源切片贴图 zip 放到 _incoming/sprite_sheet_v3.zip")
        sys.exit(1)
