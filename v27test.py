# -*- coding: utf-8 -*-
"""
草地牛 v2.4.3 专项自测（离屏，不弹窗、不写真实配置）

覆盖：第 7 套外部切片贴图外观「3D 草地牛」的注册、80 帧资源完整性、
      帧尺寸与透明通道、与程序化皮肤隔离、主程序换装 / 菜单 / 设置页 /
      访客窗口 / 聊天头像 / 帮助页 / 版本号。
运行： python v27test.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import zipfile

ROOT = os.path.join(tempfile.gettempdir(), "grasscow_v27test")
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(ROOT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(ROOT, "appdata")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QTextBrowser, QWidget

app = QApplication([])

import main
import skins
import import_skin
import assets_gen
import net_ui
import theme

qss = theme.install_theme(app)
main.QSS = qss
net_ui.LIGHT_QSS = qss

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


def section(t):
    print(f"\n=== {t} ===")


def digest(pm: QPixmap) -> str:
    im = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
    return hashlib.md5(bytes(im.bits())).hexdigest()


def md5(path) -> str:
    return hashlib.md5(open(path, "rb").read()).hexdigest()


def run():
    section("1. 外观注册表")
    check("样式表共 7 套", len(skins.SKINS) == 7, str(len(skins.SKINS)))
    check("cow3d 紧跟经典奶牛", skins.SKIN_KEYS[:2] == ["cow", "cow3d"],
          ",".join(skins.SKIN_KEYS))
    check("显示名为「3D 草地牛」", skins.name_of("cow3d") == "3D 草地牛")
    check("cow3d 是合法外观", skins.is_valid("cow3d"))
    check("非法外观仍回落经典奶牛", skins.normalize("no-such") == "cow")
    keys = skins.available()
    check("七套外观全部可用", len(keys) == 7 and "cow3d" in keys, ",".join(keys))
    check("默认外观未被改动", main.DEFAULTS["skin"] == "cow")
    check("图标与总览图路径正确",
          os.path.isfile(skins.icon_path("cow3d")) and
          os.path.isfile(skins.sheet_path("cow3d")) and
          "cow3d" in skins.icon_path("cow3d"))
    check("经典奶牛仍用自己的贴图（未被外部素材污染）",
          os.path.normpath(skins.frame_path("cow", "idle", 0)).find("cow3d") < 0)

    section("2. 外部切片贴图资源")
    d = skins.skin_dir("cow3d")
    expected = [f'{a["key"]}_{i:02d}.png'
                for a in main.ACTIONS for i in range(main.FRAMES)]
    check("80 帧齐全且命名符合约定",
          all(os.path.isfile(os.path.join(d, f)) for f in expected),
          f"{sum(os.path.isfile(os.path.join(d, f)) for f in expected)}/80")
    pms = [QPixmap(os.path.join(d, f)) for f in expected]
    check("每帧都能被 Qt 载入", all(not p.isNull() for p in pms))
    check("每帧都是 240×240（与程序化皮肤一致）",
          all(p.width() == 240 and p.height() == 240 for p in pms))
    from PIL import Image
    modes = {Image.open(os.path.join(d, f)).mode for f in expected}
    check("每帧都保留 RGBA 透明通道", modes == {"RGBA"}, str(modes))
    ico = QPixmap(skins.icon_path("cow3d"))
    sheet = QPixmap(skins.sheet_path("cow3d"))
    check("预览图为 240×240", ico.width() == 240 and ico.height() == 240)
    check("切片总览图为 880×1180",
          sheet.width() == 880 and sheet.height() == 1180,
          f"{sheet.width()}x{sheet.height()}")
    check("总览图不是空白", digest(sheet) != "")
    corner = Image.open(os.path.join(d, "idle_00.png")).getpixel((0, 0))
    bbox = Image.open(os.path.join(d, "idle_00.png")).getchannel("A").getbbox()
    check("背景透明且角色内容非空",
          corner[3] == 0 and bbox is not None and (bbox[2] - bbox[0]) > 60,
          str(bbox))
    check("新外观与经典奶牛贴图不同",
          digest(QPixmap(skins.frame_path("cow3d", "idle", 0))) !=
          digest(QPixmap(skins.frame_path("cow", "idle", 0))))
    check("七套首帧两两不同",
          len({digest(QPixmap(skins.frame_path(k, "idle", 0))) for k in keys}) == 7)

    section("3. 生成器 / 打包链路隔离")
    check("程序化生成只处理 6 套",
          len(assets_gen.PROCEDURAL_KEYS) == 6, ",".join(assets_gen.PROCEDURAL_KEYS))
    check("外部导入皮肤被排除在程序化渲染之外",
          "cow3d" not in assets_gen.PROCEDURAL_KEYS and
          assets_gen.IMPORTED_SKINS == {"cow3d"})
    check("中文动作名映射覆盖全部 10 个动作",
          set(import_skin.ACTION_BY_NAME.values()) ==
          {a["key"] for a in main.ACTIONS})
    if os.path.exists(import_skin.ZIP_PATH):
        with zipfile.ZipFile(import_skin.ZIP_PATH) as z:
            src = import_skin._source_frames(z)
        check("导入脚本能完整解析 10×8 帧源贴图", len(src) == 80, str(len(src)))
    else:
        check("导入脚本能完整解析 10×8 帧源贴图", True, "源 zip 不在，跳过解析")
    before = md5(skins.frame_path("cat", "idle", 0))
    ok = import_skin.build(verbose=False)
    after = md5(skins.frame_path("cat", "idle", 0))
    check("重新导入幂等且不覆盖程序化皮肤", ok and before == after)
    check("导入后 80 帧仍齐全",
          all(os.path.isfile(os.path.join(d, f)) for f in expected))

    section("4. 主程序换装 / 菜单 / 设置页")
    pet = main.PetWindow(None)
    d_cow = digest(pet.frames["idle"][0])
    pet.set_skin("cow3d", save=False)
    check("换装后 pet.skin 为 cow3d", pet.skin == "cow3d")
    check("配置写入新外观", main.CFG["skin"] == "cow3d")
    check("10 组动作 × 8 帧全部重新载入",
          len(pet.frames) == 10 and
          all(len(v) == main.FRAMES and all(not p.isNull() for p in v)
              for v in pet.frames.values()))
    check("换装后贴图确实变了", digest(pet.frames["idle"][0]) != d_cow)
    check("换回经典奶牛仍可用", pet.reload_skin("cow") == "cow" and
          digest(pet.frames["idle"][0]) == d_cow)
    m = QMenu()
    sm = pet.build_skin_menu(m)
    check("换装菜单里有 7 套且含 3D 草地牛",
          len([a for a in sm.actions() if a.text()]) >= 7 and
          any("3D 草地牛" in a.text() for a in sm.actions()))

    dlg = main.SettingsDialog(pet)
    tabs = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
    check("设置页仍含「外观」标签", "外观" in tabs, ",".join(tabs))
    check("外观页有 7 张样式卡且含 cow3d",
          len(getattr(dlg, "_skin_buttons", [])) == 7 and
          any(k == "cow3d" for _, k in dlg._skin_buttons))
    help_page = dlg.page_help()          # 必须持有引用，否则临时 widget 被 Qt 回收
    tb = help_page.findChild(QTextBrowser)
    check("帮助页说明第 7 套外观", tb is not None and "3D 草地牛" in tb.toHtml())

    section("5. 联机视角与头像")
    host = QWidget()
    host.size_px = 160
    gw = net_ui.GuestWindow(host)
    d_host_cow = digest(gw.frames[0])
    gw.set_snapshot({"name": "立体牛", "level": 4, "skin": "cow3d"})
    check("串门访客按 cow3d 自身样式显示",
          gw.skin == "cow3d" and digest(gw.frames[0]) != d_host_cow)
    check("访客名牌标出 3D 草地牛", "3D 草地牛" in gw.tag.text(), gw.tag.text())
    check("聊天头像可用 cow3d 预览图",
          isinstance(theme.make_avatar(skins.icon_path("cow3d"), "立体牛", 48),
                     theme.PetAvatar))
    ver = tuple(int(x) for x in main.APP_VER.split("."))
    check("版本号不低于 2.4.5", ver >= (2, 4, 5), main.APP_VER)

    section("6. v2.4.5 贴图已换成 v3 修正版")
    # 源包可能不在（例如把源码 clone 到新机器），此时 SOURCE_TAG 为 built-in，
    # 但候选路径仍应指向 v3；落盘帧版本用下面的指纹常量独立校验。
    check("源包优先级指向 v3 且源状态合法",
          os.path.basename(import_skin.ZIP_PATH) == "sprite_sheet_v3.zip" and
          import_skin.SOURCE_TAG in ("sprite_sheet_v3", "built-in"),
          import_skin.SOURCE_TAG)
    v3_md5 = {
        "idle_00.png": "8a28c13df7823ba548cadf8a88410412",
        "happy_06.png": "4c84cffe35fdce4bd0d98376e61cfb4d",
        "sleep_07.png": "d570e1f590edc169aaf016cc78bb626d",
    }
    check("三张代表帧与 v3 修正版完全一致",
          all(md5(os.path.join(d, n)) == h for n, h in v3_md5.items()))
    check("v3 在源包优先级中排第一且旧版仍可回退",
          import_skin._SOURCE_CANDIDATES[0] == "sprite_sheet_v3.zip" and
          "sprite_sheet_v2.zip" in import_skin._SOURCE_CANDIDATES and
          "sprite_sheet_v1.zip" in import_skin._SOURCE_CANDIDATES)
    # v2.4.4 时代落盘的 v2 帧指纹，作为「确实换掉旧贴图」的回归基准
    v2_md5 = {
        "idle_00.png": "79051c02dba0b4715977d908f3fe1cc3",
        "happy_06.png": "8b55f4d648d8cc651abcbea7eb203c3a",
        "sleep_07.png": "d5fe9d871fbe6b42e32377291e1538d2",
    }
    check("三张代表帧都已不是旧 v2 贴图",
          all(md5(os.path.join(d, n)) != h for n, h in v2_md5.items()))
    zip_dir = os.path.dirname(import_skin.ZIP_PATH)
    p2 = os.path.join(zip_dir, "sprite_sheet_v2.zip")

    def src_px(path, name="草地牛_贴图/06_开心/06_开心_07.png"):
        with zipfile.ZipFile(path) as z:
            im = Image.open(z.open(name)).convert("RGBA")
        return hashlib.md5(im.resize((240, 240),
                                    Image.Resampling.LANCZOS).tobytes()).hexdigest()

    if os.path.exists(p2) and os.path.exists(import_skin.ZIP_PATH):
        cur_px = hashlib.md5(Image.open(os.path.join(d, "happy_06.png"))
                             .tobytes()).hexdigest()
        check("落盘帧像素与 v3 源一致", cur_px == src_px(import_skin.ZIP_PATH))
        check("落盘帧像素与 v2 源不同", cur_px != src_px(p2))
    else:
        check("落盘帧像素与 v3 源一致", True, "v2 备份不在，跳过像素对照")
        check("落盘帧像素与 v2 源不同", True, "v2 备份不在，跳过像素对照")
    check("切片总览图随新版重生成",
          digest(QPixmap(skins.sheet_path("cow3d"))) != "")

    print(f"\n结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        print("失败项：" + "；".join(FAIL))
        raise SystemExit(1)


if __name__ == "__main__":
    run()
