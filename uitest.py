# -*- coding: utf-8 -*-
"""
草地牛 · UI 粘合层端到端自测（离屏，不弹窗、不生成 exe）

两个 NetManager 跑在同一个 Qt 事件循环里，真实走 UDP 发现 / TLS 组网 /
Handoff 帧 / PK 帧 / 聊天 / 文件，验证 NetManager 的帧语义与状态机联动。
运行： python uitest.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QPoint
from PySide6.QtWidgets import QApplication, QWidget

import net_ui
import social

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


class FakeCfg(dict):
    def save(self):
        pass


class FakePet(QWidget):
    """只提供 NetManager 用到的最小宿主接口。"""

    def __init__(self, tag):
        super().__init__()
        self.tag = tag
        self.size_px = 196
        self.tray = None
        self.said = []
        self.move(200, 200)
        self.show()          # 与真实宠物一致：默认可见，串门后才 hide

    def say(self, text):
        self.said.append(text)

    def update_level_badge(self):
        pass

    def show_settings(self):
        pass


def spin(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def main():
    app = QApplication([])
    root = os.path.join(tempfile.gettempdir(), "grasscow_uitest")
    if os.path.exists(root):
        shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)

    base = {
        "pet_name": "草地牛", "net_enabled": True, "net_auto_start": True,
        "room_code": "UITEST", "nick": "", "net_port": 47001, "udp_port": 47000,
        "allow_pairing": True, "auto_accept_files": True, "accept_visit": True,
        "auto_visit": False, "visit_interval": 20, "show_guest": True,
        "show_level_badge": True, "badge_opacity": 88,
    }
    cfgA = FakeCfg(base)
    cfgB = FakeCfg(base)
    cfgA.update({"nick": "牛A", "net_port": 47201, "udp_port": 47020,
                 "extra_udp_ports": [47021]})
    cfgB.update({"nick": "牛B", "net_port": 47202, "udp_port": 47021,
                 "extra_udp_ports": [47020]})

    pa, pb = FakePet("A"), FakePet("B")
    logs = []
    a = net_ui.NetManager(pa, cfgA, log=lambda s: logs.append(("A", s)),
                          base_dir=os.path.join(root, "a"))
    b = net_ui.NetManager(pb, cfgB, log=lambda s: logs.append(("B", s)),
                          base_dir=os.path.join(root, "b"))

    def ensure_link():
        """同机多实例各占一个 UDP 端口，回环 beacon 有方向性（设备号决定发起方），
        约一半概率由收不到 beacon 的一方发起。真实局域网所有节点共用 47000 广播端口，
        不受影响，该路径已由 nettest.py 的 74 项自测覆盖。这里用手动直连兜底，
        保证 UI 帧语义测试稳定。"""
        spin(app, 3)
        if not (a.node.links or b.node.links):
            a.node.connect_manual("127.0.0.1", b.node.tcp_port)
            spin(app, 2)

    print("=== UI 粘合层：双实例真实组网 ===")
    check("A 启动", a.start_node())
    check("B 启动", b.start_node())
    ensure_link()
    check("A 看到 1 位邻居", len(a.node.links) == 1, f"links={len(a.node.links)}")
    check("B 看到 1 位邻居", len(b.node.links) == 1)
    check("链路建立后双方熟悉度 +4",
          a.state.fam(b.node.dev) >= 4 and b.state.fam(a.node.dev) >= 4)

    print("\n=== 群聊 / 私聊 / 文件 ===")
    a.node.send_chat("大厅见")
    a.node.send_chat("悄悄话", to=b.node.dev)
    spin(app, 1)
    check("B 大厅收到消息", any(m["text"] == "大厅见" for m in b.chats.get("", [])))
    check("B 私聊收到消息", any(m["text"] == "悄悄话"
                                for m in b.chats.get(a.node.dev, [])))
    check("私聊没有混进大厅", not any(m["text"] == "悄悄话" for m in b.chats.get("", [])))

    src = os.path.join(root, "ui_file.txt")
    with open(src, "w", encoding="utf-8") as f:
        f.write("grass cow ui test\n" * 50)
    a.node.send_file(src, to=b.node.dev)
    spin(app, 2)
    check("自动接收策略下文件落地",
          os.path.exists(os.path.join(b.node.recv_dir, "ui_file.txt")))
    check("收文件给经验 / 计数", b.state.counters.get("file_recv", 0) >= 1)

    print("\n=== 串门：三段握手 + 托管 + 叫回 ===")
    # 熟悉度不够会被 VisitPolicy 拦在门外，先喂熟
    a.state.add_familiarity(b.node.dev, 30)
    b.state.add_familiarity(a.node.dev, 30)
    # v2.3：两端用不同样式，验证托管端画的是客人自己的样子
    pa.skin = "panda"
    pb.skin = "cow"
    b.node.send_presence()
    spin(app, 0.5)
    ok = a.manual_visit(b.node.dev)
    check("发起串门成功", ok is not False)
    spin(app, 2)
    check("原主人进入 Visiting（本地牛隐藏）",
          a.ctrl.phase == social.HandoffPhase.VISITING and not pa.isVisible(),
          f"phase={a.ctrl.phase.value}")
    check("托管端进入 Hosting（显示访客）",
          b.ctrl.phase == social.HandoffPhase.HOSTING,
          f"phase={b.ctrl.phase.value}")
    check("访客窗口已出现", b.guest is not None and b.guest.isVisible())
    check("访客快照带等级与称号",
          b.guest is not None and b.guest.tag.text().startswith("草地牛 · Lv"))
    check("访客按对方自身样式显示（非本机样式）",
          b.guest is not None and b.guest.skin == "panda" and
          "熊猫团子" in b.guest.tag.text(),
          f"skin={getattr(b.guest, 'skin', None)}")
    pa.skin = "dino"
    a.node.send_presence()
    spin(app, 0.5)
    check("串门途中换装实时同步给托管端",
          b.guest is not None and b.guest.skin == "dino" and
          "小恐龙" in b.guest.tag.text(),
          f"skin={getattr(b.guest, 'skin', None)}")

    a.call_back()
    spin(app, 2)
    check("叫回后双方都回 Idle",
          a.ctrl.phase == social.HandoffPhase.IDLE and
          b.ctrl.phase == social.HandoffPhase.IDLE,
          f"A={a.ctrl.phase.value}, B={b.ctrl.phase.value}")
    check("原主人的牛回来了", pa.isVisible())
    check("访客窗口已收起", b.guest is None or not b.guest.isVisible())
    check("串门回家给经验", a.state.counters.get("visit", 0) >= 1)

    print("\n=== 邀请串门（反向 offer） ===")
    # 回家后状态机有 10 秒防抖冷却（设计行为），自测里直接放行以缩短耗时
    a.ctrl._cooldown_until = 0
    b.ctrl._cooldown_until = 0
    b.invite(a.node.dev)
    spin(app, 2)
    # B 请 A 来自己家：被邀请方 A 反向发起标准 offer，A 的牛出门、B 托管接待
    check("邀请后由被邀请方反向发起，A 的牛去 B 家做客",
          a.ctrl.phase == social.HandoffPhase.VISITING and
          b.ctrl.phase == social.HandoffPhase.HOSTING,
          f"A={a.ctrl.phase.value}, B={b.ctrl.phase.value}")
    b.call_back()
    spin(app, 2)
    check("邀请串门也能正常回家",
          a.ctrl.phase == social.HandoffPhase.IDLE and
          b.ctrl.phase == social.HandoffPhase.IDLE)

    # ------------------------------------------------------------------
    # v2.1：外出静默 / 驱赶 / 召回 / 串门时长可调
    # ------------------------------------------------------------------
    print("\n=== v2.1：外出静默与固定时长 ===")
    a.ctrl._cooldown_until = 0
    b.ctrl._cooldown_until = 0
    a.cfg["visit_minutes"] = 30
    b.cfg["visit_minutes"] = 30
    a.manual_visit(b.node.dev)
    spin(app, 2)
    check("固定 30 分钟档生效", abs(a.ctrl._stay_seconds - 1800) < 1,
          f"stay={a.ctrl._stay_seconds}")
    check("托管端拿到倒计时", b.ctrl._stay_until is not None)
    check("外出状态可识别", a.is_away and not pa.isVisible())

    n0 = len(pa.said)
    a.say("外出期间不该冒出来")
    a.notify("外出通知", "也不该冒出来")
    check("外出期间气泡被抑制", len(pa.said) == n0)
    check("外出动态被记账", len(a._away_notices) >= 2)
    a.on_file_offer(b.node.dev, {"tid": "ui-away-offer", "name": "x.txt",
                                 "size": 10, "from_nick": "牛B", "sha256": "abc"})
    check("外出期间不弹文件确认框", not a.pending_prompts)
    pw_a = a.get_window("pk")
    pw_a.receive_challenge(b.node.dev, {"nick": "牛B", "level": 1,
                                        "attack": 10, "hp": 80})
    check("外出期间不弹 PK 对战窗口", not pw_a.isVisible())

    print("\n=== v2.1：驱赶客人 ===")
    n1 = len(pa.said)
    check("托管端可驱赶", b.evict_guest())
    spin(app, 2)
    check("驱赶后双方回 Idle",
          a.ctrl.phase == social.HandoffPhase.IDLE and
          b.ctrl.phase == social.HandoffPhase.IDLE)
    check("被赶回来有对应台词", any("赶" in s for s in pa.said[n1:]))
    check("回家时汇总外出动态", any("出门期间" in s for s in pa.said[n1:]))
    check("回家后牛重新显示", pa.isVisible())

    print("\n=== v2.1：召回我的牛 ===")
    a.ctrl._cooldown_until = 0
    b.ctrl._cooldown_until = 0
    a.manual_visit(b.node.dev)
    spin(app, 2)
    check("再次串门成功",
          a.ctrl.phase == social.HandoffPhase.VISITING and
          b.ctrl.phase == social.HandoffPhase.HOSTING)
    check("召回请求可发出", a.recall_pet() and a._recall_at > 0)
    spin(app, 2)
    check("召回后双方回 Idle",
          a.ctrl.phase == social.HandoffPhase.IDLE and
          b.ctrl.phase == social.HandoffPhase.IDLE)
    check("召回标记已清零", a._recall_at == 0)

    print("\n=== v2.1：串门途中调时长 ===")
    a.ctrl._cooldown_until = 0
    b.ctrl._cooldown_until = 0
    a.manual_visit(b.node.dev)
    spin(app, 2)
    deadline = b.ctrl._stay_until
    a.apply_visit_duration(5)
    spin(app, 1)
    check("改档即时同步到托管端",
          b.ctrl._stay_until is not None and b.ctrl._stay_until < deadline,
          f"before={deadline}, after={b.ctrl._stay_until}")
    deadline2 = b.ctrl._stay_until
    b.extend_visit(10)
    spin(app, 1)
    check("延长 10 分钟生效并同步",
          b.ctrl._stay_until > deadline2 and a._stay_deadline > time.time())
    a.apply_visit_duration(social.VisitDuration.UNLIMITED)
    spin(app, 1)
    check("不限时档同步后托管端无倒计时", b.ctrl.stay_unlimited)
    check("不限时状态文案可读", "不限时" in b.visit_status())
    b.evict_guest()
    spin(app, 2)
    check("调整时长后仍能正常结束串门",
          a.ctrl.phase == social.HandoffPhase.IDLE and
          b.ctrl.phase == social.HandoffPhase.IDLE)

    print("\n=== PK 对战 ===")
    exp_a, exp_b = a.state.level * 1000 + a.state.exp, b.state.level * 1000 + b.state.exp
    a.send_pk_challenge(b.node.dev, [0, 1, 2, 0, 1])
    spin(app, 1)
    pk_id = list(a.pk_state)[-1]
    payload = a.pk_state[pk_id]["payload"]
    check("B 收到挑战并打开应战面板", b.windows.get("pk") is not None)
    b.accept_pk(a.node.dev, payload, [1, 2, 0, 1, 2])
    spin(app, 1)
    check("双方都完成战斗结算",
          (a.state.counters.get("pk_win", 0) + a.state.counters.get("pk_lose", 0)) >= 1 and
          (b.state.counters.get("pk_win", 0) + b.state.counters.get("pk_lose", 0)) >= 1)
    check("PK 给经验",
          (a.state.level * 1000 + a.state.exp) > exp_a and
          (b.state.level * 1000 + b.state.exp) > exp_b)

    print("\n=== 窗口构建 / 等级页 ===")
    for key in ("neighbors", "chat", "level", "pk", "diagnostics"):
        try:
            w = a.get_window(key)
            check(f"{key} 窗口可构建并刷新", w is not None and (w.refresh() or True))
        except Exception as e:
            check(f"{key} 窗口可构建并刷新", False, str(e))

    a.stop_node()
    b.stop_node()
    spin(app, 0.5)
    print(f"\n{'=' * 60}")
    print(f"结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
    if FAIL:
        for f in FAIL:
            print("  FAILED:", f)
        return 1
    print("全部通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
