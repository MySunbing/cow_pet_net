# -*- coding: utf-8 -*-
"""
草地牛 · 桌面宠物  (Windows / PySide6)

功能：透明置顶窗口、10 套逐帧动作、拖拽/点击/双击/滚轮互动、自动漫步与随机动作、
      气泡台词、程序化合成音效、系统托盘、动作快捷选择器、全局热键、设置面板、
      JSON 配置持久化、HKCU 注册表开机自启、单实例 IPC；
      v2.0 起增加等级养成系统与局域网互动（自动串门 / 邀请 / PK / 群聊 / 私聊 / 文件）；
      v2.1 起串门时长可调，支持驱赶客人 / 召回宠物、外出期间静默本地提示；
      v2.2 起加入多套宠物样式、石头剪子布 / 摇骰子 / 五子棋、文件另存与微信式聊天室、
      统一的现代界面主题，以及设置页「保存 / 取消」语义；
      v2.3 起串门访客按对方自身样式显示、五子棋升级为 15 路标准棋盘。
      v2.4 起聊天室用宠物贴图圆形头像、标题两栏对齐，所有窗口统一应用图标。
      v2.4.1 起对话泡 / 动作面板与宠物共用同一窗口层级，不再独自浮到上层。
      v2.4.2 起五子棋棋盘放大，并支持尺寸档位与滚轮缩放。
      v2.4.3 起新增第 7 套外观「3D 草地牛」（外部 3D 切片贴图导入）。
      v2.4.4 将该外观的贴图整体换成 v2 调色修正版（更白净、斑块更清晰）。
      v2.4.5 再换成 v3 修正版（牛身更亮、草地更鲜绿、腮红更明显）。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes
import json
import math
import os
import random
import struct
import sys
import tempfile
import time
import wave

from PySide6.QtCore import Qt, QTimer, QPoint, QSize, QRect, QPropertyAnimation
from PySide6.QtGui import (QPixmap, QPainter, QColor, QFont, QIcon,
                           QTransform, QPainterPath, QCursor, QPen, QBrush,
                           QFontMetrics, QGuiApplication)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QMenu, QSystemTrayIcon,
                               QDialog, QTabWidget, QCheckBox, QSlider, QSpinBox,
                               QComboBox, QPushButton, QToolButton, QVBoxLayout,
                               QHBoxLayout, QGridLayout, QGroupBox, QLabel as QLabelW,
                               QTextBrowser, QMessageBox, QListWidget, QListWidgetItem,
                               QFrame, QScrollArea, QRadioButton, QSizePolicy,
                               QFileDialog, QButtonGroup)

from actions import ACTIONS, ACTION_MAP, FRAMES, DEFAULT_ACTION, REACTIONS, LINES
import skins
import theme

try:
    import net_ui
    NET_AVAILABLE = True
    NET_IMPORT_ERROR = ""
except Exception as _e:              # 缺依赖时主程序仍可单机运行
    net_ui = None
    NET_AVAILABLE = False
    NET_IMPORT_ERROR = str(_e)

APP_NAME = "草地牛桌面宠物"
APP_VER = "2.4.5"
REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_NAME = "GrassCowPet"
IPC_KEY = "GrassCowPet_SingleInstance_IPC"
MUTEX_NAME = "GrassCowPet_SingleInstance_Mutex"
BASE_SIZE = 240

# ----------------------------------------------------------------------------
# 基础工具
# ----------------------------------------------------------------------------

def res(rel: str) -> str:
    """兼容源码运行与 PyInstaller onefile 的资源路径。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", rel)


def pet_asset(action: str, idx: int, skin: str | None = None) -> str:
    """当前样式的逐帧贴图；老版本资源缺皮肤目录时自动回落到经典奶牛。"""
    key = skins.normalize(skin if skin is not None else CFG["skin"])
    return skins.frame_path(key, action, idx)


def config_dir() -> str:
    d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "GrassCowPet")
    os.makedirs(d, exist_ok=True)
    return d


CONFIG_PATH = os.path.join(config_dir(), "config.json")

DEFAULTS = {
    "action": DEFAULT_ACTION,
    "startup_action": DEFAULT_ACTION,
    "auto_action": True,
    "auto_action_interval": 25,      # 秒
    "auto_walk": True,
    "walk_speed": 100,               # %
    "roam_mode": "screen",           # screen=全屏二维 / horizontal=仅横向 / virtual=跨所有显示器
    "scale": 82,                     # %  → 约 197px
    "opacity": 100,                  # %
    "anim_speed": 100,               # %
    "always_on_top": True,
    "show_bubble": True,
    "click_react": True,
    "follow_mouse": False,
    "sound": True,
    "volume": 55,
    "care_remind": True,
    "care_interval": 45,          # 分钟
    "start_tray": False,
    "hotkey": True,
    # ---- v2.0 等级养成 ----
    "pet_name": "草地牛",
    "show_level_badge": True,
    "badge_opacity": 88,
    "skin": "cow",                   # v2.2 宠物样式，可随时切换
    # ---- v2.0 局域网联机 ----
    "net_enabled": False,
    "net_auto_start": True,
    "room_code": "",
    "nick": "",
    "net_port": 47001,
    "udp_port": 47000,
    "allow_pairing": True,
    "auto_accept_files": False,
    "accept_visit": True,
    "auto_visit": True,
    "visit_interval": 20,           # 分钟
    "visit_minutes": 20,            # 串门时长：0=按熟悉度自动(3~15分)，1~120=固定分钟，-1=不限时
    "show_guest": True,
    "gomoku_board_size": 600,        # v2.4.2 五子棋棋盘边长（px）
    "x": None,
    "y": None,
}


class Config:
    def __init__(self):
        self.d = dict(DEFAULTS)
        self.load()

    def load(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in DEFAULTS:
                        self.d[k] = v
        except Exception:
            pass
        if self.d["action"] not in ACTION_MAP:
            self.d["action"] = DEFAULT_ACTION

    def save(self):
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.d, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print("保存配置失败:", e)

    def __getitem__(self, k):
        return self.d.get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        self.d[k] = v

    def reset(self):
        self.d = dict(DEFAULTS)
        self.save()


CFG = Config()


def launch_command() -> str:
    """用于写入开机自启注册表的启动命令。"""
    if getattr(sys, "frozen", False):
        cmd = f'"{os.path.abspath(sys.executable)}"'
    else:
        cmd = f'"{os.path.abspath(sys.executable)}" "{os.path.abspath(__file__)}"'
    if CFG["start_tray"]:
        cmd += " --tray"
    return cmd


def is_autostart() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_READ) as k:
            v, _ = winreg.QueryValueEx(k, REG_NAME)
            return bool(v)
    except Exception:
        return False


def set_autostart(enabled: bool) -> bool:
    """写入 HKCU\\...\\Run，不需要管理员权限。成功返回 True。"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_WRITE) as k:
            if enabled:
                winreg.SetValueEx(k, REG_NAME, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(k, REG_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        print("设置开机自启失败:", e)
        return False


def _autostart_value():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY, 0, winreg.KEY_READ) as k:
            return winreg.QueryValueEx(k, REG_NAME)[0]
    except Exception:
        return ""


def fix_autostart_path():
    """exe 被移动 / 改名后，自动把开机启动项指向新路径。"""
    if not getattr(sys, "frozen", False) or not is_autostart():
        return False
    v = _autostart_value()
    parts = v.split('"')
    old = parts[1] if len(parts) > 2 else v.strip('"')
    exe = os.path.abspath(sys.executable)
    if os.path.normcase(os.path.abspath(old)) != os.path.normcase(exe):
        set_autostart(True)
        return True
    return False


def _crypto_version():
    try:
        import cryptography
        return cryptography.__version__
    except Exception as e:
        return f"未安装（{e}）"


def write_info():
    """--info：把运行环境与自启信息写到文件（无控制台 exe 也能诊断）。"""
    asset_dir = os.path.dirname(res("cow.ico"))
    try:
        n_frames = len([f for f in os.listdir(asset_dir) if f.lower().endswith(".png")])
    except Exception:
        n_frames = -1
    lines = [
        f"{APP_NAME} v{APP_VER}",
        f"时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"运行方式: {'打包 exe' if getattr(sys, 'frozen', False) else 'Python 源码'}",
        f"程序路径: {os.path.abspath(sys.executable)}",
        f"资源目录: {asset_dir}",
        f"动画帧文件: {n_frames}",
        f"配置文件: {CONFIG_PATH}",
        f"开机自启: {'已开启' if is_autostart() else '未开启'}",
        f"启动命令: {launch_command()}",
        f"注册表位置: HKCU\\{REG_KEY}  值名 {REG_NAME}",
        f"异常日志: {os.path.join(config_dir(), 'error.log')}",
        f"宠物样式: {skins.name_of(CFG['skin'])}（可用 {len(skins.available())} 套）",
        f"联机模块: {'可用' if NET_AVAILABLE else '不可用'}"
        + (f"（{NET_IMPORT_ERROR}）" if not NET_AVAILABLE else ""),
        f"cryptography: {_crypto_version()}",
    ]
    path = os.path.join(config_dir(), "info.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


# ----------------------------------------------------------------------------
# 程序化合成音效（无需外部音频文件）
# ----------------------------------------------------------------------------

SFX_DIR = os.path.join(tempfile.gettempdir(), "GrassCowPet_sfx")
_SFX_VOL = [-1.0]
_ACTIVE_PET = None      # 供全局函数判断「牛是否出门」，出门期间连音效都静默


def pet_is_away() -> bool:
    """统一的本地静默判定：牛去串门 / 回家途中，本机不该有任何提示或声音。"""
    mgr = getattr(_ACTIVE_PET, "netmgr", None) if _ACTIVE_PET is not None else None
    return bool(mgr is not None and getattr(mgr, "is_away", False))


def _write_wav(path, samples, sr=22050):
    data = b"".join(struct.pack("<h", max(-32760, min(32760, int(s * 32760))))
                    for s in samples)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data)


def _make_sfx(vol=1.0):
    """按当前音量实时合成三音效，音量改变时自动重新生成。"""
    os.makedirs(SFX_DIR, exist_ok=True)
    sr = 22050
    amp = max(0.0, min(1.0, vol))
    # 「哞~」：下滑基频 + 谐波 + 颤音
    s = []
    dur = 0.62
    for i in range(int(sr * dur)):
        t = i / sr
        k = t / dur
        f = 172 - 58 * k + 7 * math.sin(2 * math.pi * 5.5 * t)
        env = min(1.0, t / 0.045) * (1 - k) ** 1.25
        v = (0.60 * math.sin(2 * math.pi * f * t) +
             0.24 * math.sin(2 * math.pi * f * 2 * t) +
             0.10 * math.sin(2 * math.pi * f * 3 * t))
        s.append(v * env * 0.9 * amp)
    _write_wav(os.path.join(SFX_DIR, "moo.wav"), s, sr)
    # 「叮」：点击提示
    s = []
    for i in range(int(sr * 0.20)):
        t = i / sr
        env = math.exp(-19 * t)
        s.append((0.55 * math.sin(2 * math.pi * 880 * t) +
                  0.22 * math.sin(2 * math.pi * 1320 * t)) * env * 0.7 * amp)
    _write_wav(os.path.join(SFX_DIR, "ding.wav"), s, sr)
    # 「啵」：喂草 / 开心
    s = []
    for i in range(int(sr * 0.24)):
        t = i / sr
        k = t / 0.24
        f = 420 + 520 * k
        s.append(math.sin(2 * math.pi * f * t) * (1 - k) ** 2 * 0.55 * amp)
    _write_wav(os.path.join(SFX_DIR, "pop.wav"), s, sr)
    _SFX_VOL[0] = vol


def play_sfx(name: str):
    if not CFG["sound"] or pet_is_away():
        return
    try:
        import winsound
        vol = max(0, min(100, CFG["volume"])) / 100.0
        path = os.path.join(SFX_DIR, name + ".wav")
        if _SFX_VOL[0] != vol or not os.path.exists(path):
            _make_sfx(vol)
        # SND_ASYNC | SND_FILENAME | SND_NODEFAULT
        winsound.PlaySound(path, winsound.SND_FILENAME |
                           winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception as e:
        print("播放音效失败:", e)


# ----------------------------------------------------------------------------
# 通用样式
# ----------------------------------------------------------------------------

# 统一主题：install_theme() 会在 QApplication 创建后补上运行时生成的下拉箭头位图，
# 并把完整 QSS 回写到这里的模块全局，供各窗口 / 菜单复用。
QSS = theme.current_qss()


# ----------------------------------------------------------------------------
# 窗口层级：让对话泡 / 动作面板与宠物本体严格共用同一 Z 序
#
# 以前气泡是独立顶层窗口并写死了 WindowStaysOnTopHint，还会在每次说话时
# raise_() 到 HWND_TOP。于是关掉「窗口置顶」、牛被其它程序窗口盖住之后，
# 台词泡仍会单独浮到最上层，看起来像凭空冒出来的幽灵窗口。
# 现在：① 置顶状态跟随宠物；② 挂成宠物窗口的 owned window（同一 Z 序组）；
#       ③ 显示时只放到宠物窗口「正上方」，而不是整个桌面的最顶层。
# ----------------------------------------------------------------------------

def native_layer_ready() -> bool:
    """离屏自测 / 非 Windows 平台没有真实 HWND，不能调用 Win32 Z 序 API。"""
    if sys.platform != "win32":
        return False
    plat_env = (os.environ.get("QT_QPA_PLATFORM", "") or "").lower()
    if plat_env and any(k in plat_env for k in ("offscreen", "minimal", "vnc")):
        return False
    try:
        return QGuiApplication.platformName().lower() in ("windows", "win32")
    except Exception:
        return False


def _hwnd(widget: QWidget) -> int:
    try:
        return int(widget.winId()) or 0
    except Exception:
        return 0


def bind_layer_owner(child: QWidget, owner: QWidget) -> bool:
    """把 child 设为 owner 的 owned window：Windows 会让二者同组升降。"""
    if not native_layer_ready():
        return False
    ch, oh = _hwnd(child), _hwnd(owner)
    if not ch or not oh:
        return False
    try:
        u = ctypes.windll.user32
        fn = getattr(u, "SetWindowLongPtrW", None) or u.SetWindowLongW
        fn.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        fn.restype = ctypes.c_void_p
        fn(ctypes.c_void_p(ch), -8, ctypes.c_void_p(oh))   # GWLP_HWNDPARENT
        return True
    except Exception:
        return False


def stack_on_owner(child: QWidget, owner: QWidget) -> bool:
    """把 child 插到 owner 正上方（hWndInsertAfter=owner），不是 HWND_TOP。

    这样即使宠物被其它窗口遮住，气泡也只会贴在宠物上方、同样被遮住，
    绝不会单独跑到那些窗口的上层。
    """
    if not native_layer_ready():
        return False
    ch, oh = _hwnd(child), _hwnd(owner)
    if not ch or not oh:
        return False
    try:
        u = ctypes.windll.user32
        u.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_uint]
        u.SetWindowPos.restype = ctypes.c_int
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
        return bool(u.SetWindowPos(ctypes.c_void_p(ch), ctypes.c_void_p(oh),
                                   0, 0, 0, 0,
                                   SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE))
    except Exception:
        return False


def sync_window_layer(widget: QWidget, owner: QWidget, on_top: bool) -> bool:
    """把附属窗口的「总在最前」状态与宠物对齐，并重新挂 owner 关系。

    setWindowFlags 会重建原生窗口（原有 owner 关系丢失），因此每次切换
    置顶状态后都必须重新 bind_layer_owner。
    """
    on_top = bool(on_top)
    flags = widget.windowFlags()
    raw = int(flags)
    top_bit = int(Qt.WindowStaysOnTopHint)
    visible = widget.isVisible()
    if bool(raw & top_bit) != on_top:
        raw = (raw | top_bit) if on_top else (raw & ~top_bit)
        widget.setWindowFlags(Qt.WindowFlags(raw))
        if visible:
            widget.show()
    if owner is not None:
        bind_layer_owner(widget, owner)
        if visible:
            stack_on_owner(widget, owner)
    return on_top


# ----------------------------------------------------------------------------
# 气泡
# ----------------------------------------------------------------------------

class Bubble(QWidget):
    def __init__(self, owner: QWidget | None = None):
        super().__init__()
        self._owner = owner
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool |
                            Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._text = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.fade_out)
        self._anim = None
        try:
            self._anim = QPropertyAnimation(self, b"windowOpacity", self)
            self._anim.setDuration(220)
        except Exception:
            pass

    def bind_owner(self, owner: QWidget):
        self._owner = owner
        return bind_layer_owner(self, owner)

    def apply_layer(self, on_top: bool):
        """由宠物主窗口统一调度，保证与宠物同层。"""
        return sync_window_layer(self, self._owner, on_top)

    def stack(self):
        """紧贴宠物之上；非 Windows / 无原生句柄时退化为成对提升。"""
        if self._owner is not None:
            # Qt 在 show() 时可能替 Tool 窗口重设 owner，这里每次都确认归属
            bind_layer_owner(self, self._owner)
            if stack_on_owner(self, self._owner):
                return
        if self._owner is not None and self._owner.isVisible():
            self._owner.raise_()
        self.raise_()

    def say(self, text: str, anchor: QRect, ms=2600):
        # 宠物被隐藏（串门 / 手动隐藏）时，绝不让气泡单独冒出来。
        if self._owner is not None and not self._owner.isVisible():
            self._timer.stop()
            self.hide()
            return
        self._text = text
        fm = QFontMetrics(QFont("Microsoft YaHei UI", 10))
        w = min(240, max(84, fm.horizontalAdvance(text) + 34))
        lines = max(1, math.ceil(fm.horizontalAdvance(text) / (w - 30)))
        h = 22 + lines * 20
        self.setFixedSize(w, h + 10)
        self.setWindowOpacity(1.0)
        x = anchor.center().x() - w // 2
        y = anchor.top() - h - 12
        scr = QApplication.primaryScreen().availableGeometry()
        x = max(scr.left() + 4, min(x, scr.right() - w - 4))
        if y < scr.top() + 4:
            y = anchor.bottom() + 6
        self.move(x, y)
        self.show()
        self.stack()
        self.update()
        self._timer.start(ms)

    def fade_out(self):
        if self._anim is None:
            self.hide()
            return
        self._anim.stop()
        self._anim.setStartValue(1.0)
        self._anim.setEndValue(0.0)
        self._anim.start()
        QTimer.singleShot(240, self.hide)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height() - 10
        path = QPainterPath()
        path.addRoundedRect(1, 1, w - 2, h - 2, 12, 12)
        p.setPen(QPen(QColor(214, 224, 238), 1.2))
        p.setBrush(QBrush(QColor(255, 255, 255, 246)))
        p.drawPath(path)
        # 小尾巴
        tail = QPainterPath()
        cx = w // 2
        tail.moveTo(cx - 8, h - 1)
        tail.lineTo(cx, h + 9)
        tail.lineTo(cx + 8, h - 1)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(255, 255, 255, 246)))
        p.drawPath(tail)
        p.setPen(QColor(45, 56, 74))
        p.setFont(QFont("Microsoft YaHei UI", 10))
        p.drawText(QRect(13, 8, w - 26, h - 14), Qt.AlignCenter | Qt.TextWordWrap, self._text)


# ----------------------------------------------------------------------------
# 动作快捷选择器
# ----------------------------------------------------------------------------

class ActionDock(QWidget):
    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        # 置顶状态跟随宠物主窗口，由 PetWindow.sync_layer() 统一调度
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName("dock")
        self.setStyleSheet(QSS + """
            QWidget#panel { background: #ffffff; border: 1px solid #dfe4ec;
                            border-radius: 14px; }
            QToolButton { border: 1px solid #e6ebf3; border-radius: 10px;
                          background: #fbfcfe; color: #2b3340; font-size: 11px;
                          padding: 4px 2px 3px 2px; }
            QToolButton:hover { background: #eaf3ff; border-color: #9cc2f5; }
            QLabel { color: #2b3340; }
        """)
        panel = QWidget(self)
        panel.setObjectName("panel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(8)
        title = QLabelW("选个动作 · 草地牛")
        title.setStyleSheet("font-size: 13px; font-weight: bold; color: #1668c9;")
        lay.addWidget(title)
        grid = QGridLayout()
        grid.setSpacing(7)
        for idx, a in enumerate(ACTIONS):
            btn = QToolButton()
            btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            btn.setFixedSize(76, 84)
            pm = QPixmap(res(f'{a["key"]}_02.png')).scaled(
                46, 46, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            btn.setIcon(QIcon(pm))
            btn.setIconSize(QSize(46, 46))
            btn.setText(a["name"])
            btn.setToolTip(a["desc"])
            btn.clicked.connect(lambda _=False, k=a["key"]: self.pick(k))
            grid.addWidget(btn, idx // 5, idx % 5)
        lay.addLayout(grid)
        row = QHBoxLayout()
        rnd = QPushButton("随机一个")
        rnd.clicked.connect(lambda _=False: self.random_one())
        close = QPushButton("关闭")
        close.clicked.connect(lambda _=False: self.hide())
        row.addWidget(rnd)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.addWidget(panel)
        self.adjustSize()
        self.setFixedSize(self.sizeHint())

    def pick(self, key):
        self.pet.set_action(key, user=True)
        self.hide()

    def random_one(self):
        self.pet.random_action()
        self.hide()

    def apply_layer(self, on_top: bool):
        return sync_window_layer(self, self.pet, on_top)

    def stack(self):
        if self.pet is not None:
            bind_layer_owner(self, self.pet)
            if stack_on_owner(self, self.pet):
                return
        if self.pet is not None and self.pet.isVisible():
            self.pet.raise_()
        self.raise_()

    def popup(self, anchor: QRect):
        scr = QApplication.primaryScreen().availableGeometry()
        w, h = self.width(), self.height()
        x = anchor.center().x() - w // 2
        y = anchor.top() - h - 8
        if y < scr.top() + 4:
            y = anchor.bottom() + 8
        x = max(scr.left() + 4, min(x, scr.right() - w - 4))
        y = max(scr.top() + 4, min(y, scr.bottom() - h - 4))
        self.move(x, y)
        self.show()
        self.stack()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.hide()
        super().keyPressEvent(e)


# ----------------------------------------------------------------------------
# 宠物主窗口
# ----------------------------------------------------------------------------

class PetWindow(QWidget):
    def __init__(self, tray=None):
        super().__init__()
        global _ACTIVE_PET
        _ACTIVE_PET = self
        self.tray = tray
        self.cfg = CFG
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(res("cow.ico")))
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.apply_top_flag()

        self.label = QLabel(self)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setAttribute(Qt.WA_TranslucentBackground)

        self.frames = {}
        self._pm_cache = {}
        self.skin = skins.normalize(CFG["skin"])
        self.load_skin_frames()

        self.action = CFG["action"]
        if self.action not in ACTION_MAP:
            self.action = DEFAULT_ACTION
        self.frame = 0
        self.facing = 1
        self.size_px = self.compute_size()
        self._drag = False
        self._moved = False
        self._press_at = QPoint()
        self._offset = QPoint()
        self._last_bubble_drag = False
        self._last_release = 0.0
        self._care_elapsed = 0
        self._hotkey_failed = []
        # 二维漫游状态：方向向量 + 浮点累加器（低速也能平滑移动）
        self._vx = 1.0
        self._vy = 0.55
        self._acc_x = 0.0
        self._acc_y = 0.0
        self._roam_ticks = 0

        # ---- v2.0 等级徽章 / 联机管理器 ----
        self.netmgr = None
        self.badge = QLabel(self)
        self.badge.setObjectName("badge")
        self.badge.setAttribute(Qt.WA_TranslucentBackground)
        self.badge.setAlignment(Qt.AlignCenter)

        self.bubble = Bubble(self)
        self.dock = ActionDock(self)
        # 附属窗口与宠物本体同层（置顶状态 + Windows Z 序绑定）
        self.sync_layer()

        self.frame_timer = QTimer(self)
        self.frame_timer.timeout.connect(self.next_frame)
        self.auto_timer = QTimer(self)
        self.auto_timer.setInterval(1000)
        self.auto_timer.timeout.connect(self.on_auto_tick)
        self._auto_elapsed = 0
        self.walk_timer = QTimer(self)
        self.walk_timer.setInterval(40)
        self.walk_timer.timeout.connect(self.on_walk_tick)
        self.click_timer = QTimer(self)
        self.click_timer.setSingleShot(True)
        self.click_timer.timeout.connect(self.do_click_react)
        self.follow_timer = QTimer(self)
        self.follow_timer.setInterval(90)
        self.follow_timer.timeout.connect(self.on_follow_tick)

        self.apply_scale()
        self.apply_opacity()
        self.set_action(self.action, silent=True)
        self.restore_position()
        self.start_timers()
        self.setMouseTracking(True)

    # ---------- 宠物样式 ----------
    def load_skin_frames(self):
        """按当前样式重新载入 10 套 × 8 帧贴图。"""
        self.frames.clear()
        self._pm_cache.clear()
        for a in ACTIONS:
            arr = []
            for i in range(FRAMES):
                pm = QPixmap(pet_asset(a["key"], i, self.skin))
                if pm.isNull():       # 极端情况下资源缺失也不让程序崩
                    pm = QPixmap(res(f'{a["key"]}_{i:02d}.png'))
                arr.append(pm)
            self.frames[a["key"]] = arr

    def reload_skin(self, key: str | None = None):
        """随时换样貌：重读贴图、清缓存、刷新当前帧与徽章。"""
        k = skins.normalize(key if key is not None else CFG["skin"])
        if k != self.skin:
            self.skin = k
            self.load_skin_frames()
        self.apply_scale()
        if self.tray:
            self.tray.refresh_menu()
        return k

    def set_skin(self, key: str, save=True):
        if not skins.is_valid(key):
            return
        CFG["skin"] = key
        if save:
            CFG.save()
        self.reload_skin(key)
        self.say(f"换装成{skins.name_of(key)}啦~")

    # ---------- 尺寸 / 外观 ----------
    def compute_size(self):
        return max(80, min(480, int(BASE_SIZE * self.cfg["scale"] / 100)))

    def apply_scale(self):
        self.size_px = self.compute_size()
        self._pm_cache.clear()
        self.setFixedSize(self.size_px, self.size_px)
        self.label.setFixedSize(self.size_px, self.size_px)
        self.label.move(0, 0)
        self.show_frame()
        self.update_level_badge()

    def update_level_badge(self):
        """右下角显示 Lv / 称号；未启用或没有联机管理器时自动隐藏。"""
        if not hasattr(self, "badge"):
            return
        if not self.cfg["show_level_badge"] or not self.netmgr:
            self.badge.hide()
            return
        s = self.netmgr.state.summary()
        self.badge.setText(f"Lv{s['level']} · {s['title']}")
        alpha = int(255 * max(0.3, min(1.0, self.cfg["badge_opacity"] / 100.0)))
        self.badge.setStyleSheet(
            f"background: rgba(255,255,255,{alpha}); color:#2b6cb0;"
            "border:1px solid #b9d4f5; border-radius:9px; padding:1px 7px;"
            "font-size:10px; font-weight:bold;")
        self.badge.adjustSize()
        self.badge.move(max(0, self.size_px - self.badge.width() - 4),
                        max(0, self.size_px - self.badge.height() - 4))
        self.badge.raise_()
        self.badge.show()

    def local_interact(self, kind):
        """本地互动统一走权威端数值（冷却 / 收益递减 / 升级都在这里）。"""
        if not self.netmgr:
            return None
        r = self.netmgr.state.interact(kind, actor="local", is_owner=True)
        if r.get("levels"):
            self.netmgr.on_level_up(r)
        self.update_level_badge()
        return r

    def apply_opacity(self):
        self.setWindowOpacity(max(0.25, min(1.0, self.cfg["opacity"] / 100.0)))

    def apply_top_flag(self):
        flags = Qt.FramelessWindowHint | Qt.Tool
        if self.cfg["always_on_top"]:
            flags |= Qt.WindowStaysOnTopHint
        was = self.isVisible()
        self.setWindowFlags(flags)
        if was:
            self.show()
        # 切换「窗口置顶」时，气泡 / 动作面板必须一起升降
        self.sync_layer()

    def sync_layer(self):
        """让所有附属窗口与宠物共用同一层级，并把它们挂到宠物窗口名下。"""
        on_top = bool(self.cfg["always_on_top"])
        attached = [w for w in (getattr(self, "bubble", None),
                                getattr(self, "dock", None)) if w is not None]
        for w in attached:
            w.apply_layer(on_top)

        def rebind():
            for w in attached:
                bind_layer_owner(w, self)

        rebind()
        # setWindowFlags 后原生窗口可能延迟重建，下一轮事件循环再兜一次
        QTimer.singleShot(0, rebind)

    def pixmap(self, key, idx):
        ck = (key, idx, self.size_px, self.facing)
        pm = self._pm_cache.get(ck)
        if pm is None:
            pm = self.frames[key][idx]
            if pm.width() != self.size_px:
                pm = pm.scaled(self.size_px, self.size_px, Qt.KeepAspectRatio,
                               Qt.SmoothTransformation)
            if self.facing < 0:
                pm = pm.transformed(QTransform().scale(-1, 1), Qt.SmoothTransformation)
            self._pm_cache[ck] = pm
        return pm

    def show_frame(self):
        self.label.setPixmap(self.pixmap(self.action, self.frame))

    # ---------- 动作 ----------
    def set_action(self, key, user=False, silent=False):
        if key not in ACTION_MAP:
            return
        self.action = key
        self.frame = 0
        if user:
            # 只有用户主动选择的动作才写进配置，自动切换 / 临时反应不污染设置
            self.cfg["action"] = key
            self._auto_elapsed = 0
            self.cfg.save()
        self.frame_timer.setInterval(self.frame_interval())
        self.show_frame()
        if not silent:
            if self.cfg["show_bubble"]:
                self.say(random.choice(LINES.get(key, ["哞~"])))
            if key == "moo":
                play_sfx("moo")
            elif key in ("happy", "graze", "jump"):
                play_sfx("pop")
        if ACTION_MAP[key]["moving"] and self.cfg["auto_walk"] and not self._drag:
            self.walk_timer.start()
        else:
            self.walk_timer.stop()
        if self.tray:
            self.tray.refresh_menu()

    def frame_interval(self):
        base = ACTION_MAP[self.action]["speed"]
        return max(30, int(base * 100 / max(30, self.cfg["anim_speed"])))

    def next_frame(self):
        self.frame = (self.frame + 1) % FRAMES
        self.show_frame()

    def random_action(self):
        keys = [a["key"] for a in ACTIONS]
        # 睡觉概率低一些，避免长时间不动
        weights = [1] * len(keys)
        weights[keys.index("sleep")] = 0.35
        self.set_action(random.choices(keys, weights=weights, k=1)[0])

    def on_auto_tick(self):
        # 牛出门串门时，本地的「定时陪伴提醒 / 自动换动作」整套都停掉：
        # 桌面上已经没有牛了，再冒泡泡、响音效或切动作都是打扰。
        if pet_is_away():
            return
        # 定时陪伴提醒
        if self.cfg["care_remind"] and not self._drag and not self.dock.isVisible():
            self._care_elapsed += 1
            if self._care_elapsed >= max(1, int(self.cfg["care_interval"])) * 60:
                self._care_elapsed = 0
                if self.cfg["show_bubble"]:
                    self.say(random.choice(LINES["care"]))
                else:
                    self.set_action("wave", silent=True)
                play_sfx("ding")
        if not self.cfg["auto_action"] or self._drag or self.dock.isVisible():
            return
        self._auto_elapsed += 1
        if self._auto_elapsed >= max(5, self.cfg["auto_action_interval"]):
            self._auto_elapsed = 0
            self.random_action()

    # ---------- 位置 ----------
    def screen_rect(self):
        """可活动范围：主屏工作区，或整个虚拟桌面（多显示器）。"""
        scr = QApplication.primaryScreen()
        if self.cfg["roam_mode"] == "virtual":
            return scr.virtualGeometry()
        return scr.availableGeometry()

    def clamp_pos(self, x, y):
        r = self.screen_rect()
        return (max(r.left(), min(x, r.right() - self.width() + 1)),
                max(r.top(), min(y, r.bottom() - self.height() + 1)))

    def restore_position(self):
        r = QApplication.primaryScreen().availableGeometry()
        x, y = self.cfg["x"], self.cfg["y"]
        if not isinstance(x, int) or not isinstance(y, int):
            x = r.right() - self.width() - 60
            y = r.bottom() - self.height() - 24
        x, y = self.clamp_pos(x, y)
        self.move(x, y)

    def save_position(self):
        self.cfg["x"], self.cfg["y"] = self.x(), self.y()
        self.cfg.save()

    def set_roam_mode(self, key):
        if key not in ("screen", "horizontal", "virtual"):
            return
        CFG["roam_mode"] = key
        CFG.save()
        # 切换范围后立刻把宠物拉回合法区域
        self.move(*self.clamp_pos(self.x(), self.y()))
        self.say({"screen": "我要满屏幕溜达啦~",
                  "horizontal": "还是沿着一条线走吧",
                  "virtual": "去隔壁屏幕串个门！"}[key])
        app = QApplication.instance()
        if getattr(app, "_settings", None):
            app._settings.sync()

    def on_walk_tick(self):
        if self._drag or self.dock.isVisible():
            return
        if not (self.cfg["auto_walk"] and ACTION_MAP[self.action]["moving"]):
            return
        speed = (1.1 if self.action == "walk" else 2.9) * self.cfg["walk_speed"] / 100.0
        r = self.screen_rect()
        max_x = r.right() - self.width() + 1
        max_y = r.bottom() - self.height() + 1

        # 兼容旧的「仅横向」行为
        if self.cfg["roam_mode"] == "horizontal":
            dx = self.facing * max(1, int(round(speed)))
            nx = self.x() + dx
            if nx < r.left():
                nx, self.facing = r.left(), 1
            elif nx > max_x:
                nx, self.facing = max_x, -1
            self.move(nx, self.y())
            self.show_frame()
            return

        # 全屏二维漫游：斜向前进 + 缓慢随机改变垂直分量 + 四边反弹
        self._roam_ticks += 1
        if self._roam_ticks % 40 == 0:
            self._vy = max(-1.0, min(1.0, self._vy + random.uniform(-0.6, 0.6)))
        self._acc_x += self._vx * speed
        self._acc_y += self._vy * speed
        dx, dy = int(self._acc_x), int(self._acc_y)
        self._acc_x -= dx
        self._acc_y -= dy
        nx, ny = self.x() + dx, self.y() + dy
        if nx < r.left():
            nx, self._vx = r.left(), abs(self._vx)
        elif nx > max_x:
            nx, self._vx = max_x, -abs(self._vx)
        if ny < r.top():
            ny, self._vy = r.top(), abs(self._vy)
        elif ny > max_y:
            ny, self._vy = max_y, -abs(self._vy)
        new_facing = 1 if self._vx > 0 else -1
        if new_facing != self.facing:
            self.facing = new_facing
            self.show_frame()
        self.move(nx, ny)

    def on_follow_tick(self):
        if not self.cfg["follow_mouse"] or self._drag or self.dock.isVisible():
            return
        if ACTION_MAP[self.action]["moving"]:
            return
        r = self.screen_rect()
        cur = QCursor.pos()
        tx = max(r.left(), min(cur.x() - self.width() // 2, r.right() - self.width() + 1))
        ty = max(r.top(), min(cur.y() - self.height() // 2, r.bottom() - self.height() + 1))
        dx, dy = tx - self.x(), ty - self.y()
        if abs(dx) > 24 or abs(dy) > 24:
            if abs(dx) > 24:
                self.facing = 1 if dx > 0 else -1
            sx = max(-6, min(6, int(dx * 0.08)))
            sy = max(-6, min(6, int(dy * 0.08)))
            if sx or sy:
                self.move(self.x() + sx, self.y() + sy)
                self.show_frame()

    def start_timers(self):
        self.frame_timer.start(self.frame_interval())
        self.auto_timer.start()
        self.follow_timer.start()
        if self.cfg["auto_walk"] and ACTION_MAP[self.action]["moving"]:
            self.walk_timer.start()

    # ---------- 交互 ----------
    def say(self, text):
        if not self.cfg["show_bubble"]:
            return
        # 牛去别人家做客 / 手动隐藏时本地窗口不可见，而气泡是独立顶层窗口，
        # 不拦住的话陪伴提醒 / 随机台词仍会在空无一物的桌面上冒出来。
        if pet_is_away() or not self.isVisible():
            return
        self.bubble.say(text, self.frameGeometry())

    def say_line(self, key):
        self.say(random.choice(LINES.get(key, ["哞~"])))

    def feed(self):
        self.set_action("graze", user=True, silent=True)
        self.say(random.choice(LINES["feed"]))
        play_sfx("pop")
        self.local_interact("feed")

    def do_click_react(self):
        if not self.cfg["click_react"]:
            return
        prev = self.action
        k = random.choice(REACTIONS)
        self.set_action(k, silent=True)
        self.say(random.choice(LINES["click"]))
        play_sfx("ding")
        self.local_interact("poke")

        def restore():
            if self.action == k:
                self.set_action(prev, silent=True)

        QTimer.singleShot(2600, restore)

    def hide(self):
        """本体隐藏时，对话泡 / 动作面板一起收起，绝不留下幽灵窗口。

        串门、托盘隐藏等路径都会走到这里；以前气泡是独立顶层窗口，
        牛消失了它却还留在屏幕上（甚至还浮在别的窗口之上）。
        """
        if hasattr(self, "bubble"):
            self.bubble.hide()
        if hasattr(self, "dock"):
            self.dock.hide()
        super().hide()

    def toggle_visible(self):
        if self.isVisible():
            self.bubble.hide()
            self.dock.hide()
            self.hide()
        else:
            self.show()
            self.raise_()
            self.say("我回来啦~")

    # ---------- 鼠标 / 键盘事件 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.RightButton:
            self.show_menu(e.globalPosition().toPoint())
            return
        if e.button() == Qt.LeftButton:
            self._drag = True
            self._moved = False
            self._press_at = e.globalPosition().toPoint()
            self._offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.ClosedHandCursor)
            self.bubble.hide()
            self.walk_timer.stop()  # 拖动时暂停自动漫步

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        g = e.globalPosition().toPoint()
        if (g - self._press_at).manhattanLength() > 6:
            self._moved = True
        x, y = self.clamp_pos(g.x() - self._offset.x(), g.y() - self._offset.y())
        self.move(x, y)
        if self._moved and not self._last_bubble_drag:
            self._last_bubble_drag = True
            self.say(random.choice(LINES["drag"]))

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or not self._drag:
            return
        self._drag = False
        self._last_bubble_drag = False
        self.setCursor(Qt.ArrowCursor)
        if self._moved:
            self.save_position()
            if self.cfg["show_bubble"]:
                self.say("呼，站稳了")
            if self.netmgr:
                r = self.netmgr.state.add_exp(2, reason="drag")
                if r.get("levels"):
                    self.netmgr.on_level_up(r)
                self.update_level_badge()
        else:
            now = time.monotonic()
            # 双击的第二次释放不触发单击反应；第一次的定时器由 doubleClickEvent 取消
            if now - self._last_release < 0.4:
                self.click_timer.stop()
            else:
                self.click_timer.start(QApplication.doubleClickInterval() + 40)
            self._last_release = now
        if self.cfg["auto_walk"] and ACTION_MAP[self.action]["moving"]:
            self.walk_timer.start()

    def mouseDoubleClickEvent(self, e):
        self.click_timer.stop()
        if self.dock.isVisible():
            self.dock.hide()
        else:
            self.dock.popup(self.frameGeometry())
            play_sfx("ding")

    def wheelEvent(self, e):
        delta = 5 if e.angleDelta().y() > 0 else -5
        CFG["scale"] = max(45, min(180, CFG["scale"] + delta))
        self.apply_scale()
        CFG.save()
        self.say(f"大小 {CFG['scale']}%")

    def enterEvent(self, e):
        self.setCursor(Qt.OpenHandCursor)
        super().enterEvent(e)

    def leaveEvent(self, e):
        if not self._drag:
            self.setCursor(Qt.ArrowCursor)
        super().leaveEvent(e)

    # ---------- 菜单 ----------
    def build_skin_menu(self, parent=None):
        """右键 / 托盘里的快速换装菜单。"""
        sm = QMenu("宠物样式", parent or self)
        sm.setStyleSheet(QSS)
        for key in skins.available():
            s = skins.SKIN_MAP[key]
            a = sm.addAction(s["name"])
            a.setCheckable(True)
            a.setChecked(skins.normalize(CFG["skin"]) == key)
            a.triggered.connect(lambda _=False, k=key: self.set_skin(k))
        sm.addSeparator()
        a = sm.addAction("打开外观设置…")
        a.triggered.connect(lambda _=False: self.show_settings_skin())
        return sm

    def show_settings_skin(self):
        self.show_settings()
        dlg = getattr(QApplication.instance(), "_settings", None)
        if dlg:
            for i in range(dlg.tabs.count()):
                if dlg.tabs.tabText(i) == "外观":
                    dlg.tabs.setCurrentIndex(i)
                    break

    def build_menu(self, parent=None):
        m = QMenu(parent or self)
        m.setStyleSheet(QSS)

        sub = QMenu("当前动作", m)
        sub.setStyleSheet(QSS)
        for a in ACTIONS:
            act = sub.addAction(f'{a["name"]}  ·  {a["desc"]}')
            act.setCheckable(True)
            act.setChecked(self.action == a["key"])
            act.triggered.connect(lambda _=False, k=a["key"]: self.set_action(k, user=True))
            act.setToolTip(a["desc"])
        m.addMenu(sub)
        m.addAction("随机来一个", lambda _=False: self.random_action())
        m.addAction("喂一把草", lambda _=False: self.feed())
        m.addAction("让它说句话", lambda _=False: self.say_line(self.action))
        m.addSeparator()
        m.addAction("动作选择器", lambda _=False: self.dock.popup(self.frameGeometry()))
        m.addMenu(self.build_skin_menu(m))
        if self.netmgr and NET_AVAILABLE:
            net_ui.extend_pet_menu(self.netmgr, m, self)
            m.addSeparator()
        m.addAction("设置…", lambda _=False: self.show_settings())
        m.addSeparator()

        def toggle(label, cfgkey, callback=None):
            act = m.addAction(label)
            act.setCheckable(True)
            act.setChecked(bool(CFG[cfgkey]))
            def on(_=False):
                CFG[cfgkey] = not CFG[cfgkey]
                CFG.save()
                if callback:
                    callback()
                self.refresh_all()
            act.triggered.connect(on)
            return act

        roam = QMenu("漫游范围", m)
        roam.setStyleSheet(QSS)
        for label, key in (("全屏自由漫游（上下左右）", "screen"),
                           ("仅左右横向", "horizontal"),
                           ("跨所有显示器", "virtual")):
            ra = roam.addAction(label)
            ra.setCheckable(True)
            ra.setChecked(CFG["roam_mode"] == key)
            ra.triggered.connect(lambda _=False, k=key: self.set_roam_mode(k))
        m.addMenu(roam)

        toggle("窗口置顶", "always_on_top", self.apply_top_flag)
        toggle("自由漫步", "auto_walk")
        toggle("自动换动作", "auto_action")
        toggle("点击有反应", "click_react")
        toggle("气泡台词", "show_bubble")
        toggle("音效", "sound")
        toggle("跟随鼠标", "follow_mouse")

        act = m.addAction("开机自动启动")
        act.setCheckable(True)
        act.setChecked(is_autostart())
        def on_autostart(_=False):
            ok = set_autostart(not is_autostart())
            if not ok:
                QMessageBox.warning(self, "设置失败", "无法写入开机启动项，请检查系统权限。")
            else:
                self.say("开机自启已" + ("开启" if is_autostart() else "关闭"))
            self.refresh_all()
        act.triggered.connect(on_autostart)
        m.addSeparator()
        m.addAction("隐藏到托盘", lambda _=False: self.hide())
        m.addAction("退出", lambda _=False: QApplication.instance().quit())
        return m

    def show_menu(self, pos):
        m = self.build_menu()
        m.exec(pos)

    def show_settings(self):
        app = QApplication.instance()
        if not hasattr(app, "_settings") or app._settings is None:
            app._settings = SettingsDialog(self)
        dlg = app._settings
        dlg.begin_session()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def refresh_all(self):
        self.frame_timer.setInterval(self.frame_interval())
        self.apply_opacity()
        self.apply_scale()
        if self.tray:
            self.tray.refresh_menu()

    # ---------- 全局热键 ----------
    def register_hotkeys(self):
        if not CFG["hotkey"]:
            return
        try:
            u = ctypes.windll.user32
            hwnd = int(self.winId())
            MOD_CONTROL, MOD_ALT, MOD_NOREPEAT = 0x0002, 0x0001, 0x4000
            mod = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
            wanted = ((1, "Ctrl+Alt+C", "C"), (2, "Ctrl+Alt+A", "A"),
                      (3, "Ctrl+Alt+S", "S"), (4, "Ctrl+Alt+N", "N"),
                      (5, "Ctrl+Alt+M", "M"), (6, "Ctrl+Alt+L", "L"))
            self._hotkey_failed = []
            for hid, label, ch in wanted:
                if not u.RegisterHotKey(hwnd, hid, mod, ord(ch)):
                    self._hotkey_failed.append(label)
        except Exception:
            self._hotkey_failed = ["全部组合"]

    def hotkey_status_text(self):
        if not CFG["hotkey"]:
            return "热键状态：已关闭（重新开启后需重启程序）"
        if self._hotkey_failed:
            return "热键状态：以下组合被其它软件占用 → " + "、".join(self._hotkey_failed) + \
                   "（照样可用右键菜单 / 托盘操作）"
        return "热键状态：六组热键均可用"

    def unregister_hotkeys(self):
        try:
            u = ctypes.windll.user32
            for i in (1, 2, 3, 4, 5, 6):
                u.UnregisterHotKey(int(self.winId()), i)
        except Exception:
            pass

    def nativeEvent(self, eventType, message):
        try:
            if eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0312:  # WM_HOTKEY
                    if msg.wParam == 1:
                        self.toggle_visible()
                    elif msg.wParam == 2:
                        self.dock.popup(self.frameGeometry()) if not self.dock.isVisible() else self.dock.hide()
                    elif msg.wParam == 3:
                        self.show()
                        self.show_settings()
                    elif self.netmgr and NET_AVAILABLE and msg.wParam in (4, 5, 6):
                        net_ui.handle_hotkey(self.netmgr, int(msg.wParam))
                    return True, 0
        except Exception:
            pass
        return super().nativeEvent(eventType, message)

    def closeEvent(self, e):
        self.save_position()
        self.unregister_hotkeys()
        super().closeEvent(e)


# ----------------------------------------------------------------------------
# 系统托盘
# ----------------------------------------------------------------------------

class Tray(QSystemTrayIcon):
    def __init__(self, pet):
        super().__init__(QIcon(res("cow.ico")))
        self.pet = pet
        self.setToolTip(APP_NAME)
        self._menu = None
        self.refresh_menu()
        self.activated.connect(self.on_activated)
        self.show()

    def refresh_menu(self):
        m = QMenu()
        m.setStyleSheet(QSS)
        m.addAction("显示 / 隐藏  (Ctrl+Alt+C)", lambda _=False: self.pet.toggle_visible())
        sub = QMenu("当前动作", m)
        sub.setStyleSheet(QSS)
        for a in ACTIONS:
            act = sub.addAction(a["name"])
            act.setCheckable(True)
            act.setChecked(self.pet.action == a["key"])
            act.triggered.connect(lambda _=False, k=a["key"]: self.pet.set_action(k, user=True))
        m.addMenu(sub)
        m.addAction("动作选择器", lambda _=False: self.pet.dock.popup(self.pet.frameGeometry()))
        m.addMenu(self.pet.build_skin_menu(m))
        m.addSeparator()
        if self.pet.netmgr and NET_AVAILABLE:
            net_ui.extend_tray_menu(self.pet.netmgr, m)
            m.addSeparator()
        m.addAction("设置…", lambda _=False: self.pet.show_settings())
        act = m.addAction("开机自动启动")
        act.setCheckable(True)
        act.setChecked(is_autostart())
        def on_auto(_=False):
            set_autostart(not is_autostart())
            self.refresh_menu()
            app = QApplication.instance()
            if hasattr(app, "_settings") and app._settings:
                app._settings.sync()
        act.triggered.connect(on_auto)
        m.addSeparator()
        m.addAction(f"关于 {APP_NAME} v{APP_VER}", lambda _=False: self.pet.show_settings())
        m.addAction("退出", lambda _=False: QApplication.instance().quit())
        self.setContextMenu(m)
        self._menu = m

    def on_activated(self, reason):
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger):
            if reason == QSystemTrayIcon.DoubleClick:
                self.pet.show() if not self.pet.isVisible() else self.pet.hide()

    def notify(self, title, text):
        # 最后一道兜底：即使有代码绕过 NetManager.notify 直接调托盘，
        # 外出期间也绝不弹 Windows 通知气泡。
        if pet_is_away():
            return
        self.showMessage(title, text, QIcon(res("cow.ico")), 3500)


# ----------------------------------------------------------------------------
# 设置对话框
# ----------------------------------------------------------------------------

class SettingsDialog(QDialog):
    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self.setWindowTitle(f"{APP_NAME} · 设置")
        self.setWindowIcon(QIcon(res("cow.ico")))
        self.setMinimumWidth(520)
        self.setStyleSheet(QSS)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self._loading = False
        self._bound_checks = []
        self._bound_sliders = []
        self._extra_pages = []
        # v2.2：设置页改成「暂存 → 保存 / 放弃」语义。
        # 控件为了实时预览仍会即时改 CFG，但关闭 / 取消时整体回滚到打开时的快照。
        self._snapshot = dict(CFG.d)
        self._auto_snapshot = is_autostart()
        self._committed = False
        self._rolled_back = False
        self.tabs = QTabWidget()
        self.tabs.addTab(self.page_general(), "常规")
        self.tabs.addTab(self.page_action(), "动作")
        self.tabs.addTab(self.page_skin(), "外观")
        self.tabs.addTab(self.page_interact(), "互动")
        if pet.netmgr and NET_AVAILABLE:
            p1 = net_ui.build_level_page(pet.netmgr, self)
            p2 = net_ui.build_network_page(pet.netmgr, self)
            self.tabs.addTab(p1, "等级")
            self.tabs.addTab(p2, "联机")
            self._extra_pages = [p1, p2]
        self.tabs.addTab(self.page_help(), "帮助")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.addWidget(self.tabs)
        bottom = QHBoxLayout()
        self.lbl_status = QLabelW("")
        self.lbl_status.setStyleSheet("color:#7a869a;")
        bottom.addWidget(self.lbl_status)
        bottom.addStretch(1)
        b_reset = QPushButton("恢复默认设置")
        b_reset.setObjectName("danger")
        b_reset.clicked.connect(lambda _=False: self.reset_all())
        b_quit = QPushButton("退出程序")
        b_quit.setObjectName("danger")
        b_quit.clicked.connect(lambda _=False: QApplication.instance().quit())
        b_cancel = QPushButton("取消")
        b_cancel.clicked.connect(lambda _=False: self.reject())
        b_save = QPushButton("保存")
        b_save.setObjectName("primary")
        b_save.setDefault(True)
        b_save.clicked.connect(lambda _=False: self.save_and_close())
        bottom.addWidget(b_reset)
        bottom.addWidget(b_quit)
        bottom.addWidget(b_cancel)
        bottom.addWidget(b_save)
        lay.addLayout(bottom)
        self.sync()

    # ----- 保存 / 取消 -----
    def begin_session(self):
        """每次重新打开设置页都记一份新快照；上一次的保存/放弃结果不带过来。"""
        self._snapshot = dict(CFG.d)
        self._auto_snapshot = is_autostart()
        self._committed = False
        self._rolled_back = False
        self.status("")
        self.sync()

    def save_and_close(self):
        """「保存」：把各页里还没落地的文本控件提交，然后真正写盘。"""
        self._commit_pages()
        CFG.save()
        self._committed = True
        self._rolled_back = False
        self.status("已保存")
        self.hide()

    def _commit_pages(self):
        for page in self._extra_pages:
            fn = getattr(page, "_commit", None)
            if callable(fn):
                try:
                    fn()
                except Exception as e:
                    print("提交设置页失败:", e)

    def _rollback(self):
        """「取消」/ 右上角 X / Alt+F4：丢弃本次全部改动，恢复预览效果。"""
        if self._rolled_back or self._committed:
            return
        self._rolled_back = True
        before = dict(CFG.d)
        CFG.d = dict(self._snapshot)
        CFG.save()
        # 开机自启写的是注册表，不在 CFG 里，单独还原
        try:
            if is_autostart() != self._auto_snapshot:
                set_autostart(self._auto_snapshot)
        except Exception:
            pass
        try:
            self.pet.apply_top_flag()
            self.pet.refresh_all()
            key = CFG["action"] if CFG["action"] in ACTION_MAP else DEFAULT_ACTION
            self.pet.set_action(key, silent=True)
            if hasattr(self.pet, "reload_skin"):
                self.pet.reload_skin(CFG["skin"])
            self.pet.update_level_badge()
        except Exception as e:
            print("恢复设置失败:", e)
        # 联机相关配置若真的变了，按快照重建节点
        net_keys = ("net_enabled", "room_code", "net_port", "udp_port", "nick",
                    "allow_pairing", "accept_visit", "auto_visit", "auto_accept_files")
        if self.pet.netmgr and NET_AVAILABLE and any(
                before.get(k) != self._snapshot.get(k) for k in net_keys):
            try:
                self.pet.netmgr.apply_settings()
            except Exception:
                pass
        self.sync()
        self.status("已放弃本次修改")

    def reject(self):
        self._rollback()
        super().reject()

    def closeEvent(self, e):
        # 系统关闭按钮 / Alt+F4 走这里，和「取消」完全一致
        self._rollback()
        super().closeEvent(e)

    # ----- 小部件工厂 -----
    def check(self, label, key, callback=None, tip=""):
        c = QCheckBox(label)
        c.setToolTip(tip)
        c.setChecked(bool(CFG[key]))
        def on(_):
            if self._loading:
                return
            CFG[key] = c.isChecked()
            CFG.save()
            if callback:
                callback()
            self.status(f"已保存：{label} = {'开' if c.isChecked() else '关'}")
        c.stateChanged.connect(on)
        self._bound_checks.append((c, key))
        return c

    def slider(self, label, key, lo, hi, suffix="%", callback=None):
        box = QHBoxLayout()
        lab = QLabelW(label)
        lab.setFixedWidth(96)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        s.setValue(int(CFG[key]))
        val = QLabelW(f"{CFG[key]}{suffix}")
        val.setFixedWidth(46)
        val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        def on(v):
            if self._loading:
                return
            CFG[key] = v
            val.setText(f"{v}{suffix}")
            CFG.save()
            if callback:
                callback()
        s.valueChanged.connect(on)
        box.addWidget(lab)
        box.addWidget(s)
        box.addWidget(val)
        w = QWidget()
        w.setLayout(box)
        self._bound_sliders.append((s, val, key, suffix))
        return w

    def status(self, text):
        self.lbl_status.setText(text)

    # ----- 常规页 -----
    def page_general(self):
        w = QWidget()
        w.setObjectName("root")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        g1 = QGroupBox("启动")
        v = QVBoxLayout(g1)
        self.cb_auto = QCheckBox("开机自动启动（写入当前用户注册表，无需管理员权限）")
        self.cb_auto.setChecked(is_autostart())
        self.cb_auto.stateChanged.connect(self.on_autostart)
        v.addWidget(self.cb_auto)
        self.cb_tray = self.check("启动时最小化到托盘，不直接出现在桌面", "start_tray")
        v.addWidget(self.cb_tray)
        row = QHBoxLayout()
        row.addWidget(QLabelW("启动后的初始动作"))
        self.cb_start_action = QComboBox()
        for a in ACTIONS:
            self.cb_start_action.addItem(a["name"], a["key"])
        self.cb_start_action.setCurrentIndex(
            max(0, [a["key"] for a in ACTIONS].index(CFG["startup_action"])
                if CFG["startup_action"] in ACTION_MAP else 0))
        self.cb_start_action.currentIndexChanged.connect(
            lambda i: (CFG.__setitem__("startup_action", self.cb_start_action.itemData(i)),
                       CFG.save()))
        row.addWidget(self.cb_start_action)
        row.addStretch(1)
        v.addLayout(row)
        lay.addWidget(g1)

        g2 = QGroupBox("外观")
        v2 = QVBoxLayout(g2)
        v2.addWidget(self.check("窗口始终置顶", "always_on_top", self.pet.apply_top_flag))
        v2.addWidget(self.slider("宠物大小", "scale", 45, 180, "%", self.pet.apply_scale))
        v2.addWidget(self.slider("不透明度", "opacity", 30, 100, "%", self.pet.apply_opacity))
        v2.addWidget(self.slider("动画速度", "anim_speed", 50, 200, "%",
                                 lambda: self.pet.frame_timer.setInterval(self.pet.frame_interval())))
        lay.addWidget(g2)

        g3 = QGroupBox("配置")
        v3 = QVBoxLayout(g3)
        v3.addWidget(QLabelW(f"配置文件：{CONFIG_PATH}"))
        b = QPushButton("打开配置所在文件夹")
        b.clicked.connect(lambda _=False: os.startfile(config_dir()))
        v3.addWidget(b)
        lay.addWidget(g3)
        lay.addStretch(1)
        return w

    # ----- 动作页 -----
    def page_action(self):
        w = QWidget()
        w.setObjectName("root")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        lay.addWidget(QLabelW("点选一个动作即可立即切换（也可以在牛身上右键 / 双击调出动作选择器）："))
        self.lst = QListWidget()
        self.lst.setFixedHeight(250)
        for a in ACTIONS:
            QListWidgetItem(f'{a["name"]}　—　{a["desc"]}　（{FRAMES} 帧 / {a["speed"]}ms）',
                            self.lst)
        self.lst.currentRowChanged.connect(self.on_pick_action)
        lay.addWidget(self.lst)

        g = QGroupBox("自动行为")
        v = QVBoxLayout(g)
        v.addWidget(self.check("自动换动作（手动选动作后重新计时）", "auto_action"))
        row = QHBoxLayout()
        row.addWidget(QLabelW("每隔"))
        self.sp_interval = QSpinBox()
        self.sp_interval.setRange(5, 600)
        self.sp_interval.setValue(int(CFG["auto_action_interval"]))
        self.sp_interval.setSuffix(" 秒换一次")
        self.sp_interval.valueChanged.connect(
            lambda v_: (CFG.__setitem__("auto_action_interval", v_), CFG.save()))
        row.addWidget(self.sp_interval)
        row.addStretch(1)
        v.addLayout(row)
        v.addWidget(self.check("允许自由漫步（散步 / 奔跑时自动移动）", "auto_walk"))
        row_roam = QHBoxLayout()
        row_roam.addWidget(QLabelW("漫游范围"))
        self.cb_roam = QComboBox()
        self.cb_roam.addItem("全屏自由漫游（上下左右 + 边界反弹）", "screen")
        self.cb_roam.addItem("仅左右横向（旧版行为）", "horizontal")
        self.cb_roam.addItem("跨所有显示器（多屏虚拟桌面）", "virtual")
        self.cb_roam.setCurrentIndex(max(0, self.cb_roam.findData(CFG["roam_mode"])))
        self.cb_roam.currentIndexChanged.connect(self.on_roam_mode)
        row_roam.addWidget(self.cb_roam)
        row_roam.addStretch(1)
        v.addLayout(row_roam)
        v.addWidget(self.slider("漫步速度", "walk_speed", 30, 250, "%"))
        lay.addWidget(g)
        row2 = QHBoxLayout()
        b1 = QPushButton("随机来一个")
        b1.clicked.connect(lambda _=False: self.pet.random_action())
        b2 = QPushButton("喂一把草")
        b2.clicked.connect(lambda _=False: self.pet.feed())
        b3 = QPushButton("弹出动作选择器")
        b3.clicked.connect(lambda _=False: self.pet.dock.popup(self.pet.frameGeometry()))
        row2.addWidget(b1)
        row2.addWidget(b2)
        row2.addWidget(b3)
        row2.addStretch(1)
        lay.addLayout(row2)
        lay.addStretch(1)
        return w

    # ----- 外观 / 宠物样式 -----
    def page_skin(self):
        w = QWidget()
        w.setObjectName("root")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        head = QLabelW("宠物样式 · 随时换样貌")
        head.setStyleSheet("font-size:15px; font-weight:bold; color:#3B66DE;")
        lay.addWidget(head)
        tip = QLabelW("每套样式都含 10 组动作 × 8 帧逐帧贴图，切换后立即生效；"
                      "点「保存」保留，点「取消」或右上角关闭会还原。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#8A94A6;")
        lay.addWidget(tip)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        grid_w = QWidget()
        grid_w.setObjectName("root")
        grid = QGridLayout(grid_w)
        grid.setSpacing(12)
        grid.setContentsMargins(2, 2, 2, 2)
        self._skin_buttons = []
        self._skin_group = QButtonGroup(self)
        self._skin_group.setExclusive(True)
        keys = skins.available()
        for idx, key in enumerate(keys):
            s = skins.SKIN_MAP[key]
            card = QFrame()
            card.setObjectName("card")
            card.setFrameShape(QFrame.StyledPanel)
            card.setFixedHeight(168)
            cv = QVBoxLayout(card)
            cv.setContentsMargins(12, 10, 12, 10)
            cv.setSpacing(4)
            row = QHBoxLayout()
            pic = QLabelW()
            pic.setFixedSize(96, 96)
            pic.setAlignment(Qt.AlignCenter)
            pic.setStyleSheet("background:#F7F9FD; border-radius:10px;")
            pm = QPixmap(skins.icon_path(key))
            if not pm.isNull():
                pic.setPixmap(pm.scaled(90, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            row.addWidget(pic)
            radio = QRadioButton(s["name"])
            radio.setProperty("skin", key)
            radio.setStyleSheet("font-weight:bold; font-size:13px;")
            radio.toggled.connect(lambda on, k=key: (self.pet.set_skin(k)
                                                     if on and not self._loading else None))
            self._skin_group.addButton(radio)
            self._skin_buttons.append((radio, key))
            row.addWidget(radio, 1)
            cv.addLayout(row)
            desc = QLabelW(s["desc"])
            desc.setWordWrap(True)
            desc.setStyleSheet("color:#8A94A6; font-size:11px;")
            cv.addWidget(desc)
            cv.addStretch(1)
            b = QPushButton("查看切片贴图")
            b.setObjectName("soft")
            b.clicked.connect(lambda _=False, k=key: self.show_skin_sheet(k))
            cv.addWidget(b)
            grid.addWidget(card, idx // 2, idx % 2)
        scroll.setWidget(grid_w)
        lay.addWidget(scroll, 1)

        row2 = QHBoxLayout()
        b_export = QPushButton("导出当前样式的切片贴图…")
        b_export.clicked.connect(lambda _=False: self.export_skin_sheet())
        row2.addWidget(b_export)
        row2.addStretch(1)
        lay.addLayout(row2)
        return w

    def show_skin_sheet(self, key):
        """在窗口里预览该样式的整张 sprite sheet。"""
        path = skins.sheet_path(key)
        if not os.path.exists(path):
            QMessageBox.information(self, "暂无贴图", "这套样式的切片总览图还没生成。")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{skins.name_of(key)} · 切片贴图总览")
        dlg.setWindowIcon(QIcon(res("cow.ico")))
        dlg.resize(760, 720)
        dlg.setStyleSheet(QSS)
        v = QVBoxLayout(dlg)
        area = QScrollArea()
        area.setWidgetResizable(True)
        lab = QLabelW()
        lab.setAlignment(Qt.AlignCenter)
        lab.setPixmap(QPixmap(path))
        area.setWidget(lab)
        v.addWidget(area)
        b = QPushButton("关闭")
        b.clicked.connect(dlg.accept)
        v.addWidget(b)
        dlg.exec()

    def export_skin_sheet(self):
        key = skins.normalize(CFG["skin"])
        src = skins.sheet_path(key)
        if not os.path.exists(src):
            QMessageBox.information(self, "暂无贴图", "这套样式的切片总览图还没生成。")
            return
        dst, _ = QFileDialog.getSaveFileName(
            self, "导出切片贴图", f"{skins.name_of(key)}_切片贴图.png", "PNG 图片 (*.png)")
        if dst:
            try:
                import shutil
                shutil.copy2(src, dst)
                QMessageBox.information(self, "已导出", f"切片贴图已保存到：\n{dst}")
            except Exception as e:
                QMessageBox.warning(self, "导出失败", str(e))

    # ----- 互动页 -----
    def page_interact(self):
        w = QWidget()
        w.setObjectName("root")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        g = QGroupBox("鼠标与台词")
        v = QVBoxLayout(g)
        v.addWidget(self.check("单击牛身有随机反应", "click_react"))
        v.addWidget(self.check("显示对话气泡", "show_bubble"))
        v.addWidget(self.check("缓慢跟随鼠标（散步 / 奔跑时优先漫步）", "follow_mouse"))
        v.addWidget(QLabelW("提示：按住左键拖动可移动位置；滚轮缩放大小；双击打开动作选择器；右键打开主菜单。"))
        lay.addWidget(g)

        g2 = QGroupBox("音效（程序实时合成，无需音频文件）")
        v2 = QVBoxLayout(g2)
        v2.addWidget(self.check("启用音效", "sound"))
        v2.addWidget(self.slider("音量", "volume", 0, 100, "%"))
        row = QHBoxLayout()
        for text, name in (("试听「哞~」", "moo"), ("试听「叮」", "ding"), ("试听「啵」", "pop")):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, n=name: play_sfx(n))
            row.addWidget(b)
        row.addStretch(1)
        v2.addLayout(row)
        lay.addWidget(g2)

        g3 = QGroupBox("全局热键")
        v3 = QVBoxLayout(g3)
        v3.addWidget(self.check("启用全局热键（重启程序后生效）", "hotkey"))
        v3.addWidget(QLabelW("Ctrl+Alt+C　显示 / 隐藏\nCtrl+Alt+A　动作选择器\nCtrl+Alt+S　打开设置"))
        self.lbl_hotkey = QLabelW("")
        self.lbl_hotkey.setStyleSheet("color:#8490a3;")
        self.lbl_hotkey.setWordWrap(True)
        v3.addWidget(self.lbl_hotkey)
        lay.addWidget(g3)

        g4 = QGroupBox("陪伴提醒")
        v4 = QVBoxLayout(g4)
        v4.addWidget(self.check("定时冒出来提醒你休息 / 喝水", "care_remind"))
        row = QHBoxLayout()
        row.addWidget(QLabelW("每隔"))
        sp = QSpinBox()
        sp.setRange(1, 240)
        sp.setValue(int(CFG["care_interval"]))
        sp.setSuffix(" 分钟提醒一次")
        sp.valueChanged.connect(
            lambda v_: (CFG.__setitem__("care_interval", v_), CFG.save()))
        row.addWidget(sp)
        row.addStretch(1)
        v4.addLayout(row)
        lay.addWidget(g4)
        lay.addStretch(1)
        return w

    # ----- 帮助页 -----
    def page_help(self):
        w = QWidget()
        w.setObjectName("root")
        lay = QVBoxLayout(w)
        t = QTextBrowser()
        t.setHtml(f"""
        <div style="font-family:'Microsoft YaHei UI'; color:#2b3340; font-size:12px;">
        <h2 style="color:#1668c9; margin-bottom:2px;">草地牛 · 桌面宠物 v{APP_VER}</h2>
        <p>一只住在你桌面上的小奶牛。所有画面与音效都由代码实时绘制 / 合成，
        不依赖任何外部素材文件。<b>默认完全离线</b>，只有在你主动填写房间码并启用联机后，
        才会与同一局域网的设备通信；不会连接任何公网服务器，也不上传任何数据。</p>
        <h3 style="color:#1668c9;">等级系统</h3>
        <p>喂草、摸头、玩耍、聊天、在线、收文件、串门、PK 都会给牛涨经验；
        升级解锁称号、外观与成就。每日经验 200 以内全额、200–300 只给 30%，
        同一动作连做会收益递减，防止刷级。三围（心情 / 饱食 / 体力）会随时间变化，
        离线也会结算。等级、经验、熟悉度与聊天记录存在配置目录的
        <code>petstate.json</code>。</p>
        <h3 style="color:#1668c9;">局域网互动（v2.4）</h3>
        <p>在「设置 → 联机」填一个<b>房间码</b>，同一 Wi-Fi 下填相同房间码的设备会自动互相发现。
        房间码经 PBKDF2 12 万次迭代派生密钥，UDP 广播只带 HMAC 标签（不知道房间码连房间存在都探测不到），
        TCP 走 <b>TLS 1.3 双向证书认证</b> + 房间码 HMAC 挑战 + 指纹固定（信任首次使用）。<br>
        可用功能：<b>邻居列表</b>（等级 / 熟悉度星级 / 指纹）、<b>群聊</b>与<b>一对一私聊</b>、
        <b>文件发送</b>（报价 → 明确接收 → 64KB 分块 → SHA256 校验；接收时可以直接收下，
        也可以<b>自己选保存位置</b>，收 / 发都会在聊天记录里留下可点开的文件卡片）、
        <b>远程投喂 / 摸摸 / 送礼</b>、<b>自动串门</b>与<b>邀请串门</b>、
        <b>驱赶客人</b>与<b>召回宠物</b>、<b>对战乐园</b>（石头剪子布 / 摇骰子 / 五子棋）、
        <b>便签留言</b>。<br>
        聊天室是微信式的：左侧会话列表带未读红点，右侧左右分侧气泡，支持表情、文件与传输进度。
        会话与消息的头像都是<b>圆形宠物贴图</b>（跟随各家自己的样式），
        左右两栏的标题与副标题严格对齐，右上角会显示当前会话数与在线人数。<br>
        联网开关、端口、自动串门间隔、串门时长、自动接收文件、不接客等都在「联机」页；
        「网络诊断」能看到逐网卡广播去向与网卡体检表。</p>
        <h3 style="color:#1668c9;">对战：三种玩法</h3>
        <p><b>石头剪子布</b>：五回合出招，石头 &gt; 剪刀 &gt; 布 &gt; 石头，同招僵持；
        <b>摇骰子</b>：每回合双方各摇两颗骰子，预选的幸运数押中可 +1，五回合比胜场；
        这两种都用共享随机种子，两端各自算出同一结果，不受网速影响。<br>
        <b>五子棋</b>：15×15 <b>标准棋盘</b>（木质盘面、五个星位与天元、A~O / 1~15 坐标），
        落子在交叉点上，按设备号排序决定黑棋先手，落子实时同步，
        先连五者胜，也能随时认输。棋盘默认放大到 <b>600px</b>（旧版只有 420px），
        坐标、星位、棋子与最后一手的红圈都会跟着放大；「棋盘大小」可切
        480 / 600 / 680 / 760 px，也能直接在棋盘上<b>滚轮缩放</b>，
        窗口随之变大、小屏幕自动收敛到放得下的尺寸，并记住你的选择。
        三种玩法的胜负都会给宠物加经验。</p>
        <h3 style="color:#1668c9;">宠物样式</h3>
        <p>「设置 → 外观」提供 <b>经典奶牛 / 3D 草地牛 / 橘猫团子 / 熊猫团子 /
        垂耳兔 / 柴犬豆豆 / 小恐龙</b> 共七套形象：前六套里除经典奶牛外都是程序化绘制，
        <b>3D 草地牛（v2.4.3 新增，v2.4.5 起使用 v3 修正版贴图）</b>
        来自一套 3D 渲染的 1024×1024 切片贴图，10 组动作 × 8 帧统一缩放对齐，
        自带草坪底座与傲娇小表情；v3 版牛身更亮、深棕斑块与草地更鲜绿清晰。
        每套都是 10 组动作 × 8 帧的逐帧贴图，并附一张完整<b>切片贴图总览图</b>
        （可预览、可导出）。右键或托盘菜单里也能一键换装，随时切换、立即生效。<br>
        串门时<b>客人会显示它自己的样式</b>（不是照着本机样子画），名牌上也会标出样式名，
        邻居列表里能看到各家宠物的小头像；串门途中换装也会实时同步给对方，一眼分清谁是谁。</p>
        <h3 style="color:#1668c9;">设置页：保存与取消</h3>
        <p>改设置时可以即时预览效果，但只有点右下角<b>「保存」</b>才会真正保留；
        点<b>「取消」</b>、右上角 <b>×</b> 或 Alt+F4 都会放弃本次全部改动并还原
        （包括开机自启、宠物样貌与联机开关）。
        所有窗口（设置、邻居、聊天室、等级、对战、诊断与各类弹窗）左上角统一使用
        <b>草地牛应用图标</b>，任务栏与 Alt+Tab 里也一眼能认出来。</p>
        <h3 style="color:#1668c9;">窗口层级（v2.4.1）</h3>
        <p>对话泡与动作选择器和牛<b>共用同一窗口层级</b>：关闭「窗口始终置顶」后，
        牛被其它程序窗口盖住时，台词泡不会自己浮到那些窗口上面；
        重新开启置顶则三者一起回到最前。牛被隐藏或出门串门时，也不会凭空冒出气泡。</p>
        <h3 style="color:#1668c9;">串门：时长、驱赶与召回</h3>
        <p>「设置 → 联机 → 串门时长」可选 <b>按熟悉度自动</b>（3~15 分钟）、
        <b>5 / 10 / 20 / 30 / 60 / 120 分钟</b>，或 <b>不限时</b>（只能手动召回 / 驱赶）。
        默认 20 分钟；串门途中修改会即时同步给对方，也可在菜单里「延长 10 分钟」。<br>
        牛出门后本机进入<b>静默</b>：气泡、托盘通知、文件接收确认框、对战挑战窗口都不会再弹出，
        连本地的<b>定时陪伴提醒 / 自动换动作 / 音效 / 自动漫步</b>也整套暂停，
        外出期间的动态会在回家时汇总成一条提示；文件请求会被礼貌婉拒，让对方回来后再发。
        想提前结束串门，用右键 / 托盘 / 邻居列表里的 <b>召回我的牛</b>（我去别人家）或
        <b>驱赶客人</b>（别人来我家）；来访的牛上点右键也能直接送客。</p>
        <h3 style="color:#1668c9;">怎么玩</h3>
        <ul>
          <li><b>拖拽</b>：按住左键把牛拖到任意位置，位置会自动记住。</li>
          <li><b>单击</b>：随机反应 + 一句台词。</li>
          <li><b>双击</b>：打开 10 个动作的可视化选择器。</li>
          <li><b>右键</b>：完整菜单（动作、置顶、漫步、音效、开机自启、退出）。</li>
          <li><b>滚轮</b>：直接缩放大小。</li>
          <li><b>托盘图标</b>：隐藏后可从托盘找回；关闭程序请从菜单「退出」。</li>
        </ul>
        <h3 style="color:#1668c9;">10 套动作</h3>
        <p>{'、'.join(a['name'] for a in ACTIONS)}。每套 {FRAMES} 帧循环，
        其中「散步 / 奔跑」会真的在屏幕上移动并自动折返。</p>
        <h3 style="color:#1668c9;">全屏漫游</h3>
        <p>默认在整个屏幕范围内<b>二维漫游</b>：斜向前进、缓慢随机改变上下方向、
        碰到四边自动反弹并转身。可在「动作 → 漫游范围」切换为
        <b>仅左右横向</b>或<b>跨所有显示器</b>（多屏虚拟桌面）；开启「跟随鼠标」时也会上下左右跟随。
        按住左键可把它拖到范围内任意位置，位置会在退出时自动保存。</p>
        <h3 style="color:#1668c9;">开机自启</h3>
        <p>在当前用户注册表 <code>HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run</code>
        下写入名为 <code>{REG_NAME}</code> 的启动项，值为本程序 exe 的完整路径，
        <b>不需要管理员权限</b>，也不会修改系统目录。关闭开关即刻删除该键值。<br>
        把 exe 移动或改名后再次启动，程序会自动把启动项修正为新路径。<br>
        当前启动命令：<code>{launch_command()}</code></p>
        <h3 style="color:#1668c9;">命令行参数</h3>
        <p><code>--tray</code> 启动后只显示托盘；<code>--reset</code> 恢复默认配置并重置窗口位置；
        <code>--action=walk</code> 指定启动动作；<code>--autostart=on</code> /
        <code>--autostart=off</code> 用命令行开 / 关开机自启（便于脚本部署）；
        <code>--info</code> 把运行环境与自启状态写到配置目录的 <code>info.txt</code>；
        <code>--selftest</code> 自检所有素材与界面后自动退出。</p>
        <h3 style="color:#1668c9;">热键</h3>
        <p>Ctrl+Alt+C 显示/隐藏 · Ctrl+Alt+A 动作选择器 · Ctrl+Alt+S 设置 ·
        Ctrl+Alt+N 邻居列表 · Ctrl+Alt+M 群聊 · Ctrl+Alt+L 等级面板。
        被其它软件占用时「互动」页会列出冲突项，右键菜单与托盘照样可用。</p>
        <p>另外，默认每 45 分钟会冒出来提醒你休息一下，可以在「互动」页关掉或改间隔。</p>
        <h3 style="color:#1668c9;">文件位置</h3>
        <p>配置：<code>{CONFIG_PATH}</code><br>
        程序：<code>{os.path.abspath(sys.executable) if getattr(sys, 'frozen', False) else os.path.abspath(__file__)}</code></p>
        <p style="color:#8490a3;">配置文件为纯 JSON，可直接用记事本编辑；程序退出时会自动保存窗口位置与所有设置。</p>
        </div>
        """)
        # Qt 富文本对 CSS line-height 的解析在不同字体环境下不稳定（会把 1.75
        # 当成 1.75px，中文折行时字形上下压叠）。直接给每个文本块按字体高度
        # 设 155% 行距，保留原有的段前段后格式。
        try:
            from PySide6.QtGui import QTextCursor, QTextBlockFormat
            # PySide6 的 setLineHeight 只收 (float, int)，枚举对象 / int(枚举) 都不行，
            # 必须取 .value（ProportionalHeight = 1）。
            try:
                _mode = QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
            except AttributeError:
                _mode = 1
            _blk = t.document().begin()
            while _blk.isValid():
                _f = _blk.blockFormat()
                _f.setLineHeight(155.0, _mode)
                _c = QTextCursor(_blk)
                _c.setBlockFormat(_f)
                _blk = _blk.next()
        except Exception:
            pass
        t.setOpenExternalLinks(False)
        lay.addWidget(t)
        return w

    # ----- 逻辑 -----
    def on_autostart(self, state):
        if self._loading:
            return
        enable = bool(state)
        ok = set_autostart(enable)
        if not ok:
            QMessageBox.warning(self, "设置失败", "无法写入注册表启动项。")
            self.sync()
        else:
            self.status("开机自启已" + ("开启" if enable else "关闭"))
            if self.pet.tray:
                self.pet.tray.refresh_menu()
            if enable:
                self.pet.say("以后开机我也会来陪你~")

    def on_roam_mode(self, i):
        if self._loading:
            return
        self.pet.set_roam_mode(self.cb_roam.itemData(i))
        self.status("漫游范围已切换")

    def on_pick_action(self, row):
        if self._loading or row < 0 or row >= len(ACTIONS):
            return
        self.pet.set_action(ACTIONS[row]["key"], user=True)

    def reset_all(self):
        r = QMessageBox.question(self, "恢复默认", "确定要恢复所有默认设置吗？\n（开机自启注册表项不会被改动）")
        if r != QMessageBox.Yes:
            return
        CFG.reset()
        self.pet.apply_top_flag()
        self.pet.apply_opacity()
        self.pet.apply_scale()
        self.pet.set_action(CFG["startup_action"], silent=True)
        CFG["x"] = CFG["y"] = None
        self.pet.restore_position()
        self.pet.update_level_badge()
        if hasattr(self.pet, "reload_skin"):
            self.pet.reload_skin(CFG["skin"])
        if self.pet.netmgr and NET_AVAILABLE:
            self.pet.netmgr.apply_settings()   # 房间码被重置，顺手停掉节点
        self.sync()
        self.status("已恢复默认设置")

    def sync(self):
        """把配置回写到控件（供外部刷新调用）。"""
        self._loading = True
        try:
            self.cb_auto.setChecked(is_autostart())
            self.cb_tray.setChecked(bool(CFG["start_tray"]))
            keys = [a["key"] for a in ACTIONS]
            if CFG["startup_action"] in keys:
                self.cb_start_action.setCurrentIndex(keys.index(CFG["startup_action"]))
            self.cb_roam.setCurrentIndex(max(0, self.cb_roam.findData(CFG["roam_mode"])))
            row = keys.index(self.pet.action) if self.pet.action in keys else 0
            self.lst.setCurrentRow(row)
            self.lbl_hotkey.setText(self.pet.hotkey_status_text())
            for c, k in self._bound_checks:
                c.setChecked(bool(CFG[k]))
            for radio, k in getattr(self, "_skin_buttons", []):
                radio.setChecked(k == skins.normalize(CFG["skin"]))
            for s, lab, k, suf in self._bound_sliders:
                v = int(CFG[k] or 0)
                s.setValue(v)
                lab.setText(f"{v}{suf}")
            for page in self._extra_pages:
                if hasattr(page, "_sync"):
                    page._sync()
        finally:
            self._loading = False


# ----------------------------------------------------------------------------
# 入口
# ----------------------------------------------------------------------------

_MUTEX_HANDLE = None


def acquire_single_instance():
    """Windows 命名互斥体：可靠保证全局只有一个实例。"""
    global _MUTEX_HANDLE
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, 0, MUTEX_NAME)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return False
    _MUTEX_HANDLE = h
    return True


def wake_existing():
    """把已运行的实例唤出来（best effort，失败也不影响单实例保证）。"""
    try:
        sock = QLocalSocket()
        sock.connectToServer(IPC_KEY)
        if sock.waitForConnected(600):
            sock.write(b"show")
            sock.flush()
            sock.waitForBytesWritten(600)
            sock.disconnectFromServer()
    except Exception:
        pass


def setup_error_log():
    """打包成无控制台 exe 后，把未捕获异常写到日志文件便于排查。"""
    import traceback
    path = os.path.join(config_dir(), "error.log")

    def hook(t, v, tb):
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n==== " + time.strftime("%Y-%m-%d %H:%M:%S") + " ====\n")
                traceback.print_exception(t, v, tb, file=f)
        except Exception:
            pass
        sys.__excepthook__(t, v, tb)

    sys.excepthook = hook


def main():
    args = [a.lower() for a in sys.argv[1:]]
    setup_error_log()
    if "--info" in args:
        write_info()
        return 0
    for a in args:
        if a.startswith("--autostart="):
            val = a.split("=", 1)[1]
            if val not in ("on", "off"):
                return 2
            ok = set_autostart(val == "on")
            write_info()
            return 0 if ok else 2
    if "--reset" in args:
        CFG.reset()
        CFG.save()

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    # 所有顶层窗口（含 QMessageBox / QFileDialog / QInputDialog）统一继承应用图标
    app.setWindowIcon(QIcon(res("cow.ico")))
    # 安装统一主题（含运行时生成的下拉箭头位图），并把完整 QSS 同步给各窗口
    installed_qss = theme.install_theme(app)
    globals()["QSS"] = installed_qss
    if NET_AVAILABLE:
        net_ui.LIGHT_QSS = installed_qss
    app.setQuitOnLastWindowClosed(False)
    app._settings = None

    # 单实例：已有实例则唤醒它并退出
    if not acquire_single_instance():
        wake_existing()
        return 0
    # 本地 socket 仅作唤醒通道；Qt 在 Windows 上允许同名管道多实例，
    # 所以唯一性由上面的命名互斥体保证。
    server = QLocalServer()
    if not server.listen(IPC_KEY):
        QLocalServer.removeServer(IPC_KEY)
        server.listen(IPC_KEY)

    if not os.path.exists(res("cow.ico")):
        QMessageBox.critical(None, "资源缺失",
                             f"找不到动画素材目录：\n{os.path.dirname(res('cow.ico'))}\n"
                             "请先运行 python assets_gen.py 生成素材。")
        return 1

    _make_sfx(max(0, min(100, CFG["volume"])) / 100.0)
    moved = fix_autostart_path()
    pet = PetWindow()
    tray = Tray(pet)
    pet.tray = tray
    mgr = None
    if NET_AVAILABLE:
        mgr = net_ui.NetManager(pet, CFG)
        pet.netmgr = mgr
        pet.update_level_badge()
    else:
        print("联机模块不可用：", NET_IMPORT_ERROR)
    tray.refresh_menu()
    if mgr and CFG["net_auto_start"] and mgr.can_start():
        QTimer.singleShot(700, lambda: mgr.start_node(quiet=True))

    def on_ipc():
        conn = server.nextPendingConnection()
        if not conn:
            return
        conn.readyRead.connect(lambda: on_ipc_read(conn))

    def on_ipc_read(conn):
        data = bytes(conn.readAll()).decode("utf-8", "ignore")
        if "show" in data:
            pet.show()
            pet.raise_()
            pet.say("我在这儿~")
        conn.disconnectFromServer()

    server.newConnection.connect(on_ipc)

    # 启动动作：命令行 > 配置
    start_action = CFG["startup_action"]
    for a in args:
        if a.startswith("--action="):
            k = a.split("=", 1)[1]
            if k in ACTION_MAP:
                start_action = k
    if start_action in ACTION_MAP:
        pet.set_action(start_action, silent=True)

    if "--tray" in args:
        pet.hide()
    else:
        pet.show()
    pet.register_hotkeys()

    if moved and "--tray" not in args:
        QTimer.singleShot(1300, lambda: pet.say("搬家啦，开机自启路径已自动更新~"))
    elif is_autostart() and "--tray" not in args:
        QTimer.singleShot(1200, lambda: pet.say("早上好呀~ 今天也要好好摸鱼！"))

    if "--selftest" in args:
        def self_test():
            pet.build_menu()                      # 菜单构建
            for a in ACTIONS:                     # 所有动作帧
                pet.set_action(a["key"], silent=True)
                for i in range(FRAMES):
                    pet.pixmap(a["key"], i)
            pet.set_action("idle", silent=True)
            # v2.2：每套皮肤的每一帧贴图都要能真正加载
            skin_ok = []
            for sk in skins.available():
                for a in ACTIONS:
                    assert not QPixmap(skins.frame_path(sk, a["key"], 0)).isNull(), sk
                skin_ok.append(sk)
            dlg = SettingsDialog(pet)             # 设置七个页面（含外观）
            dlg.sync()
            if pet.netmgr:
                for k in ("neighbors", "chat", "level", "pk", "diagnostics"):
                    pet.netmgr.get_window(k)       # 所有联机窗口能正常构建
                pw = pet.netmgr.get_window("pk")
                for gk, _, _ in net_ui.PK_GAMES:
                    pw._set_game(gk)               # 三种玩法界面都能切换
                pet.netmgr.state.summary()
                pet.update_level_badge()
                # v2.3：15 路标准棋盘 + 访客按对方自身样式渲染
                import social as _soc
                assert _soc.GOMOKU_N == 15 and len(_soc.GomokuGame("st", "a", "b").board) == 15
                _gw = net_ui.GuestWindow(pet)
                _gw.set_snapshot({"name": "自检牛", "level": 3, "skin": "panda"})
                assert _gw.skin == "panda" and not _gw.frames[0].isNull()
                _gw.hide()
                # v2.4：聊天室圆形贴图头像 + 所有窗口统一应用图标
                import theme as _theme
                _cw = pet.netmgr.get_window("chat")
                assert isinstance(_cw.header_avatar, _theme.PetAvatar) \
                    and _cw.header_avatar.has_image()
                assert not _cw.windowIcon().isNull()
                assert not app.windowIcon().isNull() and not dlg.windowIcon().isNull()
            # 联机自检：真正生成一次房间 CA / 设备证书 / TLS1.3 上下文，
            # 确保打包后 cryptography 的 Rust 后端与 _ssl 都随包带上了
            net_check = "off"
            if NET_AVAILABLE:
                import tempfile as _tf
                import shutil as _sh
                _d = os.path.join(_tf.gettempdir(), "GrassCowPet_selftest_id")
                _sh.rmtree(_d, ignore_errors=True)
                try:
                    _ident = net_ui.petnet.Identity(_d, "SELFTEST")
                    _ident.tls_context(server=True)
                    _ident.tls_context(server=False)
                    net_check = f"on/tls1.3/dev={_ident.dev[:6]}"
                finally:
                    _sh.rmtree(_d, ignore_errors=True)
            pet.dock.popup(pet.frameGeometry())   # 动作选择器
            pet.say("自检通过")
            assert is_autostart() in (True, False)
            print(f"SELFTEST OK: {len(ACTIONS)} actions x {FRAMES} frames, "
                  f"size={pet.size_px}, skins={len(skin_ok)}({','.join(skin_ok)}), "
                  f"games=3, gomoku=15, avatars=ok, icons=ok, "
                  f"net={net_check}, config={CONFIG_PATH}")
            QTimer.singleShot(600, app.quit)

        QTimer.singleShot(900, self_test)

    def on_quit():
        pet.save_position()
        pet.unregister_hotkeys()
        CFG.save()
        if mgr:
            mgr.stop_node()
            mgr.state.tick()
            mgr.state.save()
            for w in mgr.windows.values():
                w.close()
            if mgr.guest:
                mgr.guest.close()
        tray.hide()
        server.close()

    app.aboutToQuit.connect(on_quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
