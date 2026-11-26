"""Lightweight 46-key Pinyin candidate bar & ASCII/Chinese text input controller."""
from __future__ import annotations

import json
from pathlib import Path
import pygame


_DEFAULT_DATA_PATH = Path(__file__).resolve().parents[2] / "assets" / "data" / "pinyin_mini.json"


class MiniPinyinIME:
    """Zero-dependency offline Pinyin input bar (~15 KB lexicon, < 200 KB RAM)."""

    def __init__(self, data_path: Path | None = None) -> None:
        self.data_path = data_path or _DEFAULT_DATA_PATH
        self.lexicon: dict[str, str] = {}
        self.active = False
        self.mode_pinyin = True  # Toggle between Pinyin (CN) and Direct (EN) via TAB
        self.text = ""
        self.pinyin_buf = ""
        self.page = 0
        self._load()

    def _load(self) -> None:
        if self.data_path.exists():
            try:
                raw = json.loads(self.data_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.lexicon = {str(k).lower(): str(v) for k, v in raw.items()}
            except Exception:
                self.lexicon = {}

    def open(self, initial: str = "", pinyin: bool = True) -> None:
        self.active = True
        self.mode_pinyin = pinyin
        self.text = initial
        self.pinyin_buf = ""
        self.page = 0

    def close(self) -> None:
        self.active = False
        self.pinyin_buf = ""
        self.page = 0

    def _split_head_syllable(self, py: str) -> tuple[str, str]:
        """Return (matched_syllable, remaining_pinyin) using longest-prefix match."""
        s = (py or "").lower().strip()
        if not s:
            return "", ""
        if s in self.lexicon:
            return s, ""
        for end in range(min(len(s), 6), 0, -1):
            sub = s[:end]
            if sub in self.lexicon:
                return sub, s[end:]
        return "", s

    def lookup(self, py: str) -> list[str]:
        s = (py or "").lower().strip()
        if not s:
            return []
        head, _ = self._split_head_syllable(s)
        if head:
            return list(self.lexicon[head])
        # Prefix match fallback while typing incomplete syllable like 'zh'
        cands: list[str] = []
        seen: set[str] = set()
        for k, chars in self.lexicon.items():
            if k.startswith(s):
                for ch in chars:
                    if ch not in seen:
                        seen.add(ch)
                        cands.append(ch)
                    if len(cands) >= 18:
                        return cands
        return cands

    def _commit_candidate(self, char_choice: str) -> None:
        head, rest = self._split_head_syllable(self.pinyin_buf)
        self.text += char_choice
        self.pinyin_buf = rest if head else ""
        self.page = 0

    def candidates_page(self, page_size: int = 6) -> list[str]:
        all_c = self.lookup(self.pinyin_buf)
        start = self.page * page_size
        return all_c[start : start + page_size]

    def handle_key(self, key: int, char: str = "") -> str | None:
        """Process key; returns committed text string if user pressed Enter to submit, else None."""
        if not self.active:
            return None

        if key == pygame.K_TAB:
            if self.pinyin_buf:
                self.text += self.pinyin_buf
                self.pinyin_buf = ""
                self.page = 0
            self.mode_pinyin = not self.mode_pinyin
            return None

        if key == pygame.K_ESCAPE:
            if self.pinyin_buf:
                self.pinyin_buf = ""
                self.page = 0
                return None
            self.close()
            return ""  # Empty string signals cancelled

        if key == pygame.K_BACKSPACE:
            if self.pinyin_buf:
                self.pinyin_buf = self.pinyin_buf[:-1]
                self.page = 0
            else:
                self.text = self.text[:-1]
            return None

        if key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if self.pinyin_buf:
                cands = self.candidates_page()
                if cands:
                    self._commit_candidate(cands[0])
                else:
                    self.text += self.pinyin_buf
                    self.pinyin_buf = ""
                    self.page = 0
                return None
            out = self.text.strip()
            self.text = ""
            self.close()
            return out

        if self.mode_pinyin and self.pinyin_buf:
            if char in ("1", "2", "3", "4", "5", "6"):
                idx = int(char) - 1
                cands = self.candidates_page()
                if idx < len(cands):
                    self._commit_candidate(cands[idx])
                return None
            if key == pygame.K_SPACE:
                cands = self.candidates_page()
                if cands:
                    self._commit_candidate(cands[0])
                else:
                    self.text += self.pinyin_buf
                    self.pinyin_buf = ""
                    self.page = 0
                return None
            if char in ("=", ".", "]") or key == pygame.K_RIGHT:
                all_c = self.lookup(self.pinyin_buf)
                if (self.page + 1) * 6 < len(all_c):
                    self.page += 1
                return None
            if char in ("-", ",", "[") or key == pygame.K_LEFT:
                if self.page > 0:
                    self.page -= 1
                return None

        if self.mode_pinyin and char and "a" <= char.lower() <= "z":
            if len(self.pinyin_buf) < 10:
                self.pinyin_buf += char.lower()
                self.page = 0
            return None

        if char and char.isprintable():
            if len(self.text) < 240:
                self.text += char
        return None
