# -*- coding: utf-8 -*-
"""
草地牛 · 统一现代视觉主题

· MODERN_QSS：全局样式表（按钮 / 输入框 / 下拉框 / 弹窗 / 菜单 / 列表 / 滚动条…）
· StaticBar：纯自绘静态进度条（无动画、无光泽，用于等级经验条）
· Avatar / ChatBubble / ConvRow：微信式聊天界面组件
"""
from __future__ import annotations

import os
import tempfile

from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import (QPainter, QColor, QPen, QBrush, QFont, QFontMetrics,
                           QPixmap, QPainterPath, QLinearGradient)
from PySide6.QtWidgets import (QWidget, QLabel, QHBoxLayout, QVBoxLayout,
                               QSizePolicy, QPushButton)

ACCENT = "#4C7CF6"
ACCENT_DARK = "#3B66DE"
GREEN = "#07C160"
TEXT = "#263248"
MUTED = "#8A94A6"
BORDER = "#E4E9F2"
BG = "#F5F7FB"
CARD = "#FFFFFF"

_ARROW = "__ARROW_PNG__"

MODERN_QSS = r"""
* { font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif; }
QWidget { color: #263248; font-size: 12px; }
QDialog, QWidget#root, QWidget#panel, QFrame#card {
    background: #F5F7FB;
}
QFrame#card {
    background: #FFFFFF; border: 1px solid #E7ECF4; border-radius: 12px;
}
QLabel { color: #263248; background: transparent; }
QLabel#muted { color: #8A94A6; }
QLabel#title { color: #1D2B45; font-size: 15px; font-weight: bold; }
QLabel#accent { color: #4C7CF6; font-weight: bold; }

/* ---------- 按钮 ---------- */
QPushButton {
    background: #FFFFFF; color: #33415C;
    border: 1px solid #E0E6F0; border-radius: 9px;
    padding: 7px 15px; min-height: 16px;
}
QPushButton:hover { background: #F0F5FF; border-color: #AFC8F8; color: #2F63D8; }
QPushButton:pressed { background: #E2ECFF; }
QPushButton:disabled { color: #B4BCCB; background: #F2F4F8; border-color: #E9EDF3; }
QPushButton#primary {
    background: #4C7CF6; border: 1px solid #4C7CF6; color: #FFFFFF; font-weight: bold;
}
QPushButton#primary:hover { background: #3B66DE; border-color: #3B66DE; }
QPushButton#primary:pressed { background: #3057C4; }
QPushButton#primary:disabled { background: #B9C9F5; border-color: #B9C9F5; color: #FFFFFF; }
QPushButton#soft { background: #EAF1FF; border-color: #D6E4FF; color: #3B66DE; }
QPushButton#soft:hover { background: #DDE9FF; }
QPushButton#soft:disabled { background: #F2F4F8; border-color: #E9EDF3; color: #B4BCCB; }
QPushButton#green { background: #07C160; border-color: #07C160; color: #FFFFFF; font-weight: bold; }
QPushButton#green:hover { background: #06AE57; }
QPushButton#green:disabled { background: #D8E5DD; border-color: #D8E5DD; color: #FFFFFF; }
QPushButton#danger:disabled { color: #C9AFAD; }
QPushButton#danger { color: #D9534F; }
QPushButton#danger:hover { background: #FFF0EF; border-color: #F3B7B4; color: #C03A36; }
QToolButton { background: transparent; border: none; border-radius: 8px;
              padding: 6px 9px; color: #5B6880; }
QToolButton:hover { background: #EAF1FF; color: #3B66DE; }

/* ---------- 输入框 / 下拉框 ---------- */
QLineEdit, QTextEdit, QTextBrowser, QSpinBox, QComboBox, QListWidget, QPlainTextEdit {
    background: #FFFFFF; border: 1px solid #E0E6F0; border-radius: 9px;
    padding: 7px 10px; color: #263248; selection-background-color: #CFE0FF;
}
QLineEdit:focus, QTextEdit:focus, QTextBrowser:focus, QSpinBox:focus,
QComboBox:focus, QListWidget:focus { border: 1px solid #4C7CF6; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    background: #F4F6FA; color: #A7B0BF;
}
QLineEdit[placeholderText] { color: #A7B0BF; }
QTextBrowser { border: none; background: #F5F7FB; line-height: 150%; }

QComboBox { padding-right: 28px; min-height: 18px; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right;
    width: 27px; border: none; border-left: 1px solid #E7ECF4;
    background: #F8FAFE; border-top-right-radius: 9px; border-bottom-right-radius: 9px;
}
QComboBox::down-arrow { image: url(__ARROW_PNG__); width: 11px; height: 7px; }
QComboBox QAbstractItemView {
    background: #FFFFFF; border: 1px solid #DDE5F0; border-radius: 10px;
    padding: 5px; outline: none; selection-background-color: transparent;
}
QComboBox QAbstractItemView::item {
    min-height: 26px; padding: 5px 10px; border-radius: 6px; color: #33415C;
}
QComboBox QAbstractItemView::item:hover { background: #EAF1FF; color: #3B66DE; }
QComboBox QAbstractItemView::item:selected { background: #EAF1FF; color: #3B66DE; }

QSpinBox { padding-right: 20px; }
QSpinBox::up-button, QSpinBox::down-button {
    width: 18px; background: #F8FAFE; border: none;
}
QSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right;
                      border-top-right-radius: 9px; border-left: 1px solid #E7ECF4; }
QSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
                        border-bottom-right-radius: 9px; border-left: 1px solid #E7ECF4; }
QSpinBox::up-arrow { image: url(__ARROW_PNG__); width: 9px; height: 6px; }
QSpinBox::down-arrow { image: url(__ARROW_PNG__); width: 9px; height: 6px; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: #EAF1FF; }

/* ---------- 复选 / 滑块 ---------- */
QCheckBox, QRadioButton { color: #33415C; spacing: 8px; background: transparent; }
QCheckBox::indicator, QRadioButton::indicator {
    width: 17px; height: 17px; border: 1.5px solid #C9D3E2;
    border-radius: 5px; background: #FFFFFF;
}
QRadioButton::indicator { border-radius: 9px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: #4C7CF6; }
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background: #4C7CF6; border: 1.5px solid #4C7CF6;
}
QSlider::groove:horizontal { height: 6px; background: #E6ECF5; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #4C7CF6; border-radius: 3px; }
QSlider::add-page:horizontal { background: #E6ECF5; border-radius: 3px; }
QSlider::handle:horizontal {
    width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
    background: #FFFFFF; border: 2px solid #4C7CF6;
}
QSlider::handle:horizontal:hover { background: #EAF1FF; }

/* ---------- 分组 / 标签页 ---------- */
QGroupBox {
    border: 1px solid #E5EAF3; border-radius: 12px; margin-top: 16px;
    padding: 16px 13px 12px 13px; background: #FFFFFF; color: #44536C;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 14px; padding: 0 7px;
    color: #3B66DE; font-weight: bold; font-size: 12px;
}
QTabWidget::pane { border: 1px solid #E5EAF3; border-radius: 12px;
                   background: #FFFFFF; top: -1px; }
QTabBar::tab {
    background: transparent; color: #7A869B; padding: 9px 20px;
    border: none; border-bottom: 2px solid transparent; margin-right: 4px;
}
QTabBar::tab:selected { color: #3B66DE; font-weight: bold;
                        border-bottom: 2px solid #4C7CF6; }
QTabBar::tab:hover { color: #3B66DE; }

/* ---------- 列表 / 滚动条 ---------- */
QListWidget { border: 1px solid #E5EAF3; border-radius: 11px;
              background: #FFFFFF; outline: none; padding: 4px; }
QListWidget::item { padding: 8px 10px; border-radius: 8px; border: none;
                    margin: 1px 2px; color: #33415C; }
QListWidget::item:hover { background: #F2F6FE; }
QListWidget::item:selected { background: #EAF1FF; color: #2F63D8; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: #CFD8E6; border-radius: 4px; min-height: 28px; min-width: 28px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: #AEBBD0; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---------- 进度条（纯色，无动画） ---------- */
QProgressBar {
    border: 1px solid #E5EAF3; border-radius: 8px; background: #EEF2F8;
    height: 16px; text-align: center; color: #3B4A63; font-size: 11px;
}
QProgressBar::chunk { background-color: #4C7CF6; border-radius: 7px; margin: 1px; }

/* ---------- 菜单 / 弹窗 / 提示 ---------- */
QMenu {
    background: #FFFFFF; border: 1px solid #E1E7F1; border-radius: 12px;
    padding: 7px; color: #33415C;
}
QMenu::item { padding: 8px 28px 8px 22px; border-radius: 7px; }
QMenu::item:selected { background: #EAF1FF; color: #2F63D8; }
QMenu::item:disabled { color: #B4BCCB; }
QMenu::separator { height: 1px; background: #EDF1F7; margin: 5px 10px; }
QMenu::indicator { width: 15px; height: 15px; margin-left: 5px; }
QDialog { background: #F5F7FB; }
QMessageBox { background: #FFFFFF; }
QMessageBox QLabel { color: #33415C; font-size: 12px; }
QMessageBox QPushButton { min-width: 76px; }
QInputDialog { background: #F5F7FB; }
QToolTip {
    background: #2B3852; color: #FFFFFF; border: none; border-radius: 7px;
    padding: 6px 9px; font-size: 11px;
}
QSplitter::handle { background: #E5EAF3; }
"""

CURRENT_QSS = MODERN_QSS.replace("image: url(__ARROW_PNG__);", "")


def _arrow_png() -> str:
    """运行时生成下拉箭头位图；QSS 里用绝对路径引用，跨机器可用。"""
    folder = os.path.join(tempfile.gettempdir(), "GrassCowPet_theme")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "arrow_down.png")
    try:
        if not os.path.exists(path):
            pm = QPixmap(22, 14)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#6C7A91"))
            poly = QPainterPath()
            from PySide6.QtCore import QPointF
            poly.moveTo(QPointF(3, 4))
            poly.lineTo(QPointF(19, 4))
            poly.lineTo(QPointF(11, 12))
            poly.closeSubpath()
            p.drawPath(poly)
            p.end()
            pm.save(path, "PNG")
    except Exception:
        return ""
    return path


def install_theme(app) -> str:
    """在 QApplication 创建后调用；返回完整 QSS，供各窗口复用。"""
    global CURRENT_QSS
    arrow = _arrow_png().replace("\\", "/")
    CURRENT_QSS = MODERN_QSS.replace(_ARROW, arrow) if arrow else \
        MODERN_QSS.replace("image: url(__ARROW_PNG__);", "")
    app.setStyleSheet(CURRENT_QSS)
    return CURRENT_QSS


def current_qss() -> str:
    return CURRENT_QSS


def style_window(w: QWidget):
    """给普通窗口套上统一浅色底（透明宠物窗口切勿调用）。"""
    w.setObjectName("panel")
    w.setAttribute(Qt.WA_StyledBackground, True)
    return w


# ---------------------------------------------------------------------------
# 静态进度条
# ---------------------------------------------------------------------------

class StaticBar(QWidget):
    """自绘进度条：没有 chunk 动画、没有光泽、没有忙碌效果，数值变化只是重绘一次。"""

    def __init__(self, color: str = ACCENT, height: int = 18, parent=None):
        super().__init__(parent)
        self._lo = 0
        self._hi = 100
        self._val = 0
        self._fmt = "%v / %m"
        self._color = QColor(color)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_StyledBackground, False)

    def setRange(self, lo, hi):
        self._lo, self._hi = int(lo), max(int(lo) + 1, int(hi))
        self.update()

    def setValue(self, v):
        v = max(self._lo, min(self._hi, int(v)))
        if v != self._val:
            self._val = v
            self.update()

    def value(self): return self._val
    def maximum(self): return self._hi
    def minimum(self): return self._lo

    def setFormat(self, fmt: str):
        self._fmt = str(fmt)
        self.update()

    def set_color(self, color: str):
        self._color = QColor(color)
        self.update()

    def text(self) -> str:
        span = max(1, self._hi - self._lo)
        pct = int((self._val - self._lo) * 100 / span)
        return (self._fmt.replace("%v", str(self._val))
                        .replace("%m", str(self._hi))
                        .replace("%p", str(pct)))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = r.height() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#EDF1F7"))
        p.drawRoundedRect(r, radius, radius)
        span = max(1, self._hi - self._lo)
        frac = max(0.0, min(1.0, (self._val - self._lo) / span))
        if frac > 0:
            fill = QRectF(r.left(), r.top(), max(radius * 2, r.width() * frac), r.height())
            p.setBrush(self._color)
            p.drawRoundedRect(fill, radius, radius)
        p.setPen(QColor("#3B4A63"))
        f = QFont("Microsoft YaHei UI", 9)
        p.setFont(f)
        p.drawText(r, Qt.AlignCenter, self.text())
        p.end()


# ---------------------------------------------------------------------------
# 聊天组件
# ---------------------------------------------------------------------------

AVATAR_COLORS = ["#6C8BF5", "#F0A05A", "#65BFA5", "#D98AB4",
                 "#8C7BE0", "#5BB6D6", "#E2A33C"]


def avatar_color(key: str) -> str:
    h = 0
    for ch in str(key):
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return AVATAR_COLORS[h % len(AVATAR_COLORS)]


def _initial(label: str) -> str:
    """取昵称里第一个可读字符；跳过 emoji / 标点，避免出现豆腐块。"""
    for ch in str(label or ""):
        if ch.isalnum() or "\u4e00" <= ch <= "\u9fff":
            return ch
    return "牛"


class PetAvatar(QWidget):
    """圆形宠物头像：把宠物贴图裁进圆里，淡色底 + 细描边 + 可选在线点。"""

    def __init__(self, source=None, size: int = 36, badge: bool = False,
                 parent=None):
        super().__init__(parent)
        self._size = size
        self._badge = badge
        self._pm = QPixmap()
        self.setFixedSize(size, size)
        self.set_source(source)

    def set_source(self, source):
        """source 可以是图片路径 / QPixmap / None（None 只留淡色圆底）。"""
        pm = QPixmap()
        if isinstance(source, QPixmap):
            pm = source
        elif source:
            pm = QPixmap(str(source))
        self._pm = pm
        self.update()

    def has_image(self) -> bool:
        return not self._pm.isNull()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0.6, 0.6, self._size - 1.2, self._size - 1.2)
        grad = QLinearGradient(0, 0, 0, self._size)
        grad.setColorAt(0, QColor("#F4F8FF"))
        grad.setColorAt(1, QColor("#E5EEFC"))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawEllipse(r)
        clip = QPainterPath()
        clip.addEllipse(r)
        p.save()
        p.setClipPath(clip)
        if not self._pm.isNull():
            side = int(self._size * 1.04)
            pm = self._pm.scaled(side, side, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
            p.drawPixmap(int((self._size - pm.width()) / 2),
                         int((self._size - pm.height()) / 2), pm)
        p.restore()
        p.setPen(QPen(QColor("#DCE5F5"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(r)
        if self._badge:
            p.setPen(QPen(QColor("#FFFFFF"), 1.6))
            p.setBrush(QColor(GREEN))
            p.drawEllipse(QRectF(self._size - 9.5, self._size - 9.5, 8, 8))
        p.end()


def make_avatar(source, label: str, size: int = 36, badge: bool = False):
    """优先用宠物贴图，找不到资源时回落到干净的昵称首字圆牌。"""
    av = PetAvatar(source, size, badge)
    if av.has_image():
        return av
    return Avatar(label, size)


class Avatar(QWidget):
    """回落头像：昵称首字 + 稳定散列色（不再使用 emoji）。"""

    def __init__(self, label: str, size: int = 36, parent=None):
        super().__init__(parent)
        self._label = _initial(label)
        self._size = size
        self._color = QColor(avatar_color(label))
        self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self._color)
        p.drawEllipse(0, 0, self._size, self._size)
        p.setPen(QColor("#FFFFFF"))
        f = QFont("Microsoft YaHei UI", max(9, self._size // 3))
        f.setBold(True)
        p.setFont(f)
        p.drawText(0, 0, self._size, self._size, Qt.AlignCenter, self._label)
        p.end()


class _BubbleBody(QWidget):
    """圆角气泡本体（带小尖角），内部放文本或文件卡片。"""

    def __init__(self, mine: bool, kind: str = "text"):
        super().__init__()
        self.mine = mine
        self.kind = kind
        self.setObjectName("bubbleBody")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            "#bubbleBody { background: transparent; }"
            "QLabel { background: transparent; color: #263248; }"
            "QLabel#sub { color: #8A94A6; font-size: 10px; }"
            "QPushButton { padding: 4px 10px; border-radius: 7px; font-size: 11px; }")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(13, 9, 13, 9)
        self.lay.setSpacing(5)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        color = QColor("#D9EAFF" if self.mine else "#FFFFFF") if self.kind != "system" \
            else QColor("#EDF1F7")
        border = QColor("#C9DDFD" if self.mine else "#E5EAF2")
        p.setPen(QPen(border, 1))
        p.setBrush(color)
        p.drawRoundedRect(r, 11, 11)
        # 小尖角
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        from PySide6.QtCore import QPointF
        tri = QPainterPath()
        if self.mine:
            tri.moveTo(QPointF(r.right() - 1, 9))
            tri.lineTo(QPointF(r.right() + 6, 13))
            tri.lineTo(QPointF(r.right() - 1, 19))
        else:
            tri.moveTo(QPointF(r.left() + 1, 9))
            tri.lineTo(QPointF(r.left() - 6, 13))
            tri.lineTo(QPointF(r.left() + 1, 19))
        tri.closeSubpath()
        p.drawPath(tri)
        p.end()


class ChatBubble(QWidget):
    """一条消息：头像 + 昵称/时间 + 气泡；文件消息显示可点开的卡片。"""

    def __init__(self, item: dict, on_open=None, avatar_source=None, parent=None):
        super().__init__(parent)
        self.item = dict(item)
        self.mine = bool(item.get("mine"))
        self.kind = item.get("kind", "text")
        self.on_open = on_open
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(14, 5, 14, 5)
        outer.setSpacing(9)
        av = make_avatar(avatar_source,
                         "我" if self.mine else (item.get("nick") or "邻"), 36)
        if self.mine:
            outer.addStretch(1)
        else:
            outer.addWidget(av, 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(4)
        meta = QLabel(f"{'我' if self.mine else (item.get('nick') or '邻居')}"
                      f"   {_short_time(item.get('ts', 0))}")
        meta.setObjectName("sub")
        meta.setAlignment(Qt.AlignRight if self.mine else Qt.AlignLeft)
        meta.setStyleSheet("color:#98A2B3; font-size:10px; background:transparent;")
        col.addWidget(meta)

        body = _BubbleBody(self.mine, self.kind)
        self.body = body
        if self.kind == "file":
            self._build_file_card(body, item)
        else:
            lab = QLabel(str(item.get("text", "")))
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lab.setMaximumWidth(360)
            lab.setStyleSheet("font-size:12px; line-height:150%; background:transparent;")
            body.lay.addWidget(lab)
        body.setMaximumWidth(410)
        col.addWidget(body, 0, Qt.AlignRight if self.mine else Qt.AlignLeft)
        outer.addLayout(col)
        if self.mine:
            outer.addWidget(av, 0, Qt.AlignTop)
        else:
            outer.addStretch(1)

    def _build_file_card(self, body, item):
        name = str(item.get("text", "")).replace("[文件] ", "")
        path = item.get("path", "")
        size = int(item.get("size", 0) or 0)
        row = QHBoxLayout()
        icon = QLabel("文件")
        icon.setAlignment(Qt.AlignCenter)
        icon.setFixedSize(36, 36)
        icon.setStyleSheet(
            "background:#EAF1FF; color:#3B66DE; border-radius:9px;"
            "font-size:10px; font-weight:bold;")
        row.addWidget(icon, 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        t = QLabel(name)
        t.setStyleSheet("font-weight:bold; font-size:12px; background:transparent;")
        t.setMaximumWidth(250)
        t.setWordWrap(True)
        col.addWidget(t)
        sub = QLabel(f"{size / 1024:.1f} KB · {'已发送' if self.mine else '已接收'}"
                     if size else ("文件" if not self.mine else "已发送"))
        sub.setStyleSheet("color:#8A94A6; font-size:10px; background:transparent;")
        col.addWidget(sub)
        row.addLayout(col, 1)
        body.lay.addLayout(row)
        if path:
            b = QPushButton("打开文件" if self.mine else "打开所在文件夹")
            b.setObjectName("soft")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False: self.on_open and self.on_open(path))
            body.lay.addWidget(b, 0, Qt.AlignLeft)


class ConvRow(QWidget):
    """会话列表里的一行：头像 + 昵称 + 最后一条消息 + 未读徽标。"""

    def __init__(self, title: str, preview: str = "", unread: int = 0,
                 key: str = "", time_text: str = "", avatar_source=None):
        super().__init__()
        self.key = key
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 7, 9, 7)
        lay.setSpacing(9)
        lay.addWidget(make_avatar(avatar_source, title, 34, badge=bool(key)),
                      0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(2)
        top = QHBoxLayout()
        t = QLabel(title)
        t.setObjectName("convTitle")
        t.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        t.setStyleSheet("font-weight:bold; font-size:12px; background:transparent;")
        top.addWidget(t, 1)
        if time_text:
            tm = QLabel(time_text)
            tm.setStyleSheet("color:#A6AFBE; font-size:10px; background:transparent;")
            top.addWidget(tm, 0, Qt.AlignRight)
        col.addLayout(top)
        pv = QLabel()
        pv.setObjectName("preview")
        pv.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        pv.setStyleSheet("color:#8A94A6; font-size:10px; background:transparent;")
        pv.setMaximumWidth(112)
        pv.setWordWrap(False)
        self._preview_width = 112
        pv.setText(QFontMetrics(pv.font()).elidedText(
            str(preview or "暂无消息"), Qt.ElideRight, self._preview_width))
        col.addWidget(pv)
        lay.addLayout(col, 1)
        self.badge = QLabel(str(unread) if unread < 100 else "99+")
        self.badge.setFixedHeight(18)
        self.badge.setMinimumWidth(18)
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setStyleSheet(
            "background:#FA5151; color:white; border-radius:9px;"
            "font-size:10px; font-weight:bold; padding:1px 5px;")
        self.badge.setVisible(unread > 0)
        lay.addWidget(self.badge, 0, Qt.AlignRight | Qt.AlignVCenter)

    def set_unread(self, n: int):
        self.badge.setText(str(n) if n < 100 else "99+")
        self.badge.setVisible(n > 0)

    def set_preview(self, text: str):
        lab = self.findChild(QLabel, "preview")
        if lab:
            lab.setText(QFontMetrics(lab.font()).elidedText(
                str(text or "暂无消息"), Qt.ElideRight, self._preview_width))


def _short_time(ts) -> str:
    import time
    try:
        return time.strftime("%H:%M", time.localtime(int(ts)))
    except Exception:
        return ""
