"""Configuration loader/saver with DeepSeek preset and zero-leak secret masking."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "mode": "standalone",  # "standalone" | "desktop"
    "llm": {
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "api_key": "",
        "thinking_mode": "auto",  # "auto" | "always" | "never"
        "web_search": False,
        "temperature": 0.85,
        "timeout_sec": 45,
    },
    "tts": {
        "provider": "fish",  # "fish" | "qwen" | "openai" | "desktop" | "off"
        "emotion": "tsundere",
        "fish": {
            "url": "wss://api.fish.audio/v1/tts/live",
            "model": "s2.1-pro-free",
            "voice_id": "",
            "api_key": "",
            "latency": "low",
            "speed": 1.0,
        },
        "qwen": {
            "base_url": "https://dashscope.aliyuncs.com/api/v1",
            "model": "qwen3-tts-flash",
            "voice_id": "Cherry",
            "api_key": "",
        },
        "openai": {
            "base_url": "https://api.openai.com/v1",
            "model": "tts-1",
            "voice": "alloy",
            "api_key": "",
        },
    },
    "stt": {
        "provider": "openai",  # "qwen" | "openai" | "desktop" | "off"
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "FunAudioLLM/SenseVoiceSmall",
        "qwen_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen_model": "qwen3-asr-flash",
        "language": "zh",
        "api_key": "",
    },
    "desktop": {
        "base_url": "",
        "token": "",
    },
    "persona": {
        "language": "zh",  # "zh" | "ja" | "en"
        "bilingual_lock": False,
        "night_mode": False,
        "voice_desc": "牧瀬紅莉栖",
    },
    "audio": {
        "ptt_mode": "hold",  # "hold" | "toggle"
        "sample_rate": 16000,
        "input_device": "auto",
        "output_device": "auto",
        "volume": 0.85,
        "ring_chime": True,
    },
    "ui": {
        "language": "zh",  # "zh" | "en"
        "scale": 3,
        "show_japanese": False,
        "pack": "default",
        "web_input_port": 18765,
        "web_input_autostart": True,
    },
}


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def mask_secret(val: str) -> str:
    s = (val or "").strip()
    if not s:
        return "未配置"
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"


def default_config_dir() -> Path:
    env_dir = os.environ.get("CP0_AMADEUS_HOME", "").strip()
    if env_dir:
        return Path(env_dir)
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        return Path(xdg) / "cp0-amadeus"
    return Path.home() / ".config" / "cp0-amadeus"


@dataclass
class ConfigStore:
    config_dir: Path = field(default_factory=default_config_dir)
    data: dict[str, Any] = field(default_factory=lambda: deepcopy(DEFAULT_CONFIG))

    def __post_init__(self) -> None:
        self.config_dir = Path(self.config_dir)
        self.config_path = self.config_dir / "config.json"
        self.db_path = self.config_dir / "brain.db"
        self.packs_dir = self.config_dir / "packs"
        self.load()

    def load(self) -> dict[str, Any]:
        loaded: dict[str, Any] = {}
        if self.config_path.exists():
            try:
                loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    loaded = {}
            except Exception:
                loaded = {}
        self.data = deep_merge(DEFAULT_CONFIG, loaded)
        self._apply_env_overrides()
        return self.data

    def _apply_env_overrides(self) -> None:
        env_map = {
            ("llm", "api_key"): os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("CP0_AMADEUS_LLM_KEY"),
            ("llm", "base_url"): os.environ.get("CP0_AMADEUS_LLM_BASE"),
            ("llm", "model"): os.environ.get("CP0_AMADEUS_LLM_MODEL"),
            ("tts", "fish", "api_key"): os.environ.get("FISH_API_KEY"),
            ("tts", "fish", "voice_id"): os.environ.get("FISH_VOICE_ID"),
            ("tts", "qwen", "api_key"): os.environ.get("QWEN_API_KEY") or os.environ.get("DASHSCOPE_API_KEY"),
            ("stt", "api_key"): os.environ.get("CP0_AMADEUS_STT_KEY") or os.environ.get("SILICONFLOW_API_KEY"),
        }
        for path, val in env_map.items():
            if val and not str(self.get(*path, default="")).strip():
                self.set(*path, value=val.strip(), save=False)
        qwen_env = os.environ.get("QWEN_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
        if qwen_env and self.get("llm", "provider", default="deepseek") == "qwen":
            if not str(self.get("llm", "api_key", default="")).strip():
                self.set("llm", "api_key", value=qwen_env.strip(), save=False)

    def effective_llm_api_key(self) -> str:
        key = str(self.get("llm", "api_key", default="")).strip()
        if key:
            return key
        if str(self.get("llm", "provider", default="")).strip().lower() == "qwen":
            return str(self.get("tts", "qwen", "api_key", default="")).strip()
        return ""

    def apply_preset(self, preset: str, save: bool = True) -> None:
        name = (preset or "").strip().lower()
        if name == "qwen":
            self.set("llm", "provider", value="qwen", save=False)
            self.set("llm", "base_url", value="https://dashscope.aliyuncs.com/compatible-mode/v1", save=False)
            cur_llm_m = str(self.get("llm", "model", default="")).strip().lower()
            if not cur_llm_m or cur_llm_m.startswith("deepseek"):
                self.set("llm", "model", value="qwen-plus", save=False)
            self.set("tts", "provider", value="qwen", save=False)
            self.set("stt", "provider", value="qwen", save=False)
        elif name == "deepseek-qwen":
            self.set("llm", "provider", value="deepseek", save=False)
            self.set("llm", "base_url", value="https://api.deepseek.com/v1", save=False)
            cur_llm_m = str(self.get("llm", "model", default="")).strip().lower()
            if not cur_llm_m or cur_llm_m.startswith("qwen"):
                self.set("llm", "model", value="deepseek-chat", save=False)
            self.set("tts", "provider", value="qwen", save=False)
            self.set("stt", "provider", value="qwen", save=False)
        elif name == "deepseek-fish":
            self.set("llm", "provider", value="deepseek", save=False)
            self.set("llm", "base_url", value="https://api.deepseek.com/v1", save=False)
            cur_llm_m = str(self.get("llm", "model", default="")).strip().lower()
            if not cur_llm_m or cur_llm_m.startswith("qwen"):
                self.set("llm", "model", value="deepseek-chat", save=False)
            self.set("tts", "provider", value="fish", save=False)
            self.set("stt", "provider", value="openai", save=False)
        else:
            raise ValueError(f"Unknown preset: {preset}")
        if save:
            self.save()

    def save(self) -> Path:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return self.config_path

    def get(self, *keys: str, default: Any = None) -> Any:
        cur: Any = self.data
        for k in keys:
            if not isinstance(cur, dict) or k not in cur:
                return default
            cur = cur[k]
        return cur

    def set(self, *keys: str, value: Any, save: bool = True) -> None:
        cur = self.data
        for k in keys[:-1]:
            if k not in cur or not isinstance(cur[k], dict):
                cur[k] = {}
            cur = cur[k]
        cur[keys[-1]] = value
        if save:
            self.save()

    def readiness_summary(self) -> dict[str, Any]:
        mode = self.get("mode", default="standalone")
        if mode == "desktop":
            d_ok = bool(str(self.get("desktop", "base_url", default="")).strip())
            return {
                "mode": "desktop",
                "llm_ok": d_ok,
                "tts_ok": d_ok,
                "stt_ok": d_ok,
                "tts_provider": "desktop",
                "stt_provider": "desktop",
            }
        llm_ok = bool(
            str(self.get("llm", "base_url", default="")).strip()
            and str(self.get("llm", "model", default="")).strip()
            and self.effective_llm_api_key()
        )
        tts_prov = self.get("tts", "provider", default="fish")
        tts_ok = False
        if tts_prov == "fish":
            tts_ok = all(
                bool(str(self.get("tts", "fish", f, default="")).strip())
                for f in ("url", "voice_id", "api_key")
            )
        elif tts_prov == "qwen":
            tts_ok = all(
                bool(str(self.get("tts", "qwen", f, default="")).strip())
                for f in ("model", "voice_id", "api_key")
            )
        elif tts_prov == "openai":
            tts_ok = all(
                bool(str(self.get("tts", "openai", f, default="")).strip())
                for f in ("base_url", "model", "api_key")
            )
        stt_prov = self.get("stt", "provider", default="openai")
        stt_ok = False
        if stt_prov == "qwen":
            q_key = str(
                self.get("stt", "api_key", default="")
                or self.get("tts", "qwen", "api_key", default="")
            ).strip()
            q_base = str(self.get("stt", "qwen_base_url", default="")).strip()
            q_model = str(self.get("stt", "qwen_model", default="")).strip()
            stt_ok = bool(q_key and q_base and q_model)
        elif stt_prov == "openai":
            stt_ok = all(
                bool(str(self.get("stt", f, default="")).strip())
                for f in ("base_url", "model", "api_key")
            )
        return {
            "mode": "standalone",
            "llm_ok": llm_ok,
            "tts_ok": tts_ok,
            "stt_ok": stt_ok,
            "tts_provider": tts_prov,
            "stt_provider": stt_prov,
        }
