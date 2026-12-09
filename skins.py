# -*- coding: utf-8 -*-
"""
草地牛 · 宠物样式（皮肤）注册表

资源约定（由 assets_gen.py 生成）：
    assets/skins/<key>/<action>_<nn>.png     逐帧贴图
    assets/skins/<key>/sheet.png             整张切片总览图（10 动作 × 8 帧）
    assets/skins/<key>/icon.png              样式预览图
    assets/<action>_<nn>.png                 经典奶牛的兼容副本
    assets/cow.ico                           程序图标（与皮肤无关）
"""
from __future__ import annotations

import os
import sys

DEFAULT_SKIN = "cow"

# name 显示在设置页 / 菜单；accent 用于预览卡与选中态
SKINS = [
    {"key": "cow",   "name": "经典奶牛", "emoji": "🐄",
     "desc": "黑白花斑 · 小牛角 · 原创默认形象", "accent": "#4b8f6a"},
    {"key": "cow3d", "name": "3D 草地牛", "emoji": "🐄",
     "desc": "3D 渲染 · 草坪底座 · 傲娇小表情（外部切片贴图）",
     "accent": "#7a9a5b"},
    {"key": "cat",   "name": "橘猫团子", "emoji": "🐱",
     "desc": "橘白条纹 · 尖耳朵 · 爱撒娇", "accent": "#e89542"},
    {"key": "panda", "name": "熊猫团子", "emoji": "🐼",
     "desc": "黑白圆耳 · 黑眼圈 · 慢半拍", "accent": "#4a5568"},
    {"key": "bunny", "name": "垂耳兔",   "emoji": "🐰",
     "desc": "奶油白 · 长耳朵 · 粉腮红", "accent": "#d98aa6"},
    {"key": "shiba", "name": "柴犬豆豆", "emoji": "🐶",
     "desc": "焦糖棕 · 卷尾巴 · 元气满满", "accent": "#c9884b"},
    {"key": "dino",  "name": "小恐龙",   "emoji": "🦕",
     "desc": "薄荷绿 · 背刺 · 隐藏款", "accent": "#55a89a"},
]

SKIN_MAP = {s["key"]: s for s in SKINS}
SKIN_KEYS = [s["key"] for s in SKINS]


def is_valid(key) -> bool:
    return key in SKIN_MAP


def normalize(key) -> str:
    return key if is_valid(key) else DEFAULT_SKIN


def name_of(key) -> str:
    return SKIN_MAP.get(normalize(key), SKIN_MAP[DEFAULT_SKIN])["name"]


def base_dir() -> str:
    """兼容源码运行与 PyInstaller onefile。"""
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def skin_dir(key) -> str:
    return os.path.join(base_dir(), "assets", "skins", normalize(key))


def frame_path(key, action: str, idx: int) -> str:
    """优先皮肤目录；缺失时回落到经典奶牛根目录（旧版本资源也能启动）。"""
    p = os.path.join(skin_dir(key), f"{action}_{int(idx):02d}.png")
    if os.path.exists(p):
        return p
    return os.path.join(base_dir(), "assets", f"{action}_{int(idx):02d}.png")


def icon_path(key) -> str:
    p = os.path.join(skin_dir(key), "icon.png")
    if os.path.exists(p):
        return p
    return frame_path(key, "idle", 2)


def sheet_path(key) -> str:
    return os.path.join(skin_dir(key), "sheet.png")


def available() -> list[str]:
    """返回本机真正存在贴图的皮肤（打包缺资源时不显示空选项）。"""
    out = []
    for s in SKINS:
        p = os.path.join(skin_dir(s["key"]), "idle_00.png")
        if os.path.exists(p) or s["key"] == DEFAULT_SKIN:
            out.append(s["key"])
    return out
