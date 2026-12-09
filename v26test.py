# -*- coding: utf-8 -*-
"""
草地牛 v2.4.2 专项自测（离屏，不弹窗、不写真实配置）

覆盖：五子棋棋盘放大 / 尺寸档位 / 滚轮缩放 / 小屏幕自适应 /
      放大后坐标、棋子、命中与窗口布局。
运行： python v26test.py
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tempfile

ROOT = os.path.join(tempfile.gettempdir(), "grasscow_v26test")
shutil.rmtree(ROOT, ignore_errors=True)
os.makedirs(ROOT, exist_ok=True)
os.environ["APPDATA"] = os.path.join(ROOT, "appdata")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtGui import QImage, QPixmap, QWheelEvent
from PySide6.QtWidgets import QApplication, QTextBrowser, QWidget

app = QApplication([])

import main
import net_ui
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


def digest(pm: QPixmap) -> str:
    im = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
    return hashlib.md5(bytes(im.bits())).hexdigest()


class FakeCfg(dict):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.saved = 0

    def save(self):
        self.saved += 1


class FakePet(QWidget):
    def __init__(self):
        super().__init__()
        self.netmgr = None
        self.tray = None
        self.said = []
        self.skin = "cow"
        self.size_px = 160

    def say(self, text):
        self.said.append(text)

    def update_level_badge(self):
        pass

    def show_settings(self):
        pass


def make_mgr(board_size=None):
    cfg = FakeCfg({
        "pet_name": "测试牛", "nick": "本机", "net_enabled": False,
        "room_code": "", "show_level_badge": True, "badge_opacity": 88,
        "auto_accept_files": False, "auto_visit": False, "accept_visit": True,
        "visit_interval": 20, "visit_minutes": 20, "show_guest": True,
        "skin": "cow", "allow_pairing": True,
    })
    if board_size is not None:
        cfg["gomoku_board_size"] = board_size
    pet = FakePet()
    mgr = net_ui.NetManager(pet, cfg, log=lambda s: None,
                            base_dir=os.path.join(ROOT, "mgr"))
    pet.netmgr = mgr
    return mgr, cfg


def wheel(board, dy=120):
    ev = QWheelEvent(QPointF(20, 20), QPointF(20, 20),
                     QPoint(0, 0), QPoint(0, dy),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    board.wheelEvent(ev)


def run():
    section("1. 版本与棋盘尺寸常量")
    ver = tuple(int(x) for x in main.APP_VER.split("."))
    check("版本号不低于 2.4.2", ver >= (2, 4, 2), main.APP_VER)
    check("配置默认棋盘 600px",
          main.DEFAULTS.get("gomoku_board_size") == 600)
    check("四档尺寸可用且默认在其中",
          len(net_ui.GOMOKU_BOARD_SIZES) == 4 and
          net_ui.GOMOKU_BOARD_DEFAULT in net_ui.GOMOKU_BOARD_SIZES,
          str(net_ui.GOMOKU_BOARD_SIZES))
    check("尺寸范围 420~820",
          net_ui.GOMOKU_BOARD_MIN == 420 and net_ui.GOMOKU_BOARD_MAX == 820)

    mgr, cfg = make_mgr()
    section("2. 棋盘放大与绘制同比放大")
    board = net_ui.GomokuBoard(mgr)
    old = net_ui.GomokuBoard(mgr, size=420)
    m0, cell0, n0 = old._geom()
    m1, cell1, n1 = board._geom()
    check("默认棋盘 600px 且为正方形",
          board.width() == 600 and board.height() == 600,
          f"size={board.width()}")
    check("每格比旧版 420px 明显更大",
          cell1 > cell0 * 1.4, f"{cell0:.1f}px -> {cell1:.1f}px")
    check("坐标留白随棋盘放大", m1 > m0, f"{m0} -> {m1}")
    check("15 路 / 五眼 / A~O 不变",
          n1 == 15 and board.STARS == ((3, 3), (3, 11), (11, 3), (11, 11), (7, 7))
          and len(board.COLS) == 15)

    g = social.GomokuGame("v26", "dev-a", "dev-b")
    for x, y in ((7, 7), (6, 6), (8, 7), (9, 6), (9, 7)):
        g.place(g.turn, x, y)
    board.set_game(g)
    shot = board.grab()
    check("放大后的棋盘能离屏绘制",
          not shot.isNull() and shot.width() == 600 and
          digest(shot) != digest(QPixmap(600, 600)))
    check("放大后落子吸附仍准确",
          board._at(QPointF(m1 + 2 * cell1, m1 + 3 * cell1)) == (2, 3) and
          board._at(QPointF(m1 + 2.5 * cell1, m1 + 3.5 * cell1)) is None)

    cells = []
    for px in (480, 600, 680, 760):
        board.set_board_size(px)
        cells.append(board._geom()[1])
    check("格距随档位递增", all(a < b for a, b in zip(cells, cells[1:])),
          " / ".join(f"{c:.1f}" for c in cells))
    check("尺寸被限制在 420~820",
          board.set_board_size(100) == 420 and board.set_board_size(9999) == 820)

    section("3. 对战面板档位 / 滚轮 / 窗口自适应")
    pw = mgr.get_window("pk")
    check("棋盘初始尺寸读取配置缺省 600", pw.board.width() == 600)
    check("尺寸下拉含四档 + 自定义",
          pw.cb_board.count() == 5 and
          [pw.cb_board.itemData(i) for i in range(4)] == list(net_ui.GOMOKU_BOARD_SIZES)
          and pw.cb_board.itemData(4) == 0)
    check("下拉初始选中标准档", pw.cb_board.currentData() == 600)
    check("离屏环境不做屏幕收敛",
          pw._headless() and pw._screen_cap() == 0)

    pw._set_game("gomoku")
    check("切到五子棋后窗口跟着放大",
          pw.stack.currentIndex() == 1 and pw.width() >= 600 + 100 and
          pw.height() >= 600 + 200,
          f"window={pw.width()}x{pw.height()} board={pw.board.width()}")
    check("五子棋模式压缩规则与战报",
          not pw.rule.isVisibleTo(pw) and pw.report.height() == 72)

    idx_big = pw.cb_board.findData(760)
    pw.cb_board.setCurrentIndex(idx_big)
    check("选「超大」后棋盘与窗口同步放大",
          pw.board.width() == 760 and pw.width() >= 760 + 100 and
          pw.height() >= 760 + 200,
          f"window={pw.width()}x{pw.height()}")
    check("档位写入配置", cfg.get("gomoku_board_size") == 760 and cfg.saved >= 1)

    before = pw.board.width()
    wheel(pw.board, 120)
    check("棋盘滚轮向上放大 40px", pw.board.width() == min(820, before + 40),
          f"{before} -> {pw.board.width()}")
    check("滚轮缩放同步自定义档与配置",
          pw.cb_board.currentData() == 0 and
          "自定义" in pw.cb_board.currentText() and
          cfg.get("gomoku_board_size") == pw.board.width())
    wheel(pw.board, -120)
    check("滚轮向下缩小回原尺寸", pw.board.width() == before,
          f"-> {pw.board.width()}")

    orig_cap = net_ui.PkWindow._screen_cap
    try:
        net_ui.PkWindow._screen_cap = classmethod(lambda cls: 500)
        got = pw.apply_board_size(760)
        check("小屏幕自动收敛到放得下的尺寸", got == 500 and pw.board.width() == 500,
              f"board={pw.board.width()}")
        check("仍记住用户首选的大尺寸", cfg.get("gomoku_board_size") == 760)
    finally:
        net_ui.PkWindow._screen_cap = orig_cap
    pw.apply_board_size(600, save=False)
    check("恢复默认档位后棋盘正常", pw.board.width() == 600)

    mgr2, cfg2 = make_mgr(board_size=680)
    pw2 = mgr2.get_window("pk")
    check("新建面板能读回用户保存的档位",
          pw2.board.width() == 680 and pw2.cb_board.currentData() == 680)
    mgr2.timer.stop()

    section("4. 文案与兼容")
    pet = main.PetWindow(None)
    dlg = main.SettingsDialog(pet)
    help_page = dlg.page_help()
    tb = help_page.findChild(QTextBrowser)
    html = tb.toHtml() if tb else ""
    check("帮助页说明棋盘放大与滚轮缩放",
          "600px" in html and "滚轮缩放" in html)
    old.set_game(g)
    check("旧配置 420px 仍能正常绘制（向后兼容）",
          not old.grab().isNull() and old._geom()[2] == 15)

    for t in (pet.frame_timer, pet.auto_timer, pet.walk_timer,
              pet.click_timer, pet.follow_timer, pet.bubble._timer, mgr.timer):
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
