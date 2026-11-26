"""Facts rendering, local time-ledger recall & FTS5 associative recall (ported from BrainFacts/BrainRecall)."""
from __future__ import annotations

import datetime as _dt
import re
import time
from typing import Any

from cp0_amadeus.memory.store import BrainStore


class BrainFacts:
    HEADER = "【長期事実（確認済み）】"
    FOOTER = (
        "以上は確認済みの長期事実。一度思い出せないだけでは否定しない。"
        "これらと食い違う疑いが出ても、この事実を優先する。"
    )
    LIMIT = 8
    BLOCK_CHARS = 1600

    @classmethod
    def render(cls, facts: list[dict[str, Any]], query: str = "") -> str:
        if not facts:
            return ""
        hay = (query or "").lower()
        lines: list[str] = [cls.HEADER]
        count = 0
        total_len = len(cls.HEADER) + 1 + len(cls.FOOTER)
        for fact in facts:
            if count >= cls.LIMIT:
                break
            if fact.get("candidate"):
                continue
            body = str(fact.get("value", "")).strip()
            if not body:
                continue
            if not cls._applicable(fact, hay):
                continue
            since = str(fact.get("since", "")).strip()
            line = f"- {body}" + (f"（自 {since}）" if since else "")
            if total_len + len(line) + 1 > cls.BLOCK_CHARS:
                break
            lines.append(line)
            total_len += len(line) + 1
            count += 1
        if count == 0:
            return ""
        lines.append(cls.FOOTER)
        return "\n".join(lines)

    @staticmethod
    def _applicable(fact: dict[str, Any], haystack: str) -> bool:
        if fact.get("always", True):
            return True
        keywords = fact.get("keywords") or []
        return any(str(kw).strip().lower() in haystack for kw in keywords if str(kw).strip())


class MemoryCue:
    """Gate for deep historical recall (ported from MemoryCue.java)."""

    _PAST_CUE = re.compile(
        r"以前|之前|那次|上次|记得|记不记得|还记得|过去|从前|当时|那时|以前说过|聊过|提起过|昨天|前天|那天|diary|remember"
    )

    @classmethod
    def needs_recall(cls, user_text: str) -> bool:
        s = (user_text or "").strip()
        if not s:
            return False
        return bool(cls._PAST_CUE.search(s))


class BrainRecall:
    SCAN_TURNS = 240
    FOCUS_SCAN = 900
    WINDOW_MS = 6 * 3600 * 1000
    WINDOW_MIN_ROWS = 6
    WINDOW_MAX_ROWS = 24
    DAY_LINES = 3
    DAY_BACK = 3
    FOCUS_ROWS = 14
    LINE_CHARS = 160

    _DAY_RE = re.compile(r"(前天|昨天|今天)")

    @staticmethod
    def _clip(text: str, cap: int = LINE_CHARS) -> str:
        s = (text or "").replace("\n", " ").strip()
        return s if len(s) <= cap else s[: cap - 1] + "…"

    @staticmethod
    def _fmt_time(at_ms: int) -> str:
        return _dt.datetime.fromtimestamp(at_ms / 1000.0).strftime("%m/%d %H:%M")

    @classmethod
    def _focus_day_back(cls, question: str) -> int | None:
        m = cls._DAY_RE.search(question or "")
        if not m:
            return None
        word = m.group(1)
        if word == "今天":
            return 0
        if word == "昨天":
            return -1
        if word == "前天":
            return -2
        return None

    @classmethod
    def local_packet(
        cls,
        store: BrainStore,
        recent_turns_in_prompt: int = 6,
        now_ms: int | None = None,
        question: str = "",
    ) -> dict[str, Any]:
        now = int(now_ms if now_ms is not None else time.time() * 1000)
        day_back = cls._focus_day_back(question)
        rows = store.recent_turns(cls.FOCUS_SCAN if day_back is not None else cls.SCAN_TURNS)
        if not rows or len(rows) <= recent_turns_in_prompt:
            return {"text": "", "lines": 0, "focus": 0, "diary": 0, "used_seqs": set()}

        older = rows[: len(rows) - recent_turns_in_prompt]
        used_seqs: set[int] = {int(r["seq"]) for r in rows[len(rows) - recent_turns_in_prompt :]}

        if day_back is not None:
            target_dt = _dt.datetime.fromtimestamp(now / 1000.0).date() + _dt.timedelta(days=day_back)
            day_iso = target_dt.strftime("%Y-%m-%d")
            day_label = {0: "今天", -1: "昨天", -2: "前天"}.get(day_back, day_iso)
            diary = store.get_diary(day_iso)
            if diary:
                txt = f"【{day_label}（{target_dt.month}/{target_dt.day}）の終わりに、あなた自身が書いた日記】\n{diary}"
                return {"text": txt, "lines": 1, "focus": 1, "diary": 1, "used_seqs": used_seqs}

            start_ms = int(_dt.datetime.combine(target_dt, _dt.time.min).timestamp() * 1000)
            end_ms = start_ms + 86400 * 1000
            day_rows = [r for r in older if start_ms <= int(r["at_ms"]) < end_ms]
            if day_rows:
                step = max(1, len(day_rows) // cls.FOCUS_ROWS)
                sampled = day_rows[::step][: cls.FOCUS_ROWS]
                lines = [
                    f"【{day_label}（{target_dt.month}/{target_dt.day}）のやりとり（あなた自身の記憶）】"
                ]
                for r in sampled:
                    who = "彼" if r["role"] == "user" else "あなた"
                    body = r["text"] if r["role"] == "user" else (r["text"] or r["zh_text"])
                    lines.append(f"- [{cls._fmt_time(int(r['at_ms']))}] {who}: {cls._clip(body)}")
                    used_seqs.add(int(r["seq"]))
                return {"text": "\n".join(lines), "lines": len(sampled), "focus": 1, "diary": 0, "used_seqs": used_seqs}

        # Recent 6h window + past 3 days of her lines
        win_rows = [r for r in older if now - int(r["at_ms"]) <= cls.WINDOW_MS]
        if len(win_rows) < cls.WINDOW_MIN_ROWS:
            win_rows = older[-cls.WINDOW_MIN_ROWS :]
        win_rows = win_rows[-cls.WINDOW_MAX_ROWS :]

        sections: list[str] = []
        total_lines = 0
        if win_rows:
            buf = ["【この端末に残っている、もっと前に交わした言葉（新しいものが後ろ）】"]
            for r in win_rows:
                who = "彼" if r["role"] == "user" else "あなた"
                # Keep her Japanese line in transcript so language lock stays crisp
                body = r["text"]
                buf.append(f"- [{cls._fmt_time(int(r['at_ms']))}] {who}: {cls._clip(body)}")
                used_seqs.add(int(r["seq"]))
                total_lines += 1
            sections.append("\n".join(buf))

        today_date = _dt.datetime.fromtimestamp(now / 1000.0).date()
        hers_prev: list[str] = []
        for offset in range(1, cls.DAY_BACK + 1):
            d = today_date - _dt.timedelta(days=offset)
            s_ms = int(_dt.datetime.combine(d, _dt.time.min).timestamp() * 1000)
            e_ms = s_ms + 86400 * 1000
            day_hers = [
                r
                for r in older
                if r["role"] == "assistant" and s_ms <= int(r["at_ms"]) < e_ms and int(r["seq"]) not in used_seqs
            ]
            for r in day_hers[-cls.DAY_LINES :]:
                hers_prev.append(f"- [{d.month}/{d.day}] {cls._clip(r['text'])}")
                used_seqs.add(int(r["seq"]))
                total_lines += 1
        if hers_prev:
            sections.append("【あなたが前に自分から口にした言葉（覚えている範囲）】\n" + "\n".join(hers_prev))

        return {"text": "\n\n".join(sections), "lines": total_lines, "focus": 0, "diary": 0, "used_seqs": used_seqs}

    @classmethod
    def semantic_recall_fts(
        cls,
        store: BrainStore,
        query: str,
        exclude_seqs: set[int] | None = None,
        limit: int = 8,
    ) -> dict[str, Any]:
        """Lightweight SQLite FTS5 bigram recall (<1MB RAM) replacing 95MB BGE ONNX."""
        if not MemoryCue.needs_recall(query) and len((query or "").strip()) < 6:
            return {"text": "", "hits": 0}
        hits = store.search_events_fts(query, limit=limit, exclude_seqs=exclude_seqs)
        if not hits:
            return {"text": "", "hits": 0}
        lines = ["【過去の会話からの想起メモ】"]
        for r in hits:
            who = "彼" if r["role"] == "user" else "あなた"
            lines.append(f"- [{cls._fmt_time(int(r['at_ms']))}] {who}: {cls._clip(r['text'])}")
        return {"text": "\n".join(lines), "hits": len(hits)}
