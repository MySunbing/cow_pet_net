# -*- coding: utf-8 -*-
"""
草地牛 · 联机 UI 与业务粘合层

职责：
  · NetBridge：把网络线程回调转成 Qt 信号（跨线程自动排队）
  · NetManager：等级状态、网络节点、串门状态机、PK、自动串门、聊天存档
  · 各种窗口：邻居 / 群聊私聊 / PK / 等级 / 文件接收 / 访客 / 诊断
  · 给 main.py 提供的挂载函数：build_network_page / build_level_page /
    extend_pet_menu / extend_tray_menu / handle_hotkey
"""
from __future__ import annotations

import os
import random
import sys
import time

from PySide6.QtCore import Qt, QObject, Signal, QTimer, QSize, QPoint, QPointF, QRectF
from PySide6.QtGui import (QPixmap, QPainter, QColor, QFont, QIcon, QFontMetrics,
                           QTextCursor, QBrush, QIntValidator, QPen,
                           QLinearGradient, QRadialGradient, QGuiApplication)
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton,
                               QVBoxLayout, QHBoxLayout,
                               QGridLayout, QGroupBox, QListWidget, QListWidgetItem,
                               QLineEdit, QTextBrowser, QTextEdit, QCheckBox, QComboBox,
                               QSpinBox, QSlider, QProgressBar, QFileDialog, QMessageBox,
                               QDialog, QMenu, QTabWidget, QFrame, QSplitter,
                               QInputDialog, QToolButton, QSizePolicy, QScrollArea,
                               QStackedWidget)

import cowlevel
import petnet
import skins
import social
import theme
from theme import StaticBar, ChatBubble, ConvRow

# ---------------------------------------------------------------------------
# 资源 / 路径
# ---------------------------------------------------------------------------

def res(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", rel)


def app_icon() -> QIcon:
    """所有窗口统一使用草地牛应用图标（兼容源码运行与 PyInstaller）。"""
    return QIcon(res("cow.ico"))


def avatar_source(skin: str | None) -> str:
    """按皮肤 key 取圆形头像用的宠物贴图；无效 key 回落经典奶牛。"""
    return skins.icon_path(skins.normalize(skin or skins.DEFAULT_SKIN))


def cfg_dir() -> str:
    d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "GrassCowPet")
    os.makedirs(d, exist_ok=True)
    return d


# 全局统一现代主题（main() 启动后会替换成带运行时箭头位图的完整版）
LIGHT_QSS = theme.current_qss()

STICKERS = ["哞~", "吃草中", "摸鱼", "犯困", "开心", "生气", "加油", "笔芯"]
SOCIAL_LABELS = [("feed", "喂一把草"), ("pet", "摸摸头"),
                 ("play", "一起玩"), ("poke", "戳一下"), ("gift", "送礼物")]

# ---- v2.2 对战玩法 ----
PK_MOVES = ["石头", "剪刀", "布"]                 # 0 石头 > 1 剪刀 > 2 布 > 0 石头
PK_GAMES = [
    ("rps", "石头剪子布", "五回合出招，石头 > 剪刀 > 布 > 石头"),
    ("dice", "摇骰子", "五回合各摇两颗骰子，点数高者得分"),
    ("gomoku", "五子棋", "15×15 标准棋盘（星位 / 天元 / 坐标），黑棋先手，先连五子者胜"),
]
PK_GAME_NAMES = dict((k, n) for k, n, _ in PK_GAMES)
FILE_ICON = "[文件]"

# ---- v2.4.2 五子棋棋盘尺寸 ----
# 旧版固定 420px，15 路每格只有约 26px，坐标与棋子都偏小、不好看清。
# 现在默认 600px（每格约 37px），并可随时切换档位或在棋盘上滚轮微调。
GOMOKU_BOARD_SIZES = (480, 600, 680, 760)      # 紧凑 / 标准 / 大 / 超大
GOMOKU_BOARD_DEFAULT = 600
GOMOKU_BOARD_MIN, GOMOKU_BOARD_MAX = 420, 820
GOMOKU_WINDOW_EXTRA_W = 160                    # 棋盘左右留白 + 窗口边距
GOMOKU_WINDOW_EXTRA_H = 300                    # 标题 / 玩法 / 状态 / 工具行 / 按钮 / 战报


def hms(ts) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(int(ts)))
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Qt 信号桥
# ---------------------------------------------------------------------------

class NetBridge(QObject):
    peer_ready = Signal(str, str, dict)
    peer_lost = Signal(str, str)
    peer_seen = Signal(str, str)
    presence = Signal(str, dict)
    chat = Signal(str, dict)
    sticker = Signal(str, dict)
    note = Signal(str, dict)
    social_in = Signal(str, dict)
    social_ack = Signal(str, dict)
    handoff = Signal(str, dict)
    pk = Signal(str, dict)
    file_offer = Signal(str, dict)
    offer_expired = Signal(str)
    file_started = Signal(str, str, int)
    file_progress = Signal(str, int, int)
    file_received = Signal(str, str, str, int)
    file_sent = Signal(str, str, int)
    file_error = Signal(str, str)
    connect_failed = Signal(str, str)
    log = Signal(str)
    refresh = Signal()


# ---------------------------------------------------------------------------
# 访客窗口：托管别人家的牛
# ---------------------------------------------------------------------------

def tinted(pm: QPixmap, color: QColor, alpha: int = 34) -> QPixmap:
    out = QPixmap(pm.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, pm)
    p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
    c = QColor(color)
    c.setAlpha(alpha)
    p.fillRect(out.rect(), c)
    p.end()
    return out


TINTS = [QColor("#8ecae6"), QColor("#a8dadc"), QColor("#ffd6a5"),
         QColor("#caffbf"), QColor("#bdb2ff"), QColor("#ffadad")]


class GuestWindow(QWidget):
    """来访的宠物：独立透明置顶窗口，带名字牌，可拖动。

    v2.3 起按来访者自己的样式贴图显示，而不是拿本机的奶牛帧染色 ——
    多台设备串门时一眼就能分清谁是谁。旧版本不带 skin 字段时回落经典奶牛。
    """

    def __init__(self, host: QWidget):
        super().__init__()
        self.host = host
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setWindowTitle("来访的宠物")
        self.setWindowIcon(app_icon())
        self.skin = skins.DEFAULT_SKIN
        self.frames: list[QPixmap] = []
        self.load_skin(self.skin, force=True)
        self.tint = TINTS[0]
        self.idx = 0
        self.size_px = host.size_px
        self.label = QLabel(self)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setAttribute(Qt.WA_TranslucentBackground)
        self.tag = QLabel("来访的宠物", self)
        self.tag.setAlignment(Qt.AlignCenter)
        self._style_tag()
        self.hint = QLabel("右键可送客", self)
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setStyleSheet(
            "background: rgba(255,255,255,205); color:#5a6a80;"
            "border-radius:7px; padding:1px 7px; font-size:10px;")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._next)
        self.timer.start(140)
        self._drag = False
        self._off = QPoint()
        self.resize(self.size_px, self.size_px + 62)
        self._layout()
        self._next()

    def _style_tag(self):
        c = self.tint.name()
        self.tag.setStyleSheet(
            "background: rgba(255,255,255,232); color:#2b6cb0;"
            f"border:1px solid {c}; border-left:4px solid {c};"
            "border-radius:9px; padding:3px 9px; font-size:11px; font-weight:bold;")

    def load_skin(self, key: str, force: bool = False) -> bool:
        """切到指定皮肤的 idle 逐帧贴图；返回是否真的换了。"""
        k = skins.normalize(key)
        if k == self.skin and self.frames and not force:
            return False
        self.skin = k
        frames = [QPixmap(skins.frame_path(k, "idle", i)) for i in range(8)]
        if any(pm.isNull() for pm in frames):     # 打包缺资源时不至于空白
            frames = [QPixmap(res(f"idle_{i:02d}.png")) for i in range(8)]
        self.frames = frames
        if hasattr(self, "label"):
            self._next()
        return True

    def set_coat(self, key: str):
        """串门途中对方换了样貌：名牌和贴图一起实时跟着变。"""
        if not self.load_skin(key):
            return
        first = self.tag.text().split("<br>")[0]
        self._write_tag(first, skins.name_of(self.skin))
        self._layout()

    def _write_tag(self, first: str, coat: str):
        self.tag.setText(
            f"{first}<br><span style='font-size:10px; color:#7A8494; font-weight:normal;'>"
            f"{coat} · 来做客</span>")

    def _layout(self):
        self.tag.adjustSize()
        self.hint.adjustSize()
        w = max(self.size_px, self.tag.width() + 14, self.hint.width() + 14)
        self.resize(w, self.size_px + 62)
        self.label.setGeometry((self.width() - self.size_px) // 2, 0,
                               self.size_px, self.size_px)
        self.tag.move((self.width() - self.tag.width()) // 2, self.size_px - 4)
        self._place_hint()

    def _place_hint(self):
        self.hint.adjustSize()
        self.hint.move(max(0, (self.width() - self.hint.width()) // 2),
                       self.size_px + 34)

    def set_status(self, text: str):
        short = text if len(text) <= 24 else text[:23] + "…"
        self.hint.setText(short)
        self._place_hint()

    def set_snapshot(self, snap: dict):
        self.load_skin(snap.get("skin") or skins.DEFAULT_SKIN)
        name = snap.get("name") or "来访的牛"
        lv = int(snap.get("level", 1))
        title = snap.get("title") or cowlevel.level_title(lv)
        self.tint = TINTS[(lv - 1) % len(TINTS)]
        self._style_tag()
        self._write_tag(f"{name} · Lv{lv} {title}", skins.name_of(self.skin))
        self._layout()
        self._next()

    def _next(self):
        if not self.frames:
            return
        self.idx = (self.idx + 1) % len(self.frames)
        pm = self.frames[self.idx].scaled(self.size_px, self.size_px,
                                          Qt.KeepAspectRatio, Qt.SmoothTransformation)
        # 保留对端原本的配色，不再整体染色，否则换装也看不出来
        self.label.setPixmap(pm)

    def popup(self, at: QPoint):
        self.move(at)
        self.show()
        self.raise_()

    # 拖拽
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = True
            self._off = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag:
            self.move(e.globalPosition().toPoint() - self._off)

    def mouseReleaseEvent(self, e):
        self._drag = False

    def contextMenuEvent(self, e):
        """在来访的牛身上点右键：看剩余时间、延长、送客。"""
        mgr = getattr(self.host, "netmgr", None)
        if not mgr:
            return
        m = QMenu(self)
        m.setStyleSheet(LIGHT_QSS)
        head = m.addAction(mgr.visit_status())
        head.setEnabled(False)
        m.addSeparator()
        m.addAction("延长 10 分钟", lambda: mgr.extend_visit(10))
        m.addAction("把 Ta 赶回去", mgr.evict_guest)
        if mgr.is_away:
            m.addAction("召回我的牛", mgr.recall_pet)
        m.addSeparator()
        m.addAction("邻居列表…", mgr.show_neighbors)
        try:
            m.exec(e.globalPosition().toPoint())
        except AttributeError:
            m.exec(e.globalPos())


# ---------------------------------------------------------------------------
# 业务粘合
# ---------------------------------------------------------------------------

class NetManager(QObject):
    def __init__(self, pet, cfg, log=None, base_dir=None):
        super().__init__()
        self.pet = pet
        self.cfg = cfg
        self.base = base_dir or cfg_dir()      # 可注入，便于同机多实例自测
        self.log_fn = log or (lambda s: None)
        self.bridge = NetBridge()
        self.state = cowlevel.PetState(os.path.join(self.base, "petstate.json"))
        self.state.name = cfg["pet_name"] or "草地牛"
        self.node: petnet.PetNetNode | None = None
        self.ctrl = social.HandoffController("", "", log=self.emit_log)
        self.windows: dict[str, QWidget] = {}
        self.guest: GuestWindow | None = None
        self.chats: dict[str, list[dict]] = {"": []}   # "" = 大厅
        self.unread: dict[str, int] = {}
        self.pending_prompts: dict[str, QDialog] = {}
        self.pk_state: dict = {}
        self._last_visit = 0.0
        self._last_presence_bump: dict[str, float] = {}
        self._last_exp_minute = int(time.time() // 60)
        self._file_progress: dict[str, QProgressBar] = {}
        # v2.1：外出静默与可调串门时长
        self._away_notices: list[tuple[str, str]] = []
        self._recall_at = 0.0
        self._stay_deadline = 0.0        # 访客侧估算的回家时刻（真正计时在托管端）
        self._last_countdown = -1

        b = self.bridge
        b.peer_ready.connect(self.on_peer_ready)
        b.peer_lost.connect(self.on_peer_lost)
        b.presence.connect(self.on_presence)
        b.chat.connect(self.on_chat)
        b.sticker.connect(self.on_sticker)
        b.note.connect(self.on_note)
        b.social_in.connect(self.on_social_in)
        b.social_ack.connect(self.on_social_ack)
        b.handoff.connect(self.on_handoff_frame)
        b.pk.connect(self.on_pk_frame)
        b.file_offer.connect(self.on_file_offer)
        b.offer_expired.connect(self.on_offer_expired)
        b.file_started.connect(self.on_file_started)
        b.file_progress.connect(self.on_file_progress)
        b.file_received.connect(self.on_file_received)
        b.file_sent.connect(self.on_file_sent)
        b.file_error.connect(self.on_file_error)
        b.connect_failed.connect(self.on_connect_failed)
        b.log.connect(self.emit_log)
        b.refresh.connect(self.refresh_windows)

        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    # ---------------- 日志 / 提示 ----------------
    def emit_log(self, text: str):
        self.log_fn(str(text))
        w = self.windows.get("diagnostics")
        if w and hasattr(w, "append_log"):
            w.append_log(str(text))

    @property
    def is_away(self) -> bool:
        """我的牛已经离开本机屏幕（正在别人家做客 / 回家途中）。"""
        return self.ctrl.phase in (social.HandoffPhase.VISITING,
                                   social.HandoffPhase.RETURNING)

    def note_away(self, text: str, kind: str = "msg"):
        """外出期间不打扰，把动态攒起来，回家后汇总成一条提示。"""
        self._away_notices.append((kind, str(text)[:120]))
        self.emit_log(f"[外出静默] {text}")

    def _flush_away_notices(self):
        n = len(self._away_notices)
        if not n:
            return
        self._away_notices.clear()
        text = f"出门期间攒了 {n} 条动态，去群聊 / 邻居列表看看~"
        try:
            self.pet.say(text)
        except Exception:
            pass
        self.notify("草地牛 · 回家啦", text)

    def _dismiss_prompts(self):
        """出门那一刻关掉还挂在桌面上的文件确认框，避免本地冒出孤立弹窗。"""
        for tid, dlg in list(self.pending_prompts.items()):
            try:
                if self.node:
                    self.node.respond_file_offer(tid, False)
                dlg.reject()
                dlg.deleteLater()
            except Exception:
                pass
        self.pending_prompts.clear()

    def visit_status(self) -> str:
        """给菜单 / 邻居窗口 / 访客窗口用的当前串门状态（含剩余时间）。"""
        ph = self.ctrl.phase
        d = social.VisitDuration.describe
        if ph == social.HandoffPhase.HOSTING:
            if self.ctrl.stay_unlimited:
                return "正在托管来客 · 不限时（可驱赶）"
            return "正在托管来客 · " + d(self.ctrl.stay_left)
        if ph == social.HandoffPhase.VISITING:
            if self._recall_at:
                return "正在召回我的牛…"
            if not self._stay_deadline:
                return "我的牛在别人家做客 · 不限时（可召回）"
            return "我的牛在别人家做客 · " + d(
                max(0.0, self._stay_deadline - time.time()))
        return {
            social.HandoffPhase.OFFERING: "正在出门串门…",
            social.HandoffPhase.INCOMING: "有客人准备上门…",
            social.HandoffPhase.INVITING: "正在邀请对方来做客…",
            social.HandoffPhase.RETURNING: "串门结束，正在回家…",
            social.HandoffPhase.IDLE: "牛在家 · 未串门",
        }.get(ph, "未串门")

    def notify(self, title: str, text: str):
        if self.is_away:
            self.note_away(f"{title}：{text}")
            return
        try:
            if getattr(self.pet, "tray", None):
                self.pet.tray.notify(title, text[:120])
        except Exception:
            pass

    def say(self, text: str):
        if self.is_away:
            self.note_away(text)
            return
        try:
            self.pet.say(text)
        except Exception:
            pass

    # ---------------- 节点生命周期 ----------------
    def can_start(self) -> bool:
        return bool(self.cfg["net_enabled"] and (self.cfg["room_code"] or "").strip())

    def start_node(self, quiet=False) -> bool:
        self.stop_node()
        if not self.can_start():
            if not quiet:
                self.say("先在「设置 → 联机」填房间码并启用哦")
            return False
        room = (self.cfg["room_code"] or "").strip().upper()
        nick = (self.cfg["nick"] or "").strip() or os.environ.get("COMPUTERNAME", "我的电脑")
        h = {
            "on_peer_ready": lambda d, n, i: self.bridge.peer_ready.emit(d, n, i),
            "on_peer_lost": lambda d, n: self.bridge.peer_lost.emit(d, n),
            "on_seen": lambda d, n: self.bridge.peer_seen.emit(d, n),
            "on_presence": lambda d, x: self.bridge.presence.emit(d, x),
            "on_chat": lambda d, m: self.bridge.chat.emit(d, m),
            "on_sticker": lambda d, m: self.bridge.sticker.emit(d, m),
            "on_note": lambda d, m: self.bridge.note.emit(d, m),
            "on_social": self.authoritative_social,
            "on_social_ack": lambda d, m: self.bridge.social_ack.emit(d, m),
            "on_handoff": lambda d, m: self.bridge.handoff.emit(d, m),
            "on_pk": lambda d, m: self.bridge.pk.emit(d, m),
            "on_file_offer": lambda d, m: self.bridge.file_offer.emit(d, m),
            "on_offer_expired": lambda t: self.bridge.offer_expired.emit(t),
            "on_file_started": lambda t, n, s: self.bridge.file_started.emit(t, n, s),
            "on_file_progress": lambda t, r, s: self.bridge.file_progress.emit(t, r, s),
            "on_file_received": lambda d, p, n, s: self.bridge.file_received.emit(d, p, n, s),
            "on_file_sent": lambda d, p, s: self.bridge.file_sent.emit(d, p, s),
            "on_file_error": lambda d, e: self.bridge.file_error.emit(d, e),
            "on_connect_failed": lambda d, e: self.bridge.connect_failed.emit(d, e),
            "on_link_established": self.on_link_established,
            "presence_for": self.presence_for,
            "familiarity_for": lambda d: self.state.fam(d),
            "file_policy": self.file_policy,
            "log": lambda s: self.bridge.log.emit(s),
        }
        extra = []
        try:                       # 仅同机多实例自测用：向其它回环端口也发 beacon
            extra = list(self.cfg.get("extra_udp_ports") or [])
        except Exception:
            pass
        try:
            self.node = petnet.PetNetNode(
                os.path.join(self.base, "net"), room, nick,
                tcp_port=int(self.cfg["net_port"] or 47001),
                recv_dir=os.path.join(self.base, "downloads"),
                discovery_port=int(self.cfg["udp_port"] or 47000),
                extra_loopback_ports=extra,
                allow_pairing=bool(self.cfg["allow_pairing"]),
                handlers=h, log=lambda s: self.bridge.log.emit(s))
            ok = self.node.start()
        except Exception as e:
            self.emit_log(f"网络启动失败：{e}")
            return False
        self.ctrl = social.HandoffController(self.node.dev, self.node.dev,
                                             log=self.emit_log)
        self.ctrl.on_phase_changed = self.on_phase_changed
        if ok:
            self.emit_log(f"联机已启动：房间 {room}，昵称 {nick}")
            self.say(f"已连上房间 {room}~")
        return ok

    def stop_node(self):
        if self.node:
            try:
                self.node.stop()
            except Exception:
                pass
        self.node = None

    def restart_node(self):
        ok = self.start_node()
        self.refresh_windows()
        return ok

    def apply_settings(self):
        """设置页改动后立即重建节点（房间码/端口/配对开关都会变）。"""
        self.state.name = self.cfg["pet_name"] or "草地牛"
        self.state.save()
        return self.restart_node()

    # ---------------- 网络回调（工作线程，必须线程安全） ----------------
    def current_skin(self) -> str:
        """本机宠物当前样式（以 PetWindow 实际加载的为准，测试桩回退到配置）。"""
        return skins.normalize(
            getattr(self.pet, "skin", None) or
            self.cfg_value("skin", skins.DEFAULT_SKIN))

    def pet_snapshot(self) -> dict:
        """串门快照：除了等级数值，还带上外观，托管端才能照原样把客人画出来。"""
        snap = self.state.snapshot()
        key = self.current_skin()
        snap["skin"] = key
        snap["coat"] = skins.name_of(key)
        snap["owner"] = self.node.dev if self.node else snap.get("owner", "")
        return snap

    def presence_for(self, dev: str) -> dict:
        s = self.state.summary()
        key = self.current_skin()
        return {"pet_name": s["name"], "level": s["level"], "title": s["title"],
                "mood": s["mood"], "familiarity": self.state.fam(dev),
                "skin": key, "coat": skins.name_of(key),
                "accessories": s["accessories"]}

    def file_policy(self, dev, offer) -> str:
        if self.cfg["auto_accept_files"]:
            return "accept"
        return "ask"

    def on_link_established(self, dev: str):
        self.state.add_familiarity(dev, 4)
        self.state.save()

    def authoritative_social(self, dev: str, h: dict) -> dict:
        """权威端跑数值：只有宠物当前所在的那台机器能改状态。"""
        if self.ctrl.phase == social.HandoffPhase.VISITING:
            return {"ok": False, "message": "牛串门去了，等它回来再摸吧"}
        if self.node and self.node.is_blocked(dev):
            return {"ok": False, "message": "对方把你设成了不接客"}
        r = self.state.interact(h.get("action", ""), actor=dev,
                                food_id=h.get("food") or None, is_owner=False)
        try:
            self.bridge.social_in.emit(dev, {"header": h, "result": r})
        except Exception:
            pass
        return r

    # ---------------- Qt 槽：邻居 / 聊天 ----------------
    def on_peer_ready(self, dev, nick, info):
        self.emit_log(f"邻居上线：{nick}（{dev[:6]}）")
        self.say(f"{nick} 来啦，打个招呼吧~")
        self.notify("草地牛 · 邻居上线", f"{nick} 加入了房间")
        self.refresh_windows()

    def on_peer_lost(self, dev, nick):
        self.emit_log(f"邻居下线：{nick}（{dev[:6]}）")
        if self.ctrl.peer == dev:
            cmd = self.ctrl.end_hosting() if self.ctrl.phase == social.HandoffPhase.HOSTING \
                else self.ctrl.try_takeover() and None
            if cmd:
                self.send_handoff_cmd(cmd)
            self.hide_guest()
        self.refresh_windows()

    def on_presence(self, dev, h):
        # 客人串门期间在自家换了样貌，这边也跟着换，不用等下次串门
        if (h.get("skin") and self.ctrl.phase == social.HandoffPhase.HOSTING
                and dev == self.ctrl.peer and self.guest):
            self.guest.set_coat(h["skin"])
        self.refresh_windows()

    def _store_chat(self, key: str, item: dict):
        self.chats.setdefault(key, []).append(item)
        self.chats[key] = self.chats[key][-300:]
        self.state.add_chat({**item, "conv": key})

    def on_chat(self, dev, h):
        key = "" if not h.get("to") else dev
        item = {"from": dev, "nick": h.get("nick", ""), "text": h.get("text", ""),
                "ts": h.get("ts", time.time()), "mine": False}
        self._store_chat(key, item)
        w = self.windows.get("chat")
        if w and hasattr(w, "append_message"):
            w.append_message(key, item, store=False)   # 上面已存档，避免重复
        else:
            self.unread[key] = self.unread.get(key, 0) + 1
        self.say(f"{item['nick']}：{item['text'][:18]}")
        self.refresh_windows()

    def on_sticker(self, dev, h):
        key = "" if not h.get("to") else dev
        item = {"from": dev, "nick": h.get("nick", ""),
                "text": f"[{h.get('sticker', '表情')}] {h.get('text', '')}",
                "ts": h.get("ts", time.time()), "mine": False}
        self._store_chat(key, item)
        w = self.windows.get("chat")
        if w and hasattr(w, "append_message"):
            w.append_message(key, item, store=False)
        self.say(item["text"][:20])

    def on_note(self, dev, h):
        self.state.add_note(dict(h))
        self.notify("草地牛 · 收到便签", f"{h.get('from_nick', '')}：{h.get('text', '')[:60]}")
        self.say(f"收到一张便签：{h.get('text', '')[:16]}")

    def on_social_in(self, dev, payload):
        h, r = payload.get("header", {}), payload.get("result", {})
        nick = h.get("from_nick", "有人")
        action = dict(SOCIAL_LABELS).get(h.get("action"), "互动")
        self.say(f"{nick} 来{action}了：{r.get('message', '')[:22]}")
        if r.get("levels"):
            self.on_level_up(r)
        self.refresh_windows()

    def on_social_ack(self, dev, h):
        text = h.get("message", "")
        if h.get("ok"):
            self.state.add_familiarity(dev, 4)
            self.say(text[:26])
            if h.get("levels"):
                self.on_level_up(h)
        else:
            self.say(text[:26])
        self.state.save()
        self.refresh_windows()

    def on_level_up(self, r):
        lv = r.get("new_level", self.state.level)
        title = r.get("title", self.state.title())
        try:
            self.pet.update_level_badge()
        except Exception:
            pass
        self.say(f"升级啦！Lv{lv} · {title}")
        self.notify("草地牛 · 升级", f"恭喜升到 Lv{lv}，称号「{title}」")
        for a in r.get("unlocked", []) or []:
            self.notify("解锁成就", a.get("name", ""))
        self.refresh_windows()

    # ---------------- 串门 ----------------
    def on_phase_changed(self, phase, why):
        self.emit_log(f"串门状态：{phase.value}（{why}）")
        if phase == social.HandoffPhase.VISITING:
            # 记住出门前是否本来就被用户藏到托盘，回来时不要强行弹出来
            self._was_visible = self.pet.isVisible()
            # 气泡是独立顶层窗口，pet.hide() 不会带走它；先关掉，再关文件确认框
            try:
                self.pet.bubble.hide()
            except Exception:
                pass
            self._dismiss_prompts()
            secs = float(getattr(self.ctrl, "_stay_seconds", 0) or 0)
            self._stay_deadline = time.time() + secs if secs > 0 else 0.0
            # v2.2：连本地「定时互动」也一并停掉。定时器还跑的话，
            # 陪伴提醒的音效、自动换动作、自动漫步都会在空桌面上继续发生。
            for _name in ("frame_timer", "auto_timer", "walk_timer",
                          "follow_timer", "click_timer"):
                t = getattr(self.pet, _name, None)
                if t is not None and hasattr(t, "stop"):
                    try:
                        t.stop()
                    except Exception:
                        pass
            self.pet.hide()
            # 这里刻意不 say：牛已经不在屏幕上，不该再冒出气泡
        elif phase == social.HandoffPhase.IDLE:
            if getattr(self, "_was_visible", True):
                self.pet.show()
            self.hide_guest()
            self._recall_at = 0.0
            self._stay_deadline = 0.0
            starter = getattr(self.pet, "start_timers", None)
            if callable(starter):
                try:
                    starter()
                except Exception:
                    pass
            self._flush_away_notices()
        self.refresh_windows()

    def show_guest(self, snap: dict):
        if not self.cfg["show_guest"] or self.is_away:
            return
        if not self.guest:
            self.guest = GuestWindow(self.pet)
        self.guest.set_snapshot(snap or {})
        self.guest.popup(self.pet.pos() + QPoint(30, 0))

    def hide_guest(self):
        if self.guest:
            self.guest.hide()

    def cfg_value(self, key, default):
        """兼容 Config 对象与测试里注入的普通 dict。"""
        try:
            v = self.cfg[key]
            return default if v is None else v
        except (KeyError, TypeError):
            return default

    # ---------------- v2.1：串门时长 ----------------
    def visit_seconds(self, familiarity: float = 0.0, override=None) -> float:
        minutes = (self.cfg_value("visit_minutes", 20)
                   if override is None else override)
        return social.VisitDuration.seconds(familiarity, minutes)

    @staticmethod
    def duration_text(seconds: float) -> str:
        return "不限时" if seconds <= 0 else f"{max(1, int(seconds / 60))} 分钟"

    def apply_visit_duration(self, minutes: int, sync_peer: bool = True) -> float:
        """设置页改档位：立即生效，并把新的时长同步给串门中的对方。"""
        try:
            minutes = int(minutes)
        except (TypeError, ValueError):
            minutes = 20
        minutes = max(social.VisitDuration.UNLIMITED,
                      min(social.VisitDuration.MAX_FIXED_MINUTES, minutes))
        self.cfg["visit_minutes"] = minutes
        try:
            self.cfg.save()
        except Exception:
            pass
        peer = self.ctrl.peer
        fam = (social.VisitPolicy.closeness(self.state.fam(peer), 0)
               if peer else 0.0)
        secs = self.visit_seconds(fam, minutes)
        if self.ctrl.phase == social.HandoffPhase.HOSTING:
            self.ctrl.adjust_stay(secs)
        if self.is_away or self._stay_deadline:
            self._stay_deadline = time.time() + secs if secs > 0 else 0.0
        if self.node and peer and sync_peer:
            self.node.send_handoff("stay_adjust", peer, self.ctrl.epoch,
                                   stay_seconds=secs, reason=str(minutes))
        self.emit_log(f"串门时长设为 {minutes} 分钟档（{int(secs)} 秒）")
        self.refresh_windows()
        return secs

    def extend_visit(self, minutes: int = 10) -> bool:
        """串门途中延长，立即同步给对方。"""
        ph = self.ctrl.phase
        if ph not in (social.HandoffPhase.HOSTING, social.HandoffPhase.VISITING,
                      social.HandoffPhase.RETURNING) or not self.node or not self.ctrl.peer:
            self.say("现在没有在串门呀")
            return False
        extra = max(1, int(minutes)) * 60
        if ph == social.HandoffPhase.HOSTING:
            base = 0.0 if self.ctrl.stay_unlimited else self.ctrl.stay_left
            secs = base + extra
            self.ctrl.adjust_stay(secs)
        else:
            base = (max(0.0, self._stay_deadline - time.time())
                    if self._stay_deadline else 0.0)
            secs = base + extra
            self._stay_deadline = time.time() + secs
        self.node.send_handoff("stay_adjust", self.ctrl.peer, self.ctrl.epoch,
                               stay_seconds=secs, reason=f"+{minutes}")
        self.emit_log(f"串门延长 {minutes} 分钟（{int(secs)} 秒）")
        self.refresh_windows()
        return True

    # ---------------- 发起 / 邀请 ----------------
    def _begin_visit(self, dev: str, stay_minutes=None):
        if not self.node or dev not in self.node.links:
            self.say("对方不在线呀")
            return False
        peer = self.node.peer_info(dev)
        fam = social.VisitPolicy.closeness(self.state.fam(dev),
                                           peer.get("their_familiarity", 0))
        stay = self.visit_seconds(fam, stay_minutes)
        snap = self.pet_snapshot()
        cmd = self.ctrl.begin_offer(dev, snapshot=snap, stay_seconds=stay)
        if not cmd:
            self.say("刚串过门，歇会儿再去~")
            return False
        self.send_handoff_cmd(cmd)
        self.say(f"去找 {peer['nick']} 串门啦~（{self.duration_text(stay)}）")
        return True

    def manual_visit(self, dev: str | None = None):
        peers = self.node.peers() if self.node else []
        if not peers:
            self.say("房间里还没有别的牛")
            return
        if not dev:
            items = [f"{p['nick']}  Lv{p['level']}  {'★' * p['stars']}" for p in peers]
            choice, ok = QInputDialog.getItem(self.pet, "自动串门", "去谁家串门？", items, 0, False)
            if not ok:
                return
            dev = peers[items.index(choice)]["dev"]
        self._begin_visit(dev)

    def invite(self, dev: str | None = None, stay_minutes=None):
        peers = self.node.peers() if self.node else []
        if not peers:
            self.say("房间里还没有别的牛")
            return
        if not dev:
            items = [f"{p['nick']}  Lv{p['level']}" for p in peers]
            choice, ok = QInputDialog.getItem(self.pet, "邀请互动", "请谁来串门？", items, 0, False)
            if not ok:
                return
            dev = peers[items.index(choice)]["dev"]
        minutes = (self.cfg_value("visit_minutes", 20)
                   if stay_minutes is None else int(stay_minutes))
        cmd = self.ctrl.begin_invite(dev, stay_minutes=minutes)
        if not cmd:
            self.say("刚串过门，等会儿再邀请~")
            return
        self.send_handoff_cmd(cmd)
        self.say(f"邀请 {self.node.peer_info(dev)['nick']} 来家里玩~")

    # ---------------- v2.1：驱赶 / 召回 ----------------
    def evict_guest(self) -> bool:
        """我在托管别人的牛 → 主动把它赶回原主人屏幕。"""
        ph = self.ctrl.phase
        if ph not in (social.HandoffPhase.HOSTING,
                      social.HandoffPhase.RETURNING) or not self.node or not self.ctrl.peer:
            self.say("现在没有客人可以赶呀")
            return False
        cmd = self.ctrl.end_hosting(reason="被主人赶回去了")
        if cmd:
            self.send_handoff_cmd(cmd)
        self.hide_guest()
        self.say("把客人送回去啦~")
        return True

    def recall_pet(self) -> bool:
        """我的牛在别人家 → 请托管端把它送回来；10 秒没应答本地强制接回。"""
        ph = self.ctrl.phase
        if ph in (social.HandoffPhase.VISITING,
                  social.HandoffPhase.RETURNING) and self.node and self.ctrl.peer:
            self.node.send_handoff("return_request", self.ctrl.peer, self.ctrl.epoch,
                                   reason="主人召回")
            self._recall_at = time.time()
            self.emit_log("已发出召回请求，等对方把牛送回来")
            self.refresh_windows()
            return True
        self.say("牛就在家呀")
        return False

    def call_back(self):
        """兼容旧入口：按当前相位自动选择「召回」或「驱赶」。"""
        ph = self.ctrl.phase
        if ph in (social.HandoffPhase.VISITING, social.HandoffPhase.RETURNING):
            return self.recall_pet()
        if ph in (social.HandoffPhase.HOSTING,):
            return self.evict_guest()
        self.say("牛就在家呀")
        return False

    def send_handoff_cmd(self, cmd: social.HandoffCommand):
        if not self.node or not cmd.peer:
            return
        kind = cmd.kind.value
        snap = dict(cmd.snapshot or {})
        if cmd.kind == social.CommandKind.RETURN and self.ctrl.guest_snapshot:
            # 托管期间访客也在攒经验 / 涨心情，回家时把最新状态带回去。
            # 这里必须沿用客人的快照（含它的 skin），不能换成托管端自己的样式。
            snap = dict(self.ctrl.guest_snapshot)
            snap["exp"] = int(snap.get("exp", 0)) + 10
            snap["mood"] = min(100.0, float(snap.get("mood", 70)) + 5)
        else:
            key = self.current_skin()
            snap.setdefault("skin", key)
            snap.setdefault("coat", skins.name_of(key))
        # COMMIT / BACK 是三段握手的收尾帧，语义与状态机命令名一一对应
        self.node.send_handoff(kind, cmd.peer, cmd.epoch, snap,
                               cmd.reason, getattr(self.ctrl, "_stay_seconds", 0),
                               cmd.pet_id)

    def on_handoff_frame(self, dev, h):
        if not self.node:
            return
        kind, epoch = h.get("kind", ""), int(h.get("epoch", 0))
        snap = h.get("snapshot", {}) or {}
        reason = h.get("reason", "")
        cmd = None

        if kind == "offer":
            peer = self.node.peer_info(dev)
            allow, why = social.VisitPolicy.evaluate(
                self.state.fam(dev), peer.get("their_familiarity", 0),
                self.node.is_blocked(dev), bool(self.cfg["accept_visit"]))
            if not allow:
                self.node.send_handoff("reject", dev, epoch, reason=why)
                self.say(f"婉拒了串门：{why[:20]}")
                return
            cmd = self.ctrl.receive_offer(dev, epoch, stay_seconds=float(h.get("stay", 0)))
            if cmd and cmd.kind == social.CommandKind.REJECT:
                self.node.send_handoff("reject", dev, cmd.epoch, reason=cmd.reason)
                return
        elif kind == "invite":
            # 邀请不是第二条迁移通道：由被邀请方反向发起一次标准 offer
            self.say(f"{h.get('from_nick', '有人')} 邀请我去做客~")
            if not self.cfg["accept_visit"] or self.node.is_blocked(dev):
                self.node.send_handoff("reject", dev, epoch, reason="对方暂时不接客")
                return
            try:
                stay = int(float(reason))       # 允许 -1（不限时档）
            except (TypeError, ValueError):
                stay = int(self.cfg_value("visit_minutes", 20))
            if self.ctrl.phase == social.HandoffPhase.IDLE:
                self._begin_visit(dev, stay)
            else:
                self.node.send_handoff("reject", dev, epoch, reason="我这边正忙")
            return
        elif kind == "accept":
            cmd = self.ctrl.receive_accept(dev, epoch)
        elif kind == "reject":
            if self.ctrl.receive_reject(dev, epoch):
                self.say(f"串门没成：{reason[:20]}")
        elif kind == "commit":
            if self.ctrl.receive_commit(dev, epoch, snapshot=snap):
                self.show_guest(snap)
                self.say(f"{snap.get('name', '客人')} 来做客啦~")
                self.notify("草地牛 · 来客人了", f"{snap.get('name', '一只牛')} 来串门了")
        elif kind == "return_request":
            cmd = self.ctrl.end_hosting(reason="主人召回，送牛回家")
        elif kind == "return":
            # 托管端把牛送回来了（带最新快照）。原主人侧是 Visiting/Returning，
            # 必须走 receive_back 而不是 receive_return —— 后者是托管端专用，
            # 用错会让原主人永远卡在 visiting 回不了家。
            if snap:
                self.state.apply_snapshot(snap)
            r = self.state.on_visit_done()
            if r.get("levels"):
                self.on_level_up(r)
            self.ctrl.receive_back(snap)
            self.hide_guest()
            if "赶" in reason:
                self.say("呜……被人家赶回来了")
            elif "召回" in reason or "叫" in reason:
                self.say("喊回来啦，还带回做客攒的经验~")
            else:
                self.say("牛回家啦，还带回了做客攒的经验~")
            # 回执：托管端若因心跳超时停在 Returning，收到它才落回 Idle
            self.node.send_handoff("back", dev, epoch,
                                   snapshot=self.pet_snapshot())
        elif kind == "back":
            if self.ctrl.phase in (social.HandoffPhase.HOSTING,
                                   social.HandoffPhase.RETURNING):
                # 召回超时后对方本地把牛接回：托管端只收尾，不再回发 RETURN
                self.ctrl.end_hosting(reason="对方已把牛接回")
                self.hide_guest()
            else:
                self.ctrl.receive_back(snap)
        elif kind == "stay_adjust":
            secs = float(h.get("stay", 0) or 0)
            if self.ctrl.phase == social.HandoffPhase.HOSTING:
                self.ctrl.adjust_stay(secs)
            if self.is_away or self._stay_deadline:
                self._stay_deadline = time.time() + secs if secs > 0 else 0.0
            self.emit_log(f"对方把串门时长调成 {self.duration_text(secs)}")
            self.refresh_windows()
        elif kind == "heartbeat":
            self.ctrl.heartbeat()
        elif kind == "reject_invite":
            self.ctrl.receive_reject(dev, epoch)
        else:
            self.emit_log(f"忽略未知串门帧 {kind}")
            return

        if cmd:
            self.send_handoff_cmd(cmd)

    # ---------------- PK ----------------
    def start_pk(self, dev: str | None = None, game: str = "rps"):
        peers = self.node.peers() if self.node else []
        if not peers:
            self.say("房间里没有对手呀")
            return
        if not dev:
            items = [f"{p['nick']}  Lv{p['level']}" for p in peers]
            choice, ok = QInputDialog.getItem(self.pet, "发起对战", "挑战谁？", items, 0, False)
            if not ok:
                return
            dev = peers[items.index(choice)]["dev"]
        w = self.get_window("pk")
        w.begin_challenge(dev, game)

    def send_pk_challenge(self, dev: str, moves: list[int], game: str = "rps"):
        """兼容旧接口：不传 game 时就是石头剪子布。"""
        if not self.node:
            return
        pk_id = petnet.new_id()
        atk, hp = self.state.combat_stats()
        order = sorted([self.node.dev, dev])
        payload = {
            "pk_id": pk_id, "dev": self.node.dev, "nick": self.cfg["nick"] or "我",
            "pet_name": self.state.name, "level": self.state.level,
            "attack": atk, "hp": hp, "moves": moves, "order": order,
            "game": game if game in PK_GAME_NAMES else "rps",
            "board_n": social.GOMOKU_N,
        }
        self.pk_state[pk_id] = {"dev": dev, "payload": payload, "moves": moves,
                                "game": payload["game"], "settled": False}
        self.node.send_pk("challenge", dev, payload)
        self.say("下战书啦，等对方应战~")

    def on_pk_frame(self, dev, h):
        phase = h.get("phase", "")
        pk_id = h.get("pk_id", "")
        game = h.get("game", "rps")
        if phase == "challenge":
            if game == "gomoku" and h.get("board_n") != social.GOMOKU_N:
                # v2.2 是 9 路，混版本会导致两端棋盘坐标不同步，直接给出明确提示
                self.say("对方五子棋版本不一样，请双方都升级后再玩~")
                self.emit_log("忽略棋盘路数不一致的五子棋挑战（需要 v2.3+）")
                return
            self.pk_state[pk_id] = {"dev": dev, "payload": h, "game": game,
                                    "settled": False}
            w = self.get_window("pk")
            w.receive_challenge(dev, h)
            self.notify("草地牛 · 对战挑战",
                        f"{h.get('nick', '有人')} 邀你玩{PK_GAME_NAMES.get(game, '对战')}")
            self.say(f"{h.get('nick', '有人')} 下战书了！")
        elif phase == "accept":
            if game == "gomoku":
                self._begin_gomoku(pk_id, h.get("order") or [], dev)
                self.get_window("pk").show_gomoku(self.pk_state.get(pk_id, {}).get("gomoku"))
            else:
                self.resolve_pk(h, reply=True)
        elif phase == "move":
            self.on_gomoku_move(dev, h)
        elif phase == "result":
            if game == "gomoku" or "winner_dev" in h:
                self._settle_gomoku(pk_id, h.get("winner_dev", ""),
                                    h.get("summary", "对局结束"), remote=True)
            else:
                self.emit_log(f"收到对端对战结果：{h.get('summary', '')}")

    def accept_pk(self, dev: str, payload: dict, moves: list[int]):
        """应战：rps / dice 立即演算；gomoku 建立棋盘后等先手落子。"""
        if not self.node:
            return
        atk, hp = self.state.combat_stats()
        reply = dict(payload)
        reply.update({"dev": self.node.dev, "nick": self.cfg["nick"] or "我",
                      "pet_name": self.state.name, "level": self.state.level,
                      "attack": atk, "hp": hp, "moves": moves,
                      "peer_moves": moves})
        self.node.send_pk("accept", dev, reply)
        game = reply.get("game", "rps")
        if game == "gomoku":
            pk_id = reply.get("pk_id", "")
            self._begin_gomoku(pk_id, reply.get("order") or [], dev)
            self.get_window("pk").show_gomoku(self.pk_state.get(pk_id, {}).get("gomoku"))
        else:
            self.resolve_pk(reply, reply=False)

    def resolve_pk(self, h: dict, reply: bool):
        """rps / dice 两端用同一 seed 与同一 dev 排序各自演算，结果天然一致。"""
        pk_id = h.get("pk_id", "")
        st = self.pk_state.get(pk_id, {})
        game = h.get("game", st.get("game", "rps"))
        mine = st.get("payload", {}) if not reply else h
        challenger = st.get("payload", {}) if reply else h
        order = h.get("order") or sorted([mine.get("dev", ""), challenger.get("dev", "")])
        a_data = challenger if challenger.get("dev") == order[0] else mine
        b_data = mine if challenger.get("dev") == order[0] else challenger
        a = social.Combatant(a_data.get("dev", ""), a_data.get("pet_name", "牛A"),
                             int(a_data.get("level", 1)), float(a_data.get("attack", 10)),
                             float(a_data.get("hp", 50)), list(a_data.get("moves", [])))
        b = social.Combatant(b_data.get("dev", ""), b_data.get("pet_name", "牛B"),
                             int(b_data.get("level", 1)), float(b_data.get("attack", 10)),
                             float(b_data.get("hp", 50)), list(b_data.get("moves", [])))
        result = social.resolve_battle(pk_id, a, b, game)
        my_dev = self.node.dev if self.node else ""
        won = (result["winner"] == 1 and a.dev == my_dev) or \
              (result["winner"] == 2 and b.dev == my_dev)
        r = self.state.apply_battle_result(won)
        if r.get("levels"):
            self.on_level_up(r)
        self.state.add_familiarity(st.get("dev", ""), 6)
        self.pk_state.setdefault(pk_id, {})["settled"] = True
        w = self.get_window("pk")
        w.show_result(result, won, self.state.name, game)
        self.say(result["summary"][:26])
        if not reply and self.node and st.get("dev"):
            self.node.send_pk("result", st["dev"],
                              {"pk_id": pk_id, "summary": result["summary"]})

    # ---- 五子棋：实时对弈 ----
    def _begin_gomoku(self, pk_id: str, order: list[str], peer: str):
        if not order or len(order) < 2:
            order = sorted([self.node.dev if self.node else "me", peer])
        g = social.GomokuGame(pk_id, order[0], order[1])
        st = self.pk_state.setdefault(pk_id, {"dev": peer, "game": "gomoku",
                                              "settled": False})
        st.update({"game": "gomoku", "gomoku": g, "order": list(order)})
        return g

    def send_gomoku_move(self, x: int, y: int) -> bool:
        """本地落子：先在自己棋盘上落地，成功才发给对方，保证两端一致。"""
        if not self.node:
            return False
        for pk_id, st in reversed(list(self.pk_state.items())):
            g: social.GomokuGame | None = st.get("gomoku")
            if not g or st.get("settled") or g.winner or g.draw:
                continue
            r = g.place(self.node.dev, x, y)
            if not r.get("ok"):
                self.say(r.get("msg", "这里不能落子")[:20])
                return False
            self.node.send_pk("move", st.get("dev", ""), {
                "phase_hint": "move", "pk_id": pk_id, "game": "gomoku",
                "x": x, "y": y, "by": self.node.dev, "n": g.count})
            w = self.windows.get("pk")
            if w and hasattr(w, "update_gomoku"):
                w.update_gomoku(g)
            if r.get("win") or r.get("draw"):
                self._settle_gomoku(pk_id, g.winner,
                                    "五子连珠，赢啦！" if r.get("win") else "棋盘下满，平局")
            return True
        return False

    def on_gomoku_move(self, dev, h):
        pk_id = h.get("pk_id", "")
        st = self.pk_state.get(pk_id)
        if not st or st.get("settled"):
            return
        g = st.get("gomoku")
        if not g:
            # 对端先落子但本地还没建好棋盘（极少见），按帧里顺序补建
            g = self._begin_gomoku(pk_id, sorted([dev, self.node.dev]), dev)
        r = g.place(dev, int(h.get("x", -1)), int(h.get("y", -1)))
        if not r.get("ok"):
            self.emit_log(f"忽略非法五子棋落子：{r.get('msg')}")
            return
        w = self.windows.get("pk")
        if w and hasattr(w, "update_gomoku"):
            w.update_gomoku(g)
        if r.get("win") or r.get("draw"):
            self._settle_gomoku(pk_id, g.winner,
                                "对方五子连珠" if r.get("win") else "棋盘下满，平局")

    def resign_gomoku(self):
        if not self.node:
            return
        for pk_id, st in reversed(list(self.pk_state.items())):
            g = st.get("gomoku")
            if not g or st.get("settled"):
                continue
            winner = g.resign(self.node.dev)
            self.node.send_pk("result", st.get("dev", ""), {
                "pk_id": pk_id, "game": "gomoku", "winner_dev": winner,
                "summary": "对方认输了"})
            self._settle_gomoku(pk_id, winner, "你认输了")
            return

    def _settle_gomoku(self, pk_id: str, winner_dev: str, summary: str,
                       remote: bool = False):
        st = self.pk_state.get(pk_id)
        if not st or st.get("settled"):
            return
        st["settled"] = True
        my_dev = self.node.dev if self.node else ""
        won = bool(winner_dev) and winner_dev == my_dev
        r = self.state.apply_battle_result(won)
        if r.get("levels"):
            self.on_level_up(r)
        if st.get("dev"):
            self.state.add_familiarity(st["dev"], 6)
        w = self.get_window("pk")
        if hasattr(w, "show_gomoku_result"):
            w.show_gomoku_result(won, summary, st.get("gomoku"))
        self.say(summary[:26])

    # ---------------- 文件 ----------------
    # ---- 文件：另存 + 聊天记录 ----
    def _record_file(self, key: str, item: dict):
        """把收/发文件写成聊天记录里的文件卡片，并刷新会话预览与未读。"""
        self._store_chat(key, item)
        w = self.windows.get("chat")
        if w and hasattr(w, "refresh"):
            if getattr(w, "current", "") != key:
                self.unread[key] = self.unread.get(key, 0) + 1
            w.refresh()
        else:
            self.unread[key] = self.unread.get(key, 0) + 1

    def send_file_dialog(self, to: str = ""):
        path, _ = QFileDialog.getOpenFileName(self.pet, "选择要发送的文件")
        if not path or not self.node:
            return
        tids = self.node.send_file(path, to or None)
        if not tids:
            return
        name = os.path.basename(path)
        self.say(f"正在发送 {name}（{len(tids)} 个目标）")
        self._record_file(to or "", {
            "from": self.node.dev, "nick": self.cfg["nick"] or "我",
            "text": f"{FILE_ICON} {name}", "path": path,
            "size": os.path.getsize(path), "kind": "file",
            "mine": True, "ts": time.time()})

    def on_file_offer(self, dev, h):
        tid = h.get("tid", "")
        if self.is_away:
            # 牛不在家时不弹确认框：礼貌婉拒并记一笔，让对方回来后再发。
            # 若不处理，网络层 90 秒后也会自动过期，不会把文件悄悄收下。
            try:
                if self.node:
                    self.node.respond_file_offer(tid, False)
            except Exception:
                pass
            self.note_away(
                f"{h.get('from_nick', '有人')} 想发文件 {h.get('name', '')}"
                "（外出中已婉拒，回来可重发）", "file")
            return
        name = str(h.get("name", ""))
        size = int(h.get("size", 0))
        dlg = QDialog(self.pet)
        dlg.setWindowTitle("收到文件")
        dlg.setWindowIcon(app_icon())
        dlg.setStyleSheet(LIGHT_QSS)
        dlg.setMinimumWidth(430)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(10)
        cap = QLabel("📥  邻居给你发了一个文件")
        cap.setObjectName("title")
        v.addWidget(cap)
        info = QLabel(
            f"<b>{name}</b><br>"
            f"<span style='color:#8A94A6'>来自 {h.get('from_nick', '有人')} · "
            f"{size / 1024:.1f} KB · SHA256 {str(h.get('sha256', ''))[:16]}…</span>")
        info.setWordWrap(True)
        v.addWidget(info)
        hint = QLabel("可以直接接收（存到默认接收目录），也可以自己挑保存位置。")
        hint.setStyleSheet("color:#8A94A6; font-size:11px;")
        hint.setWordWrap(True)
        v.addWidget(hint)

        def accept_with(save_path=None):
            self.pending_prompts.pop(tid, None)
            if self.node:
                ok = self.node.respond_file_offer(tid, True, save_path)
                if not ok:
                    self.say("接收没成功，文件可能已经过期")
            dlg.accept()

        def choose():
            base = getattr(self.node, "recv_dir", "") if self.node else ""
            default = os.path.join(base, petnet.safe_filename(name)) if base else name
            p, _ = QFileDialog.getSaveFileName(dlg, "把文件保存到…", default)
            if p:
                accept_with(p)

        def decline():
            self.pending_prompts.pop(tid, None)
            if self.node:
                self.node.respond_file_offer(tid, False)
            dlg.reject()

        row = QHBoxLayout()
        btn_ok = QPushButton("直接接收")
        btn_ok.setObjectName("primary")
        btn_ok.clicked.connect(lambda _=False: accept_with())
        btn_choose = QPushButton("选择保存位置…")
        btn_choose.setObjectName("soft")
        btn_choose.clicked.connect(lambda _=False: choose())
        btn_no = QPushButton("拒绝")
        btn_no.setObjectName("danger")
        btn_no.clicked.connect(lambda _=False: decline())
        row.addWidget(btn_ok)
        row.addWidget(btn_choose)
        row.addStretch(1)
        row.addWidget(btn_no)
        v.addLayout(row)
        self.pending_prompts[tid] = dlg
        dlg.setModal(False)
        dlg.show()

    def on_offer_expired(self, tid):
        dlg = self.pending_prompts.pop(tid, None)
        if dlg:
            dlg.reject()
            dlg.deleteLater()

    def on_file_started(self, tid, name, size):
        w = self.windows.get("chat")
        if w and hasattr(w, "set_progress"):
            w.set_progress(tid, name, size)

    def on_file_progress(self, tid, received, total):
        w = self.windows.get("chat")
        if w and hasattr(w, "update_progress"):
            w.update_progress(tid, received, total)

    def on_file_received(self, dev, path, name, size):
        r = self.state.on_file_received()
        if r.get("levels"):
            self.on_level_up(r)
        self.notify("草地牛 · 文件已收到", f"{name} → {path}")
        self.say(f"收到文件 {name[:16]}~")
        nick = ""
        if self.node:
            try:
                nick = self.node.peer_info(dev).get("nick", "")
            except Exception:
                pass
        self._record_file(dev, {
            "from": dev, "nick": nick or "邻居", "text": f"{FILE_ICON} {name}",
            "path": path, "size": size, "kind": "file",
            "mine": False, "ts": time.time()})
        w = self.windows.get("chat")
        if w and hasattr(w, "finish_progress"):
            w.finish_progress(True, name)

    def on_file_sent(self, dev, path, size):
        self.say(f"文件 {os.path.basename(path)[:16]} 发完啦")

    def on_file_error(self, dev, msg):
        self.emit_log(f"文件传输失败：{msg}")
        self.say(f"传文件没成功：{str(msg)[:20]}")
        w = self.windows.get("chat")
        if w and hasattr(w, "finish_progress"):
            w.finish_progress(False, msg)

    def on_connect_failed(self, dev, msg):
        if "房间码" in str(msg) or "认证" in str(msg):
            self.emit_log(f"认证失败（{dev[:6] if dev else '手动直连'}）：{msg}")

    # ---------------- 定时驱动 ----------------
    def tick(self):
        t = time.time()
        # 召回 10 秒没应答（对方崩溃 / 断网）：本地把牛接回，避免永远卡在 visiting
        if (self._recall_at and self.ctrl.phase == social.HandoffPhase.VISITING and
                t - self._recall_at > 10):
            self._recall_at = 0.0
            peer = self.ctrl.peer
            if self.ctrl.force_return():
                if self.node and peer:
                    self.node.send_handoff("back", peer, self.ctrl.epoch)
                self.emit_log("召回未获应答，已本地把牛接回")
        # 状态机超时 / 到期 / 幽灵接管
        cmd = self.ctrl.tick(t)
        if cmd:
            self.send_handoff_cmd(cmd)
        # 串门期间每秒刷新倒计时与状态文字
        if int(t) != self._last_countdown:
            self._last_countdown = int(t)
            if self.ctrl.phase in (social.HandoffPhase.HOSTING,
                                   social.HandoffPhase.VISITING,
                                   social.HandoffPhase.RETURNING):
                w = self.windows.get("neighbors")
                if w and hasattr(w, "update_status"):
                    try:
                        w.update_status()
                    except Exception:
                        pass
                if self.guest and self.guest.isVisible() and hasattr(self.guest, "set_status"):
                    try:
                        self.guest.set_status(self.visit_status())
                    except Exception:
                        pass
        # 托管期间每 5 秒给原主人发心跳
        if self.ctrl.phase == social.HandoffPhase.HOSTING and self.ctrl.peer:
            if int(t) % 5 == 0 and self._last_presence_bump.get("hb", 0) != int(t):
                self._last_presence_bump["hb"] = int(t)
                self.node.send_handoff("heartbeat", self.ctrl.peer, self.ctrl.epoch)
        # 在线每分钟给 2 点经验（有每日上限兜底）
        minute = int(t // 60)
        if minute != self._last_exp_minute:
            self._last_exp_minute = minute
            r = self.state.add_exp(2, reason="online")
            if r.get("levels"):
                self.on_level_up(r)
            self.state.tick()
            self.state.save()
            self.refresh_windows()
        # 自动串门
        if (self.cfg["auto_visit"] and self.node and
                self.ctrl.phase == social.HandoffPhase.IDLE and
                t - self._last_visit > max(3, int(self.cfg["visit_interval"])) * 60):
            peers = self.node.peers()
            pick = social.AutoVisitPicker.pick(
                peers, lambda d: self.state.fam(d),
                lambda d: self.state.affinity_of(d))
            if pick:
                self._last_visit = t
                self._begin_visit(pick["dev"])
        # 换装后立刻广播一次，串门中的托管端也能同步新样貌（预览/取消最终都会收敛）
        if self.node:
            cur_skin = self.current_skin()
            if getattr(self, "_last_broadcast_skin", None) != cur_skin:
                self._last_broadcast_skin = cur_skin
                try:
                    self.node.send_presence()
                except Exception:
                    pass
        # 定时刷新 Presence（等级/熟悉度变化要让邻居看到）
        if self.node and int(t) % 60 == 0 and self._last_presence_bump.get("pres", 0) != int(t):
            self._last_presence_bump["pres"] = int(t)
            self.node.send_presence()

    # ---------------- 窗口管理 ----------------
    def get_window(self, key: str) -> QWidget:
        w = self.windows.get(key)
        if w is None:
            w = {
                "neighbors": lambda: NeighborWindow(self),
                "chat": lambda: ChatWindow(self),
                "level": lambda: LevelWindow(self),
                "pk": lambda: PkWindow(self),
                "diagnostics": lambda: DiagnosticsWindow(self),
            }[key]()
            theme.style_window(w)
            w.setStyleSheet(LIGHT_QSS)
            self.windows[key] = w
        return w

    def show_window(self, key):
        w = self.get_window(key)
        w.show()
        w.raise_()
        w.activateWindow()
        if hasattr(w, "refresh"):
            w.refresh()
        return w

    def show_neighbors(self):
        self.show_window("neighbors")

    def show_chat(self, dev: str = ""):
        w = self.show_window("chat")
        if hasattr(w, "select_conv"):
            w.select_conv(dev)

    def show_level(self):
        self.show_window("level")

    def show_diagnostics(self):
        self.show_window("diagnostics")

    def refresh_windows(self):
        for key, w in self.windows.items():
            if hasattr(w, "refresh"):
                try:
                    w.refresh()
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# 邻居列表
# ---------------------------------------------------------------------------

class NeighborWindow(QWidget):
    def __init__(self, mgr: NetManager):
        super().__init__()
        self.mgr = mgr
        self.setWindowTitle("草地牛 · 局域网邻居")
        self.setWindowIcon(app_icon())
        self.resize(720, 520)
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.lbl_room = QLabel("未联网")
        self.lbl_room.setStyleSheet("color:#1668c9; font-weight:bold;")
        top.addWidget(self.lbl_room)
        top.addStretch(1)
        b = QPushButton("刷新"); b.clicked.connect(self.refresh); top.addWidget(b)
        b = QPushButton("手动直连 IP"); b.clicked.connect(self.manual_connect); top.addWidget(b)
        b = QPushButton("群聊"); b.clicked.connect(lambda: mgr.show_chat("")); top.addWidget(b)
        root.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        self.lst = QListWidget()
        self.lst.setMinimumWidth(250)
        self.lst.setIconSize(QSize(38, 38))
        self.lst.currentRowChanged.connect(self.on_select)
        split.addWidget(self.lst)

        right = QWidget()
        v = QVBoxLayout(right)
        self.info = QLabel("选择一位邻居")
        self.info.setWordWrap(True)
        self.info.setStyleSheet("background:#f6f9fe; border:1px solid #dfe4ec;"
                                "border-radius:8px; padding:10px;")
        self.info.setMinimumHeight(110)
        v.addWidget(self.info)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("background:#eaf3ff; color:#1668c9; border:1px solid #b9d4f5;"
                                  "border-radius:8px; padding:6px 9px; font-size:11px;")
        v.addWidget(self.status)

        grid = QGridLayout()
        self.buttons = {}
        items = [
            ("私聊", "chat"), ("发文件", "file"), ("喂一把草", "feed"),
            ("摸摸头", "pet"), ("一起玩", "play"), ("送礼物", "gift"),
            ("请 Ta 来串门", "invite"), ("我去串门", "visit"),
            ("延长串门 10 分钟", "extend"), ("驱赶客人", "evict"),
            ("召回我的牛", "recall"), ("发起对战", "pk"),
            ("留张便签", "note"), ("拉黑 / 不接客", "block"),
            ("重置配对指纹", "unpin"),
        ]
        for i, (label, key) in enumerate(items):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, k=key: self.action(k))
            grid.addWidget(btn, i // 3, i % 3)
            self.buttons[key] = btn
        v.addLayout(grid)
        v.addStretch(1)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        root.addWidget(split)
        self.refresh()

    def current_dev(self) -> str:
        row = self.lst.currentRow()
        if row < 0 or row >= self.lst.count():
            return ""
        return self.lst.item(row).data(Qt.UserRole) or ""

    def refresh(self):
        mgr = self.mgr
        node = mgr.node
        self.lbl_room.setText(
            f"房间 {node.room_code if node else '（未启用）'} · "
            f"我：{node.nick if node else '-'}  Lv{mgr.state.level} {mgr.state.title()}")
        cur = self.current_dev()
        self.lst.clear()
        if not node:
            it = QListWidgetItem("联机未启用，请到「设置 → 联机」开启")
            self.lst.addItem(it)
            self.update_status()
            return
        for p in node.peers():
            key = skins.normalize(p.get("skin"))
            coat = p.get("coat") or skins.name_of(key)
            it = QListWidgetItem(
                f"{p['nick']}   Lv{p['level']}  {'★' * p['stars']}{'☆' * (5 - p['stars'])}\n"
                f"{coat} · {p['title'] or '小牛犊'} · "
                f"在线 {p['online_secs'] // 60} 分钟")
            it.setIcon(QIcon(skins.icon_path(key)))
            it.setData(Qt.UserRole, p["dev"])
            self.lst.addItem(it)
        if cur:
            for i in range(self.lst.count()):
                if self.lst.item(i).data(Qt.UserRole) == cur:
                    self.lst.setCurrentRow(i)
                    break
        elif self.lst.count():
            self.lst.setCurrentRow(0)
        has = bool(self.current_dev())
        for k, btn in self.buttons.items():
            btn.setEnabled(has or k in ("extend", "evict", "recall"))
        self.on_select()
        self.update_status()

    def update_status(self):
        """只刷新状态条；串门中每秒调用，避免整表重建导致列表闪烁。"""
        v = self.mgr.cfg_value("visit_minutes", 20)
        if v == social.VisitDuration.UNLIMITED:
            label = "不限时（手动召回 / 驱赶）"
        elif v == 0:
            label = "按熟悉度自动（3~15 分钟）"
        else:
            label = f"{v} 分钟"
        self.status.setText(f"串门状态：{self.mgr.visit_status()}"
                            f"　·　时长档：{label}")

    def on_select(self, *_):
        dev = self.current_dev()
        if not dev or not self.mgr.node:
            self.info.setText("选择一位邻居")
            return
        p = self.mgr.node.peer_info(dev)
        fam = self.mgr.state.fam(dev)
        self.info.setText(
            f"<b>{p['nick']}</b> · {p['title'] or '小牛犊'} · Lv{p['level']}<br>"
            f"设备 {dev[:8]}… 指纹 {p['fingerprint']}<br>"
            f"熟悉度 {fam:.0f}/100  {'★' * p['stars']}{'☆' * (5 - p['stars'])} · "
            f"对方对我 {p['their_familiarity']:.0f}<br>"
            f"心情 {p['mood'] or '未知'} · {p['addr']}:{p['port']} · "
            f"{'手动链路' if p['manual'] else '自动发现'}"
            + ("<br><span style='color:#c0392b'>已设为不接客</span>" if p["blocked"] else ""))
        self.buttons["block"].setText("取消拉黑" if p["blocked"] else "拉黑 / 不接客")

    def action(self, key):
        dev = self.current_dev()
        mgr = self.mgr
        node = mgr.node
        if key in ("extend", "evict", "recall"):
            {"extend": lambda: mgr.extend_visit(10),
             "evict": mgr.evict_guest,
             "recall": mgr.recall_pet}[key]()
            self.update_status()
            return
        if not dev or not node:
            return
        if key == "chat":
            mgr.show_chat(dev)
        elif key == "file":
            mgr.send_file_dialog(dev)
        elif key in dict(SOCIAL_LABELS):
            node.send_social(key, dev)
            mgr.say(f"给 {node.peer_info(dev)['nick']} 发了个互动~")
        elif key == "invite":
            mgr.invite(dev)
        elif key == "visit":
            mgr.manual_visit(dev)
        elif key == "pk":
            names = [n for _, n, _ in PK_GAMES]
            g, ok = QInputDialog.getItem(self, "选个玩法", "和这位邻居玩什么？",
                                         names, 0, False)
            if ok:
                mgr.start_pk(dev, PK_GAMES[names.index(g)][0])
        elif key == "note":
            text, ok = QInputDialog.getText(self, "留张便签", "想说点什么？")
            if ok and text.strip():
                node.send_note(text.strip(), dev)
                mgr.say("便签送到啦~")
        elif key == "block":
            node.set_blocked(dev, not node.is_blocked(dev))
            self.refresh()
        elif key == "unpin":
            node.identity.forget_pin(dev)
            QMessageBox.information(self, "已重置",
                                    "已删除对方的指纹登记。下次连接会按「信任首次使用」重新配对。")

    def manual_connect(self):
        text, ok = QInputDialog.getText(self, "手动直连", "IP:端口（如 192.168.1.8:47001）")
        if not ok or not text.strip():
            return
        addr, _, port = text.strip().partition(":")
        if not self.mgr.node:
            QMessageBox.warning(self, "未联网", "请先在设置里启用联机。")
            return
        ok2 = self.mgr.node.connect_manual(addr, int(port or 47001))
        QMessageBox.information(self, "已发起", "正在连接…" if ok2 else "地址不合法（只允许私网地址）")


# ---------------------------------------------------------------------------
# 群聊 / 私聊
# ---------------------------------------------------------------------------

class ChatInput(QTextEdit):
    """回车发送、Shift+回车换行的输入框。"""
    submitted = Signal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and \
                not (e.modifiers() & Qt.ShiftModifier):
            self.submitted.emit()
            e.accept()
            return
        super().keyPressEvent(e)


class ChatWindow(QWidget):
    """微信式聊天室：左侧会话列表 + 右侧气泡消息 + 底部输入栏。"""

    def __init__(self, mgr: NetManager):
        super().__init__()
        self.mgr = mgr
        self.current = ""
        self._refreshing = False
        self._file_progress: dict[str, QProgressBar] = {}
        self.setWindowTitle("草地牛 · 聊天室")
        self.setWindowIcon(app_icon())
        self.resize(880, 620)
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        # ---- 左：会话列表（顶部与右侧 header 严格等高，标题不再错位） ----
        left = QFrame()
        left.setObjectName("card")
        left.setFixedWidth(248)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(0)
        lhead = QFrame()
        lhead.setFixedHeight(66)
        lhead.setStyleSheet("QFrame { background:#FFFFFF; border-bottom:1px solid #EDF1F7; }")
        lhv = QHBoxLayout(lhead)
        lhv.setContentsMargins(16, 8, 14, 8)
        lhv.setSpacing(8)
        lcol = QVBoxLayout()
        lcol.setContentsMargins(0, 0, 0, 0)
        lcol.setSpacing(2)
        cap = QLabel("消息")
        cap.setObjectName("title")
        cap.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lcol.addWidget(cap)
        capsub = QLabel("最近会话")
        capsub.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        capsub.setStyleSheet("color:#8A94A6; font-size:11px;")
        lcol.addWidget(capsub)
        lhv.addLayout(lcol, 1)
        self.conv_count = QLabel("1")
        self.conv_count.setAlignment(Qt.AlignCenter)
        self.conv_count.setStyleSheet(
            "background:#EEF3FD; color:#5B78B8; border-radius:9px;"
            "font-size:10px; font-weight:bold; padding:2px 8px;")
        lhv.addWidget(self.conv_count, 0, Qt.AlignVCenter)
        lv.addWidget(lhead)

        lbody = QWidget()
        lbv = QVBoxLayout(lbody)
        lbv.setContentsMargins(10, 10, 10, 10)
        lbv.setSpacing(9)
        self.lst = QListWidget()
        self.lst.setObjectName("convList")
        self.lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lst.currentRowChanged.connect(self.on_select)
        lbv.addWidget(self.lst, 1)
        b_new = QPushButton("＋  发起私聊")
        b_new.setObjectName("soft")
        b_new.clicked.connect(self.new_private)
        lbv.addWidget(b_new)
        lv.addWidget(lbody, 1)
        root.addWidget(left)

        # ---- 右：消息区 ----
        right = QFrame()
        right.setObjectName("card")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        header = QFrame()
        header.setFixedHeight(66)
        header.setStyleSheet("QFrame { background:#FFFFFF; border-bottom:1px solid #EDF1F7; }")
        hh = QHBoxLayout(header)
        hh.setContentsMargins(16, 8, 16, 8)
        hh.setSpacing(11)
        self.header_avatar = theme.PetAvatar(avatar_source("cow"), 38)
        hh.addWidget(self.header_avatar, 0, Qt.AlignVCenter)
        hcol = QVBoxLayout()
        hcol.setContentsMargins(0, 0, 0, 0)
        hcol.setSpacing(2)
        self.title = QLabel("房间大厅")
        self.title.setObjectName("title")
        self.title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        hcol.addWidget(self.title)
        self.subtitle = QLabel("")
        self.subtitle.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.subtitle.setStyleSheet("color:#8A94A6; font-size:11px;")
        hcol.addWidget(self.subtitle)
        hh.addLayout(hcol, 1)
        rv.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background:#F7F9FC; }")
        self.msg_host = QWidget()
        self.msg_host.setStyleSheet("background:#F7F9FC;")
        self.msg_lay = QVBoxLayout(self.msg_host)
        self.msg_lay.setContentsMargins(6, 12, 6, 12)
        self.msg_lay.setSpacing(2)
        self.msg_lay.addStretch(1)
        self.scroll.setWidget(self.msg_host)
        rv.addWidget(self.scroll, 1)

        self.progress_box = QVBoxLayout()
        self.progress_box.setContentsMargins(12, 2, 12, 2)
        rv.addLayout(self.progress_box)

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(12, 6, 12, 2)
        b_sticker = QToolButton()
        b_sticker.setText("表情")
        b_sticker.setToolTip("发送表情")
        b_sticker.clicked.connect(self.send_sticker)
        toolbar.addWidget(b_sticker)
        b_file = QToolButton()
        b_file.setText("发文件")
        b_file.setToolTip("发送文件")
        b_file.clicked.connect(self.send_file)
        toolbar.addWidget(b_file)
        toolbar.addStretch(1)
        rv.addLayout(toolbar)

        input_row = QHBoxLayout()
        input_row.setContentsMargins(12, 2, 12, 12)
        input_row.setSpacing(9)
        self.edit = ChatInput()
        self.edit.setFixedHeight(74)
        self.edit.setPlaceholderText("说点什么…  Enter 发送 / Shift+Enter 换行")
        self.edit.submitted.connect(self.send)
        input_row.addWidget(self.edit, 1)
        b_send = QPushButton("发送")
        b_send.setObjectName("primary")
        b_send.setFixedHeight(74)
        b_send.setFixedWidth(88)
        b_send.clicked.connect(self.send)
        input_row.addWidget(b_send)
        rv.addLayout(input_row)
        root.addWidget(right, 1)

        self.refresh()
        self.select_conv("")

    # ---- 会话列表 ----
    def refresh(self):
        if self._refreshing:
            return
        self._refreshing = True
        try:
            dev = self.current
            self.lst.blockSignals(True)
            self.lst.clear()
            self._add_conv("", "房间大厅", "", avatar_source("cow"))
            peers = self.mgr.node.peers() if self.mgr.node else []
            for p in peers:
                self._add_conv(p["dev"], p["nick"], f"Lv{p['level']} · 在线",
                               avatar_source(p.get("skin")))
            self.conv_count.setText(str(len(peers) + 1))
            row = 0
            for i in range(self.lst.count()):
                if self.lst.item(i).data(Qt.UserRole) == dev:
                    row = i
                    break
            self.lst.setCurrentRow(row)
            self.lst.blockSignals(False)
            self._update_badges()
            self._update_header()
            self._rebuild_messages()
        finally:
            self._refreshing = False

    def _add_conv(self, key, title, preview, avatar=None):
        msgs = self.mgr.chats.get(key, [])
        last = msgs[-1].get("text", "") if msgs else (preview or "暂无消息")
        ts = msgs[-1].get("ts", 0) if msgs else 0
        it = QListWidgetItem()
        it.setData(Qt.UserRole, key)
        it.setSizeHint(QSize(226, 58))
        self.lst.addItem(it)
        row = ConvRow(title, str(last)[:28], self.mgr.unread.get(key, 0), key,
                      hms(ts) if ts else "", avatar_source=avatar)
        self.lst.setItemWidget(it, row)

    def _badge(self, key):
        return self.mgr.unread.get(key, 0)

    def _update_badges(self):
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            w = self.lst.itemWidget(it)
            if isinstance(w, ConvRow):
                w.set_unread(self.mgr.unread.get(it.data(Qt.UserRole) or "", 0))

    def _update_header(self):
        if self.current:
            p = self.mgr.node.peer_info(self.current) if self.mgr.node else {}
            self.title.setText(str(p.get("nick") or self.current[:6]))
            self.subtitle.setText("一对一私聊 · 只有你们两个人看得见")
            self.header_avatar.set_source(avatar_source(p.get("skin")))
        else:
            peers = len(self.mgr.node.peers()) if self.mgr.node else 0
            self.title.setText("房间大厅")
            self.subtitle.setText(f"{peers} 位邻居在线 · 消息对全房间可见")
            self.header_avatar.set_source(avatar_source("cow"))

    def select_conv(self, dev, force=False):
        self.current = dev or ""
        hit = False
        for i in range(self.lst.count()):
            if self.lst.item(i).data(Qt.UserRole) == self.current:
                self.lst.setCurrentRow(i)
                hit = True
                break
        self.mgr.unread[self.current] = 0
        self.on_select()          # 始终重建消息区，代码切换会话时也不会残留上一段聊天

    def on_select(self, *_args, **_kw):
        if self._refreshing:
            return
        row = self.lst.currentRow()
        if row >= 0:
            self.current = self.lst.item(row).data(Qt.UserRole) or ""
        self.mgr.unread[self.current] = 0
        self._update_header()
        self._rebuild_messages()
        self._update_badges()

    # ---- 消息气泡 ----
    def _clear_messages(self):
        while self.msg_lay.count():
            it = self.msg_lay.takeAt(0)
            w = it.widget()
            if w:
                w.hide()          # 立刻隐藏，切换会话时不残留上一屏的气泡
                w.deleteLater()
        self.msg_lay.addStretch(1)

    def _rebuild_messages(self):
        self._clear_messages()
        for item in self.mgr.chats.get(self.current, []):
            self._add_bubble(item)
        self._scroll_bottom()

    def _add_bubble(self, item):
        if item.get("kind") == "system":
            lab = QLabel(str(item.get("text", "")))
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet(
                "color:#98A2B3; font-size:10px; background:#EDF1F7;"
                "border-radius:9px; padding:3px 12px;")
            self.msg_lay.insertWidget(self.msg_lay.count() - 1, lab, 0, Qt.AlignHCenter)
            return
        bubble = ChatBubble(item, on_open=self._open_file,
                            avatar_source=self._avatar_for(item))
        self.msg_lay.insertWidget(self.msg_lay.count() - 1, bubble)

    def _avatar_for(self, item):
        """自己用当前装扮，邻居用它 presence 里的皮肤；缺信息回落经典奶牛。"""
        if item.get("mine"):
            get_skin = getattr(self.mgr, "current_skin", None)
            key = get_skin() if callable(get_skin) else None
        else:
            key = item.get("skin")
            if not key and self.mgr.node and item.get("from"):
                try:
                    key = (self.mgr.node.peer_info(item["from"]) or {}).get("skin")
                except Exception:
                    key = None
        return avatar_source(key)

    def _scroll_bottom(self):
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(
            self.scroll.verticalScrollBar().maximum()))

    def _open_file(self, path):
        if not path:
            return
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            target = path if os.path.isdir(path) else os.path.dirname(path)
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        except Exception as e:
            self.mgr.emit_log(f"打开文件失败：{e}")

    def append_message(self, key, item, store=True):
        if store:
            self.mgr._store_chat(key, item)
        if key != self.current:
            self.mgr.unread[key] = self.mgr.unread.get(key, 0) + 1
            self.refresh()
            return
        self._add_bubble(item)
        self._update_conv_preview(key, str(item.get("text", "")))
        self._scroll_bottom()

    def _update_conv_preview(self, key, text):
        """新消息同步刷新左侧会话列表的最后一条预览。"""
        for i in range(self.lst.count()):
            it = self.lst.item(i)
            if (it.data(Qt.UserRole) or "") != (key or ""):
                continue
            row = self.lst.itemWidget(it)
            if isinstance(row, ConvRow):
                row.set_preview(text)
            break

    # ---- 发送 ----
    def new_private(self):
        peers = self.mgr.node.peers() if self.mgr.node else []
        if not peers:
            QMessageBox.information(self, "没有邻居", "房间里还没有其它在线设备。")
            return
        items = [f"{p['nick']}  Lv{p['level']}" for p in peers]
        choice, ok = QInputDialog.getItem(self, "新建私聊", "和谁聊？", items, 0, False)
        if ok:
            self.select_conv(peers[items.index(choice)]["dev"])

    def send(self):
        text = self.edit.toPlainText().strip()
        if not text:
            return
        self.edit.clear()
        if not self.mgr.node:
            QMessageBox.information(self, "未联网", "请先在设置里启用联机。")
            return
        h = self.mgr.node.send_chat(text, to=self.current)
        item = {"from": self.mgr.node.dev, "nick": self.mgr.cfg["nick"] or "我",
                "text": text, "ts": h["ts"], "mine": True}
        self.append_message(self.current, item)
        r = self.mgr.state.on_chat_sent()
        if r.get("levels"):
            self.mgr.on_level_up(r)

    def send_sticker(self):
        s, ok = QInputDialog.getItem(self, "发表情", "选一个", STICKERS, 0, False)
        if not ok or not self.mgr.node:
            return
        h = self.mgr.node.send_sticker(s, to=self.current)
        self.append_message(self.current, {
            "from": self.mgr.node.dev, "nick": self.mgr.cfg["nick"] or "我",
            "text": f"[{s}]", "ts": h["ts"], "mine": True})

    def send_file(self):
        self.mgr.send_file_dialog(self.current)

    def refresh_view(self):
        """兼容旧调用：刷新消息与会话列表。"""
        self.refresh()

    def set_progress(self, tid, name, size):
        bar = QProgressBar()
        bar.setRange(0, max(1, size))
        bar.setFormat(f"接收 {name}  %p%")
        self.progress_box.addWidget(bar)
        self._file_progress[tid] = bar

    def update_progress(self, tid, received, total):
        bar = self._file_progress.get(tid)
        if bar:
            bar.setMaximum(max(1, total))
            bar.setValue(received)

    def finish_progress(self, ok, msg):
        for tid, bar in list(self._file_progress.items()):
            bar.setFormat(("完成 " if ok else "失败 ") + str(msg)[:30])
            bar.setValue(bar.maximum() if ok else 0)
        self._file_progress.clear()


# ---------------------------------------------------------------------------
# 等级面板
# ---------------------------------------------------------------------------

class LevelWindow(QWidget):
    def __init__(self, mgr: NetManager):
        super().__init__()
        self.mgr = mgr
        self.setWindowTitle("草地牛 · 等级与成就")
        self.setWindowIcon(app_icon())
        self.resize(500, 560)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(12)
        self.head = QLabel()
        self.head.setObjectName("title")
        self.head.setStyleSheet("font-size:18px; font-weight:bold; color:#3B66DE;")
        v.addWidget(self.head)
        # 静态自绘进度条：没有 chunk 动画 / 光泽 / 过渡，数值变了只重绘一次
        self.exp = StaticBar(theme.ACCENT, 20)
        self.exp.setFormat("%v / %m 经验")
        v.addWidget(self.exp)
        self.sub = QLabel()
        self.sub.setStyleSheet("color:#8A94A6;")
        v.addWidget(self.sub)

        g = QGroupBox("三围")
        gl = QGridLayout(g)
        gl.setSpacing(9)
        self.bars = {}
        colors = ("#07C160", "#F0A05A", "#6C8BF5", "#D98AB4")
        for i, (key, label) in enumerate((("mood_value", "心情"),
                                          ("satiety", "饱食"),
                                          ("stamina", "体力"),
                                          ("bond", "羁绊"))):
            gl.addWidget(QLabel(label), i, 0)
            bar = StaticBar(colors[i], 14)
            bar.setRange(0, 100)
            bar.setFormat("%v")
            gl.addWidget(bar, i, 1)
            self.bars[key] = bar
        v.addWidget(g)

        g2 = QGroupBox("怎么涨经验")
        v2 = QVBoxLayout(g2)
        v2.addWidget(QLabel(
            "喂草 +6 / 摸头 +3 / 玩耍 +8 / 戳一下 +1 / 送礼 +5\n"
            "聊天 +1 · 在线每分钟 +2 · 收到文件 +3 · 串门回家 +20\n"
            "PK 胜 +40 / 负 +18 · 别人来喂你家牛也会给它加经验\n"
            "每日经验 200 以内全额，200–300 只给 30%，超过不再增长。"))
        v.addWidget(g2)

        g3 = QGroupBox("成就与解锁")
        v3 = QVBoxLayout(g3)
        self.ach = QLabel()
        self.ach.setWordWrap(True)
        v3.addWidget(self.ach)
        v.addWidget(g3)
        row = QHBoxLayout()
        b = QPushButton("喂一把草"); b.clicked.connect(self.feed); row.addWidget(b)
        b = QPushButton("摸摸头"); b.clicked.connect(self.pet); row.addWidget(b)
        b = QPushButton("一起玩"); b.clicked.connect(self.play); row.addWidget(b)
        v.addLayout(row)
        self.refresh()

    def _local(self, kind):
        r = self.mgr.state.interact(kind, actor="local", is_owner=True)
        self.mgr.say(r.get("message", "")[:26])
        if r.get("levels"):
            self.mgr.on_level_up(r)
        self.refresh()

    def feed(self): self._local("feed")
    def pet(self): self._local("pet")
    def play(self): self._local("play")

    def refresh(self):
        s = self.mgr.state.summary()
        cur, need, pct = self.mgr.state.level_progress()
        self.head.setText(f"{s['name']}   Lv{s['level']} · {s['title']}")
        self.exp.setRange(0, need)
        self.exp.setValue(cur)
        stage = ("已满级" if s["level"] >= 30 else
                 f"Lv{s['level']} → Lv{s['level'] + 1}")
        self.exp.setFormat(f"{stage}  ·  %v / %m 经验")
        self.sub.setText(
            f"今日经验 {s['exp_today']}/200（软上限） · 青草币 {s['coins']} · "
            f"心情状态 {s['mood']} · 称号 {s['title']}")
        for key, bar in self.bars.items():
            bar.setValue(int(s.get(key, 0)))
        got = set(s["achievements"])
        lines = []
        for aid, name, desc, _ in cowlevel.ACHIEVEMENTS:
            lines.append(("✅ " if aid in got else "⬜ ") + f"{name} — {desc}")
        lines.append("已解锁外观：" + "、".join(s["accessories"]) or "—")
        self.ach.setText("\n".join(lines))


# ---------------------------------------------------------------------------
# PK 窗口
# ---------------------------------------------------------------------------

class GomokuBoard(QWidget):
    """标准 15 路五子棋棋盘：木纹底、加粗边框、五个星位与天元、A~O / 1~15 坐标。

    落子点在线与线的交叉点上（不是格子里），棋子为渐变黑白云子，
    最后一手有红圈标记，鼠标悬停在空交叉点会显示半透明预览子。
    """

    STARS = ((3, 3), (3, 11), (11, 3), (11, 11), (7, 7))
    COLS = "ABCDEFGHIJKLMNO"

    def __init__(self, mgr: NetManager, size: int = GOMOKU_BOARD_DEFAULT,
                 on_resize=None):
        super().__init__()
        self.mgr = mgr
        self.on_resize = on_resize
        self.game: social.GomokuGame | None = None
        self.set_board_size(size)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.hover: tuple[int, int] | None = None

    def set_board_size(self, px: int) -> int:
        """改变棋盘边长；网格、坐标、棋子都从格距推导，自动同比放大。"""
        px = max(GOMOKU_BOARD_MIN, min(GOMOKU_BOARD_MAX, int(px)))
        self.setFixedSize(px, px)
        self.hover = None
        self.update()
        return px

    def _margin(self) -> int:
        """四周留给 A~O / 1~15 坐标的区域，随棋盘一起放大。"""
        return max(30, round(self.width() * 0.068))

    def wheelEvent(self, e):
        """棋盘上滚轮直接缩放（向上放大），交给对战面板同步窗口与下拉。"""
        dy = e.angleDelta().y()
        if not dy:
            return
        step = 40 if dy > 0 else -40
        px = max(GOMOKU_BOARD_MIN,
                 min(GOMOKU_BOARD_MAX, self.width() + step))
        if px != self.width() and self.on_resize:
            self.on_resize(px)
        e.accept()

    def set_game(self, g):
        self.game = g
        self.hover = None
        self.update()

    def _geom(self):
        n = self.game.n if self.game else social.GOMOKU_N
        m = self._margin()
        return m, (self.width() - 2 * m) / (n - 1), n

    def _at(self, pos):
        """把鼠标位置吸附到最近的交叉点；线中间 / 已有子的位置不命中。"""
        m, cell, n = self._geom()
        x = int(round((pos.x() - m) / cell))
        y = int(round((pos.y() - m) / cell))
        if not (0 <= x < n and 0 <= y < n):
            return None
        if (abs(pos.x() - (m + x * cell)) > cell * 0.48 or
                abs(pos.y() - (m + y * cell)) > cell * 0.48):
            return None
        if self.game and self.game.board[y][x]:
            return None
        return x, y

    @staticmethod
    def _stone(p: QPainter, cx, cy, cell, color: int, alpha: int = 255):
        r = cell * 0.44
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 55))
        p.drawEllipse(QPointF(cx + cell * 0.045, cy + cell * 0.065), r, r)
        grad = QRadialGradient(QPointF(cx - r * 0.35, cy - r * 0.42), r * 1.6)
        if color == 1:
            grad.setColorAt(0.0, QColor("#707070"))
            grad.setColorAt(0.55, QColor("#292929"))
            grad.setColorAt(1.0, QColor("#0A0A0A"))
            line = QColor("#000000")
        else:
            grad.setColorAt(0.0, QColor("#FFFFFF"))
            grad.setColorAt(0.6, QColor("#F5F5F5"))
            grad.setColorAt(1.0, QColor("#BDBDBD"))
            line = QColor("#8A8A8A")
        p.setOpacity(alpha / 255.0)
        p.setPen(QPen(line, max(1.0, cell * 0.028)))
        p.setBrush(grad)
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setOpacity(1.0)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        # 木质底盘 + 细木纹
        wood = QLinearGradient(0, 0, w, h)
        wood.setColorAt(0.0, QColor("#EBCF96"))
        wood.setColorAt(0.5, QColor("#E1BA73"))
        wood.setColorAt(1.0, QColor("#D2A55B"))
        p.setPen(QPen(QColor("#8B6230"), max(2.0, w * 0.004)))
        p.setBrush(wood)
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 10, 10)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        for i in range(1, 12):
            yy = h * i / 12.0
            p.drawLine(QPointF(5, yy), QPointF(w - 5, yy + 3))

        m, cell, n = self._geom()
        end = m + (n - 1) * cell
        # 坐标（横向 A~O，纵向 1~15）：字号、线宽、星位都随格距放大
        p.setPen(QPen(QColor("#5A3E1E"), 1))
        coord_font = QFont("Segoe UI", max(9, round(cell * 0.30)))
        coord_font.setBold(True)
        p.setFont(coord_font)
        for i, ch in enumerate(self.COLS[:n]):
            p.drawText(QRectF(m + i * cell - cell / 2, 4, cell, m - 6),
                       Qt.AlignCenter, ch)
        for i in range(n):
            p.drawText(QRectF(2, m + i * cell - cell / 2, m - 6, cell),
                       Qt.AlignCenter, str(i + 1))
            p.drawText(QRectF(end + 8, m + i * cell - cell / 2, m - 10, cell),
                       Qt.AlignCenter, str(i + 1))
        # 15 条横线 + 15 条竖线，最外圈加粗
        line_w = max(1.15, cell * 0.036)
        edge_w = max(2.2, cell * 0.075)
        for i in range(n):
            p.setPen(QPen(QColor("#4E3518"),
                          edge_w if i in (0, n - 1) else line_w))
            p.drawLine(QPointF(m, m + i * cell), QPointF(end, m + i * cell))
            p.drawLine(QPointF(m + i * cell, m), QPointF(m + i * cell, end))
        # 四个星位 + 中央天元
        star_r = max(3.6, cell * 0.115)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4E3518"))
        for sx, sy in self.STARS:
            p.drawEllipse(QPointF(m + sx * cell, m + sy * cell), star_r, star_r)

        if self.game:
            # 悬停预览：只在轮到自己、该点为空时显示
            if (self.hover and not (self.game.winner or self.game.draw)
                    and getattr(self.mgr, "node", None)):
                hx, hy = self.hover
                if self.game.board[hy][hx] == 0:
                    self._stone(p, m + hx * cell, m + hy * cell, cell,
                                self.game.color_of(self.mgr.node.dev), alpha=95)
            for y in range(n):
                for x in range(n):
                    c = self.game.board[y][x]
                    if c:
                        self._stone(p, m + x * cell, m + y * cell, cell, c)
            if self.game.last:
                lx, ly = self.game.last
                px, py = m + lx * cell, m + ly * cell
                # 最后一手：淡红外晕 + 实心红圈，放大后依旧一眼能看到
                p.setPen(QPen(QColor(250, 81, 81, 90), max(4.0, cell * 0.16)))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(px, py), cell * 0.30, cell * 0.30)
                p.setPen(QPen(QColor("#FA5151"), max(2.0, cell * 0.055)))
                p.drawEllipse(QPointF(px, py), cell * 0.19, cell * 0.19)
        p.end()

    def mouseMoveEvent(self, e):
        at = self._at(e.position())
        if at != self.hover:
            self.hover = at
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if not self.game or self.game.winner or self.game.draw:
            return
        at = self._at(e.position())
        if at:
            self.mgr.send_gomoku_move(at[0], at[1])


class PkWindow(QWidget):
    """对战面板：石头剪子布 / 摇骰子 / 五子棋。"""

    def __init__(self, mgr: NetManager):
        super().__init__()
        self.mgr = mgr
        self.setWindowTitle("草地牛 · 对战乐园")
        self.setWindowIcon(app_icon())
        self.resize(640, 600)      # 切到五子棋时按棋盘尺寸自动加宽加高
        self.game = "rps"
        self.target = ""
        self.incoming: dict = {}
        try:
            preferred = int(self.mgr.cfg["gomoku_board_size"])
        except Exception:
            preferred = GOMOKU_BOARD_DEFAULT
        self._board_pref = preferred
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        self.head = QLabel("选一位邻居发起挑战")
        self.head.setObjectName("title")
        v.addWidget(self.head)

        row = QHBoxLayout()
        row.addWidget(QLabel("对战玩法"))
        self.cb_game = QComboBox()
        for key, name, _ in PK_GAMES:
            self.cb_game.addItem(name, key)
        self.cb_game.currentIndexChanged.connect(self.on_game_changed)
        row.addWidget(self.cb_game, 1)
        v.addLayout(row)
        self.rule = QLabel(PK_GAMES[0][2])
        self.rule.setWordWrap(True)
        self.rule.setMinimumHeight(40)
        self.rule.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.rule.setStyleSheet("color:#8A94A6;")
        v.addWidget(self.rule)

        self.stack = QStackedWidget()
        # ---- 页 0：五回合出招 ----
        setup = QWidget()
        sv = QVBoxLayout(setup)
        sv.setContentsMargins(0, 0, 0, 0)
        g = QGroupBox("我的五回合出招")
        gl = QGridLayout(g)
        self.moves: list[QComboBox] = []
        for i in range(5):
            lab = QLabel(f"第 {i + 1} 回合")
            gl.addWidget(lab, i, 0)
            cb = QComboBox()
            cb.addItems(PK_MOVES + ["随机"])
            cb.setCurrentIndex(3)
            gl.addWidget(cb, i, 1)
            self.moves.append(cb)
        sv.addWidget(g)
        b_rand = QPushButton("全部随机")
        b_rand.clicked.connect(self.randomize)
        sv.addWidget(b_rand, 0, Qt.AlignLeft)
        sv.addStretch(1)
        self.stack.addWidget(setup)
        # ---- 页 1：五子棋 ----
        gom = QWidget()
        gv = QVBoxLayout(gom)
        gv.setContentsMargins(0, 0, 0, 0)
        self.gomoku_status = QLabel("等待开局…")
        self.gomoku_status.setObjectName("accent")
        gv.addWidget(self.gomoku_status)
        self.board = GomokuBoard(mgr, size=preferred,
                                 on_resize=self.on_board_resized)
        gv.addWidget(self.board, 0, Qt.AlignCenter)

        # v2.4.2：棋盘尺寸档位 + 滚轮微调提示 + 认输，合成一行省高度
        tools = QHBoxLayout()
        tools.addWidget(QLabel("棋盘大小"))
        self.cb_board = QComboBox()
        self.cb_board.blockSignals(True)
        for px in GOMOKU_BOARD_SIZES:
            self.cb_board.addItem(f"{px} px", px)
        self.cb_board.addItem("自定义", 0)
        self.cb_board.blockSignals(False)
        self.cb_board.currentIndexChanged.connect(self.on_board_size_changed)
        tools.addWidget(self.cb_board)
        hint = QLabel("滚轮也能缩放 · 落子点在线的交叉处")
        hint.setStyleSheet("color:#8A94A6;")
        tools.addWidget(hint)
        tools.addStretch(1)
        b_resign = QPushButton("认输")
        b_resign.setObjectName("danger")
        b_resign.clicked.connect(mgr.resign_gomoku)
        tools.addWidget(b_resign)
        gv.addLayout(tools)
        self._sync_board_combo(self.board.width())
        self.stack.addWidget(gom)
        v.addWidget(self.stack, 1)

        row2 = QHBoxLayout()
        self.btn_challenge = QPushButton("发起挑战")
        self.btn_challenge.setObjectName("primary")
        self.btn_challenge.clicked.connect(self.challenge)
        row2.addWidget(self.btn_challenge)
        self.btn_accept = QPushButton("应战")
        self.btn_accept.setObjectName("green")
        self.btn_accept.clicked.connect(self.accept)
        self.btn_accept.setEnabled(False)
        row2.addWidget(self.btn_accept)
        row2.addStretch(1)
        v.addLayout(row2)

        self.report = QTextBrowser()
        self.report.setFixedHeight(120)
        self.report.setHtml(
            "<span style='color:#98A2B3'>选好玩法、点「发起挑战」，战报会出现在这里。</span>")
        v.addWidget(self.report)

    # ---- 玩法切换 ----
    def on_game_changed(self, idx):
        self.game = self.cb_game.itemData(idx) or "rps"
        stack = getattr(self, "stack", None)
        if stack is None:            # 构造期 addItem 可能提前触发信号
            return
        desc = next((d for k, _, d in PK_GAMES if k == self.game), "")
        self.rule.setText(desc + (" · 双方用同一随机种子演算，结果不受网速影响。"
                                  if self.game in ("rps", "dice") else
                                  " · 按设备号排序决定先手（黑棋）。"))
        is_gom = self.game == "gomoku"
        stack.setCurrentIndex(1 if is_gom else 0)
        # 五子棋模式把规则说明与战报压薄，把高度全让给棋盘
        rule = getattr(self, "rule", None)
        if rule is not None:
            rule.setVisible(not is_gom)
        rep = getattr(self, "report", None)
        if rep is not None:
            rep.setFixedHeight(72 if is_gom else 120)
        if is_gom:
            self.apply_board_size(self.board.width(), save=False)
        else:
            self.resize(640, 600)
        options = (PK_MOVES + ["随机"]) if self.game == "rps" else \
                  (["1 点", "2 点", "3 点", "4 点", "5 点", "6 点", "随机"])
        for cb in self.moves:
            cb.blockSignals(True)
            cb.clear()
            cb.addItems(options)
            cb.setCurrentIndex(len(options) - 1)
            cb.blockSignals(False)

    # ---- v2.4.2 棋盘尺寸：档位 / 滚轮 / 屏幕自适应 ----
    @staticmethod
    def _headless() -> bool:
        """离屏截图与自动化测试不做屏幕收敛，方便验证真实放大尺寸。"""
        try:
            return QGuiApplication.platformName().lower() in ("offscreen", "minimal")
        except Exception:
            return False

    @classmethod
    def _screen_cap(cls) -> int:
        try:
            if cls._headless():
                return 0
            scr = QApplication.primaryScreen().availableGeometry()
            return max(GOMOKU_BOARD_MIN,
                       min(scr.height() - GOMOKU_WINDOW_EXTRA_H,
                           scr.width() - GOMOKU_WINDOW_EXTRA_W))
        except Exception:
            return 0

    def _fit_window(self, px: int):
        w = px + GOMOKU_WINDOW_EXTRA_W
        h = px + GOMOKU_WINDOW_EXTRA_H
        if not self._headless():
            try:
                scr = QApplication.primaryScreen().availableGeometry()
                w = min(w, max(560, scr.width() - 40))
                h = min(h, max(560, scr.height() - 40))
            except Exception:
                pass
        self.resize(w, h)

    def _sync_board_combo(self, px: int):
        idx = self.cb_board.findData(px)
        if idx < 0:
            idx = self.cb_board.findData(0)
            if idx < 0:
                return
            self.cb_board.setItemText(idx, f"自定义 · {px} px")
        self.cb_board.blockSignals(True)
        self.cb_board.setCurrentIndex(idx)
        self.cb_board.blockSignals(False)

    def apply_board_size(self, px: int, save=True) -> int:
        """统一改棋盘、下拉与窗口；小屏幕上自动收敛到放得下的尺寸。"""
        px = max(GOMOKU_BOARD_MIN, min(GOMOKU_BOARD_MAX, int(px)))
        preferred = px
        cap = self._screen_cap()
        if cap and px > cap:
            px = max(GOMOKU_BOARD_MIN, int(cap))
        self.board.set_board_size(px)
        self._sync_board_combo(px)
        if save:
            try:
                self.mgr.cfg["gomoku_board_size"] = preferred
                saver = getattr(self.mgr.cfg, "save", None)
                if saver:
                    saver()
            except Exception:
                pass
        if self.game == "gomoku":
            self._fit_window(px)
        return px

    def on_board_size_changed(self, idx):
        px = self.cb_board.itemData(idx)
        if px:
            self.apply_board_size(px)

    def on_board_resized(self, px):
        """棋盘上滚轮缩放的回调。"""
        self.apply_board_size(px)

    def _moves(self) -> list[int]:
        out = []
        for cb in self.moves:
            i, n = cb.currentIndex(), cb.count() - 1
            out.append(random.randint(0, n - 1) if i >= n else i)
        return out

    def randomize(self):
        for cb in self.moves:
            cb.setCurrentIndex(cb.count() - 1)

    def _set_game(self, game):
        idx = self.cb_game.findData(game)
        if idx >= 0 and idx != self.cb_game.currentIndex():
            self.cb_game.blockSignals(True)
            self.cb_game.setCurrentIndex(idx)
            self.cb_game.blockSignals(False)
            self.on_game_changed(idx)

    def refresh(self):
        s = self.mgr.state.summary()
        if not self.target:
            self.head.setText(f"选一位邻居发起挑战 · 我方 {s['name']} Lv{s['level']}")

    # ---- 挑战 / 应战 ----
    def begin_challenge(self, dev, game="rps"):
        self.target = dev
        self.incoming = {}
        self.game = game
        self._set_game(game)
        self.btn_accept.setEnabled(False)
        p = self.mgr.node.peer_info(dev) if self.mgr.node else {}
        self.head.setText(f"挑战 {p.get('nick', dev[:6])} · Lv{p.get('level', 1)}")
        self.report.clear()
        self.report.append("选好玩法后点「发起挑战」，等对方应战。")
        self.show()
        self.raise_()

    def challenge(self):
        if not self.target:
            self.mgr.start_pk(None, self.game)
            return
        self.mgr.send_pk_challenge(self.target, self._moves(), self.game)
        self.report.append("战书已发出，等对方应战…")
        self.btn_challenge.setEnabled(False)

    def receive_challenge(self, dev, h):
        self.target = dev
        self.incoming = h
        game = h.get("game", "rps")
        self.game = game
        self._set_game(game)
        self.btn_accept.setEnabled(True)
        self.btn_challenge.setEnabled(True)
        self.head.setText(f"{h.get('nick', dev[:6])} 邀你玩"
                          f"{PK_GAME_NAMES.get(game, '对战')} · Lv{h.get('level', 1)}")
        self.report.append(f"收到挑战！玩法：{PK_GAME_NAMES.get(game, '对战')}。")
        if self.mgr.is_away:
            self.mgr.note_away(f"{h.get('nick', dev[:6])} 发来对战挑战"
                               "（外出中不弹窗，回家后可到对战面板应战）", "pk")
            return
        self.show()
        self.raise_()

    def accept(self):
        if not self.incoming:
            return
        self.mgr.accept_pk(self.target, self.incoming, self._moves())
        self.btn_accept.setEnabled(False)

    # ---- 结果 ----
    def show_result(self, result: dict, won: bool, my_name: str, game: str = "rps"):
        self.head.setText("🏆 赢啦！" if won else "这局没赢，下次再来")
        self.btn_challenge.setEnabled(True)
        self.report.append(f"种子 {result['seed'][:16]}…（两端一致）")
        for r in result["rounds"]:
            if game == "dice":
                da = " + ".join(social.DICE_NAMES[d - 1] for d in r["dice_a"])
                db = " + ".join(social.DICE_NAMES[d - 1] for d in r["dice_b"])
                self.report.append(
                    f"第 {r['index']} 回合：[{da}] = {r['point_a']}  vs  "
                    f"[{db}] = {r['point_b']} → {r['verdict']}")
            else:
                self.report.append(
                    f"第 {r['index']} 回合：{r['name_a']} vs {r['name_b']} → {r['verdict']}"
                    f"　士气 {r['hp_a']:.0f}:{r['hp_b']:.0f}")
        self.report.append(f"<b>{result['summary']}</b>（{my_name} {'胜' if won else '负'}）")

    # ---- 五子棋 ----
    def show_gomoku(self, g):
        if not g:
            return
        self.stack.setCurrentIndex(1)
        self.board.set_game(g)
        self.btn_accept.setEnabled(False)
        self.btn_challenge.setEnabled(True)
        self.report.append("五子棋开局！黑棋先手，点棋盘交叉点落子。")
        self.update_gomoku(g)
        self.show()
        self.raise_()

    def update_gomoku(self, g):
        self.board.set_game(g)
        my_dev = self.mgr.node.dev if self.mgr.node else ""
        if g.winner:
            self.gomoku_status.setText("对局结束 · " +
                                       ("你赢了 🎉" if g.winner == my_dev else "对方五子连珠"))
        elif g.draw:
            self.gomoku_status.setText("棋盘下满 · 平局")
        elif g.turn == my_dev:
            self.gomoku_status.setText("轮到你落子 · 你执" +
                                       ("黑棋" if g.first == my_dev else "白棋"))
        else:
            self.gomoku_status.setText("等待对方落子…")

    def show_gomoku_result(self, won: bool, summary: str, g):
        self.head.setText("🏆 五子连珠！" if won else "这局没赢，再来一盘")
        if g:
            self.update_gomoku(g)
        self.report.append(f"<b>{summary}</b>")


# ---------------------------------------------------------------------------
# 网络诊断
# ---------------------------------------------------------------------------

class DiagnosticsWindow(QWidget):
    def __init__(self, mgr: NetManager):
        super().__init__()
        self.mgr = mgr
        self.setWindowTitle("草地牛 · 网络诊断")
        self.setWindowIcon(app_icon())
        self.resize(640, 500)
        v = QVBoxLayout(self)
        self.info = QLabel()
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        self.nics = QTextBrowser()
        v.addWidget(self.nics)
        self.logview = QTextBrowser()
        self.logview.setMaximumHeight(160)
        v.addWidget(self.logview)
        row = QHBoxLayout()
        b = QPushButton("刷新"); b.clicked.connect(self.refresh); row.addWidget(b)
        b = QPushButton("重启网络"); b.clicked.connect(lambda: self.mgr.restart_node()); row.addWidget(b)
        b = QPushButton("打开接收目录")
        b.clicked.connect(lambda: os.startfile(self.mgr.node.recv_dir if self.mgr.node
                                               else os.path.join(cfg_dir(), "downloads")))
        row.addWidget(b)
        v.addLayout(row)
        self.refresh()

    def append_log(self, text):
        self.logview.append(f"[{hms(time.time())}] {text}")
        self.logview.moveCursor(QTextCursor.End)

    def refresh(self):
        node = self.mgr.node
        if not node:
            self.info.setText("联机未启用。到「设置 → 联机」填房间码并勾选启用。")
            return
        d = node.diagnostics()
        self.info.setText(
            f"设备号 <code>{d['dev']}</code> · 指纹 <b>{d['fingerprint']}</b><br>"
            f"房间 <b>{d['room']}</b> · 密钥前缀 {d['room_key']} · TLS 1.3 双向证书<br>"
            f"TCP {d['tcp_port']} / UDP {d['udp_port']} · 在线邻居 {d['peers']} · "
            f"已配对 {d['pins']} 台 · 接收目录 {d['recv_dir']}<br>"
            f"广播去向：" + ("；".join(f"{t['ip']}→{t['broadcast']}" for t in d["targets"]) or "全网广播"))
        lines = ["<b>网卡体检</b>"]
        for n in d["nics"]:
            mark = "✅" if n["used"] else "⏭"
            lines.append(f"{mark} <b>{n['name']}</b> — {n['note']}<br>"
                         f"　　{n['addresses']}")
        self.nics.setHtml("<br>".join(lines))


# ---------------------------------------------------------------------------
# 设置页（供 main.SettingsDialog 调用）
# ---------------------------------------------------------------------------

def build_level_page(mgr: NetManager, dlg) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(12)
    g = QGroupBox("宠物档案")
    v = QVBoxLayout(g)
    row = QHBoxLayout()
    row.addWidget(QLabel("名字"))
    ed = QLineEdit(mgr.cfg["pet_name"] or "草地牛")
    ed.setPlaceholderText("给宠物起个名字")
    row.addWidget(ed)

    def commit_name(quiet=False):
        name = ed.text().strip() or "草地牛"
        mgr.cfg.__setitem__("pet_name", name)
        mgr.cfg.save()
        mgr.state.name = name
        mgr.state.save()
        if not quiet:
            mgr.pet.say("记住新名字啦~")
            mgr.pet.update_level_badge()

    b = QPushButton("更新名字")
    b.setObjectName("soft")
    b.clicked.connect(lambda _=False: commit_name())
    row.addWidget(b)
    v.addLayout(row)
    v.addWidget(dlg.check("显示等级徽章", "show_level_badge",
                          lambda: mgr.pet.update_level_badge()))
    v.addWidget(dlg.slider("徽章不透明度", "badge_opacity", 30, 100, "%",
                           lambda: mgr.pet.update_level_badge()))
    lay.addWidget(g)

    g2 = QGroupBox("当前状态")
    v2 = QVBoxLayout(g2)
    lbl = QLabel()
    lbl.setWordWrap(True)
    v2.addWidget(lbl)
    # 静态自绘经验条：无任何动画效果
    bar = StaticBar(theme.ACCENT, 18)
    v2.addWidget(bar)
    lay.addWidget(g2)

    row = QHBoxLayout()
    b = QPushButton("打开等级面板")
    b.clicked.connect(mgr.show_level)
    row.addWidget(b)
    b = QPushButton("查看成就说明")
    b.clicked.connect(lambda: QMessageBox.information(
        w, "成就", "升级、互动、串门、对战、聊天、收文件都会解锁成就。\n"
                   "每日经验有上限，慢慢养比较有成就感~"))
    row.addWidget(b)
    lay.addLayout(row)
    lay.addStretch(1)

    def sync():
        s = mgr.state.summary()
        cur, need, pct = mgr.state.level_progress()
        lbl.setText(f"<b>{s['name']}</b> · Lv{s['level']} · {s['title']}<br>"
                    f"经验 {cur}/{need} · 今日 {s['exp_today']}/200 · "
                    f"青草币 {s['coins']} · 成就 {len(s['achievements'])}/{len(cowlevel.ACHIEVEMENTS)}")
        bar.setRange(0, need)
        bar.setValue(cur)
        ed.setText(mgr.cfg["pet_name"] or "草地牛")
    w._sync = sync
    w._commit = lambda: commit_name(quiet=True)
    sync()
    return w


def build_network_page(mgr: NetManager, dlg) -> QWidget:
    # 联机页控件较多，小屏 / 固定高度对话框会把分组压扁造成重叠，
    # 用可滚动容器保证内容始终按自然高度排布。
    outer = QWidget()
    ol = QVBoxLayout(outer)
    ol.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    w = QWidget()
    lay = QVBoxLayout(w)

    g = QGroupBox("房间与身份")
    v = QGridLayout(g)
    v.addWidget(QLabel("房间码"), 0, 0)
    room = QLineEdit(mgr.cfg["room_code"] or "")
    room.setPlaceholderText("同一局域网填相同的码，例如 GRASSCOW2026")
    v.addWidget(room, 0, 1)
    v.addWidget(QLabel("我的昵称"), 1, 0)
    nick = QLineEdit(mgr.cfg["nick"] or "")
    nick.setPlaceholderText(os.environ.get("COMPUTERNAME", "我的电脑"))
    v.addWidget(nick, 1, 1)
    v.addWidget(QLabel("TCP 端口"), 2, 0)
    # 用 QLineEdit + 整数校验而非 QSpinBox：全局 QSS 给 spinbox 加了圆角/内边距，
    # 却没定义 ::up-button / ::down-button 子控件，箭头会被画成残缺的竖线。
    port = QLineEdit(str(mgr.cfg["net_port"]))
    port.setValidator(QIntValidator(1024, 65535, port))
    v.addWidget(port, 2, 1)
    v.addWidget(QLabel("UDP 发现端口"), 3, 0)
    udp = QLineEdit(str(mgr.cfg["udp_port"]))
    udp.setValidator(QIntValidator(1024, 65535, udp))
    v.addWidget(udp, 3, 1)
    lay.addWidget(g)

    g2 = QGroupBox("开关")
    v2 = QVBoxLayout(g2)
    enable = QCheckBox("启用局域网联机")
    enable.setChecked(bool(mgr.cfg["net_enabled"]))
    v2.addWidget(enable)
    v2.addWidget(dlg.check("开机后自动联网", "net_auto_start"))
    v2.addWidget(dlg.check("允许新设备配对（信任首次使用）", "allow_pairing"))
    v2.addWidget(dlg.check("自动接收文件（不推荐）", "auto_accept_files"))
    v2.addWidget(dlg.check("接受别人来串门", "accept_visit"))
    v2.addWidget(dlg.check("允许宠物自动串门", "auto_visit"))
    v2.addWidget(dlg.slider("自动串门间隔", "visit_interval", 3, 120, " 分钟"))
    v2.addWidget(dlg.check("来客人时在屏幕上显示", "show_guest"))
    # 串门时长是高频设置，放在开关分组之前，保证打开设置页第一屏就能看到

    g3 = QGroupBox("串门")
    v3 = QVBoxLayout(g3)
    row_dur = QHBoxLayout()
    row_dur.addWidget(QLabel("串门时长"))
    dur = QComboBox()
    dur.addItem("按熟悉度自动（3~15 分钟）", 0)
    for _m in (5, 10, 20, 30, 60, 120):
        dur.addItem(f"{_m} 分钟", _m)
    dur.addItem("不限时（手动召回 / 驱赶）", social.VisitDuration.UNLIMITED)
    row_dur.addWidget(dur, 1)
    v3.addLayout(row_dur)
    dur_tip = QLabel("牛去别人家做客的时长，默认 20 分钟。修改后立即生效，"
                     "正在串门时也会同步给对方；「不限时」需手动召回或由对方驱赶。")
    dur_tip.setWordWrap(True)
    # 固定最小高度：QScrollArea 内 wordWrap 标签被压缩时文字会溢出到相邻控件上
    dur_tip.setMinimumHeight(40)
    dur_tip.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    dur_tip.setStyleSheet("color:#8A94A6; font-size:11px;")
    v3.addWidget(dur_tip)
    lay.addWidget(g3)
    lay.addWidget(g2)

    row = QHBoxLayout()
    apply_btn = QPushButton("应用并重启网络")
    apply_btn.setObjectName("primary")
    row.addWidget(apply_btn)
    diag = QPushButton("网络诊断")
    diag.clicked.connect(mgr.show_diagnostics)
    row.addWidget(diag)
    nb = QPushButton("邻居列表")
    nb.clicked.connect(mgr.show_neighbors)
    row.addWidget(nb)
    # 操作按钮与状态提示放在滚动区外，滚动设置项时也始终可见

    tip = QLabel()
    tip.setWordWrap(True)
    tip.setMinimumHeight(56)
    tip.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    tip.setStyleSheet("color:#8A94A6; font-size:11px;")
    lay.addStretch(1)

    def port_value(widget, default):
        try:
            v = int(widget.text())
            return v if 1024 <= v <= 65535 else default
        except (ValueError, TypeError):
            return default

    _syncing = {"v": False}

    def on_dur_changed(_):
        if _syncing["v"]:
            return
        mgr.apply_visit_duration(int(dur.currentData()))

    dur.currentIndexChanged.connect(on_dur_changed)

    def commit(silent=True):
        """把文本控件写回配置；主设置页点「保存」时也会走这里。"""
        mgr.cfg["room_code"] = room.text().strip().upper()
        mgr.cfg["nick"] = nick.text().strip()
        mgr.cfg["net_port"] = port_value(port, 47001)
        mgr.cfg["udp_port"] = port_value(udp, 47000)
        mgr.cfg["net_enabled"] = enable.isChecked()
        mgr.cfg.save()
        if mgr.cfg["net_enabled"] and not mgr.cfg["room_code"]:
            if not silent:
                QMessageBox.warning(w, "还差一步", "启用联机必须填写房间码。")
            return False
        node = mgr.node
        changed = (bool(node) != bool(mgr.cfg["net_enabled"]) or
                   (node and (node.room_code != mgr.cfg["room_code"] or
                              getattr(node, "tcp_port", 0) != mgr.cfg["net_port"] or
                              getattr(node, "udp_port", 0) != mgr.cfg["udp_port"])))
        if silent and not changed:
            return True
        ok = mgr.apply_settings()
        if not silent:
            QMessageBox.information(w, "联机",
                                    ("已启动，稍等几秒邻居就会出现。" if ok else
                                     "网络未启动（未启用或端口被占用），可到「网络诊断」查看原因。"))
        return ok

    def apply():
        commit(silent=False)
        sync()

    apply_btn.clicked.connect(apply)

    def sync():
        _syncing["v"] = True
        room.setText(mgr.cfg["room_code"] or "")
        nick.setText(mgr.cfg["nick"] or "")
        port.setText(str(mgr.cfg["net_port"]))
        udp.setText(str(mgr.cfg["udp_port"]))
        enable.setChecked(bool(mgr.cfg["net_enabled"]))
        idx = dur.findData(int(mgr.cfg_value("visit_minutes", 20)))
        dur.setCurrentIndex(idx if idx >= 0 else dur.findData(20))
        node = mgr.node
        if node:
            tip.setText(
                f"当前：房间 {node.room_code} · 设备 {node.dev[:8]}… · "
                f"指纹 {petnet.Identity.pretty_fingerprint(node.identity.fingerprint)} · "
                f"在线 {len(node.links)} 台<br>"
                "身份私钥用 Windows DPAPI 加密保存，拷到别的账户/机器会解不开——"
                "删掉 net/device.key 重新生成并重新配对即可。")
        else:
            tip.setText("未联网。房间码相同的设备会自动互相发现；"
                        "不同房间码的设备连「房间是否存在」都探测不到。")
        _syncing["v"] = False
    scroll.setWidget(w)
    ol.addWidget(scroll)
    ol.addLayout(row)
    ol.addWidget(tip)
    outer._sync = sync
    outer._commit = lambda: commit(silent=True)
    w._sync = sync
    w._commit = outer._commit
    sync()
    return outer


# ---------------------------------------------------------------------------
# 菜单 / 热键挂载
# ---------------------------------------------------------------------------

def extend_pet_menu(mgr: NetManager, menu: QMenu, parent=None):
    sub = QMenu("局域网互动", menu)
    sub.setStyleSheet(LIGHT_QSS)
    sub.addAction("邻居列表", mgr.show_neighbors)
    sub.addAction("群聊 / 一对一私聊", lambda: mgr.show_chat(""))
    sub.addAction("等级与成就", mgr.show_level)
    sub.addSeparator()
    state = sub.addAction(mgr.visit_status())
    state.setEnabled(False)
    sub.addAction("我去串门…", lambda: mgr.manual_visit())
    sub.addAction("邀请 Ta 来串门…", lambda: mgr.invite())
    sub.addAction("召回我的牛", mgr.recall_pet)
    sub.addAction("驱赶客人", mgr.evict_guest)
    sub.addAction("延长串门 10 分钟", lambda: mgr.extend_visit(10))
    sub.addSeparator()
    play = QMenu("发起对战…", sub)
    play.setStyleSheet(LIGHT_QSS)
    for key, name, _ in PK_GAMES:
        play.addAction(name, lambda _=False, k=key: mgr.start_pk(None, k))
    sub.addMenu(play)
    sub.addAction("发送文件…", lambda: mgr.send_file_dialog(""))
    sub.addSeparator()
    sub.addAction("对战乐园（石头剪子布 / 骰子 / 五子棋）",
                  lambda: mgr.show_window("pk"))
    sub.addAction("网络诊断…", mgr.show_diagnostics)
    menu.addMenu(sub)
    return sub


def extend_tray_menu(mgr: NetManager, menu: QMenu):
    menu.addAction("邻居列表  (Ctrl+Alt+N)", mgr.show_neighbors)
    menu.addAction("群聊 / 私聊  (Ctrl+Alt+M)", lambda: mgr.show_chat(""))
    menu.addAction("等级与成就  (Ctrl+Alt+L)", mgr.show_level)
    menu.addAction("召回我的牛", mgr.recall_pet)
    menu.addAction("驱赶客人", mgr.evict_guest)


def handle_hotkey(mgr: NetManager, code: int) -> bool:
    if code == 4:
        mgr.show_neighbors()
    elif code == 5:
        mgr.show_chat("")
    elif code == 6:
        mgr.show_level()
    else:
        return False
    return True
