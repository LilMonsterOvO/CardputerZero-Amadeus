"""Convert user-provided 10-expression portrait PNGs into a CardputerZero 320x170 portrait pack."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
from PIL import Image


EXPRESSIONS = (
    "neutral", "shy", "shy2", "joy", "smile1", "smile2",
    "anger", "sadness", "unhappy", "surprise",
)


def import_pack(src_dir: Path, dst_dir: Path, name: str, size: tuple[int, int] = (94, 118)) -> Path:
    pack_dir = dst_dir / name
    pack_dir.mkdir(parents=True, exist_ok=True)
    found: list[str] = []
    for p in sorted(src_dir.glob("*.png")):
        stem = p.stem.lower()
        base = stem.split("_")[0]
        if base in EXPRESSIONS:
            img = Image.open(p).convert("RGBA")
            img.thumbnail(size, Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", size, (0, 0, 0, 0))
            canvas.paste(img, ((size[0] - img.width) // 2, size[1] - img.height))
            out_file = pack_dir / p.name.lower()
            canvas.save(out_file, "PNG")
            found.append(out_file.name)
    for fallback_name in ("avatar-kurisu.jpg", "avatar.png", "portrait.png"):
        cand = src_dir / fallback_name
        if cand.exists():
            shutil.copy2(cand, pack_dir / fallback_name)
            found.append(fallback_name)
    manifest = {"name": name, "files": found}
    (pack_dir / "pack.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return pack_dir


def main() -> None:
    ap = argparse.ArgumentParser(description="Import custom expression PNG pack for Amadeus Zero")
    ap.add_argument("src", type=Path, help="Folder containing neutral.png, shy.png, joy.png, etc.")
    ap.add_argument("--name", default="custom", help="Pack name")
    ap.add_argument(
        "--dest",
        type=Path,
        default=Path.home() / ".config" / "cp0-amadeus" / "packs",
        help="Destination packs directory",
    )
    args = ap.parse_args()
    out = import_pack(args.src, args.dest, args.name)
    print(f"Imported portrait pack to: {out}")


if __name__ == "__main__":
    main()
