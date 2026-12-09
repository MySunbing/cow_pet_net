# -*- coding: utf-8 -*-
"""
草地牛 · 串门状态机 / PK 对战 / 自动串门选人（纯逻辑层）

不碰网络、不碰 Qt。UI 每 200ms 调 Tick(now)，把返回的命令转成 Handoff 帧；
收到帧时调 Receive*。这样状态机可单独做确定性测试。

对应技术文档 §12 / §13 / §14。
"""
from __future__ import annotations

import hashlib
import hmac
import random
import time
from dataclasses import dataclass, field
from enum import Enum

# ---------------------------------------------------------------------------
# 串门状态机
# ---------------------------------------------------------------------------

class HandoffPhase(Enum):
    IDLE = "idle"            # 宠物在自己屏幕上，我是权威端
    OFFERING = "offering"    # 我发起串门，等对方接受
    INVITING = "inviting"    # 我邀请对方把宠物送过来，等他动身
    INCOMING = "incoming"    # 别人要送过来，我还没接受
    VISITING = "visiting"    # 我的宠物在别人屏幕上，我不是权威端
    HOSTING = "hosting"      # 我在托管别人的宠物，我是权威端
    RETURNING = "returning"  # 正在回来的路上


class CommandKind(Enum):
    OFFER = "offer"
    ACCEPT = "accept"
    REJECT = "reject"
    COMMIT = "commit"
    RETURN = "return"
    BACK = "back"
    INVITE = "invite"
    TAKEOVER = "takeover"


@dataclass
class HandoffCommand:
    kind: CommandKind
    peer: str
    epoch: int
    pet_id: str = ""
    reason: str = ""
    snapshot: dict = field(default_factory=dict)

    def __str__(self):
        return f"{self.kind.value}→{self.peer[:6]}#{self.epoch} {self.reason}"


# 超时参数（秒）
OFFER_TIMEOUT = 0.8
INVITE_TIMEOUT = 30.0
INCOMING_TIMEOUT = 10.0
HOST_HEARTBEAT_TIMEOUT = 30.0
VISIT_HEARTBEAT_TIMEOUT = 30.0
COOLDOWN_SHORT = 10.0
COOLDOWN_LONG = 20.0


class HandoffController:
    """任意时刻只有一只宠物在跑模拟：显式相位 + 单调 epoch。"""

    def __init__(self, local_dev: str, pet_id: str, log=None):
        self.local_dev = local_dev
        self.pet_id = pet_id
        self._log = log or (lambda s: None)
        self.phase = HandoffPhase.IDLE
        self.peer: str | None = None
        self._epoch = 0
        self._deadline: float | None = None
        self._last_heartbeat = time.time()
        self._cooldown_until = 0.0
        self._stay_until: float | None = None
        self._stay_seconds = 0.0          # 0 = 不限时，靠手动召回 / 驱赶
        self._stay_minutes = 0            # 邀请帧里带的档位（分钟）
        self.guest_snapshot: dict | None = None
        self.on_phase_changed = None     # callable(phase, why)

    @property
    def epoch(self):
        return self._epoch

    @property
    def is_authority(self):
        return self.phase in (HandoffPhase.IDLE, HandoffPhase.HOSTING,
                              HandoffPhase.INVITING, HandoffPhase.RETURNING)

    @property
    def stay_left(self) -> float:
        if self._stay_until is None:
            return 0.0
        return max(0.0, self._stay_until - time.time())

    @property
    def stay_unlimited(self) -> bool:
        """托管中且没有自动回家倒计时（不限时档）。"""
        return (self.phase == HandoffPhase.HOSTING and
                self._stay_until is None)

    def adjust_stay(self, seconds: float, now: float | None = None) -> bool:
        """串门进行中调整时长：托管端重算回家时刻，0 表示改成不限时。"""
        now = now or time.time()
        if self.phase != HandoffPhase.HOSTING:
            return False
        self._stay_seconds = max(0.0, float(seconds))
        self._stay_until = (now + self._stay_seconds
                            if self._stay_seconds > 0 else None)
        self._log(f"串门时长调整为 {int(self._stay_seconds)} 秒"
                  if self._stay_seconds else "串门时长改为不限时")
        return True

    def _set(self, phase: HandoffPhase, why: str):
        if self.phase == phase:
            return
        old = self.phase
        self.phase = phase
        if phase == HandoffPhase.IDLE:
            self.peer = None
            self._stay_until = None
            self._stay_seconds = 0.0
        self._log(f"串门 {old.value} → {phase.value}：{why}")
        if self.on_phase_changed:
            try:
                self.on_phase_changed(phase, why)
            except Exception:
                pass

    # ---------------- 主动发起 ----------------
    def begin_offer(self, peer: str, now: float | None = None,
                    snapshot: dict | None = None, stay_seconds: float = 0) -> HandoffCommand | None:
        now = now or time.time()
        if self.phase != HandoffPhase.IDLE or peer == self.local_dev:
            return None
        if self._cooldown_until > now:
            self._log("串门冷却中")
            return None
        self._epoch += 1
        self.peer = peer
        self._deadline = now + OFFER_TIMEOUT
        self.guest_snapshot = snapshot
        self._stay_seconds = stay_seconds
        self._set(HandoffPhase.OFFERING, "发出邀请")
        return HandoffCommand(CommandKind.OFFER, peer, self._epoch, self.pet_id,
                              snapshot=snapshot or {})

    def begin_invite(self, peer: str, now: float | None = None,
                     stay_minutes: int = 0) -> HandoffCommand | None:
        now = now or time.time()
        if self.phase != HandoffPhase.IDLE or peer == self.local_dev:
            return None
        if self._cooldown_until > now:
            self._log("刚串过门，先等一会儿再邀请")
            return None
        self._epoch += 1
        self.peer = peer
        self._deadline = now + INVITE_TIMEOUT
        self._stay_minutes = stay_minutes
        self._set(HandoffPhase.INVITING, f"邀请 {peer[:6]} 的牛过来")
        return HandoffCommand(CommandKind.INVITE, peer, self._epoch, self.pet_id,
                              reason=str(stay_minutes))

    def cancel_invite(self, now: float | None = None) -> bool:
        now = now or time.time()
        if self.phase != HandoffPhase.INVITING:
            return False
        self._deadline = None
        self._cooldown_until = now + COOLDOWN_SHORT
        self._set(HandoffPhase.IDLE, "算了，不请了")
        return True

    # ---------------- 被动接收 ----------------
    def receive_offer(self, peer: str, epoch: int, now: float | None = None,
                      stay_seconds: float = 0) -> HandoffCommand | None:
        now = now or time.time()
        # 我邀请的那只动身了：不设门槛
        if self.phase == HandoffPhase.INVITING and self.peer == peer:
            self._epoch = max(self._epoch, epoch)
            self._deadline = now + INCOMING_TIMEOUT
            self._stay_seconds = stay_seconds
            self._set(HandoffPhase.INCOMING, "我邀请的牛动身了")
            return HandoffCommand(CommandKind.ACCEPT, peer, self._epoch, self.pet_id)

        # 迟到的旧帧一律丢弃；Offering 时必须特判，否则双方同时发起会死锁
        if epoch < self._epoch and self.phase not in (HandoffPhase.INCOMING,
                                                      HandoffPhase.OFFERING):
            return HandoffCommand(CommandKind.REJECT, peer, epoch, reason="过期请求")

        if self.phase == HandoffPhase.OFFERING:
            if self.local_dev < peer:
                self._log(f"与 {peer[:6]} 同时发起，我优先，拒绝对方")
                return HandoffCommand(CommandKind.REJECT, peer, epoch, reason="同时发起")
            self._log(f"与 {peer[:6]} 同时发起，我让位")
            self._epoch = max(self._epoch, epoch)
            self.peer = peer
            self._set(HandoffPhase.INCOMING, "让对方优先，改为接受")
            return HandoffCommand(CommandKind.ACCEPT, peer, epoch, self.pet_id)

        if self.phase != HandoffPhase.IDLE:
            return HandoffCommand(CommandKind.REJECT, peer, epoch, reason="我这边正忙")

        self._epoch = max(self._epoch + 1, epoch)
        self.peer = peer
        self._deadline = now + INCOMING_TIMEOUT
        self._stay_seconds = stay_seconds
        self._set(HandoffPhase.INCOMING, "收到串门请求")
        return HandoffCommand(CommandKind.ACCEPT, peer, self._epoch, self.pet_id)

    def receive_accept(self, peer: str, epoch: int, now: float | None = None) -> HandoffCommand | None:
        now = now or time.time()
        if self.phase != HandoffPhase.OFFERING or self.peer != peer or epoch < self._epoch:
            return None
        self._epoch = epoch
        self._deadline = None
        self._last_heartbeat = now
        self._set(HandoffPhase.VISITING, "对方接受，牛开始走过去")
        # 三段握手最后一段：发出 Offer 或接受 Offer 之后才移交控制权
        return HandoffCommand(CommandKind.COMMIT, peer, self._epoch, self.pet_id,
                              snapshot=self.guest_snapshot or {})

    def receive_reject(self, peer: str, epoch: int, now: float | None = None) -> bool:
        now = now or time.time()
        if self.phase == HandoffPhase.INVITING and self.peer == peer:
            self._deadline = None
            self._cooldown_until = now + COOLDOWN_LONG
            self._set(HandoffPhase.IDLE, "对方婉拒了邀请")
            return True
        if self.phase != HandoffPhase.OFFERING or self.peer != peer:
            return False
        self._deadline = None
        self._cooldown_until = now + COOLDOWN_LONG
        self._set(HandoffPhase.IDLE, "对方拒绝了，牛掉头走回来")
        return True

    def receive_commit(self, peer: str, epoch: int, now: float | None = None,
                       snapshot: dict | None = None) -> bool:
        now = now or time.time()
        if self.phase != HandoffPhase.INCOMING or self.peer != peer or epoch < self._epoch:
            return False
        self._epoch = epoch
        self._deadline = None
        self._last_heartbeat = now
        self.guest_snapshot = snapshot or self.guest_snapshot
        stay = getattr(self, "_stay_seconds", 0) or 0
        self._stay_until = now + stay if stay > 0 else None
        self._set(HandoffPhase.HOSTING, "开始托管对方的牛")
        return True

    def receive_return(self, peer: str, epoch: int, now: float | None = None) -> HandoffCommand | None:
        """托管端收到原主人"我要回去了"。"""
        now = now or time.time()
        if self.phase != HandoffPhase.HOSTING or self.peer != peer:
            return None
        self._cooldown_until = now + COOLDOWN_SHORT
        snap = self.guest_snapshot or {}
        self._set(HandoffPhase.IDLE, "对方把牛叫回去了")
        return HandoffCommand(CommandKind.BACK, peer, self._epoch, self.pet_id,
                              snapshot=snap)

    def end_hosting(self, now: float | None = None,
                    reason: str = "托管结束，送回") -> HandoffCommand | None:
        """托管端主动送回（到期 / 心跳超时 / 被召回 / 用户驱赶）。

        reason 会随 RETURN 帧送到原主人，用于区分「到点回家」与「被赶回去了」。
        """
        now = now or time.time()
        if self.phase not in (HandoffPhase.HOSTING, HandoffPhase.RETURNING) or not self.peer:
            return None
        cmd = HandoffCommand(CommandKind.RETURN, self.peer, self._epoch, self.pet_id,
                             reason=reason, snapshot=self.guest_snapshot or {})
        self._cooldown_until = now + COOLDOWN_SHORT
        self._set(HandoffPhase.IDLE, reason)
        return cmd

    def force_return(self, now: float | None = None) -> bool:
        """召回请求长时间没人应答时，原主人本地把牛接回来（防失联卡死）。"""
        now = now or time.time()
        if self.phase not in (HandoffPhase.VISITING, HandoffPhase.RETURNING):
            return False
        self._cooldown_until = now + COOLDOWN_SHORT
        self._set(HandoffPhase.IDLE, "召回未获应答，本地接回（防失联）")
        return True

    def receive_back(self, snapshot: dict | None = None,
                     now: float | None = None) -> bool:
        now = now or time.time()
        if self.phase not in (HandoffPhase.VISITING, HandoffPhase.RETURNING):
            return False
        self._cooldown_until = now + COOLDOWN_SHORT
        self._set(HandoffPhase.IDLE, "牛回来了")
        return True

    def heartbeat(self, now: float | None = None):
        self._last_heartbeat = now or time.time()

    def try_takeover(self, now: float | None = None) -> bool:
        """原主人侧：对方进程崩溃，30 秒无心跳就本地转正（幽灵态）。"""
        now = now or time.time()
        if self.phase != HandoffPhase.VISITING:
            return False
        if now - self._last_heartbeat < VISIT_HEARTBEAT_TIMEOUT:
            return False
        self._cooldown_until = now + 15
        self._set(HandoffPhase.IDLE, "对方失联，本地接管（幽灵态）")
        return True

    def tick(self, now: float | None = None) -> HandoffCommand | None:
        now = now or time.time()

        if self.phase == HandoffPhase.INVITING and self._deadline and now > self._deadline:
            self._deadline = None
            self._cooldown_until = now + COOLDOWN_SHORT
            self._set(HandoffPhase.IDLE, "等了 30 秒，对方没答应")
            return None

        if self.phase == HandoffPhase.OFFERING and self._deadline and now > self._deadline:
            self._deadline = None
            self._cooldown_until = now + COOLDOWN_SHORT
            self._set(HandoffPhase.IDLE, "对方没响应，牛自己走回来了")
            return None

        if self.phase == HandoffPhase.INCOMING and self._deadline and now > self._deadline:
            self._deadline = None
            self._set(HandoffPhase.IDLE, "对方没有确认，取消托管")
            return HandoffCommand(CommandKind.REJECT, self.peer or "", self._epoch,
                                  reason="超时")

        if self.phase == HandoffPhase.HOSTING and self._stay_until and now > self._stay_until:
            return self.end_hosting(now, "到点啦，送牛回家")   # 它一定会自己回家

        if (self.phase == HandoffPhase.HOSTING and
                now - self._last_heartbeat > HOST_HEARTBEAT_TIMEOUT):
            self._set(HandoffPhase.RETURNING, "对方失联，准备送回")
            return HandoffCommand(CommandKind.RETURN, self.peer or "", self._epoch,
                                  reason="心跳超时", snapshot=self.guest_snapshot or {})

        if self.phase == HandoffPhase.VISITING:
            self.try_takeover(now)
        return None


# ---------------------------------------------------------------------------
# 串门准入 / 时长
# ---------------------------------------------------------------------------

class VisitPolicy:
    TRUST_THRESHOLD = 12.0

    @staticmethod
    def closeness(my_fam: float, their_fam: float) -> float:
        return max(0.0, min(100.0, max(my_fam, their_fam)))

    @classmethod
    def evaluate(cls, my_fam: float, their_fam: float, blocked: bool = False,
                 accept_visit: bool = True):
        if blocked:
            return False, "对方把你设成了不接客"
        if not accept_visit:
            return False, "对方暂时不接客"
        c = cls.closeness(my_fam, their_fam)
        if c < cls.TRUST_THRESHOLD:
            return False, (f"你们还不熟（熟悉度 {c:.0f}/{cls.TRUST_THRESHOLD:.0f}），"
                           "先互相喂喂对方的牛吧")
        return True, ""


class VisitDuration:
    MIN_MINUTES = 3
    MAX_MINUTES = 15
    MAX_FIXED_MINUTES = 120
    UNLIMITED = -1            # 配置值：不限时，只能靠召回 / 驱赶结束

    @classmethod
    def minutes(cls, familiarity: float, override: int = 0) -> float:
        if override > 0:
            return float(max(1, min(cls.MAX_FIXED_MINUTES, override)))
        return max(cls.MIN_MINUTES,
                   min(cls.MAX_MINUTES, cls.MIN_MINUTES + familiarity / 20.0))

    @classmethod
    def seconds(cls, familiarity: float, override: int = 0) -> float:
        """返回托管端应停留的秒数；0 代表不限时。

        override: 0=按熟悉度自动（3~15 分钟），
                  1~120=固定分钟数，
                  UNLIMITED(-1)=不限时。
        """
        try:
            o = int(override)
        except (TypeError, ValueError):
            o = 0
        if o == cls.UNLIMITED:
            return 0.0
        return cls.minutes(familiarity, o) * 60.0

    @staticmethod
    def describe(seconds_left: float, unlimited: bool = False) -> str:
        if unlimited:
            return "不限时（手动召回 / 驱赶）"
        if seconds_left <= 0:
            return "该回家了"
        if seconds_left < 60:
            return "马上就回"
        return f"还能待 {int(-(-seconds_left // 60))} 分钟"


class AutoVisitPicker:
    """自动串门：只找够熟的在线设备，按熟悉度 + 亲密度加权。"""

    MIN_FAMILIARITY = 20.0

    @classmethod
    def candidates(cls, peers: list[dict], familiarity_of, affinity_of) -> list[dict]:
        out = []
        for p in peers:
            dev = p.get("dev", "")
            fam = familiarity_of(dev)
            if fam < cls.MIN_FAMILIARITY:
                continue
            aff = affinity_of(dev)
            weight = fam + aff * 0.5 + 5.0
            out.append((p, weight))
        return [p for p, _ in out]

    @classmethod
    def pick(cls, peers: list[dict], familiarity_of, affinity_of,
             rng: random.Random | None = None):
        out = []
        for p in peers:
            fam = familiarity_of(p.get("dev", ""))
            if fam < cls.MIN_FAMILIARITY:
                continue
            out.append((p, fam + affinity_of(p.get("dev", "")) * 0.5 + 5.0))
        if not out:
            return None
        r = rng or random
        total = sum(w for _, w in out)
        x = r.random() * total
        for p, w in out:
            x -= w
            if x <= 0:
                return p
        return out[-1][0]


# ---------------------------------------------------------------------------
# PK：共享种子驱动的 5 回合对战
#   rps   石头剪子布（0 石头 > 1 剪刀 > 2 布 > 0 石头）
#   dice  摇骰子（每回合双方各两颗，点数高者得分）
#   gomoku 五子棋（实时对弈，落子由 PK 帧同步，见 GomokuGame）
# ---------------------------------------------------------------------------

MOVES = ("石头", "剪刀", "布")
MAX_ROUNDS = 5
DICE_NAMES = ("1", "2", "3", "4", "5", "6")


def make_seed(pk_id: str, dev_a: str, dev_b: str) -> str:
    ids = sorted([dev_a, dev_b])
    data = f"grasscow-pk|v1|{pk_id}|{'|'.join(ids)}".encode()
    return hashlib.sha256(data).hexdigest()[:32]


class _RandStream:
    """确定性随机流：同一 seed 在任何机器上产生同一序列。"""

    def __init__(self, seed_hex: str):
        self._key = bytes.fromhex(seed_hex)
        self._counter = 0

    def next_double(self) -> float:
        msg = self._counter.to_bytes(4, "big")
        self._counter += 1
        h = hmac.new(self._key, msg, hashlib.sha256).digest()
        return int.from_bytes(h[:4], "big") / 0xFFFFFFFF


@dataclass
class Combatant:
    dev: str
    name: str
    level: int
    attack: float
    hp: float
    moves: list[int] = field(default_factory=list)


def judge(a: int, b: int) -> int:
    if a == b:
        return 0
    if (a, b) in ((0, 1), (1, 2), (2, 0)):
        return 1
    return -1


class BattleEngine:
    @staticmethod
    def resolve(pk_id: str, a: Combatant, b: Combatant) -> dict:
        seed = make_seed(pk_id, a.dev, b.dev)
        rnd = _RandStream(seed)
        hp_a, hp_b = a.hp, b.hp
        rounds = []
        for i in range(MAX_ROUNDS):
            if hp_a <= 0 or hp_b <= 0:
                break
            ma = a.moves[i] if i < len(a.moves) else int(rnd.next_double() * 3)
            mb = b.moves[i] if i < len(b.moves) else int(rnd.next_double() * 3)
            ma, mb = max(0, min(2, ma)), max(0, min(2, mb))
            v = judge(ma, mb)
            dmg_a = dmg_b = 0
            crit_a = crit_b = False
            if v > 0:
                dmg_b, crit_a = BattleEngine._damage(a, b, rnd)
                hp_b -= dmg_b
            elif v < 0:
                dmg_a, crit_b = BattleEngine._damage(b, a, rnd)
                hp_a -= dmg_a
            rounds.append({
                "index": i + 1, "move_a": ma, "move_b": mb,
                "name_a": MOVES[ma], "name_b": MOVES[mb],
                "verdict": "A胜" if v > 0 else "B胜" if v < 0 else "僵持",
                "damage_a": dmg_a, "damage_b": dmg_b,
                "crit_a": crit_a, "crit_b": crit_b,
                "hp_a": max(0, round(hp_a, 1)), "hp_b": max(0, round(hp_b, 1)),
            })

        if hp_a <= 0 and hp_b <= 0:
            winner = 0
        elif hp_b <= 0:
            winner = 1
        elif hp_a <= 0:
            winner = 2
        elif abs(hp_a - hp_b) < 0.01:
            winner = 0 if a.level == b.level else (1 if a.level > b.level else 2)
        else:
            winner = 1 if hp_a > hp_b else 2
        summary = (f"{a.name} 赢下了这局石头剪子布" if winner == 1 else
                   f"{b.name} 赢下了这局石头剪子布" if winner == 2 else
                   "打平了，再来一局？")
        return {"pk_id": pk_id, "seed": seed, "rounds": rounds,
                "hp_a": max(0, hp_a), "hp_b": max(0, hp_b),
                "winner": winner, "summary": summary, "game": "rps"}

    @staticmethod
    def _damage(atk: Combatant, dfn: Combatant, rnd: _RandStream):
        crit = rnd.next_double() < 0.12 + min(0.18, atk.attack / 200.0)
        variance = 0.9 + rnd.next_double() * 0.2
        level_factor = 1 + (atk.level - dfn.level) * 0.012
        dmg = atk.attack * variance * level_factor * (1.6 if crit else 1.0)
        return max(1, int(round(dmg))), crit


class DiceEngine:
    """摇骰子：五回合，每回合双方各摇两颗；预选的「幸运数」押中可 +1。"""

    @staticmethod
    def roll(rnd: _RandStream) -> list[int]:
        return [int(rnd.next_double() * 6) + 1 for _ in range(2)]

    @staticmethod
    def resolve(pk_id: str, a: Combatant, b: Combatant) -> dict:
        seed = make_seed(pk_id, a.dev, b.dev)
        rnd = _RandStream(seed)
        rounds, score_a, score_b = [], 0, 0
        for i in range(MAX_ROUNDS):
            da, db = DiceEngine.roll(rnd), DiceEngine.roll(rnd)
            lucky_a = int(a.moves[i]) + 1 if i < len(a.moves) else 0
            lucky_b = int(b.moves[i]) + 1 if i < len(b.moves) else 0
            bonus_a = 1 if lucky_a in da else 0
            bonus_b = 1 if lucky_b in db else 0
            pa, pb = sum(da) + bonus_a, sum(db) + bonus_b
            if pa > pb:
                score_a += 1
            elif pb > pa:
                score_b += 1
            rounds.append({
                "index": i + 1, "dice_a": da, "dice_b": db,
                "bonus_a": bonus_a, "bonus_b": bonus_b,
                "point_a": pa, "point_b": pb,
                "verdict": "A胜" if pa > pb else "B胜" if pb > pa else "平",
            })
        winner = 1 if score_a > score_b else 2 if score_b > score_a else 0
        if winner == 1:
            summary = f"{a.name} 以 {score_a}:{score_b} 赢得骰子局"
        elif winner == 2:
            summary = f"{b.name} 以 {score_b}:{score_a} 赢得骰子局"
        else:
            summary = f"骰子局 {score_a}:{score_b} 打平"
        return {"pk_id": pk_id, "seed": seed, "rounds": rounds,
                "score_a": score_a, "score_b": score_b,
                "winner": winner, "summary": summary, "game": "dice"}


def resolve_battle(pk_id: str, a: Combatant, b: Combatant, game: str = "rps") -> dict:
    """按玩法分派；两端用同一 pk_id / seed，演算结果必然一致。"""
    if game == "dice":
        return DiceEngine.resolve(pk_id, a, b)
    return BattleEngine.resolve(pk_id, a, b)


# ---------------------------------------------------------------------------
# 五子棋：实时对弈（落子经 PK 帧同步，两端各自跑同一份规则）
# ---------------------------------------------------------------------------

GOMOKU_N = 15        # 标准五子棋棋盘：15 路 × 15 路交叉点


class GomokuGame:
    """标准 15×15 五子棋。first_dev 执黑先手，两端用同一 dev 排序保证先后手一致。"""

    def __init__(self, pk_id: str, first_dev: str, second_dev: str, n: int = GOMOKU_N):
        self.pk_id = pk_id
        self.n = n
        self.first = first_dev
        self.second = second_dev
        self.board = [[0] * n for _ in range(n)]
        self.turn = first_dev
        self.winner = ""
        self.draw = False
        self.last: tuple[int, int] | None = None
        self.count = 0

    def color_of(self, dev: str) -> int:
        return 1 if dev == self.first else 2

    def place(self, dev: str, x: int, y: int) -> dict:
        if self.winner or self.draw:
            return {"ok": False, "msg": "这局已经结束啦"}
        if dev != self.turn:
            return {"ok": False, "msg": "还没轮到你落子"}
        if not (0 <= x < self.n and 0 <= y < self.n) or self.board[y][x] != 0:
            return {"ok": False, "msg": "这个位置不能落子"}
        c = self.color_of(dev)
        self.board[y][x] = c
        self.count += 1
        self.last = (x, y)
        win = self._five(x, y, c)
        if win:
            self.winner = dev
        elif self.count >= self.n * self.n:
            self.draw = True
        else:
            self.turn = self.second if dev == self.first else self.first
        return {"ok": True, "x": x, "y": y, "color": c,
                "win": win, "draw": self.draw, "msg": ""}

    def resign(self, dev: str) -> str:
        """认输，返回赢家 dev。"""
        self.winner = self.second if dev == self.first else self.first
        return self.winner

    def _five(self, x: int, y: int, c: int) -> bool:
        for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
            total = 1
            for sign in (1, -1):
                cx, cy = x + dx * sign, y + dy * sign
                while 0 <= cx < self.n and 0 <= cy < self.n and self.board[cy][cx] == c:
                    total += 1
                    cx += dx * sign
                    cy += dy * sign
            if total >= 5:
                return True
        return False
