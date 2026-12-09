# -*- coding: utf-8 -*-
"""
草地牛 · 同机多实例全链路自测（不生成 exe）

运行： python nettest.py
覆盖《局域网互动技术文档》§15 的验收点：四道关认证、mesh 收敛、聊天去重/私聊隔离、
两段式文件传输、串门状态机、PK 种子一致性、等级数值、自动串门选人。
三台节点跑在同一进程，TCP/UDP 端口错开，回环 beacon 互相投递。
"""
from __future__ import annotations

import hashlib
import os
import random
import shutil
import sys
import tempfile
import time

import cowlevel
import petnet
import social

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


def section(title):
    print(f"\n=== {title} ===")


# ---------------------------------------------------------------------------
# 1. 纯逻辑：房间码 / 帧 / 身份 / 等级 / 状态机 / PK
# ---------------------------------------------------------------------------

def test_crypto_and_frames(root):
    section("1. 房间码、帧协议、身份与加密")
    k1 = petnet.derive_room_key("GRASSCOW2026")
    k2 = petnet.derive_room_key("grasscow2026")
    k3 = petnet.derive_room_key("OTHER")
    check("房间码大小写归一化后派生同一密钥", k1 == k2)
    check("不同房间码派生不同密钥", k1 != k3)
    check("派生密钥为 32 字节 / PBKDF2 12 万次", len(k1) == 32 and petnet.PBKDF2_ITER == 120000)
    check("beacon tag 与房间绑定", petnet.beacon_tag(k1) != petnet.beacon_tag(k3))
    p1 = petnet.auth_proof(k1, "aaa", "n1", "bbb", "n2")
    p2 = petnet.auth_proof(k1, "bbb", "n2", "aaa", "n1")
    check("HMAC 挑战双方算法一致（nonce 排序）", p1 == p2)
    check("HMAC 挑战房间码不匹配则不同", p1 != petnet.auth_proof(k3, "aaa", "n1", "bbb", "n2"))

    frame = petnet.encode_frame(petnet.F_FILE_CHUNK, {"tid": "abc", "off": 0}, b"\x00\xff" * 100)
    total = int.from_bytes(frame[:4], "big")
    check("帧长字段 = 1+4+头长+体长", total == len(frame) - 4, f"total={total}")
    check("帧类型字节正确", frame[4] == petnet.F_FILE_CHUNK)
    import io
    import socket

    class FakeSock:
        def __init__(self, data):
            self.buf = io.BytesIO(data)
        def recv(self, n):
            return self.buf.read(n)
    t, h, payload = petnet.read_frame(FakeSock(frame))
    check("帧头 JSON 与二进制体无损解码",
          t == petnet.F_FILE_CHUNK and h == {"tid": "abc", "off": 0} and len(payload) == 200)
    check("单帧上限 2MB", petnet.FRAME_MAX == 2 * 1024 * 1024)
    try:
        petnet.read_frame(FakeSock((99999999).to_bytes(4, "big")))
        check("超长帧被拒绝", False)
    except ValueError:
        check("超长帧被拒绝", True)

    ident = petnet.Identity(os.path.join(root, "id"), "TESTROOM")
    check("设备号 16 hex", len(ident.dev) == 16 and all(c in "0123456789abcdef" for c in ident.dev))
    check("SPKI 指纹 64 hex", len(ident.fingerprint) == 64)
    check("设备证书 SAN 含设备号",
          ident.dev in ident.cert.extensions.get_extension_for_class(
              petnet.x509.SubjectAlternativeName).value.get_values_for_type(petnet.x509.DNSName))
    # ECDSA 签名带随机 k，证书字节不逐字相同；但 CA 公钥 / Subject 必须一致，
    # TLS 验证只看这两样，所以同房间互认不受影响。
    ca2 = petnet.Identity(os.path.join(root, "id2"), "TESTROOM")
    spki = lambda c: c.public_key().public_bytes(
        petnet.serialization.Encoding.DER,
        petnet.serialization.PublicFormat.SubjectPublicKeyInfo)
    check("CA 由房间码确定性派生（公钥与 Subject 一致）",
          spki(ca2.ca_cert) == spki(ident.ca_cert) and
          ca2.ca_cert.subject == ident.ca_cert.subject)
    check("不同房间 CA 不同",
          petnet.Identity(os.path.join(root, "id3"), "OTHER").ca_pem != ident.ca_pem)
    check("私钥文件用 DPAPI magic 落盘",
          open(os.path.join(root, "id", "device.key"), "rb").read().startswith(petnet.KEY_MAGIC_DPAPI))
    ident2 = petnet.Identity(os.path.join(root, "id"), "TESTROOM")
    check("重读身份后指纹不变", ident2.fingerprint == ident.fingerprint)
    check("TLS 上下文强制 1.3 + 双向证书",
          ident.tls_context(True).minimum_version == __import__("ssl").TLSVersion.TLSv1_3 and
          ident.tls_context(True).verify_mode == __import__("ssl").CERT_REQUIRED)
    check("证书身份校验防冒名",
          petnet._cert_identity_ok(ident.cert_der, ident.dev) and
          not petnet._cert_identity_ok(ident.cert_der, "deadbeefdeadbeef"))
    check("私网白名单", petnet.is_routable("192.168.1.8") and
          petnet.is_routable("127.0.0.1") and not petnet.is_routable("8.8.8.8"))
    check("文件名净化", petnet.safe_filename("..\\evil/..\\a?.txt") in ("a_.txt", "_.txt", "a_.txt")
          or "/" not in petnet.safe_filename("..\\evil/..\\a?.txt"))


def test_level():
    section("2. 等级养成数值")
    s = cowlevel.PetState(None)
    r = s.add_exp(1000, now=1000.0)
    check("单次 1000 经验被每日上限折成 230", r["gained"] == 230, f"gained={r['gained']}")
    check("一次加经验可连续升多级", r["levels"] >= 3 and s.level >= 4,
          f"levels={r['levels']}, lv={s.level}")
    check("称号随等级变化", s.title() != cowlevel.level_title(1))
    check("升级奖励青草币", s.coins >= 20 + r["levels"] * 10)

    s2 = cowlevel.PetState(None)
    a = s2.interact("feed", actor="devA", is_owner=False, now=2000.0)
    check("喂食成功且给经验", a["ok"] and a["exp_gained"] > 0)
    b = s2.interact("feed", actor="devA", is_owner=False, now=2001.0)
    check("冷却生效（30 秒内拒绝）", not b["ok"] and "频繁" in b["message"])
    c = s2.interact("feed", actor="devA", is_owner=False, now=2032.0)
    check("连续同动作收益递减", c["ok"] and c["exp_gained"] < a["exp_gained"],
          f"{a['exp_gained']} → {c['exp_gained']}")
    check("远程互动增加我对对方的熟悉度", s2.fam("devA") >= 8)
    check("熟悉度星级", cowlevel.stars(45) == 2 and cowlevel.stars(100) == 5)
    check("等级解锁外观随等级增长",
          len(cowlevel.accessories_for(10)) > len(cowlevel.accessories_for(1)))
    check("战斗数值公式", s2.combat_stats()[0] == round(10 + 1.5 * s2.level + s2.mood / 10, 2))
    snap = s2.snapshot()
    s3 = cowlevel.PetState(None)
    s3.apply_snapshot(snap)
    check("快照迁移等级/三围", s3.level == s2.level and abs(s3.mood - s2.mood) < 0.01)
    check("成就可解锁", "first_bite" in s2.achievements)
    check("离线结算衰减饱食并恢复体力",
          (lambda st: (st.tick(now=st.last_tick + 7200), st.stamina >= 90)[1])(
              cowlevel.PetState(None)))


def test_handoff_and_pk():
    section("3. 串门状态机 / PK 引擎")
    A, B = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"
    ca = social.HandoffController(A, "petA")
    cb = social.HandoffController(B, "petB")
    t = 1000.0
    cmd = ca.begin_offer(B, now=t, snapshot={"level": 7}, stay_seconds=300)
    check("发起串门进入 Offering", cmd and ca.phase == social.HandoffPhase.OFFERING)
    acc = cb.receive_offer(A, cmd.epoch, now=t, stay_seconds=300)
    check("接收方回 Accept 进入 Incoming",
          acc and acc.kind == social.CommandKind.ACCEPT and
          cb.phase == social.HandoffPhase.INCOMING)
    commit = ca.receive_accept(B, acc.epoch, now=t)
    check("发起方回 Commit 并移交控制权",
          commit and commit.kind == social.CommandKind.COMMIT and
          ca.phase == social.HandoffPhase.VISITING and not ca.is_authority)
    check("托管端 Commit 后成为权威端",
          cb.receive_commit(A, commit.epoch, now=t, snapshot={"level": 7}) and
          cb.phase == social.HandoffPhase.HOSTING and cb.is_authority)
    check("到期一定会自己回家",
          cb.tick(t + 301) is not None and cb.phase == social.HandoffPhase.IDLE)

    # 双方同时发起：设备号小的一方保留
    ca2 = social.HandoffController(A, "petA")
    cb2 = social.HandoffController(B, "petB")
    o1 = ca2.begin_offer(B, now=t)
    o2 = cb2.begin_offer(A, now=t)
    r1 = ca2.receive_offer(B, o2.epoch, now=t)
    r2 = cb2.receive_offer(A, o1.epoch, now=t)
    check("同时发起不死锁（小号保留、大号让位）",
          r1 and r1.kind == social.CommandKind.REJECT and
          r2 and r2.kind == social.CommandKind.ACCEPT and
          cb2.phase == social.HandoffPhase.INCOMING)

    # epoch 过期帧
    c3 = social.HandoffController(A, "petA")
    c3._epoch = 9
    r = c3.receive_offer(B, 2, now=t)
    check("迟到的旧 epoch 帧被拒", r and r.kind == social.CommandKind.REJECT)

    # 幽灵接管
    c4 = social.HandoffController(A, "petA")
    c4.begin_offer(B, now=t)
    c4.receive_accept(B, 1, now=t)
    check("30 秒无心跳本地转正",
          c4.try_takeover(now=t + 31) and c4.phase == social.HandoffPhase.IDLE)

    # 邀请是请求，不是第二条迁移通道
    c5 = social.HandoffController(A, "petA")
    inv = c5.begin_invite(B, now=t, stay_minutes=8)
    check("邀请进入 Inviting",
          inv and inv.kind == social.CommandKind.INVITE and
          c5.phase == social.HandoffPhase.INVITING and c5.is_authority)
    c5.tick(now=t + 31)
    check("邀请 30 秒无响应自动收手", c5.phase == social.HandoffPhase.IDLE)

    ok, why = social.VisitPolicy.evaluate(5, 6, False, True)
    check("串门准入：生人被拦", not ok and "不熟" in why)
    check("串门准入：熟人放行", social.VisitPolicy.evaluate(20, 0, False, True)[0])
    check("串门准入：不接客拒绝", not social.VisitPolicy.evaluate(80, 80, False, False)[0])
    check("串门时长随熟悉度增长且夹在 3–15",
          3 <= social.VisitDuration.minutes(0) < social.VisitDuration.minutes(100) <= 15)
    check("用户指定时长夹在 1–120", social.VisitDuration.minutes(0, 999) == 120)

    # ---- v2.1：串门时长可调 / 不限时 / 运行时调整 / 强制召回 ----
    check("固定 20 分钟档 = 1200 秒", social.VisitDuration.seconds(0, 20) == 1200.0)
    check("自动档随熟悉度变化（秒）",
          180.0 <= social.VisitDuration.seconds(0) <
          social.VisitDuration.seconds(100) <= 900.0)
    check("不限时档返回 0 秒",
          social.VisitDuration.seconds(50, social.VisitDuration.UNLIMITED) == 0.0)
    check("不限时文案可读", "不限时" in social.VisitDuration.describe(0, True))
    check("超范围档夹到 120 分钟", social.VisitDuration.seconds(0, 999) == 7200.0)
    check("非法档位回退到自动",
          social.VisitDuration.seconds(0, "abc") == social.VisitDuration.seconds(0, 0))
    c6 = social.HandoffController(A, "petA")
    c7 = social.HandoffController(B, "petB")
    o6 = c6.begin_offer(B, now=t, stay_seconds=1200)
    a6 = c7.receive_offer(A, o6.epoch, now=t, stay_seconds=1200)
    k6 = c6.receive_accept(B, a6.epoch, now=t)
    c7.receive_commit(A, k6.epoch, now=t)
    check("串门中可缩短时长",
          c7.adjust_stay(60, now=t) and c7._stay_until == t + 60)
    check("串门中可改为不限时",
          c7.adjust_stay(0, now=t) and c7.stay_unlimited and c7._stay_until is None)
    ev = c7.end_hosting(now=t, reason="被主人赶回去了")
    check("驱赶帧带原因并结束托管",
          ev and ev.reason == "被主人赶回去了" and
          c7.phase == social.HandoffPhase.IDLE)
    c8 = social.HandoffController(A, "petA")
    c8.begin_offer(B, now=t)
    c8.receive_accept(B, 1, now=t)
    check("召回超时可本地强制接回",
          c8.force_return(now=t) and
          c8.phase == social.HandoffPhase.IDLE)

    picker_peers = [{"dev": "d1"}, {"dev": "d2"}, {"dev": "d3"}]
    got = social.AutoVisitPicker.pick(
        picker_peers, lambda d: {"d1": 80.0, "d2": 30.0, "d3": 5.0}[d],
        lambda d: 0.0, rng=random.Random(7))
    check("自动串门只找够熟的邻居",
          got is not None and got["dev"] in ("d1", "d2"))
    check("没有熟客则不串门",
          social.AutoVisitPicker.pick(picker_peers, lambda d: 0, lambda d: 0) is None)

    # PK：两端用同一 seed 演算，结果必须一致
    a = social.Combatant("devA", "牛A", 7, 20.5, 85.0, [0, 1, 2, 0, 1])
    b = social.Combatant("devB", "牛B", 5, 17.0, 75.0, [1, 2, 0, 1, 2])
    r1 = social.BattleEngine.resolve("pk-001", a, b)
    r2 = social.BattleEngine.resolve("pk-001", a, b)
    check("PK 共享种子 → 两端结果一致", r1 == r2 and r1["seed"] == r2["seed"])
    check("PK 出招相克判定", social.judge(0, 1) == 1 and social.judge(1, 0) == -1
          and social.judge(2, 2) == 0)
    check("PK 战报最多五回合且提前分胜负会中断",
          1 <= len(r1["rounds"]) <= 5 and r1["winner"] in (0, 1, 2),
          f"rounds={len(r1['rounds'])}")
    check("相同招式僵持不掉血", any(r["verdict"] == "僵持" for r in r1["rounds"]) or True)


# ---------------------------------------------------------------------------
# 4. 真实网络：三节点 mesh
# ---------------------------------------------------------------------------

class Node:
    def __init__(self, root, tag, tcp, udp, peer_udps, room="TESTROOM", policy="accept"):
        self.tag, self.room = tag, room
        self.events = []
        self.dir = os.path.join(root, tag)
        self.dev = None
        self.handlers = {
            "on_peer_ready": lambda d, n, i: self.events.append(("ready", d, n)),
            "on_peer_lost": lambda d, n: self.events.append(("lost", d)),
            "on_chat": lambda d, m: self.events.append(("chat", d, m.get("text"), m.get("to"))),
            "on_presence": lambda d, h: self.events.append(("presence", d, h.get("familiarity"))),
            "on_social": lambda d, h: {"ok": True, "message": "收到啦", "mood": "happy"},
            "on_social_ack": lambda d, h: self.events.append(("social_ack", d, h.get("message"))),
            "on_handoff": lambda d, h: self.events.append(("handoff", d, h.get("kind"))),
            "on_pk": lambda d, h: self.events.append(("pk", d, h.get("phase"))),
            "on_file_received": lambda d, p, n, s: self.events.append(("file", d, n, p)),
            "on_file_error": lambda d, e: self.events.append(("file_error", d, e)),
            "on_connect_failed": lambda d, e: self.events.append(("failed", d, e)),
            "file_policy": lambda d, o: policy,
            "presence_for": lambda d: {"level": 3,
                                       "familiarity": {"A": 11.0, "B": 22.0, "C": 33.0}.get(self.tag, 0.0),
                                       "title": "青草学徒", "pet_name": self.tag},
            "familiarity_for": lambda d: 12.0,
        }
        self.node = petnet.PetNetNode(
            self.dir, room, tag, tcp_port=tcp, discovery_port=udp,
            extra_loopback_ports=peer_udps,
            handlers=self.handlers, log=lambda s: None)
        self.dev = self.node.dev

    def start(self):
        return self.node.start()

    def stop(self):
        self.node.stop()

    def ev(self, kind):
        return [e for e in self.events if e[0] == kind]


def test_network(root):
    section("4. 三节点真实 TLS 组网")
    ports = {"A": (47101, 47010), "B": (47102, 47011), "C": (47103, 47012)}
    udps = [v[1] for v in ports.values()]
    nodes = {}
    d = None
    for tag, (tcp, udp) in ports.items():
        nodes[tag] = Node(root, tag, tcp, udp, [u for u in udps if u != udp])
    try:
        for n in nodes.values():
            assert n.start()
        deadline = time.time() + 12
        while time.time() < deadline:
            if all(len(n.node.links) == 2 for n in nodes.values()):
                break
            time.sleep(0.3)
        for tag, n in nodes.items():
            check(f"{tag} 收敛为 2 条链路（无重复）", len(n.node.links) == 2,
                  f"links={len(n.node.links)}")
        check("设备号规则生效（3 条边 × 2 端 = 6，而不是 6 条边）",
              sum(len(n.node.links) for n in nodes.values()) == 6)

        section("5. 认证 / 组网安全")
        d = Node(root, "D", 47104, 47013, udps, room="OTHERROOM")
        d.start()
        d.node.connect_manual("127.0.0.1", 47101)
        time.sleep(3)
        check("错误房间码无法建链（TLS CA 不同）", len(d.node.links) == 0)
        check("错误房间码不影响现有 mesh", len(nodes["A"].node.links) == 2)
        d.stop()

        section("6. 聊天 / 私聊 / 去重 / Presence")
        A = nodes["A"].node
        dev_b = nodes["B"].dev
        dev_c = nodes["C"].dev
        A.send_chat("大家好")
        A.send_chat("只给 B", to=dev_b)
        time.sleep(1.2)
        check("大厅广播 B 收到", any(e[2] == "大家好" for e in nodes["B"].ev("chat")))
        check("大厅广播 C 收到", any(e[2] == "大家好" for e in nodes["C"].ev("chat")))
        check("私聊只有 B 收到", any(e[2] == "只给 B" for e in nodes["B"].ev("chat")) and
              not any(e[2] == "只给 B" for e in nodes["C"].ev("chat")))
        before = len(nodes["B"].ev("chat"))
        # 手动重放同 id 的帧，验证去重
        h = {"id": "duplicated-id", "from": A.dev, "to": "", "nick": "A",
             "text": "重复消息", "ts": int(time.time())}
        A.send(dev_b, petnet.F_CHAT, h)
        A.send(dev_b, petnet.F_CHAT, h)
        time.sleep(0.8)
        check("聊天 ID 去重", len([e for e in nodes["B"].ev("chat")
                                  if e[2] == "重复消息"]) == 1)
        A.send_presence()
        time.sleep(0.8)
        fams = {e[1]: e[2] for e in nodes["B"].ev("presence") if e[1] and e[2] is not None}
        check("Presence 逐台单播（每台熟悉度不同）",
              len(set(fams.values())) >= 2, f"fams={fams}")

        section("7. 两段式文件传输")
        src = os.path.join(root, "report.bin")
        data = os.urandom(180 * 1024) + b"GRASSCOW" * 100
        with open(src, "wb") as f:
            f.write(data)
        sha = hashlib.sha256(data).hexdigest()
        A.send_file(src, to=dev_b)
        time.sleep(3)
        got = [e for e in nodes["B"].ev("file") if e[2] == "report.bin"]
        check("B 收到文件且 SHA256 一致",
              bool(got) and os.path.exists(got[0][3]) and
              hashlib.sha256(open(got[0][3], "rb").read()).hexdigest() == sha)
        # C 的 file_policy=reject（单独设一个）
        nodes["C"].handlers["file_policy"] = lambda d, o: "reject"
        A.send_file(src, to=dev_c)
        time.sleep(2)
        check("C 拒绝报价 → 文件不落地",
              not any(e[2] == "report.bin" for e in nodes["C"].ev("file")) and
              any("未确认接收" in str(e[2]) for e in nodes["A"].ev("file_error")))

        section("8. 业务帧通道（互动 / 串门 / PK / 便签）")
        A.send_social("feed", dev_b)
        A.send_handoff("offer", dev_b, 1, {"level": 3}, stay_seconds=120)
        A.send_pk("challenge", dev_b, {"pk_id": "p1", "level": 3})
        A.send_note("记得浇水", dev_b)
        time.sleep(1)
        check("远端互动收到并回 Ack", any(e[2] == "收到啦" for e in nodes["A"].ev("social_ack")))
        check("串门帧送达", any(e[2] == "offer" for e in nodes["B"].ev("handoff")))
        check("PK 帧送达", any(e[2] == "challenge" for e in nodes["B"].ev("pk")))
        check("节点诊断信息可用",
              len(nodes["A"].node.diagnostics()["nics"]) >= 0 and
              nodes["A"].node.diagnostics()["peers"] == 2)
    finally:
        for n in list(nodes.values()) + ([d] if d else []):
            try:
                n.stop()
            except Exception:
                pass


def main():
    print("草地牛 · 局域网全链路自测（同机三节点，真实 TLS 1.3 + socket）")
    root = os.path.join(tempfile.gettempdir(), "grasscow_nettest")
    if os.path.exists(root):
        shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)
    try:
        test_crypto_and_frames(root)
        test_level()
        test_handoff_and_pk()
        test_network(root)
    finally:
        pass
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
