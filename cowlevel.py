# -*- coding: utf-8 -*-
"""
草地牛 · 等级与养成系统（纯逻辑层）

不依赖 Qt / 网络，可独立单元测试。所有时间参数都可用 now 注入，
方便做确定性测试与离线结算。

设计要点（对齐 PetNet 技术文档 §13 / §14 与 demo 的 PetRuntime）：
  · 权威端唯一：跨设备互动只在"宠物当前所在的那台机器"上跑数值，
    另一端只显示回执，避免两端各自改数值造成漂移。
  · 防刷级：每日经验软上限 / 硬上限分段折算 + 动作冷却 + 连续同动作收益递减。
  · 熟悉度：每条链路 +4，喂食/抚摸/玩耍 +4，送礼 +6，激怒 +2，0..100。
  · 快照：串门迁移时把等级/经验/三围整体带走，回来时再写回。
"""
from __future__ import annotations

import json
import os
import random
import threading
import time

# ---------------------------------------------------------------------------
# 数值常量
# ---------------------------------------------------------------------------

MAX_LEVEL = 30
EXP_SOFT_CAP = 200          # 每日经验：软上限内全额
EXP_HARD_CAP = 300          # 硬上限：软→硬之间只给 30%，超过归零
EXP_OVER_SOFT_MULTIPLIER = 0.30

SATIETY_PER_HOUR = 2.0      # 饱食衰减
MOOD_PER_HOUR = 1.0         # 心情衰减
STAMINA_PER_HOUR = 5.0      # 体力恢复
OFFLINE_MAX_HOURS = 24.0    # 离线结算最多算 24 小时

SOCIAL_COOLDOWN = {         # 秒，按 (互动者, 动作) 计
    "pet": 45,
    "poke": 20,
    "play": 90,
    "feed": 30,
    "tease": 60,
    "gift": 600,
    "chat": 12,
}
REPEAT_DECAY = (1.0, 0.7, 0.5, 0.35, 0.25)
FAMILIARITY_GAIN = {"tease": 2, "gift": 6, "poke": 2, "pet": 4,
                    "feed": 4, "play": 4, "chat": 1}

FOODS = [
    {"id": "grass",  "name": "一把青草", "satiety": 14, "mood": 20, "exp": 6,  "cost": 0},
    {"id": "alfalfa", "name": "苜蓿草",  "satiety": 18, "mood": 8,  "exp": 8,  "cost": 2},
    {"id": "silage", "name": "青贮料",  "satiety": 32, "mood": 6,  "exp": 14, "cost": 4},
    {"id": "cake",   "name": "青草蛋糕", "satiety": 22, "mood": 14, "exp": 20, "cost": 6},
]
FOOD_MAP = {f["id"]: f for f in FOODS}

# 等级称号（起始等级 → 称号）
TITLES = [
    (1, "小牛犊"), (3, "青草学徒"), (5, "蹭树新手"), (7, "牧场闲逛者"),
    (10, "反刍达人"), (13, "草场老手"), (16, "哞声达人"),
    (20, "草地守护者"), (25, "牧野传说"), (30, "草地之王"),
]

# 等级解锁的外观（串门时随快照一起带走，别人屏幕上还是同一只牛）
ACCESSORY_UNLOCKS = [
    (1, "铃铛"), (2, "小铃铛"), (3, "草环"), (5, "草帽"), (8, "风铃"),
    (12, "金铃铛"), (16, "披风"), (20, "星光"), (25, "王冠"), (30, "草地之冠"),
]

ACHIEVEMENTS = [
    ("first_bite", "开饭啦", "第一次吃草", lambda s: s.counters.get("feed", 0) >= 1),
    ("lv5", "小有名气", "达到 Lv5", lambda s: s.level >= 5),
    ("lv10", "十级牛马", "达到 Lv10", lambda s: s.level >= 10),
    ("lv20", "草地守护者", "达到 Lv20", lambda s: s.level >= 20),
    ("lv30", "满级传说", "达到 Lv30", lambda s: s.level >= 30),
    ("social", "广交牛友", "与 3 台设备熟悉度达到 1 星", lambda s: s._stars_count(3)),
    ("pk_win", "哞界拳王", "赢下 1 场 PK", lambda s: s.counters.get("pk_win", 0) >= 1),
    ("visit", "串门达人", "完成 3 次串门", lambda s: s.counters.get("visit", 0) >= 3),
    ("chat", "话痨牛", "发送 20 条聊天", lambda s: s.counters.get("chat_send", 0) >= 20),
    ("file", "快递员", "成功接收 1 个文件", lambda s: s.counters.get("file_recv", 0) >= 1),
]


def exp_to_next(level: int) -> int:
    """升到下一级所需经验。"""
    return 50 + 10 * level


def clamp(v, lo=0.0, hi=100.0):
    return max(lo, min(hi, v))


def level_title(level: int) -> str:
    t = TITLES[0][1]
    for lv, name in TITLES:
        if level >= lv:
            t = name
    return t


def accessories_for(level: int):
    return [name for lv, name in ACCESSORY_UNLOCKS if level >= lv]


def stars(familiarity: float) -> int:
    return int(max(0.0, min(100.0, familiarity)) / 20)


# ---------------------------------------------------------------------------
# 宠物状态
# ---------------------------------------------------------------------------

class PetState:
    """单只草地牛的完整数值状态 + 存档。线程安全（网络层的回执会在工作线程调用）。"""

    def __init__(self, path: str | None = None, name: str = "草地牛"):
        self.path = path
        self.name = name
        self._lock = threading.RLock()
        self.level = 1
        self.exp = 0
        self.mood = 75.0
        self.satiety = 80.0
        self.stamina = 90.0
        self.coins = 20                 # 青草币（原 demo 的"鱼干"）
        self.bond = 0.0                 # 与主人的羁绊
        self.day = ""
        self.exp_today = 0
        self.last_tick = time.time()
        self.familiarity: dict[str, float] = {}
        self.affinity: dict[str, float] = {}
        self.counters: dict[str, int] = {}
        self.achievements: list[str] = []
        self.notes: list[dict] = []
        self.chat_log: list[dict] = []
        self._cooldown: dict[str, float] = {}
        self._recent: dict[str, tuple] = {}
        self.load()

    # ---------------- 存档 ----------------
    def load(self):
        if not self.path or not os.path.exists(self.path):
            self.roll_daily()
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            for k in ("level", "exp", "mood", "satiety", "stamina", "coins", "bond",
                      "day", "exp_today", "last_tick", "name"):
                if k in d:
                    setattr(self, k, d[k])
            self.familiarity = dict(d.get("familiarity", {}))
            self.affinity = dict(d.get("affinity", {}))
            self.counters = dict(d.get("counters", {}))
            self.achievements = list(d.get("achievements", []))
            self.notes = list(d.get("notes", []))[-200:]
            self.chat_log = list(d.get("chat_log", []))[-500:]
        except Exception:
            pass
        self.roll_daily()

    def save(self):
        if not self.path:
            return
        with self._lock:
            d = {
                "level": self.level, "exp": self.exp, "mood": self.mood,
                "satiety": self.satiety, "stamina": self.stamina,
                "coins": self.coins, "bond": self.bond, "day": self.day,
                "exp_today": self.exp_today, "last_tick": self.last_tick,
                "name": self.name, "familiarity": self.familiarity,
                "affinity": self.affinity, "counters": self.counters,
                "achievements": self.achievements, "notes": self.notes,
                "chat_log": self.chat_log[-500:],
            }
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception:
            pass

    # ---------------- 每日 / 时间 ----------------
    def roll_daily(self, now: float | None = None):
        now = now or time.time()
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        if self.day != day:
            self.day = day
            self.exp_today = 0

    def tick(self, now: float | None = None) -> dict:
        """按真实经过时间结算三围（含离线）。返回本次变化摘要。"""
        with self._lock:
            now = now or time.time()
            delta = max(0.0, now - self.last_tick)
            self.last_tick = now
            self.roll_daily(now)
            hours = min(delta / 3600.0, OFFLINE_MAX_HOURS)
            if hours <= 0.001:
                return {"hours": 0.0, "satiety_lost": 0.0, "mood_lost": 0.0}
            s_loss = SATIETY_PER_HOUR * hours
            m_loss = MOOD_PER_HOUR * hours * (1.6 if self.satiety < 30 else 1.0)
            self.satiety = clamp(self.satiety - s_loss)
            self.mood = clamp(self.mood - m_loss)
            self.stamina = clamp(self.stamina + STAMINA_PER_HOUR * hours)
            return {"hours": hours, "satiety_lost": s_loss, "mood_lost": m_loss}

    # ---------------- 经验 / 等级 ----------------
    def add_exp(self, amount: int, now: float | None = None, reason: str = "") -> dict:
        """分段折算每日上限后加经验，返回 {gained, levels, new_level, title, unlocked}。"""
        with self._lock:
            now = now or time.time()
            self.roll_daily(now)
            amount = max(0, int(amount))
            remaining, allowed = amount, 0
            if self.exp_today < EXP_SOFT_CAP:
                full = min(remaining, EXP_SOFT_CAP - self.exp_today)
                allowed += full
                remaining -= full
            if remaining > 0 and self.exp_today + allowed < EXP_HARD_CAP:
                soft = min(remaining, EXP_HARD_CAP - (self.exp_today + allowed))
                allowed += int(round(soft * EXP_OVER_SOFT_MULTIPLIER))
            if allowed <= 0:
                return {"gained": 0, "levels": 0, "new_level": self.level,
                        "title": self.title(), "unlocked": [], "capped": True}

            self.exp_today += allowed
            self.exp += allowed
            levels = 0
            while self.level < MAX_LEVEL and self.exp >= exp_to_next(self.level):
                self.exp -= exp_to_next(self.level)
                self.level += 1
                levels += 1
                self.coins += 10
            if self.level >= MAX_LEVEL:
                self.exp = 0
            if reason:
                self.bump(reason)
            unlocked = self.check_achievements()
            self.save()
            return {"gained": allowed, "levels": levels, "new_level": self.level,
                    "title": self.title(), "unlocked": unlocked, "capped": False}

    def bump(self, key: str, n: int = 1):
        with self._lock:
            self.counters[key] = self.counters.get(key, 0) + n

    # ---------------- 互动（权威端） ----------------
    def interact(self, kind: str, actor: str = "local", food_id: str | None = None,
                 is_owner: bool = True, now: float | None = None) -> dict:
        """
        执行一次互动。返回统一回执（可直接序列化成 SocialAck）。
        冷却 / 收益递减 / 数值 / 熟悉度 / 经验都在这里，调用方不得自行改数值。
        """
        with self._lock:
            now = now or time.time()
            self.tick(now)
            cool = SOCIAL_COOLDOWN.get(kind, 30)
            ck = f"{actor}:{kind}"
            if self._cooldown.get(ck, 0) > now:
                left = self._cooldown[ck] - now
                return {"ok": False, "message": f"太频繁啦，{int(left) + 1} 秒后再来",
                        "mood_state": self.mood_state(), "exp_gained": 0}

            last = self._recent.get(actor)
            repeat = 1
            if last and last[0] == kind and (now - last[1]) < 300:
                repeat = min(5, last[2] + 1)
            decay = REPEAT_DECAY[repeat - 1]

            satiety = mood = stamina = 0.0
            exp = 0
            counter = False
            message = ""

            if kind == "feed":
                food = FOOD_MAP.get(food_id or "", FOODS[0])
                if self.coins < food["cost"]:
                    return {"ok": False, "message": "青草币不够啦",
                            "mood_state": self.mood_state(), "exp_gained": 0}
                self.coins -= food["cost"]
                satiety, mood = food["satiety"] * decay, food["mood"] * decay
                exp = int(round(food["exp"] * decay))
                message = f"{self.name} 吃了{food['name']}，吧唧吧唧"
            elif kind == "pet":
                mood, stamina, exp = 5 * decay, -1.0, int(round(3 * decay))
                message = ("它把头顶到你手心" if is_owner else
                           f"{self.name} 眯着眼让你摸了两下")
            elif kind == "poke":
                mood, exp = -1.0, 1
                message = "戳了一下，它回头看你"
            elif kind == "play":
                if self.stamina < 10:
                    return {"ok": False, "message": "它没力气玩了，让它歇会儿",
                            "mood_state": self.mood_state(), "exp_gained": 0}
                mood, stamina, satiety = 10 * decay, -8.0, -3.0
                exp = int(round(8 * decay))
                message = "追着光点跑了两圈"
            elif kind == "tease":
                mood, exp = -10 * decay, 2
                counter = random.random() < 0.35
                message = (f"{self.name} 生气了，低头要顶你" if counter else
                           f"你逗了逗 {self.name}，它一脸无所谓")
            elif kind == "gift":
                satiety, mood, exp = 10 * decay, 12 * decay, 5
                message = f"{self.name} 收下了礼物，凑过来闻了闻你的手"
            elif kind == "chat":
                mood, exp = 1.0, 1
                message = "聊得挺开心"
            else:
                return {"ok": False, "message": "未知互动",
                        "mood_state": self.mood_state(), "exp_gained": 0}

            self.satiety = clamp(self.satiety + satiety)
            self.mood = clamp(self.mood + mood)
            self.stamina = clamp(self.stamina + stamina)

            if not is_owner:
                self.add_familiarity(actor, FAMILIARITY_GAIN.get(kind, 4))
                self.affinity[actor] = min(100.0, self.affinity.get(actor, 0.0) + 1.0)
            elif kind in ("feed", "pet", "play"):
                self.bond = clamp(self.bond + 0.4)

            self._recent[actor] = (kind, now, repeat)
            self._cooldown[ck] = now + cool
            r = self.add_exp(exp, now, reason=kind)
            self.bump(kind)
            unlocked = self.check_achievements()
            self.save()
            return {
                "ok": True, "message": message,
                "mood": self.mood_state(), "mood_value": round(self.mood, 1),
                "satiety_delta": round(satiety, 1), "mood_delta": round(mood, 1),
                "stamina_delta": round(stamina, 1), "exp_gained": r["gained"],
                "levels": r["levels"], "new_level": self.level,
                "title": r["title"], "unlocked": unlocked or r["unlocked"],
                "counter": counter,
            }

    # ---------------- 熟悉度 ----------------
    def add_familiarity(self, dev: str, gain: float = 4.0):
        with self._lock:
            self.familiarity[dev] = min(100.0, self.familiarity.get(dev, 0.0) + gain)
            self.affinity[dev] = min(100.0, self.affinity.get(dev, 0.0) + 0.6)

    def fam(self, dev: str) -> float:
        return self.familiarity.get(dev, 0.0)

    def affinity_of(self, dev: str) -> float:
        return self.affinity.get(dev, 0.0)

    def _stars_count(self, n: int) -> bool:
        return sum(1 for v in self.familiarity.values() if stars(v) >= 1) >= n

    # ---------------- PK / 串门 / 文件 ----------------
    def apply_battle_result(self, win: bool, now: float | None = None):
        with self._lock:
            now = now or time.time()
            self.tick(now)
            r = self.add_exp(40 if win else 18, now,
                             reason="pk_win" if win else "pk_lose")
            self.mood = clamp(self.mood + (8 if win else -6))
            self.stamina = clamp(self.stamina - 12)
            if win:
                self.coins += 5
            self.check_achievements()
            self.save()
            return r

    def on_visit_done(self, now: float | None = None):
        with self._lock:
            self.bump("visit")
            r = self.add_exp(20, now, reason="visit")
            self.check_achievements()
            self.save()
            return r

    def on_file_received(self, now: float | None = None):
        with self._lock:
            self.bump("file_recv")
            r = self.add_exp(3, now, reason="file_recv")
            self.check_achievements()
            self.save()
            return r

    def on_chat_sent(self, now: float | None = None):
        with self._lock:
            self.bump("chat_send")
            self.check_achievements()
            return self.add_exp(1, now, reason="chat_send")

    def add_note(self, note: dict):
        with self._lock:
            self.notes.append(note)
            self.notes = self.notes[-200:]
            self.save()

    def add_chat(self, item: dict):
        with self._lock:
            self.chat_log.append(item)
            self.chat_log = self.chat_log[-500:]
            # 聊天日志不必每条都落盘，由 UI 关闭时统一保存
            if len(self.chat_log) % 10 == 0:
                self.save()

    # ---------------- 快照（串门迁移） ----------------
    def snapshot(self) -> dict:
        with self._lock:
            return {
                "name": self.name, "level": self.level, "exp": self.exp,
                "mood": round(self.mood, 2), "satiety": round(self.satiety, 2),
                "stamina": round(self.stamina, 2), "coins": self.coins,
                "coat": "草地奶牛", "ear": "圆耳",
                "accessories": accessories_for(self.level),
                "title": self.title(),
            }

    def apply_snapshot(self, snap: dict):
        with self._lock:
            self.level = max(1, min(MAX_LEVEL, int(snap.get("level", self.level))))
            self.exp = max(0, int(snap.get("exp", self.exp)))
            self.mood = clamp(float(snap.get("mood", self.mood)))
            self.satiety = clamp(float(snap.get("satiety", self.satiety)))
            self.stamina = clamp(float(snap.get("stamina", self.stamina)))
            self.last_tick = time.time()
            self.check_achievements()
            self.save()

    # ---------------- 展示 ----------------
    def title(self) -> str:
        return level_title(self.level)

    def level_progress(self) -> tuple[int, int, float]:
        need = exp_to_next(self.level)
        return self.exp, need, (self.exp / need if need else 1.0)

    def mood_state(self) -> str:
        if self.satiety < 30:
            return "hungry"
        if self.stamina < 25:
            return "sleepy"
        if self.mood >= 80:
            return "happy"
        if self.mood < 35:
            return "grumpy"
        return "calm"

    def combat_stats(self) -> tuple[float, float]:
        attack = 10 + 1.5 * self.level + self.mood / 10.0
        hp = 50 + 5 * self.level + self.stamina / 2.0
        return round(attack, 2), round(hp, 2)

    def summary(self) -> dict:
        with self._lock:
            cur, need, pct = self.level_progress()
            return {
                "name": self.name, "level": self.level, "title": self.title(),
                "exp": cur, "need": need, "pct": pct, "exp_today": self.exp_today,
                "mood": self.mood_state(), "mood_value": round(self.mood, 1),
                "satiety": round(self.satiety, 1), "stamina": round(self.stamina, 1),
                "coins": self.coins, "bond": round(self.bond, 1),
                "achievements": list(self.achievements),
                "accessories": accessories_for(self.level),
                "familiarity": dict(self.familiarity),
            }

    def check_achievements(self) -> list[dict]:
        got = []
        for aid, name, desc, test in ACHIEVEMENTS:
            if aid not in self.achievements:
                try:
                    if test(self):
                        self.achievements.append(aid)
                        got.append({"id": aid, "name": name, "desc": desc})
                except Exception:
                    pass
        return got
