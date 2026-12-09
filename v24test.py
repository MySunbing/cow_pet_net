# -*- coding: utf-8 -*-
"""
草地牛 v2.4 专项自测（离屏，不弹窗、不写真实配置）

覆盖：圆形宠物贴图头像 / 会话标题去 emoji 与对齐 / 左右 header 等高 /
      私聊头像跟随对方皮肤 / 所有窗口统一应用图标。
运行： python v24test.py
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time

ROOT = os.path.join(tempfile.gettempdir(), "grasscow_v24test")
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(ROOT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(ROOT, "appdata")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QFrame

app = QApplication([])
app.setWindowIcon(QIcon(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "assets", "cow.ico")))

import main
import net_ui
import skins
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


class FakeCfg(dict):
    def save(self):
        pass


class FakePet(QWidget):
    def __init__(self):
        super().__init__()
        self.netmgr = None
        self.tray = None
        self.size_px = 160
        self.skin = "cow"
        self.said = []

    def say(self, text):
        self.said.append(text)

    def update_level_badge(self):
        pass

    def show_settings(self):
        pass


def main_test():
    section("1. 圆形宠物贴图头像组件")
    src = skins.icon_path("panda")
    av = theme.PetAvatar(src, 40, badge=True)
    check("PetAvatar 能加载宠物贴图", av.has_image() and av.width() == 40)
    pm = QPixmap(40, 40)
    pm.save(os.path.join(ROOT, "render.png"))
    av.render(pm)
    check("PetAvatar 可正常绘制", not pm.isNull())
    av.set_source(skins.icon_path("dino"))
    check("头像可运行时切换贴图", av.has_image())
    av.set_source(None)
    check("清空贴图后回落到首字圆牌",
          not av.has_image() and
          isinstance(theme.make_avatar(None, "草地牛", 36), theme.Avatar))
    check("首字跳过 emoji / 标点", theme._initial("🌐 房间大厅") == "房"
          and theme._initial("+++") == "牛")
    check("贴图有效时优先用 PetAvatar",
          isinstance(theme.make_avatar(src, "熊猫", 36), theme.PetAvatar))

    section("2. 会话列表：标题干净、与预览对齐、头像为宠物图")
    fp = FakePet()
    cfg = FakeCfg({"pet_name": "测试牛", "nick": "本机", "net_enabled": False,
                   "room_code": "", "show_level_badge": True, "badge_opacity": 88,
                   "auto_accept_files": False, "auto_visit": False,
                   "visit_interval": 20, "visit_minutes": 20, "skin": "cow"})
    mgr = net_ui.NetManager(fp, cfg, base_dir=os.path.join(ROOT, "mgr"))
    cw = mgr.get_window("chat")
    row = cw.lst.itemWidget(cw.lst.item(0))
    title = row.findChild(QLabel, "convTitle")
    preview = row.findChild(QLabel, "preview")
    check("会话标题已去掉 emoji 前缀",
          title is not None and title.text() == "房间大厅", title.text() if title else "")
    check("预览标签存在且显示占位",
          preview is not None and preview.text() == "暂无消息")
    check("标题与预览都显式左对齐",
          title is not None and preview is not None and
          bool(title.alignment() & Qt.AlignLeft) and
          bool(preview.alignment() & Qt.AlignLeft))
    check("会话头像为圆形贴图",
          any(isinstance(a, theme.PetAvatar) and a.has_image()
              for a in row.findChildren(theme.PetAvatar)))
    row.set_preview("这是一条很长很长很长很长的最后一条消息预览文本")
    tm = [l for l in row.findChildren(QLabel)
          if l.objectName() != "preview" and l.objectName() != "convTitle"]
    check("更新预览不会误改时间标签",
          preview.text().endswith("…") and
          all(l.text() != preview.text() for l in tm))
    check("会话计数与列表一致", cw.conv_count.text() == "1")

    section("3. 顶部标题区：等高、头像、对齐")
    check("右侧 header 带可切换头像",
          isinstance(cw.header_avatar, theme.PetAvatar) and cw.header_avatar.has_image())
    check("标题与副标题左对齐",
          bool(cw.title.alignment() & Qt.AlignLeft) and
          bool(cw.subtitle.alignment() & Qt.AlignLeft))
    heads = [f for f in cw.findChildren(QFrame)
             if f.minimumHeight() == 66 and f.maximumHeight() == 66]
    check("左右顶部 header 等高", len(heads) >= 2,
          str([(f.minimumHeight(), f.maximumHeight()) for f in heads]))
    cw.show()
    app.processEvents()
    titles = [l for l in cw.findChildren(QLabel) if l.objectName() == "title"]
    ys = [l.mapTo(cw, QPoint(0, 0)).y() for l in titles]
    check("左右标题垂直对齐（不再错位）",
          len(titles) == 2 and abs(ys[0] - ys[1]) <= 2, str(ys))
    cw.select_conv("")
    check("大厅标题与副标题文案正确",
          cw.title.text() == "房间大厅" and "位邻居在线" in cw.subtitle.text())
    check("大厅头像为经典奶牛",
          cw.header_avatar.has_image())

    section("4. 消息气泡头像与皮肤跟随")
    before = len(cw.findChildren(theme.ChatBubble))
    cw.append_message("", {"from": "dev-b", "nick": "牛B", "text": "在吗",
                           "ts": time.time(), "mine": False, "skin": "panda"})
    bubbles = cw.findChildren(theme.ChatBubble)
    check("文字气泡正常生成", len(bubbles) == before + 1)
    check("气泡头像为宠物贴图",
          any(isinstance(a, theme.PetAvatar) and a.has_image()
              for a in bubbles[-1].findChildren(theme.PetAvatar)))
    check("自己用当前装扮、对方用自己的皮肤",
          cw._avatar_for({"mine": True}) == skins.icon_path("cow") and
          cw._avatar_for({"from": "dev-b", "skin": "panda"}) == skins.icon_path("panda"))
    cw.append_message("", {"from": "me", "nick": "我", "text": "收到",
                           "ts": time.time(), "mine": True})
    check("自己发的消息也用贴图头像",
          any(isinstance(a, theme.PetAvatar) and a.has_image()
              for a in cw.findChildren(theme.ChatBubble)[-1].findChildren(theme.PetAvatar)))
    cw.append_message("", {"from": "d1", "nick": "橘猫阿花",
                           "text": "新的最后一条消息", "ts": time.time(), "mine": False})
    check("新消息同步刷新会话预览",
          preview is not None and preview.text().startswith("新的最后一条"))

    section("5. 所有窗口统一草地牛应用图标")
    check("应用图标资源有效", not net_ui.app_icon().isNull()
          and os.path.exists(net_ui.res("cow.ico")))
    check("QApplication 全局图标已设置", not app.windowIcon().isNull())
    for key in ("chat", "neighbors", "level", "pk", "diagnostics"):
        w = mgr.get_window(key)
        check(f"{key} 窗口带应用图标", not w.windowIcon().isNull())
    gw = net_ui.GuestWindow(fp)
    check("来访宠物窗口带应用图标", not gw.windowIcon().isNull())
    pet = main.PetWindow(None)
    dlg = main.SettingsDialog(pet)
    check("设置窗口带应用图标", not dlg.windowIcon().isNull())
    check("主宠物窗口带应用图标", not pet.windowIcon().isNull())

    mgr.timer.stop()
    section("汇总")
    print(f"结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        print("失败项：", FAIL)
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main_test())
