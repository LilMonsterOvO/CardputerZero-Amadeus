"""Cross-day emotional continuity & initiative budget (ported from BrainContinuity.java)."""
from __future__ import annotations

import datetime as _dt
import json
import math
import time
from typing import Any

from cp0_amadeus.memory.store import BrainStore


class BrainContinuity:
    KEY = "memory.continuity.v1"
    VERSION = 1

    HALF_LIFE_H = 12.0
    STEP = 0.03
    DAY_CAP = 0.08
    ALPHA = 0.05
    ANCHOR_CHARS = 40
    ANCHORS = 3
    UNFINISHED_TTL_MS = 6 * 3600 * 1000
    INITIATIVE_PER_DAY = 2

    _WARM = ("谢谢", "开心", "哈哈", "喜欢", "抱", "亲", "好耶", "嘿嘿", "爱你")
    _COOL = ("滚", "闭嘴", "烦", "别烦", "生气", "讨厌", "不想理", "走开")
    _OPEN = ("待会", "等下", "下次", "明天", "回头", "之后", "还没", "一会儿")

    _MOOD_MAP = {
        "happy": 0.6,
        "smile": 0.6,
        "joy": 0.6,
        "joyful": 0.6,
        "excited": 0.6,
        "sad": -0.7,
        "sadness": -0.7,
        "helpless": -0.7,
        "angry": -0.9,
        "anger": -0.9,
        "disgusted": -0.9,
        "blush": 0.35,
        "shy": 0.35,
        "flustered": -0.2,
        "tsundere": -0.2,
    }

    @staticmethod
    def _day_str(now_ms: int) -> str:
        return _dt.datetime.fromtimestamp(now_ms / 1000.0).strftime("%Y-%m-%d")

    @staticmethod
    def _clip(text: str, cap: int) -> str:
        line = (text or "").replace("\n", " ").strip()
        return line if len(line) <= cap else line[: cap - 1] + "…"

    @classmethod
    def load(cls, store: BrainStore, now_ms: int | None = None) -> dict[str, Any]:
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        raw = store.get_meta(cls.KEY, "")
        state: dict[str, Any] = {}
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    state = parsed
            except Exception:
                state = {}
        if not state:
            return {"v": cls.VERSION, "at": 0, "tone": 0.5, "mood": 0.0, "anchors": []}

        at = int(state.get("at", 0) or 0)
        if at > 0 and now > at:
            hours = (now - at) / 3600000.0
            keep = math.pow(0.5, hours / cls.HALF_LIFE_H)
            state["tone"] = 0.5 + (float(state.get("tone", 0.5)) - 0.5) * keep
            state["mood"] = float(state.get("mood", 0.0)) * keep
        return state

    @classmethod
    def _move(cls, state: dict[str, Any], field: str, delta: float, day_key: str, low: float, high: float) -> None:
        before = float(state.get(field, 0.5 if field == "tone" else 0.0))
        cap_field = f"daymoved_{day_key}"
        used = float(state.get(cap_field, 0.0) or 0.0)
        allowed = min(abs(delta), max(0.0, cls.DAY_CAP - used))
        if allowed <= 0:
            return
        sign = 1.0 if delta >= 0 else -1.0
        nxt = max(low, min(high, before + sign * allowed))
        state[field] = nxt
        state[cap_field] = used + allowed

    @classmethod
    def observe(
        cls,
        store: BrainStore,
        user_text: str,
        reply_text: str,
        mood_tag: str = "",
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        state = cls.load(store, now)
        his = user_text or ""
        hers = reply_text or ""
        day_key = cls._day_str(now)

        step = 0.0
        for w in cls._WARM:
            if w in his:
                step += 0.5
        for w in cls._COOL:
            if w in his:
                step -= 1.0
        if step != 0.0:
            sign = 1.0 if step >= 0 else -1.0
            cls._move(state, "tone", sign * min(cls.STEP, cls.ALPHA * abs(step)), day_key, 0.0, 1.0)

        feel = cls._MOOD_MAP.get((mood_tag or "").strip().lower(), 0.0)
        if feel == 0.0:
            for w in cls._WARM:
                if w in his:
                    feel += 0.4
            for w in cls._COOL:
                if w in his:
                    feel -= 0.8
        if feel != 0.0:
            sign = 1.0 if feel >= 0 else -1.0
            cls._move(state, "mood", sign * min(cls.STEP, cls.ALPHA * abs(feel)), day_key, -1.0, 1.0)

        opened = False
        for w in cls._OPEN:
            if w in hers:
                state["unfinished"] = cls._clip(hers, cls.ANCHOR_CHARS)
                state["unfinishedAt"] = now
                opened = True
                break
        if not opened:
            kept_at = int(state.get("unfinishedAt", 0) or 0)
            if kept_at > 0 and now - kept_at > cls.UNFINISHED_TTL_MS:
                state["unfinished"] = ""
                state.pop("unfinishedAt", None)

        anchor = cls._clip(his, cls.ANCHOR_CHARS)
        if len(anchor) >= 6:
            old_anchors = list(state.get("anchors") or [])
            kept: list[str] = [anchor]
            for row in old_anchors:
                if row and row != anchor and row not in kept:
                    kept.append(row)
                if len(kept) >= cls.ANCHORS:
                    break
            state["anchors"] = kept

        state["at"] = now
        state["v"] = cls.VERSION
        store.put_meta(cls.KEY, json.dumps(state, ensure_ascii=False))
        return state

    @staticmethod
    def _tone_word(tone: float) -> str:
        if tone >= 0.66:
            return "放松、敢开玩笑"
        if tone >= 0.50:
            return "平常"
        if tone >= 0.34:
            return "有点小心"
        return "很短、在忍"

    @staticmethod
    def _mood_word(mood: float) -> str:
        if mood >= 0.34:
            return "还不错"
        if mood >= 0.10:
            return "平稳偏亮"
        if mood > -0.10:
            return "平稳"
        if mood > -0.34:
            return "有点低"
        return "挺低"

    @classmethod
    def block(cls, store: BrainStore, now_ms: int | None = None) -> str:
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        state = cls.load(store, now)
        tone = max(0.0, min(1.0, float(state.get("tone", 0.5))))
        mood = max(-1.0, min(1.0, float(state.get("mood", 0.0))))
        unfinished = str(state.get("unfinished", "") or "")
        anchors = list(state.get("anchors") or [])[: cls.ANCHORS]

        parts = [f"【她还带着的那点状态】语气：{cls._tone_word(tone)}；情绪底色：{cls._mood_word(mood)}。"]
        if unfinished:
            parts.append(f"没说完的：{unfinished}")
        if anchors:
            parts.append("最近几件：" + "；".join(str(a) for a in anchors))
        at = int(state.get("at", 0) or 0)
        if at > 0:
            hours = max(0, (now - at) // 3600000)
            ago = f"{hours // 24} 天前" if hours >= 24 else ("刚才" if hours == 0 else f"{hours} 小时前")
            parts.append(f"（这是{ago}留下的，不是现在刚发生的。）")
        return "\n".join(parts)

    @classmethod
    def initiative_ok(cls, store: BrainStore, now_ms: int | None = None) -> bool:
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        state = cls.load(store, now)
        box = state.get("initiative") or {}
        today = cls._day_str(now)
        if box.get("day") != today:
            return True
        if box.get("refused"):
            return False
        return int(box.get("count", 0) or 0) < cls.INITIATIVE_PER_DAY

    @classmethod
    def initiative_used(cls, store: BrainStore, now_ms: int | None = None) -> None:
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        state = cls.load(store, now)
        today = cls._day_str(now)
        box = state.get("initiative") or {}
        if box.get("day") != today:
            box = {"day": today, "count": 0, "refused": False}
        box["count"] = int(box.get("count", 0) or 0) + 1
        state["initiative"] = box
        store.put_meta(cls.KEY, json.dumps(state, ensure_ascii=False))

    @classmethod
    def initiative_refused(cls, store: BrainStore, now_ms: int | None = None) -> None:
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        state = cls.load(store, now)
        today = cls._day_str(now)
        box = state.get("initiative") or {}
        if box.get("day") != today:
            box = {"day": today, "count": 0, "refused": False}
        box["refused"] = True
        state["initiative"] = box
        store.put_meta(cls.KEY, json.dumps(state, ensure_ascii=False))
