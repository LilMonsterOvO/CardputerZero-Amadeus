"""Build or refresh Steins;Gate 0 Amadeus 256x256 and 100x100 PNG icons for CardputerZero."""
from __future__ import annotations

import math
from pathlib import Path
import numpy as np
import pygame


def apply_rounded_alpha(surf: pygame.Surface) -> pygame.Surface:
    sz = surf.get_width()
    rgba = pygame.Surface((sz, sz), pygame.SRCALPHA, 32)
    rgba.blit(surf, (0, 0))
    r = max(12.0, sz / 6.8)
    yy, xx = np.mgrid[0:sz, 0:sz]
    dx = np.maximum(0.0, np.maximum(r - 0.5 - xx, xx - (sz - r - 0.5)))
    dy = np.maximum(0.0, np.maximum(r - 0.5 - yy, yy - (sz - r - 0.5)))
    dist = np.hypot(dx, dy) - (r - 0.5)
    alpha_mask = np.clip(1.0 - dist, 0.0, 1.0)
    a = pygame.surfarray.pixels_alpha(rgba)
    a[:] = (alpha_mask.T * 255.0).astype(np.uint8)
    del a
    return rgba


def build_from_master(master_path: Path, size: int, out_path: Path) -> None:
    raw = pygame.image.load(str(master_path))
    scaled = pygame.transform.smoothscale(raw, (size, size))
    rgba = apply_rounded_alpha(scaled)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pygame.image.save(rgba, str(out_path))


def build_fallback_emblem(size: int, out_path: Path) -> None:
    surf = pygame.Surface((size, size), pygame.SRCALPHA, 32)
    surf.fill((8, 20, 24, 255))
    cx, cy = size // 2, size // 2
    r_ring = int(size * 0.41)
    pygame.draw.circle(surf, (58, 224, 206, 255), (cx, cy), r_ring, max(2, size // 55))
    pygame.draw.circle(surf, (24, 96, 98, 255), (cx, cy), int(size * 0.36), max(1, size // 90))
    # Stylized 'A' crest + central crimson double-helix
    pts = [
        (cx, int(size * 0.24)),
        (int(size * 0.26), int(size * 0.72)),
        (int(size * 0.34), int(size * 0.72)),
        (cx, int(size * 0.38)),
        (int(size * 0.66), int(size * 0.72)),
        (int(size * 0.74), int(size * 0.72)),
    ]
    pygame.draw.polygon(surf, (78, 208, 200, 255), pts)
    pygame.draw.rect(surf, (78, 208, 200, 255), (int(size * 0.32), int(size * 0.56), int(size * 0.42), max(4, size // 22)))
    for i in range(int(size * 0.20), int(size * 0.80), max(2, size // 40)):
        t = (i - size * 0.20) / (size * 0.60)
        amp = size * 0.055
        x1 = int(cx + math.sin(t * math.pi * 4) * amp)
        x2 = int(cx - math.sin(t * math.pi * 4) * amp)
        pygame.draw.line(surf, (215, 62, 68, 255), (x1, i), (x2, i), max(1, size // 90))
        pygame.draw.circle(surf, (240, 86, 92, 255), (x1, i), max(2, size // 80))
        pygame.draw.circle(surf, (240, 86, 92, 255), (x2, i), max(2, size // 80))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pygame.image.save(apply_rounded_alpha(surf), str(out_path))


if __name__ == "__main__":
    import sys

    pygame.display.init()
    root = Path(__file__).resolve().parents[1]
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    for sz in (256, 100):
        dest = root / "assets" / f"icon_{sz}.png"
        if src and src.is_file():
            build_from_master(src, sz, dest)
        else:
            build_fallback_emblem(sz, dest)
    print("Generated Amadeus icons.")
