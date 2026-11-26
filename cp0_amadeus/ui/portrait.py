"""Amadeus portrait stage: mood data-rain, 10-expression state machine, blink & audio lip-sync."""
from __future__ import annotations

from collections import deque
import json
from pathlib import Path
import time
import numpy as np
import pygame

from cp0_amadeus.ui import theme


# Mirrored from upstream assets/live2d.js (EMOTION_ALIAS & EMOTION_MAP)
EMOTION_ALIAS: dict[str, str] = {
    "happy": "smile",
    "joy": "joyful",
    "glad": "smile",
    "think": "thinking",
    "think1": "thinking",
    "tired": "sleepy",
    "sleepy1": "sleepy",
    "surprised": "surprise",
    "mad": "angry",
    "disgust": "disgusted",
    "excited1": "excited",
}

EMOTION_MAP: dict[str, str] = {
    "angry": "anger",
    "annoyed": "anger",
    "arms_crossed": "neutral",
    "blush": "shy",
    "calm": "neutral",
    "checking_device": "neutral",
    "chin_rest": "neutral",
    "disappointed": "sadness",
    "disgusted": "anger",
    "excited": "smile2",
    "explaining": "smile1",
    "flustered": "shy2",
    "forehead_palm": "unhappy",
    "hands_on_hips": "smile2",
    "happy": "joy",
    "helpless": "unhappy",
    "joyful": "joy",
    "neutral": "neutral",
    "normal": "neutral",
    "pissed": "anger",
    "sad": "sadness",
    "serious": "neutral",
    "shy": "shy",
    "sleepy": "unhappy",
    "smile": "joy",
    "smug": "smile2",
    "stretching": "smile1",
    "surprise": "surprise",
    "surprised": "surprise",
    "tea_cup": "smile1",
    "thinking": "neutral",
    "tired": "unhappy",
    "tsundere": "shy2",
    "waving": "joy",
    "winking": "joy",
    "working": "neutral",
    "breeze": "unhappy",
    "butterfly": "smile1",
    "gentle": "smile1",
    "sweet": "smile1",
    "tender": "smile1",
    "melancholy": "sadness",
    "wistful": "sadness",
}


def resolve_expression(tag: str) -> str:
    s = (tag or "normal").lower().strip()
    for suffix in ("_speaking1", "_speaking", "_in", "_loop", "_out", "-in", "-loop", "-out"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    s = EMOTION_ALIAS.get(s, s)
    return EMOTION_MAP.get(s, "neutral")


def _chroma_clean_white_bg(surf: pygame.Surface) -> pygame.Surface:
    """Flood-fill remove outer white background from JPEG portrait with soft alpha edge."""
    w, h = surf.get_size()
    rgba = pygame.Surface((w, h), pygame.SRCALPHA, 32)
    rgba.blit(surf, (0, 0))
    rgb = pygame.surfarray.pixels3d(rgba)
    alpha = pygame.surfarray.pixels_alpha(rgba)

    visited = np.zeros((w, h), dtype=bool)
    is_bright = (rgb[:, :, 0] > 234) & (rgb[:, :, 1] > 234) & (rgb[:, :, 2] > 234)
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if is_bright[x, y] and not visited[x, y]:
                visited[x, y] = True
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if is_bright[x, y] and not visited[x, y]:
                visited[x, y] = True
                q.append((x, y))

    while q:
        cx, cy = q.popleft()
        alpha[cx, cy] = 0
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h and not visited[nx, ny] and is_bright[nx, ny]:
                visited[nx, ny] = True
                q.append((nx, ny))

    # Feather 1-px border around transparent pixels to soften JPEG halos
    near_bg = np.zeros((w, h), dtype=bool)
    near_bg[1:, :] |= visited[:-1, :]
    near_bg[:-1, :] |= visited[1:, :]
    near_bg[:, 1:] |= visited[:, :-1]
    near_bg[:, :-1] |= visited[:, 1:]
    edge = near_bg & (~visited) & (rgb[:, :, 0] > 205) & (rgb[:, :, 1] > 205) & (rgb[:, :, 2] > 205)
    alpha[edge] = 110

    del rgb
    del alpha
    return rgba


class AmadeusPortraitEngine:
    """Renders Steins;Gate 0 Amadeus digital background + expression/lip-sync portrait."""

    def __init__(self, assets_dir: Path, packs_dir: Path | None = None, pack_name: str = "default") -> None:
        self.assets_dir = Path(assets_dir)
        self.packs_dir = Path(packs_dir) if packs_dir else (self.assets_dir / "portraits")
        self.pack_name = pack_name
        self.box_w = 94
        self.box_h = 118

        self.current_tag = "neutral"
        self.expression = "neutral"
        self.mouth_level = 0.0
        self._smooth_mouth = 0.0
        self._last_blink = time.monotonic()
        self._blinking = False
        self._rain_phase = 0

        self._sprites: dict[str, pygame.Surface] = {}
        self._base_portrait: pygame.Surface | None = None
        self._rain_cols = [((i * 19 + 7) % 100) for i in range(18)]
        self._load_pack(pack_name)

    def _load_pack(self, pack_name: str) -> None:
        self._sprites.clear()
        self._base_portrait = None
        cand_dirs = [
            self.packs_dir / pack_name,
            self.assets_dir / "portraits" / pack_name,
            self.assets_dir / "portraits",
        ]
        for d in cand_dirs:
            if not d.is_dir():
                continue
            # Check for multi-expression PNG sprite pack first
            found_any = False
            for exp in (
                "neutral", "shy", "shy2", "joy", "smile1", "smile2",
                "anger", "sadness", "unhappy", "surprise",
            ):
                for suffix in ("", "_mouth1", "_mouth2", "_blink"):
                    p = d / f"{exp}{suffix}.png"
                    if p.exists():
                        try:
                            loaded = pygame.image.load(str(p))
                            rgba = pygame.Surface(loaded.get_size(), pygame.SRCALPHA, 32)
                            rgba.blit(loaded, (0, 0))
                            surf = pygame.transform.smoothscale(rgba, (self.box_w, self.box_h))
                            self._sprites[f"{exp}{suffix}"] = surf
                            found_any = True
                        except Exception:
                            pass
            if found_any:
                return
            # Fallback to single base Kurisu portrait JPEG/PNG
            for fname in ("avatar-kurisu.jpg", "avatar.png", "portrait.png"):
                p = d / fname
                if p.exists():
                    try:
                        raw = pygame.image.load(str(p))
                        cleaned = _chroma_clean_white_bg(raw)
                        size = max(self.box_w, self.box_h - 4)
                        self._base_portrait = pygame.transform.smoothscale(cleaned, (size, size))
                        return
                    except Exception:
                        pass

    def set_emotion(self, tag: str) -> None:
        self.current_tag = tag or "neutral"
        self.expression = resolve_expression(tag)

    def update(self, mouth_target: float, dt: float = 0.04) -> bool:
        """Advance lip-sync smoothing, blink timer & rain drift; returns True if visual state changed."""
        changed = False
        target = max(0.0, min(1.0, mouth_target))
        k = 1.0 - np.exp(-dt / (0.055 if target > self._smooth_mouth else 0.12))
        nxt = float(self._smooth_mouth + (target - self._smooth_mouth) * k)
        if abs(nxt - self._smooth_mouth) > 0.015 or (target == 0.0 and self._smooth_mouth > 0.0):
            self._smooth_mouth = 0.0 if (target == 0.0 and nxt < 0.03) else nxt
            changed = True

        now = time.monotonic()
        elapsed = now - self._last_blink
        if not self._blinking and elapsed >= 3.4:
            self._blinking = True
            self._last_blink = now
            changed = True
        elif self._blinking and elapsed >= 0.14:
            self._blinking = False
            self._last_blink = now
            changed = True

        if target > 0.02 or self._blinking:
            self._rain_phase = (self._rain_phase + 1) % 1000
            changed = True
        return changed

    def mood_colors(self) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
        return theme.MOOD_PALETTE.get(self.expression, (theme.BG_COLOR, theme.ACCENT))

    def draw_backdrop(self, canvas: pygame.Surface, rect: pygame.Rect) -> None:
        bg_col, accent = self.mood_colors()
        pygame.draw.rect(canvas, bg_col, rect)
        # Subtle cyber coordinate grid
        grid_col = (
            min(255, bg_col[0] + 12),
            min(255, bg_col[1] + 28),
            min(255, bg_col[2] + 28),
        )
        for gx in range(rect.x, rect.right, 16):
            pygame.draw.line(canvas, grid_col, (gx, rect.y), (gx, rect.bottom))
        for gy in range(rect.y, rect.bottom, 16):
            pygame.draw.line(canvas, grid_col, (rect.x, gy), (rect.right, gy))
        # Subtle falling data-rain bars along background
        rain_col = (
            max(0, accent[0] // 4),
            max(0, accent[1] // 4),
            max(0, accent[2] // 4),
        )
        for idx, offset in enumerate(self._rain_cols):
            rx = rect.x + 6 + idx * 18
            if rx >= rect.right - 4:
                break
            ry = rect.y + ((offset + self._rain_phase * (2 + (idx % 3))) % max(1, rect.height - 16))
            pygame.draw.line(canvas, rain_col, (rx, ry), (rx, min(rect.bottom - 2, ry + 10)), 1)

    def draw_portrait(self, canvas: pygame.Surface, rect: pygame.Rect, fonts: object | None = None) -> None:
        _, accent = self.mood_colors()
        pygame.draw.rect(canvas, theme.SURFACE, rect, border_radius=4)
        pygame.draw.rect(canvas, accent, rect, 1, border_radius=4)

        # Corner Amadeus HUD brackets
        c_len = 7
        for (cx, cy, dx, dy) in (
            (rect.x + 2, rect.y + 2, 1, 1),
            (rect.right - 3, rect.y + 2, -1, 1),
            (rect.x + 2, rect.bottom - 3, 1, -1),
            (rect.right - 3, rect.bottom - 3, -1, -1),
        ):
            pygame.draw.line(canvas, theme.ACCENT_CYAN, (cx, cy), (cx + dx * c_len, cy), 1)
            pygame.draw.line(canvas, theme.ACCENT_CYAN, (cx, cy), (cx, cy + dy * c_len), 1)

        bob_y = -1 if self._smooth_mouth > 0.25 else 0
        # 1) Multi-sprite PNG pack path
        if self._sprites:
            exp = self.expression if self.expression in self._sprites else "neutral"
            key = exp
            if self._blinking and f"{exp}_blink" in self._sprites:
                key = f"{exp}_blink"
            elif self._smooth_mouth > 0.50 and f"{exp}_mouth2" in self._sprites:
                key = f"{exp}_mouth2"
            elif self._smooth_mouth > 0.12 and f"{exp}_mouth1" in self._sprites:
                key = f"{exp}_mouth1"
            spr = self._sprites.get(key) or next(iter(self._sprites.values()))
            canvas.blit(spr, (rect.x + (rect.width - spr.get_width()) // 2, rect.y + 2 + bob_y))
            return

        # 2) Base Kurisu portrait path with procedural expression/blink/mouth overlay
        if self._base_portrait is not None:
            inner = rect.inflate(-4, -4)
            old_clip = canvas.get_clip()
            canvas.set_clip(inner)
            px = rect.x + (rect.width - self._base_portrait.get_width()) // 2
            py = rect.y + 3 + bob_y
            canvas.blit(self._base_portrait, (px, py))

            pw = self._base_portrait.get_width()
            ph = self._base_portrait.get_height()
            cx = px + pw // 2
            mouth_cx = px + round(pw * 0.510)

            # Subtle anime cheek blush for shy / shy2
            if self.expression in ("shy", "shy2"):
                blush = pygame.Surface((14, 5), pygame.SRCALPHA)
                alpha_val = 65 if self.expression == "shy2" else 42
                pygame.draw.ellipse(blush, (255, 118, 148, alpha_val), (0, 0, 14, 5))
                canvas.blit(blush, (mouth_cx - 22, py + round(ph * 0.56)))
                canvas.blit(blush, (mouth_cx + 8, py + round(ph * 0.56)))

            # Natural blink lids aligned to iris center
            if self._blinking:
                ey = py + round(ph * 0.480)
                pygame.draw.line(canvas, (72, 48, 42), (mouth_cx - 21, ey), (mouth_cx - 8, ey), 2)
                pygame.draw.line(canvas, (72, 48, 42), (mouth_cx + 8, ey), (mouth_cx + 21, ey), 2)

            # Audio-driven lip sync overlay aligned precisely to y=184/256 (0.719)
            mouth_y = py + round(ph * 0.720)
            if self._smooth_mouth > 0.10:
                # Mask the static closed-mouth dark line before drawing open lips
                mask_rect = pygame.Rect(mouth_cx - 5, mouth_y - 1, 10, 3)
                pygame.draw.ellipse(canvas, (248, 224, 202), mask_rect)
                open_h = 2 + round(self._smooth_mouth * 3.5)
                open_w = 5 + round(self._smooth_mouth * 3.0)
                mouth_rect = pygame.Rect(mouth_cx - open_w // 2, mouth_y - 1, open_w, open_h)
                pygame.draw.ellipse(canvas, (132, 62, 66), mouth_rect)
                if open_w >= 5 and open_h >= 3:
                    pygame.draw.ellipse(canvas, (216, 134, 134), mouth_rect.inflate(-2, -1))
            elif self.expression in ("joy", "smile1", "smile2"):
                pygame.draw.arc(canvas, (120, 62, 62), (mouth_cx - 5, mouth_y - 2, 10, 4), 3.3, 6.1, 1)

            canvas.set_clip(old_clip)

            # Expression micro-emblem top-right of portrait
            if self.expression == "anger":
                vx, vy = rect.right - 14, rect.y + 8
                pygame.draw.line(canvas, theme.DANGER, (vx, vy), (vx + 5, vy + 5), 2)
                pygame.draw.line(canvas, theme.DANGER, (vx + 5, vy), (vx, vy + 5), 2)
            elif self.expression == "surprise":
                pygame.draw.line(canvas, theme.WARNING, (rect.right - 10, rect.y + 7), (rect.right - 10, rect.y + 14), 2)
                pygame.draw.circle(canvas, theme.WARNING, (rect.right - 10, rect.y + 17), 1)
            return

        # 3) Clean geometric cyber Amadeus silhouette if no image file exists
        cx, cy = rect.centerx, rect.centery - 6 + bob_y
        pygame.draw.circle(canvas, accent, (cx, cy), 24, 1)
        pygame.draw.circle(canvas, theme.ACCENT_CYAN, (cx, cy), 18, 1)
        mouth_h = max(2, int(2 + self._smooth_mouth * 10))
        pygame.draw.rect(canvas, theme.TEXT_PRIMARY, (cx - 9, cy + 5, 18, mouth_h), border_radius=2)
