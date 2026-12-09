# -*- coding: utf-8 -*-
"""
草地牛 v2.4.1 专项自测（离屏，不弹窗、不写真实配置）

覆盖：对话泡 / 动作面板与宠物共用窗口层级、置顶状态同步、
      Windows Z 序贴附调用（离屏下用桩验证）、宠物隐藏时气泡静默。
运行： python v25test.py
"""
from __future__ import annotations

import os
import shutil
import tempfile

ROOT = os.path.join(tempfile.gettempdir(), "grasscow_v25test")
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(ROOT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(ROOT, "appdata")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QTextBrowser

app = QApplication([])
app.setWindowIcon(QIcon(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "assets", "cow.ico")))

import main
import theme

main.QSS = theme.install_theme(app)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


def section(t):
    print(f"\n=== {t} ===")


def has_top(w) -> bool:
    return bool(int(w.windowFlags()) & int(Qt.WindowStaysOnTopHint))


class ProbeBubble(main.Bubble):
    """记录 raise_ 次数，验证贴附宠物成功后不再提到全局最顶。"""

    def __init__(self, owner):
        super().__init__(owner)
        self.raise_count = 0

    def raise_(self):
        self.raise_count += 1


def run():
    section("1. 版本与层级基础设施")
    ver = tuple(int(x) for x in main.APP_VER.split("."))
    check("版本号不低于 2.4.1", ver >= (2, 4, 1), main.APP_VER)
    check("离屏环境跳过 Win32 Z 序调用", not main.native_layer_ready())
    check("气泡默认不再写死置顶",
          not (int(main.Bubble().windowFlags()) & int(Qt.WindowStaysOnTopHint)))

    section("2. 宠物与附属窗口同层")
    pet = main.PetWindow(None)
    check("默认宠物置顶", has_top(pet))
    check("默认气泡跟随置顶", has_top(pet.bubble))
    check("默认动作面板跟随置顶", has_top(pet.dock))
    check("气泡 owner 指向宠物", pet.bubble._owner is pet)
    check("动作面板 owner 指向宠物", pet.dock.pet is pet)
    check("气泡仍为鼠标穿透窗口",
          bool(int(pet.bubble.windowFlags()) & int(Qt.WindowTransparentForInput)))

    main.CFG["always_on_top"] = False
    pet.apply_top_flag()
    check("关闭置顶后宠物不再置顶", not has_top(pet))
    check("关闭置顶后气泡不再置顶", not has_top(pet.bubble))
    check("关闭置顶后动作面板不再置顶", not has_top(pet.dock))

    main.CFG["always_on_top"] = True
    pet.apply_top_flag()
    check("重新置顶后气泡与面板同步", has_top(pet.bubble) and has_top(pet.dock))

    section("3. Z 序贴附（离屏桩）")
    calls = []
    orig_bind, orig_stack = main.bind_layer_owner, main.stack_on_owner
    main.bind_layer_owner = lambda c, o: calls.append(("bind", c, o)) or True
    main.stack_on_owner = lambda c, o: calls.append(("stack", c, o)) or True
    try:
        pet.show()
        pet.apply_top_flag()
        pet.say("层级测试")
        check("说话时气泡可见", pet.bubble.isVisible())
        check("说话时把气泡贴到宠物上方",
              any(k == "stack" and c is pet.bubble and o is pet for k, c, o in calls))
        check("同步层级时绑定气泡 owner",
              sum(1 for k, c, o in calls
                  if k == "bind" and c is pet.bubble and o is pet) >= 2)
        check("同步层级时绑定动作面板 owner",
              any(k == "bind" and c is pet.dock and o is pet for k, c, o in calls))
    finally:
        main.bind_layer_owner, main.stack_on_owner = orig_bind, orig_stack

    probe = ProbeBubble(pet)
    try:
        main.stack_on_owner = lambda c, o: True
        probe.stack()
        check("贴附成功时不再 raise_ 到全局最顶", probe.raise_count == 0)
        main.stack_on_owner = lambda c, o: False
        probe.stack()
        check("无原生句柄时退化成成对提升", probe.raise_count >= 1)
    finally:
        main.stack_on_owner = orig_stack

    section("4. 隐藏 / 串门时不再冒出气泡")
    pet.say("正常台词")
    check("宠物可见时正常说话", pet.bubble.isVisible())
    pet.hide()
    pet.say("隐藏时不该冒出来")
    check("宠物隐藏时不弹气泡", not pet.bubble.isVisible())
    pet.bubble._timer.start(5000)
    pet.bubble.say("直接调用也要拦住", pet.frameGeometry())
    check("owner 隐藏时气泡自身也静默",
          not pet.bubble.isVisible() and not pet.bubble._timer.isActive())
    pet.show()
    pet.say("我回来啦~")
    check("宠物重新出现后气泡恢复正常", pet.bubble.isVisible())

    main.CFG["always_on_top"] = False
    pet.bubble.show()
    pet.apply_top_flag()
    check("切换层级时已显示的气泡不会丢失",
          pet.bubble.isVisible() and not has_top(pet.bubble))

    section("5. 帮助页文案")
    dlg = main.SettingsDialog(pet)
    help_page = dlg.page_help()
    tb = help_page.findChild(QTextBrowser)
    check("帮助页说明窗口层级", tb is not None and "窗口层级" in tb.toHtml())

    for t in (pet.frame_timer, pet.auto_timer, pet.walk_timer,
              pet.click_timer, pet.follow_timer, pet.bubble._timer):
        try:
            t.stop()
        except Exception:
            pass

    section("汇总")
    print(f"结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        print("失败项：", FAIL)
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
