"""Non-borrowing 4-bucket character budget (ported from MemoryBudget.java)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class MemoryBudget:
    FACTS = "事实"
    ACTIVE = "活跃"
    RECALL = "召回"
    CONTINUITY = "连续性"

    FACTS_CHARS = 1600
    ACTIVE_CHARS = 2600
    RECALL_CHARS = 3600
    CONTINUITY_CHARS = 700


@dataclass
class BucketBook:
    bucket: str
    cap: int
    used: int = 0
    clipped: bool = False
    why: str = ""

    def take(self, text: str) -> str:
        if not text:
            self.used = 0
            self.clipped = False
            self.why = ""
            return ""
        self.used = len(text)
        if self.used <= self.cap:
            self.clipped = False
            self.why = ""
            return text

        self.clipped = True
        cut = self.cap
        for idx in range(self.cap - 1, max(0, self.cap // 2), -1):
            if text[idx] in ("。", "\n", "；", "！", "？", ".", "!", "?"):
                cut = idx + 1
                break
        self.why = f"超过{self.bucket}桶上限（{self.cap} 字，原本 {self.used} 字）"
        return text[:cut] + "\n（这一桶只装到这儿）"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "bucket": self.bucket,
            "cap": self.cap,
            "used": self.used,
            "clipped": self.clipped,
        }
        if self.clipped:
            out["why"] = self.why
        return out


def budget_report(*books: BucketBook) -> dict[str, Any]:
    rows = [b.to_dict() for b in books if b is not None]
    return {
        "books": rows,
        "used": sum(r["used"] for r in rows),
        "clipped": sum(1 for r in rows if r["clipped"]),
    }
