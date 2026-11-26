"""Steins;Gate 0 Amadeus teal-black palette & cp0-keys 320x170 layout geometry."""
from __future__ import annotations

SCREEN_W = 320
SCREEN_H = 170

HEADER_H = 16
NAVBAR_H = 26
CONTENT_TOP = HEADER_H
CONTENT_BOTTOM = SCREEN_H - NAVBAR_H  # 144
CONTENT_H = CONTENT_BOTTOM - CONTENT_TOP  # 128 px

# cp0-keys spec: bottom 5 key-aligned actions mapped to keys 4..8
NAV_CENTERS_X = (49, 105, 161, 217, 273)
NAV_ICON_Y = 153
NAV_KEYS_LABELS = ("4", "5", "6", "7", "8")

# Mirrored from upstream assets/amadeus-theme.css (:root)
BG_COLOR = (6, 17, 22)          # #061116
SURFACE = (10, 29, 34)          # #0A1D22
SURFACE_ALT = (13, 37, 42)      # #0D252A
NAV_BG = (8, 22, 27)
GRID_COLOR = (18, 56, 58)
BORDER_COLOR = (36, 108, 102)
BORDER_STRONG = (72, 188, 170)

TEXT_PRIMARY = (212, 248, 239)  # #D4F8EF
TEXT_MUTED = (149, 197, 186)    # #95C5BA
TEXT_FAINT = (101, 147, 137)    # #659389

ACCENT = (36, 140, 126)         # #248C7E
ACCENT_BRIGHT = (47, 169, 150)  # #2FA996
ACCENT_CYAN = (105, 230, 214)
SUCCESS = (145, 240, 193)       # #91F0C1
WARNING = (255, 214, 154)       # #FFD69A
DANGER = (255, 154, 168)        # #FF9AA8
ROSE = (255, 176, 200)
BLUE_MOOD = (111, 184, 255)
ON_ACCENT = (3, 20, 24)         # #031418

MOOD_PALETTE = {
    "neutral": (BG_COLOR, ACCENT),
    "calm": (BG_COLOR, ACCENT),
    "thinking": ((7, 20, 28), ACCENT_CYAN),
    "happy": ((8, 26, 24), SUCCESS),
    "joy": ((8, 26, 24), SUCCESS),
    "smile1": ((8, 24, 24), ACCENT_BRIGHT),
    "smile2": ((8, 26, 24), SUCCESS),
    "shy": ((22, 15, 26), ROSE),
    "shy2": ((28, 16, 30), ROSE),
    "anger": ((30, 11, 18), DANGER),
    "sadness": ((9, 18, 34), BLUE_MOOD),
    "unhappy": ((10, 20, 32), BLUE_MOOD),
    "surprise": ((8, 26, 32), WARNING),
}
