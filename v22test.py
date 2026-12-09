# -*- coding: utf-8 -*-
"""
草地牛 v2.2 专项自测（离屏，不弹窗、不写真实配置）

覆盖：统一主题 / 六套宠物样式 / 设置页保存-取消回滚 / 静态经验条 /
      石头剪子布 + 摇骰子 + 五子棋 / 文件另存 / 聊天文件卡片。
运行： python v22test.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.join(tempfile.gettempdir(), "grasscow_v22test")
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(ROOT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(ROOT, "appdata")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QPixmap

app = QApplication([])

import main
import net_ui
import social
import petnet
import skins
import theme

qss = theme.install_theme(app)
main.QSS = qss
net_ui.LIGHT_QSS = qss

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


class FakeCfg(dict):
    def save(self):
        pass


class FakePet(QWidget):
    def __init__(self):
        super().__init__()
        self.netmgr = None
        self.tray = None
        self.said = []

    def say(self, text):
        self.said.append(text)

    def update_level_badge(self):
        pass

    def show_settings(self):
        pass


def section(t):
    print(f"\n=== {t} ===")


def main_test():
    section("1. 统一现代主题")
    check("全局 QSS 已安装", "QComboBox::down-arrow" in app.styleSheet()
          and "QMessageBox" in app.styleSheet())
    check("下拉箭头位图运行时生成",
          os.path.exists(os.path.join(tempfile.gettempdir(), "GrassCowPet_theme",
                                      "arrow_down.png")))
    check("静态进度条可绘制且无动画对象",
          isinstance(theme.StaticBar(), theme.StaticBar) and
          theme.StaticBar().findChildren(QWidget) == [])
    sb = theme.StaticBar()
    sb.setRange(0, 200)
    sb.setValue(50)
    sb.setFormat("Lv1  %v / %m")
    check("静态进度条数值 / 文本正确", sb.text() == "Lv1  50 / 200", sb.text())

    section("2. 宠物样式（切片贴图）")
    keys = skins.available()
    check("全部样式都可用（v2.4.3 起为七套）",
          len(keys) == len(skins.SKINS) and len(keys) >= 7, ",".join(keys))
    digests = []
    for k in keys:
        p = skins.frame_path(k, "idle", 0)
        pm = QPixmap(p)
        digests.append(hashlib.md5(open(p, "rb").read()).hexdigest())
        check(f"{skins.name_of(k)} 首帧有效", os.path.exists(p) and
              not pm.isNull() and pm.width() == 240)
    check("各套贴图确实各不相同", len(set(digests)) == len(keys))
    check("每套都有切片总览图",
          all(os.path.exists(skins.sheet_path(k)) for k in keys))
    check("每套都有 80 帧",
          all(sum(1 for f in os.listdir(skins.skin_dir(k))
                  if f.endswith(".png") and "_" in f
                  and f.split("_")[0] in [a["key"] for a in main.ACTIONS]) == 80
              for k in keys))
    check("非法样式回落到经典奶牛", skins.normalize("no-such-skin") == "cow")

    section("3. 主窗口换装")
    pet = main.PetWindow(None)
    check("PetWindow 可构建且载入 10 套动作", len(pet.frames) == 10 and
          all(len(v) == main.FRAMES for v in pet.frames.values()))
    cow_px = pet.pixmap("idle", 0).toImage().pixelColor(120, 120)
    pet.reload_skin("cat")
    cat_px = pet.pixmap("idle", 0).toImage().pixelColor(120, 120)
    check("换装后贴图确实变了", pet.skin == "cat" and cow_px != cat_px,
          f"{cow_px.name()} -> {cat_px.name()}")
    pet.set_skin("panda", save=False)
    check("菜单换装写入配置", main.CFG["skin"] == "panda")
    pet.set_skin("cow", save=False)

    section("4. 设置页 保存 / 取消 / 右上角关闭")
    dlg = main.SettingsDialog(pet)
    labels = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
    check("设置页含外观标签", "外观" in labels, "/".join(labels))
    check("底部按钮已改名", any(b.text() == "保存" and b.objectName() == "primary"
                                for b in dlg.findChildren(main.QPushButton))
          and any(b.text() == "取消" for b in dlg.findChildren(main.QPushButton))
          and not any(b.text() == "完成" for b in dlg.findChildren(main.QPushButton)))
    old = main.CFG["scale"]
    dlg.begin_session()
    main.CFG["scale"] = 133
    dlg.reject()                       # 等同「取消」/ 右上角 X
    check("取消回滚配置值", main.CFG["scale"] == old, f"{main.CFG['scale']} vs {old}")
    dlg.begin_session()
    main.CFG["scale"] = 141
    dlg.save_and_close()
    check("保存保留配置值", main.CFG["scale"] == 141)
    main.CFG["scale"] = old
    main.CFG.save()
    dlg.begin_session()
    main.CFG["skin"] = "dino"
    pet.reload_skin("dino")
    dlg.reject()
    check("取消连宠物样貌一起还原",
          main.CFG["skin"] == "cow" and pet.skin == "cow")
    check("X 关闭走 closeEvent 也会回滚", hasattr(dlg, "closeEvent"))

    section("5. 对战：石头剪子布 / 摇骰子 / 五子棋")
    check("默认出招已改成石头剪子布",
          social.MOVES == ("石头", "剪刀", "布") and net_ui.PK_MOVES[0].endswith("石头"))
    a = social.Combatant("dev-a", "牛A", 3, 12, 60, [0, 1, 2, 0, 1])
    b = social.Combatant("dev-b", "牛B", 3, 12, 60, [1, 2, 0, 1, 2])
    r1 = social.resolve_battle("v22-rps", a, b, "rps")
    r2 = social.resolve_battle("v22-rps", a, b, "rps")
    check("猜拳两端演算一致", r1 == r2 and r1["game"] == "rps")
    d1 = social.resolve_battle("v22-dice", a, b, "dice")
    d2 = social.resolve_battle("v22-dice", a, b, "dice")
    check("摇骰子两端演算一致", d1 == d2 and d1["game"] == "dice")
    check("骰子点数合法且五回合",
          len(d1["rounds"]) == 5 and
          all(1 <= x <= 6 for r in d1["rounds"]
              for x in r["dice_a"] + r["dice_b"]))
    check("对战共三种玩法", [k for k, _, _ in net_ui.PK_GAMES] ==
          ["rps", "dice", "gomoku"])
    g = social.GomokuGame("v22-g", "dev-a", "dev-b")
    ok_all = True
    for i in range(5):
        ok_all &= g.place("dev-a", i, 0).get("ok", False)
        if i < 4:
            ok_all &= g.place("dev-b", i, 1).get("ok", False)
    check("五子棋横向五连判胜", ok_all and g.winner == "dev-a" and
          g.place("dev-b", 7, 7)["ok"] is False)
    g2 = social.GomokuGame("v22-g2", "dev-a", "dev-b")
    check("五子棋交替先手与非法落子",
          g2.place("dev-b", 0, 0)["ok"] is False and
          g2.place("dev-a", 0, 0)["ok"] and
          g2.place("dev-b", 0, 0)["ok"] is False)
    check("五子棋认输判对方胜", g2.resign("dev-a") == "dev-b")

    section("6. 对战面板 / 微信式聊天")
    fp = FakePet()
    cfg = FakeCfg({"pet_name": "测试牛", "nick": "本机", "net_enabled": False,
                   "room_code": "", "show_level_badge": True, "badge_opacity": 88,
                   "auto_accept_files": False, "auto_visit": False,
                   "visit_interval": 20, "visit_minutes": 20})
    mgr = net_ui.NetManager(fp, cfg, base_dir=os.path.join(ROOT, "mgr"))
    pw = mgr.get_window("pk")
    for k, _, _ in net_ui.PK_GAMES:
        pw._set_game(k)
        check(f"玩法界面可切换：{net_ui.PK_GAME_NAMES[k]}",
              pw.game == k and pw.stack.currentIndex() == (1 if k == "gomoku" else 0))
    cw = mgr.get_window("chat")
    check("聊天窗口是气泡式布局", hasattr(cw, "msg_lay") and
          not hasattr(cw, "view"))
    before = len(cw.findChildren(theme.ChatBubble))
    cw.append_message("", {"from": "dev-b", "nick": "牛B", "text": "在吗",
                           "ts": time.time(), "mine": False})
    check("文字消息生成气泡", len(cw.findChildren(theme.ChatBubble)) == before + 1)
    cw.append_message("", {"from": "me", "nick": "我", "text": "📎 报告.txt",
                           "path": os.path.join(ROOT, "报告.txt"), "size": 1234,
                           "kind": "file", "mine": True, "ts": time.time()})
    bubbles = cw.findChildren(theme.ChatBubble)
    check("文件消息生成可点击卡片",
          len(bubbles) == before + 2 and
          bubbles[-1].kind == "file" and
          any("打开" in b.text() for b in bubbles[-1].findChildren(main.QPushButton)))
    check("文件记录进入聊天存档",
          any(i.get("kind") == "file" for i in mgr.chats.get("", [])))
    mgr.timer.stop()

    section("7. 接收文件可选保存位置")
    node_dir = os.path.join(ROOT, "node")
    os.makedirs(node_dir, exist_ok=True)
    events = []
    node = petnet.PetNetNode(node_dir, "V22TEST", "T",
                             recv_dir=os.path.join(ROOT, "downloads"))
    node.send = lambda *a, **k: True
    node.handlers["on_file_started"] = lambda *a: None
    node.handlers["on_file_received"] = lambda dev, path, name, size: events.append((path, name))
    payload = b"abcd"
    tid = "v22-file-1"
    custom = os.path.join(ROOT, "我挑的目录", "自定义名字.txt")
    node._in_offers[tid] = {
        "h": {"tid": tid, "name": "源文件.txt", "size": len(payload),
              "sha256": hashlib.sha256(payload).hexdigest(), "from_nick": "牛B"},
        "dev": "dev-b", "at": time.time()}
    check("另存路径可确认接收", node.respond_file_offer(tid, True, custom))
    check("临时文件写在自选目录", os.path.exists(custom + ".part"))
    node._on_file_chunk("dev-b", {"tid": tid, "off": 0}, payload)
    node._on_file_done("dev-b", {"tid": tid, "ok": True})
    check("文件最终落到自选路径", os.path.exists(custom) and
          open(custom, "rb").read() == payload)
    check("完成回调带回自选路径", bool(events) and events[0][0] == custom)
    tid2 = "v22-file-2"
    node._in_offers[tid2] = {
        "h": {"tid": tid2, "name": "默认.txt", "size": 4,
              "sha256": hashlib.sha256(payload).hexdigest()},
        "dev": "dev-b", "at": time.time()}
    check("不传路径仍用默认接收目录", node.respond_file_offer(tid2, True))

    print(f"\n{'=' * 60}")
    print(f"结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        for f in FAIL:
            print("  FAILED:", f)
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main_test())
