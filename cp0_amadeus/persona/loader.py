"""Persona baseline loader & user delta notes (ported from BrainIdentity / SyncRules)."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Any


PERSONA_DIR = Path(__file__).resolve().parent
NOTES_MAX_CHARS = 2400
NOTES_MAX_COUNT = 24


@dataclass
class PersonaDoc:
    character_id: str = "kurisu"
    ui_name: str = "牧瀬 紅莉栖"
    language: str = "zh"
    baseline_text: str = ""
    voice: str = "牧瀬紅莉栖"
    prompt_version: str = "cp0-amadeus-v0.1"
    notes: list[dict[str, Any]] = field(default_factory=list)

    def effective_text(self) -> str:
        text = self.baseline_text.strip()
        active_notes = [n for n in self.notes if not n.get("dropped")]
        if active_notes:
            lines = "\n".join(f"- {n.get('text', '').strip()}" for n in active_notes if n.get("text", "").strip())
            if lines:
                text = f"{text}\n\n【补充自我认知笔记】\n{lines}"
        return text

    def sha256(self) -> str:
        payload = json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "character_id": self.character_id,
            "ui_name": self.ui_name,
            "language": self.language,
            "baseline_text": self.baseline_text,
            "voice": self.voice,
            "prompt_version": self.prompt_version,
            "notes": list(self.notes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PersonaDoc:
        return cls(
            character_id=str(data.get("character_id", "kurisu")),
            ui_name=str(data.get("ui_name", "牧瀬 紅莉栖")),
            language=str(data.get("language", "zh")),
            baseline_text=str(data.get("baseline_text", "")),
            voice=str(data.get("voice", "牧瀬紅莉栖")),
            prompt_version=str(data.get("prompt_version", "cp0-amadeus-v0.1")),
            notes=list(data.get("notes", [])),
        )


def load_persona_bundle(lang: str = "zh", custom_dir: Path | None = None) -> PersonaDoc:
    """Load persona baseline text from zh.txt / ja.txt / en.txt."""
    code = lang if lang in ("zh", "ja", "en") else "zh"
    search_dirs = [d for d in (custom_dir, PERSONA_DIR) if d is not None]
    text = ""
    for d in search_dirs:
        cand = Path(d) / f"{code}.txt"
        if cand.exists():
            text = cand.read_text(encoding="utf-8", errors="replace").strip()
            break
    if not text:
        fallback = PERSONA_DIR / "zh.txt"
        if fallback.exists():
            text = fallback.read_text(encoding="utf-8", errors="replace").strip()
    return PersonaDoc(
        character_id="kurisu",
        ui_name="牧瀬 紅莉栖",
        language=code,
        baseline_text=text,
        voice="牧瀬紅莉栖",
    )
