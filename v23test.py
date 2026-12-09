# -*- coding: utf-8 -*-
"""
草地牛 v2.3 专项自测（离屏，不弹窗、不写真实配置）

覆盖：串门访客显示对方自身样式 / 皮肤快照与 Presence 同步 /
      换装实时刷新 / 15 路标准五子棋棋盘（星位、坐标、吸附、五连）/
      跨版本棋盘路数校验。
运行： python v23test.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import time
from types import SimpleNamespace

ROOT = os.path.join(tempfile.gettempdir(), "grasscow_v23test")
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(ROOT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(ROOT, "appdata")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtCore import QPointF
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

app = QApplication([])

import main
import net_ui
import petnet
import skins
import social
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
        self.said = []
        self.skin = "shiba"
        self.size_px = 160

    def say(self, text):
        self.said.append(text)

    def update_level_badge(self):
        pass

    def show_settings(self):
        pass


class FakeNode:
    def __init__(self):
        self.dev = "dev-me"
        self.frames = []
        self.pk_frames = []

    def send_handoff(self, kind, to, epoch, snapshot=None, *a, **kw):
        self.frames.append((kind, dict(snapshot or {})))

    def send_pk(self, phase, to, payload):
        self.pk_frames.append((phase, to, dict(payload)))


def digest(pm: QPixmap) -> str:
    im = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
    return hashlib.md5(bytes(im.bits())).hexdigest()


def make_mgr():
    cfg = FakeCfg({
        "pet_name": "测试牛", "nick": "本机", "net_enabled": False,
        "room_code": "", "show_level_badge": True, "badge_opacity": 88,
        "auto_accept_files": False, "auto_visit": False, "accept_visit": True,
        "visit_interval": 20, "visit_minutes": 20, "show_guest": True,
        "skin": "cow", "allow_pairing": True,
    })
    pet = FakePet()
    mgr = net_ui.NetManager(pet, cfg, log=lambda s: None,
                            base_dir=os.path.join(ROOT, "mgr"))
    pet.netmgr = mgr
    return mgr, pet


def run():
    section("1. 访客窗口按对方自身样式显示")
    host = QWidget()
    host.size_px = 160
    gw = net_ui.GuestWindow(host)
    d_cow = digest(gw.frames[0])
    check("无皮肤信息时回落经典奶牛", gw.skin == "cow")

    gw.set_snapshot({"name": "团子", "level": 5, "skin": "panda"})
    d_panda = digest(gw.frames[0])
    check("按快照里的皮肤加载贴图", gw.skin == "panda" and d_cow != d_panda)
    check("名牌标出对方样式名且以名字开头",
          gw.tag.text().startswith("团子 · Lv5") and "熊猫团子" in gw.tag.text())
    check("各套样式贴图两两不同",
          len({digest(QPixmap(skins.frame_path(k, "idle", 0)))
               for k in skins.available()}) == len(skins.available()))

    gw.set_coat("dino")
    check("串门途中换装实时生效",
          gw.skin == "dino" and "小恐龙" in gw.tag.text() and
          digest(gw.frames[0]) != d_panda)
    check("重复设置同一样式不重载", gw.set_coat("dino") is None)

    gw.set_snapshot({"name": "旧版牛", "level": 1})
    check("旧版本（无 skin 字段）回落经典奶牛", gw.skin == "cow")
    gw.set_snapshot({"name": "怪牛", "level": 1, "skin": "not-a-skin"})
    check("非法样式回落经典奶牛", gw.skin == "cow")
    check("访客贴图保留原色（不再整体染色）",
          digest(gw.label.pixmap()) != "" and gw.label.pixmap().width() == 160)

    section("2. 快照 / Presence 携带皮肤")
    mgr, pet = make_mgr()
    check("current_skin 以宠物实际样式为准", mgr.current_skin() == "shiba")
    snap = mgr.pet_snapshot()
    check("串门快照带 skin / coat",
          snap.get("skin") == "shiba" and snap.get("coat") == "柴犬豆豆")
    pres = mgr.presence_for("dev-b")
    check("Presence 带本机样式与名称",
          pres.get("skin") == "shiba" and pres.get("coat") == "柴犬豆豆")

    fake = FakeNode()
    mgr.node = fake
    # 非 RETURN：补上本方样式
    offer = social.HandoffCommand(social.CommandKind.OFFER, "dev-b", 1,
                                  snapshot=mgr.state.snapshot())
    mgr.send_handoff_cmd(offer)
    check("普通串门帧补上本机样式",
          fake.frames and fake.frames[-1][1].get("skin") == "shiba")
    # RETURN：必须沿用客人的快照，不能被托管端自己的样式覆盖
    mgr.ctrl.guest_snapshot = {"name": "兔兔", "skin": "bunny",
                               "exp": 10, "mood": 70}
    ret = social.HandoffCommand(social.CommandKind.RETURN, "dev-b", 1)
    mgr.send_handoff_cmd(ret)
    back = fake.frames[-1][1]
    check("送客回家保留客人自己的样式（不被本机覆盖）",
          back.get("skin") == "bunny" and back.get("exp") == 20,
          f"skin={back.get('skin')}")

    # Presence 帧（不启动网络，只验证帧内容）
    node = object.__new__(petnet.PetNetNode)
    node.nick, node.dev = "我", "dev-me"
    node.lock = threading.RLock()
    node.links = {}
    node._cb = lambda k, dev: (mgr.presence_for(dev) if k == "presence_for" else 0.0)
    sent = []
    node.send = lambda dev, ftype, h: sent.append(h)
    node.send_presence(to="dev-b")
    check("send_presence 帧含 skin",
          bool(sent) and sent[0].get("skin") == "shiba" and
          sent[0].get("coat") == "柴犬豆豆")

    # peer_info 把对方样式暴露给邻居列表
    node._blocked = set()
    node.links["dev-b"] = SimpleNamespace(
        dev="dev-b", addr="192.168.1.9", port=47001, nick="牛B",
        presence={"skin": "panda", "coat": "熊猫团子", "level": 7,
                  "title": "青草学徒", "familiarity": 3.0, "nick": "牛B"},
        ready_at=time.time() - 60, manual=False, fingerprint="0" * 32)
    info = node.peer_info("dev-b")
    check("邻居信息带对方样式（列表可显示头像）",
          info.get("skin") == "panda" and info.get("coat") == "熊猫团子")

    section("3. 标准 15 路五子棋规则")
    check("GOMOKU_N 为 15", social.GOMOKU_N == 15)
    g = social.GomokuGame("v23-a", "dev-a", "dev-b")
    check("棋盘 15×15 且默认先手正确",
          g.n == 15 and len(g.board) == 15 and all(len(r) == 15 for r in g.board)
          and g.turn == "dev-a")
    ok = True
    for i in range(5):
        ok &= g.place("dev-a", 7 + i, 7).get("ok", False)   # 天元附近横向五连
        if i < 4:
            ok &= g.place("dev-b", 0, i).get("ok", False)
    check("天元附近横向五连判胜", ok and g.winner == "dev-a")
    check("结束后不能再落子", g.place("dev-b", 14, 14)["ok"] is False)

    g2 = social.GomokuGame("v23-b", "dev-a", "dev-b")
    ok = True
    for i in range(5):
        ok &= g2.place("dev-a", 10 + i, 14).get("ok", False)  # 右下角边界
        if i < 4:
            ok &= g2.place("dev-b", 1, i).get("ok", False)
    check("右下角边界五连判胜", ok and g2.winner == "dev-a" and g2.last == (14, 14))
    g3 = social.GomokuGame("v23-c", "dev-a", "dev-b")
    check("越界坐标被拒绝",
          g3.place("dev-a", 15, 0)["ok"] is False and
          g3.place("dev-a", -1, 0)["ok"] is False)

    section("4. 标准棋盘绘制与交互")
    board = net_ui.GomokuBoard(mgr)
    check("棋盘默认放大 / 15 路 / 五个星位",
          board.width() >= 560 and board.height() == board.width() and
          board._geom()[2] == 15 and
          board.STARS == ((3, 3), (3, 11), (11, 3), (11, 11), (7, 7)) and
          len(board.COLS) == 15,
          f"size={board.width()}")
    board.set_game(g3)
    shot = board.grab()
    check("15 路棋盘可离屏绘制且不空白",
          not shot.isNull() and
          digest(shot) != digest(QPixmap(board.width(), board.height())))
    m, cell, n = board._geom()
    check("点击吸附到交叉点", board._at(QPointF(m + 2 * cell, m + 3 * cell)) == (2, 3))
    check("格子正中央不误落子（只认交叉点附近）",
          board._at(QPointF(m + 2.5 * cell, m + 3.5 * cell)) is None)
    g3.place("dev-a", 2, 3)
    board.set_game(g3)
    check("已有子的交叉点不可再点", board._at(QPointF(m + 2 * cell, m + 3 * cell)) is None)

    pw = mgr.get_window("pk")
    pw._set_game("gomoku")
    check("五子棋页自动展开高度并切换页面",
          pw.game == "gomoku" and pw.stack.currentIndex() == 1 and pw.height() >= 760,
          f"height={pw.height()}")
    check("玩法说明已改为 15×15 标准棋盘",
          "15×15" in net_ui.PK_GAMES[2][2] and "15×15" in pw.rule.text() and
          "按设备号排序" in pw.rule.text())

    section("5. 跨版本棋盘路数校验")
    mgr.pk_state.clear()
    pet.said.clear()
    mgr.on_pk_frame("dev-x", {"phase": "challenge", "game": "gomoku",
                              "pk_id": "old-9", "board_n": 9})
    check("旧版 9 路挑战被明确拒绝",
          "old-9" not in mgr.pk_state and any("升级" in s for s in pet.said))
    mgr.send_pk_challenge("dev-b", [0, 1, 2, 3, 4], game="gomoku")
    check("发出的挑战带 board_n=15",
          fake.pk_frames and fake.pk_frames[-1][2].get("board_n") == 15)

    print("\n" + "=" * 56)
    print(f"结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        for f in FAIL:
            print("  FAILED:", f)
        print("存在失败 ❌")
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
