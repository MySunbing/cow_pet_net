# -*- coding: utf-8 -*-
"""
一键重新打包成单文件 exe：  python build.py

流程：重新生成动画素材 → 挑选必要资源 → PyInstaller --onefile --windowed
      → 输出中文名 exe 到 dist/。
_pack_assets / _build 会保留作为增量构建缓存，不需要时可手动删除。
修改源码或素材后重跑本脚本即可。
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PACK = os.path.join(HERE, "_pack_assets")
BUILD = os.path.join(HERE, "_build")
DIST = os.path.join(HERE, "dist")
NAME_EN = "GrassCowPet"
NAME_CN = "草地牛桌面宠物"

# v2.0 联机模块依赖：cryptography 的 Rust 扩展与 cffi 后端必须随包带走，
# 否则 exe 在别人机器上启动时会报 "No module named '_rust'"。
HIDDEN = ["_ssl", "ssl", "_cffi_backend", "cffi", "cryptography",
          "cowlevel", "social", "petnet", "net_ui", "theme", "skins"]

EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D",
    "PySide6.QtQuickWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtSerialPort", "PySide6.QtTest", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtOpenGLWidgets", "PySide6.QtSql",
    "tkinter", "numpy", "pandas", "matplotlib", "scipy", "PIL",
]


def main():
    print("[1/4] 重新生成动画素材 …")
    subprocess.check_call([sys.executable, "assets_gen.py"], cwd=HERE)

    print("[2/4] 准备打包资源 …")
    os.makedirs(PACK, exist_ok=True)
    for f in glob.glob(os.path.join(HERE, "assets", "*.png")):
        if os.path.basename(f) in ("sheet.png", "preview.png"):
            continue
        shutil.copy2(f, PACK)
    shutil.copy2(os.path.join(HERE, "assets", "cow.ico"), PACK)
    # v2.2 起：全部宠物样式（v2.4.3 为七套，每套 80 帧 + icon + 切片总览图）整目录随包
    src_skins = os.path.join(HERE, "assets", "skins")
    dst_skins = os.path.join(PACK, "skins")
    if os.path.isdir(src_skins):
        # 覆盖式复制即可（不整目录删除，避免触发系统批量删除保护）
        shutil.copytree(src_skins, dst_skins, dirs_exist_ok=True)
        n = len(glob.glob(os.path.join(dst_skins, "*", "*.png")))
        print(f"  已包含 {n} 张皮肤贴图 / 切片图")

    print("[3/4] PyInstaller 打包中（首次约需数分钟）…")
    # 输出到全新的空目录并用 os.replace 覆盖中文名成品：
    # 不让 PyInstaller 去删 dist 里的旧 exe（系统批量删除保护会拦截）。
    out_dir = tempfile.mkdtemp(prefix="out_", dir=DIST)
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm",
           "--onefile", "--windowed", "--name", NAME_EN,
           "--icon", os.path.join(PACK, "cow.ico"),
           "--add-data", PACK + os.pathsep + "assets",
           "--distpath", out_dir, "--workpath", BUILD, "--specpath", HERE]
    for m in EXCLUDES:
        cmd += ["--exclude-module", m]
    for m in HIDDEN:
        cmd += ["--hidden-import", m]
    cmd += ["--collect-binaries", "cryptography"]
    cmd.append(os.path.join(HERE, "main.py"))
    subprocess.check_call(cmd, cwd=HERE)

    print("[4/4] 整理输出 …")
    src = os.path.join(out_dir, NAME_EN + ".exe")
    dst = os.path.join(DIST, NAME_CN + ".exe")
    os.replace(src, dst)
    try:
        os.rmdir(out_dir)
    except OSError:
        pass
    print(f"完成：{dst}  ({os.path.getsize(dst) / 1024 / 1024:.1f} MB)")
    print("提示：_pack_assets / _build 为增量构建缓存，可保留或手动删除。")


if __name__ == "__main__":
    main()
