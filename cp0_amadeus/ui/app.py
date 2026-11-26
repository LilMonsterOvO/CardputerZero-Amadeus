"""Amadeus Zero 320x170 CardputerZero Native & PC UI Application."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import queue
import sys
import threading
import time
from typing import Any

import psutil
import pygame

from cp0_amadeus.audio.io import AudioEngine
from cp0_amadeus.config import ConfigStore, mask_secret
from cp0_amadeus.memory.continuity import BrainContinuity
from cp0_amadeus.memory.prompt import BilingualStreamParser, BrainPrompt
from cp0_amadeus.memory.store import BrainStore
from cp0_amadeus.net.companion import DesktopCompanion, WebInputServer
from cp0_amadeus.net.llm_client import LlmClient
from cp0_amadeus.net.route_check import check_endpoint
from cp0_amadeus.net.stt_client import SttClient
from cp0_amadeus.net.tts_client import TtsClient
from cp0_amadeus.ui import theme
from cp0_amadeus.ui.fb_backend import FbdevBackend, should_use_fbdev
from cp0_amadeus.ui.fonts import FontPack
from cp0_amadeus.ui.i18n import norm_ui_lang, tr
from cp0_amadeus.ui.ime import MiniPinyinIME
from cp0_amadeus.ui.portrait import AmadeusPortraitEngine


@dataclass
class _SysEntry:
    label: str
    kind: str  # "cycle" | "toggle" | "edit" | "secret" | "action"
    path: tuple[str, ...]
    choices: tuple[str, ...] = ()


class AmadeusApp:
    """Native 320x170 Amadeus handheld companion with 5 views & 46-key cp0-keys mapping."""

    MODES = ("CALL", "CHAT", "MEM", "SLEEP", "SYS")

    def __init__(
        self,
        app_root: Path | None = None,
        config_dir: Path | None = None,
        screenshots_dir: Path | None = None,
        scale: int | None = None,
        headless: bool = False,
    ) -> None:
        self.app_root = app_root or Path(__file__).resolve().parents[2]
        self.cfg = ConfigStore(config_dir=config_dir) if config_dir else ConfigStore()
        self.store = BrainStore(self.cfg.db_path)
        self.store.ensure_identity(self.cfg.get("persona", "language", default="zh"))

        if screenshots_dir is not None:
            self.screenshots_dir = Path(screenshots_dir)
        elif os.access(self.app_root, os.W_OK):
            self.screenshots_dir = self.app_root / "screenshots"
        else:
            self.screenshots_dir = Path.home() / "Pictures" / "Amadeus"
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)

        self.headless = headless
        self.scale = max(1, min(4, scale or int(self.cfg.get("ui", "scale", default=3) or 3)))
        self.fb_backend: FbdevBackend | None = None
        self.fullscreen = False

        if should_use_fbdev(headless=headless):
            os.environ["SDL_VIDEODRIVER"] = "dummy"

        pygame.display.init()
        pygame.font.init()
        if headless:
            self.window = None
        elif should_use_fbdev(headless=headless):
            self.scale = 1
            self.fullscreen = True
            self.window = None
            self.fb_backend = FbdevBackend(theme.SCREEN_W, theme.SCREEN_H)
        elif sys.platform.startswith("linux") and os.environ.get("CP0_WINDOWED") != "1":
            self.scale = 1
            self.fullscreen = True
            self.window = pygame.display.set_mode(
                (theme.SCREEN_W, theme.SCREEN_H), pygame.FULLSCREEN | pygame.NOFRAME
            )
            pygame.mouse.set_visible(False)
        else:
            pygame.display.set_caption("Amadeus Zero (CardputerZero 320x170)")
            self.window = pygame.display.set_mode((theme.SCREEN_W * self.scale, theme.SCREEN_H * self.scale))

        self.canvas = pygame.Surface((theme.SCREEN_W, theme.SCREEN_H))
        self.fonts = FontPack()
        self.clock = pygame.time.Clock()

        assets_dir = self.app_root / "assets"
        self.portrait = AmadeusPortraitEngine(
            assets_dir=assets_dir,
            packs_dir=self.cfg.packs_dir,
            pack_name=str(self.cfg.get("ui", "pack", default="default")),
        )
        self.ime = MiniPinyinIME(assets_dir / "data" / "pinyin_mini.json")
        self.audio = AudioEngine(
            headless=headless, sample_rate=int(self.cfg.get("audio", "sample_rate", default=16000) or 16000)
        )
        self.llm = LlmClient()
        self.tts = TtsClient()

        self.mode = "CALL"
        self.show_help = False
        self.running = True
        self._dirty = True

        self.current_subtitle = self._t("initial_greeting")
        self.current_japanese = ""
        self.status_msg = self._initial_status()
        self.last_budget: dict[str, Any] = {}
        self.thinking_active = False
        self.generating = False

        # Scroll & selection cursors
        self.chat_scroll = 0
        self.mem_cursor = 0
        self.mem_scroll = 0
        self.sys_cursor = 0
        self.sys_scroll = 0
        self.sys_edit_target: _SysEntry | None = None
        self.route_diag_line = self._t("diag_idle")

        self._events_q: queue.Queue[dict[str, Any]] = queue.Queue()
        self._tts_q: queue.Queue[tuple[str, str] | None] = queue.Queue()
        self._tts_thread = threading.Thread(target=self._tts_worker_loop, name="cp0-tts", daemon=True)
        self._tts_thread.start()

        self._web_server: WebInputServer | None = None
        if not headless and self.cfg.get("ui", "web_input_autostart", default=True):
            try:
                self._web_server = WebInputServer(
                    port=int(self.cfg.get("ui", "web_input_port", default=18765) or 18765),
                    status_fn=self._web_status_payload,
                )
                self._web_server.start()
            except Exception:
                self._web_server = None

        self._rss_mb = self._read_rss_mb()
        self._last_rss_ts = time.monotonic()

        # Play iconic Amadeus call connect chime on startup
        ring_path = assets_dir / "sounds" / "ring.wav"
        if not headless and self.cfg.get("audio", "ring_chime", default=True) and ring_path.exists():
            self.audio.play_wav_file(ring_path, volume=float(self.cfg.get("audio", "volume", default=0.85)))

    @property
    def lang(self) -> str:
        return norm_ui_lang(self.cfg.get("ui", "language", default="zh"))

    def _t(self, key: str, **kwargs: object) -> str:
        return tr(self.lang, key, **kwargs)

    def set_ui_language(self, lang: str) -> None:
        nxt = norm_ui_lang(lang)
        old = self.lang
        self.cfg.set("ui", "language", value=nxt)
        if self.current_subtitle == tr(old, "initial_greeting"):
            self.current_subtitle = tr(nxt, "initial_greeting")
        if self.route_diag_line == tr(old, "diag_idle"):
            self.route_diag_line = tr(nxt, "diag_idle")
        self.status_msg = tr(nxt, "lang_switched")

    def _initial_status(self) -> str:
        r = self.cfg.readiness_summary()
        if not r["llm_ok"]:
            return self._t("need_key")
        return self._t("standby")

    @staticmethod
    def _read_rss_mb() -> float:
        return psutil.Process(os.getpid()).memory_info().rss / (1024.0 * 1024.0)

    def _rss_throttled(self) -> float:
        now = time.monotonic()
        if now - self._last_rss_ts >= 2.0:
            self._rss_mb = self._read_rss_mb()
            self._last_rss_ts = now
        return self._rss_mb

    def _web_status_payload(self) -> dict[str, Any]:
        turns = self.store.recent_turns(8)
        recent = [
            {
                "who": self._t("who_me") if t["role"] == "user" else self._t("who_ai"),
                "text": t["zh_text"] or t["text"],
            }
            for t in turns
        ]
        return {"ok": True, "recent": recent}

    # ── Conversation & Audio Pipeline ────────────────────────────────────────

    def submit_user_text(self, user_text: str) -> None:
        text = (user_text or "").strip()
        if not text:
            return
        if self.generating:
            self.llm.cancel()
        self.stop_speaking()

        self.store.append_turn("user", text, zh_text=text, origin="cp0")
        self.mode = "CALL"
        self.generating = True
        self.thinking_active = True
        self.current_subtitle = ""
        self.current_japanese = ""
        self.status_msg = self._t("thinking")
        self._dirty = True

        t = threading.Thread(target=self._run_llm_turn, args=(text,), name="cp0-llm", daemon=True)
        t.start()

    def _run_llm_turn(self, user_text: str) -> None:
        try:
            mode = self.cfg.get("mode", default="standalone")
            if mode == "desktop":
                comp = DesktopCompanion(
                    str(self.cfg.get("desktop", "base_url", default="")),
                    str(self.cfg.get("desktop", "token", default="")),
                )
                ans = comp.chat(user_text)
                if not ans.get("ok"):
                    self._events_q.put({"type": "llm_error", "error": ans.get("error", "桌面端连接失败")})
                    return
                reply = str(ans.get("reply") or ans.get("text") or "").strip()
                emo = str(ans.get("emotion") or "normal")
                self._events_q.put({"type": "llm_delta", "zh": reply, "ja": reply, "emotion": emo})
                self._events_q.put({"type": "llm_done", "raw": reply, "zh": reply, "speech": reply, "emotion": emo, "budget": {}})
                if reply:
                    self._tts_q.put((reply, emo))
                return

            bilingual = bool(self.cfg.get("persona", "bilingual_lock", default=False))
            night = bool(self.cfg.get("persona", "night_mode", default=False))
            dev_line = f"RSS {self._read_rss_mb():.0f}MB"
            assembled = BrainPrompt.assemble(
                self.store,
                user_text,
                bilingual_lock=bilingual,
                night_mode=night,
                device_status_line=dev_line,
            )
            parser = BilingualStreamParser(bilingual_lock=bilingual)

            def on_delta(delta: str) -> None:
                parser.feed(delta)
                zh = parser.display_text(final=False)
                self._events_q.put(
                    {"type": "llm_delta", "zh": zh, "emotion": parser.current_emotion}
                )
                for seg_text, seg_emo in parser.pop_speakable_sentences(final=False):
                    if self.cfg.get("tts", "provider", default="off") != "off":
                        self._tts_q.put((seg_text, seg_emo))

            res = self.llm.stream_chat(
                base_url=str(self.cfg.get("llm", "base_url", default="")),
                api_key=self.cfg.effective_llm_api_key(),
                model=str(self.cfg.get("llm", "model", default="")),
                messages=assembled["messages"],
                user_text=user_text,
                thinking_mode=str(self.cfg.get("llm", "thinking_mode", default="auto")),
                temperature=float(self.cfg.get("llm", "temperature", default=0.85)),
                timeout_sec=float(self.cfg.get("llm", "timeout_sec", default=45.0)),
                on_delta=on_delta,
            )
            if not res.ok:
                self._events_q.put({"type": "llm_error", "error": res.error})
                return

            fin = parser.finish()
            for seg_text, seg_emo in fin["speak_segments"]:
                if self.cfg.get("tts", "provider", default="off") != "off":
                    self._tts_q.put((seg_text, seg_emo))

            self.store.append_turn(
                "assistant",
                fin["raw"],
                zh_text=fin["zh"],
                emotion=fin["emotion"],
                meta={"thinking": res.thinking_enabled, "reason": res.thinking_reason},
            )
            BrainContinuity.observe(self.store, user_text, fin["zh"], mood_tag=fin["emotion"])
            self._events_q.put(
                {
                    "type": "llm_done",
                    "zh": fin["zh"],
                    "speech": fin["speech_text"],
                    "emotion": fin["emotion"],
                    "budget": assembled["budget"],
                    "ms": res.elapsed_ms,
                }
            )
        except Exception as err:
            self._events_q.put({"type": "llm_error", "error": f"运行异常: {err}"})

    def _tts_worker_loop(self) -> None:
        while self.running:
            try:
                item = self._tts_q.get(timeout=0.3)
            except queue.Empty:
                continue
            if item is None:
                break
            text, emo = item
            prov = str(self.cfg.get("tts", "provider", default="fish"))
            if prov == "off":
                continue
            self._events_q.put({"type": "tts_start", "emotion": emo})
            tts_cfg = dict(self.cfg.get("tts", default={}) or {})
            tts_cfg["desktop"] = self.cfg.get("desktop", default={})
            res = self.tts.synthesize(text, provider=prov, emotion=emo, config=tts_cfg)
            if res.ok and res.pcm:
                vol = float(self.cfg.get("audio", "volume", default=0.85))
                self.audio.play_pcm16(res.pcm, sample_rate=res.sample_rate, volume=vol)
            elif not res.cancelled and res.error:
                self._events_q.put({"type": "tts_warn", "error": res.error})
            self._events_q.put({"type": "tts_end"})

    def stop_speaking(self) -> None:
        while not self._tts_q.empty():
            try:
                self._tts_q.get_nowait()
            except queue.Empty:
                break
        self.tts.cancel()
        self.audio.stop_playback()

    def _start_ptt_recording(self) -> None:
        if self.audio.recording:
            return
        self.stop_speaking()
        ok, err = self.audio.start_capture()
        if ok:
            self.status_msg = self._t("rec_ing")
        else:
            self.status_msg = err
        self._dirty = True

    def _finish_ptt_recording(self) -> None:
        if not self.audio.recording:
            return
        pcm = self.audio.stop_capture()
        self.status_msg = self._t("stt_wait")
        self._dirty = True

        def _stt_job() -> None:
            prov = str(self.cfg.get("stt", "provider", default="openai"))
            stt_cfg = dict(self.cfg.get("stt", default={}) or {})
            stt_cfg["qwen"] = self.cfg.get("tts", "qwen", default={})
            stt_cfg["desktop"] = self.cfg.get("desktop", default={})
            res = SttClient.transcribe(
                pcm,
                sample_rate=self.audio.sample_rate,
                provider=prov,
                config=stt_cfg,
            )
            if res.ok and res.text:
                self._events_q.put({"type": "stt_ok", "text": res.text})
            else:
                self._events_q.put({"type": "stt_err", "error": res.error})

        threading.Thread(target=_stt_job, name="cp0-stt", daemon=True).start()

    def _drain_events(self) -> bool:
        dirty = False
        if self._web_server is not None:
            for web_txt in self._web_server.poll_texts():
                self.submit_user_text(web_txt)
                dirty = True

        while not self._events_q.empty():
            try:
                ev = self._events_q.get_nowait()
            except queue.Empty:
                break
            dirty = True
            kind = ev.get("type")
            if kind == "llm_delta":
                if ev.get("zh"):
                    self.current_subtitle = ev["zh"]
                    self.thinking_active = False
                if ev.get("emotion"):
                    self.portrait.set_emotion(ev["emotion"])
            elif kind == "llm_done":
                self.generating = False
                self.thinking_active = False
                if ev.get("zh"):
                    self.current_subtitle = ev["zh"]
                if ev.get("speech"):
                    self.current_japanese = ev["speech"]
                if ev.get("emotion"):
                    self.portrait.set_emotion(ev["emotion"])
                self.last_budget = ev.get("budget") or {}
                ms = float(ev.get("ms") or 0.0)
                self.status_msg = self._t("done_ms", ms=ms)
            elif kind == "llm_error":
                self.generating = False
                self.thinking_active = False
                self.status_msg = str(ev.get("error") or "Error")
            elif kind == "tts_start":
                if ev.get("emotion"):
                    self.portrait.set_emotion(ev["emotion"])
                self.status_msg = self._t("speaking")
            elif kind == "tts_warn":
                self.status_msg = f"TTS: {ev.get('error', '')}"
            elif kind == "tts_end":
                if not self.generating and not self.audio.playing:
                    self.status_msg = self._t("standby")
            elif kind == "stt_ok":
                self.submit_user_text(str(ev["text"]))
            elif kind == "stt_err":
                self.status_msg = self._t("stt_fail", err=ev.get("error", ""))
            elif kind == "route_done":
                self.route_diag_line = str(ev.get("summary") or "")
                self.status_msg = self._t("diag_done")
        return dirty

    # ── Settings Menu Definitions ────────────────────────────────────────────

    def _sys_entries(self) -> list[_SysEntry]:
        return [
            _SysEntry("sys_ui_lang", "cycle", ("ui", "language"), ("zh", "en")),
            _SysEntry("sys_voice_mode", "toggle", ("persona", "bilingual_lock")),
            _SysEntry("sys_persona_lang", "cycle", ("persona", "language"), ("zh", "en", "ja")),
            _SysEntry("sys_mode", "cycle", ("mode",), ("standalone", "desktop")),
            _SysEntry("sys_llm_vendor", "cycle", ("llm", "provider"), ("deepseek", "qwen", "openai")),
            _SysEntry("sys_llm_url", "edit", ("llm", "base_url")),
            _SysEntry("sys_llm_model", "edit", ("llm", "model")),
            _SysEntry("sys_llm_key", "secret", ("llm", "api_key")),
            _SysEntry("sys_thinking", "cycle", ("llm", "thinking_mode"), ("auto", "always", "never")),
            _SysEntry("sys_tts", "cycle", ("tts", "provider"), ("fish", "qwen", "openai", "desktop", "off")),
            _SysEntry("sys_fish_vid", "edit", ("tts", "fish", "voice_id")),
            _SysEntry("sys_fish_key", "secret", ("tts", "fish", "api_key")),
            _SysEntry("sys_qwen_model", "edit", ("tts", "qwen", "model")),
            _SysEntry("sys_qwen_vid", "edit", ("tts", "qwen", "voice_id")),
            _SysEntry("sys_qwen_key", "secret", ("tts", "qwen", "api_key")),
            _SysEntry("sys_stt", "cycle", ("stt", "provider"), ("qwen", "openai", "desktop", "off")),
            _SysEntry("sys_stt_url", "edit", ("stt", "base_url")),
            _SysEntry("sys_stt_key", "secret", ("stt", "api_key")),
            _SysEntry("sys_ptt_mode", "cycle", ("audio", "ptt_mode"), ("hold", "toggle")),
            _SysEntry("sys_desktop_url", "edit", ("desktop", "base_url")),
            _SysEntry("sys_show_orig", "toggle", ("ui", "show_japanese")),
            _SysEntry("sys_net_diag", "action", ("__diag__",)),
        ]

    # ── Input & Key Mapping (cp0-keys) ───────────────────────────────────────

    def handle_key(self, kind: str, key: int, char: str = "") -> None:
        # 1) Text Input / Pinyin IME overlay active
        if self.ime.active:
            if kind == "up":
                return
            out = self.ime.handle_key(key, char)
            if out is not None:
                if self.sys_edit_target is not None:
                    entry = self.sys_edit_target
                    self.sys_edit_target = None
                    if out:
                        self.cfg.set(*entry.path, value=out)
                        self.status_msg = self._t("saved_item", label=self._t(entry.label))
                else:
                    if out:
                        self.submit_user_text(out)
            return

        # 2) Push-to-Talk SPACE handling (works on CALL and SLEEP clock screens)
        if key == pygame.K_SPACE and self.mode in ("CALL", "SLEEP") and not self.show_help:
            ptt_mode = self.cfg.get("audio", "ptt_mode", default="hold")
            if ptt_mode == "hold":
                if kind == "down" and not self.audio.recording:
                    self._start_ptt_recording()
                elif kind == "up" and self.audio.recording:
                    self._finish_ptt_recording()
                return
            else:
                if kind == "down":
                    if self.audio.recording:
                        self._finish_ptt_recording()
                    else:
                        self._start_ptt_recording()
                return

        if kind == "up":
            return

        # 3) Global shortcuts (Help, Language, Screenshot, Mute, Zoom)
        if key == pygame.K_h:
            self.show_help = not self.show_help
            return
        if key == pygame.K_l:
            self.set_ui_language("en" if self.lang == "zh" else "zh")
            return
        if key == pygame.K_j or key == pygame.K_F12:
            self.save_screenshot()
            return
        if self.show_help:
            if key in (pygame.K_ESCAPE, pygame.K_RETURN):
                self.show_help = False
            return
        if key == pygame.K_m:
            self.stop_speaking()
            self.status_msg = self._t("muted")
            return
        if self.window is not None and not self.fullscreen and key in (pygame.K_1, pygame.K_2, pygame.K_3):
            self.scale = int(key - pygame.K_0)
            self.window = pygame.display.set_mode((theme.SCREEN_W * self.scale, theme.SCREEN_H * self.scale))
            self.status_msg = self._t("zoom_scale", s=self.scale)
            return

        if key == pygame.K_ESCAPE:
            if self.audio.recording:
                self.audio.stop_capture()
                self.status_msg = self._t("rec_cancelled")
            elif self.mode != "CALL":
                self.mode = "CALL"
            else:
                self.running = False
            return

        # 4) Bottom 4..8 cp0-keys actions
        if key == pygame.K_4:
            if self.mode == "CALL":
                if self.audio.recording:
                    self._finish_ptt_recording()
                else:
                    self._start_ptt_recording()
            else:
                self.mode = "CALL"
            return
        if key == pygame.K_5:
            if self.mode == "CHAT":
                self.ime.open("", pinyin=True)
            else:
                self.mode = "CHAT"
            return
        if key == pygame.K_6:
            self.mode = "MEM"
            return
        if key == pygame.K_7:
            if self.mode == "SLEEP":
                cur = bool(self.cfg.get("persona", "night_mode", default=False))
                nxt = not cur
                self.cfg.set("persona", "night_mode", value=nxt)
                self.status_msg = self._t("night_toggled", state=self._t("on" if nxt else "off"))
            else:
                self.mode = "SLEEP"
            return
        if key == pygame.K_8:
            self.mode = "SYS"
            return

        # 5) Navigation F/Z/X/C & Arrows
        if key in (pygame.K_f, pygame.K_UP):
            self._nav_vertical(-1)
        elif key in (pygame.K_x, pygame.K_DOWN):
            self._nav_vertical(1)
        elif key in (pygame.K_z, pygame.K_LEFT):
            self._nav_horizontal(-1)
        elif key in (pygame.K_c, pygame.K_RIGHT):
            self._nav_horizontal(1)
        elif key == pygame.K_r and self.mode == "SYS":
            self._run_route_diag()
        elif key == pygame.K_t and self.mode == "CALL":
            cur = self.cfg.get("audio", "ptt_mode", default="hold")
            nxt = "toggle" if cur == "hold" else "hold"
            self.cfg.set("audio", "ptt_mode", value=nxt)
            self.status_msg = self._t("ptt_mode_msg", mode=self._t("ptt_toggle" if nxt == "toggle" else "ptt_hold"))
        elif key == pygame.K_BACKSPACE and self.mode == "MEM":
            facts = self.store.list_facts(include_candidates=False)
            if 0 <= self.mem_cursor < len(facts):
                key_name = facts[self.mem_cursor]["key"]
                if self.store.forget_fact(key_name):
                    self.status_msg = self._t("forgot_fact", key=key_name)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            if self.mode in ("CALL", "CHAT", "SLEEP"):
                self.sys_edit_target = None
                self.ime.open("", pinyin=True)
            elif self.mode == "SYS":
                self._activate_sys_item()

    def _nav_vertical(self, delta: int) -> None:
        if self.mode == "CHAT":
            turns = self.store.recent_turns(30)
            self.chat_scroll = max(0, min(max(0, len(turns) - 1), self.chat_scroll + delta))
        elif self.mode == "MEM":
            facts = self.store.list_facts(include_candidates=False)
            if facts:
                self.mem_cursor = max(0, min(len(facts) - 1, self.mem_cursor + delta))
                if self.mem_cursor < self.mem_scroll:
                    self.mem_scroll = self.mem_cursor
                elif self.mem_cursor >= self.mem_scroll + 4:
                    self.mem_scroll = self.mem_cursor - 3
        elif self.mode == "SYS":
            entries = self._sys_entries()
            self.sys_cursor = max(0, min(len(entries) - 1, self.sys_cursor + delta))
            if self.sys_cursor < self.sys_scroll:
                self.sys_scroll = self.sys_cursor
            elif self.sys_cursor >= self.sys_scroll + 5:
                self.sys_scroll = self.sys_cursor - 4

    def _nav_horizontal(self, delta: int) -> None:
        if self.mode == "CHAT":
            cur = bool(self.cfg.get("ui", "show_japanese", default=False))
            self.cfg.set("ui", "show_japanese", value=not cur)
            self.status_msg = self._t("show_ja_on" if not cur else "show_ja_off")
        elif self.mode == "SYS":
            self._activate_sys_item(cycle_only=True, step=delta)

    def _activate_sys_item(self, cycle_only: bool = False, step: int = 1) -> None:
        entries = self._sys_entries()
        entry = entries[self.sys_cursor]
        if entry.kind == "cycle":
            cur = str(self.cfg.get(*entry.path, default=entry.choices[0]))
            idx = entry.choices.index(cur) if cur in entry.choices else 0
            nxt = entry.choices[(idx + step) % len(entry.choices)]
            if entry.path == ("ui", "language"):
                self.set_ui_language(nxt)
                return
            if entry.path == ("persona", "language"):
                self.cfg.set("persona", "language", value=nxt)
                self.store.sync_identity_language(nxt)
                self.status_msg = f"{self._t(entry.label)}: {nxt}"
                return
            if entry.path == ("llm", "provider"):
                if nxt == "qwen":
                    self.cfg.set("llm", "provider", value="qwen", save=False)
                    self.cfg.set("llm", "base_url", value="https://dashscope.aliyuncs.com/compatible-mode/v1", save=False)
                    self.cfg.set("llm", "model", value="qwen-plus", save=True)
                elif nxt == "deepseek":
                    self.cfg.set("llm", "provider", value="deepseek", save=False)
                    self.cfg.set("llm", "base_url", value="https://api.deepseek.com/v1", save=False)
                    self.cfg.set("llm", "model", value="deepseek-chat", save=True)
                else:
                    self.cfg.set(*entry.path, value=nxt)
            else:
                self.cfg.set(*entry.path, value=nxt)
            self.status_msg = f"{self._t(entry.label)}: {nxt}"
        elif entry.kind == "toggle":
            cur = bool(self.cfg.get(*entry.path, default=False))
            nxt = not cur
            self.cfg.set(*entry.path, value=nxt)
            if entry.path == ("persona", "bilingual_lock"):
                self.status_msg = self._t("voice_mode_bilingual" if nxt else "voice_mode_direct")
            else:
                self.status_msg = f"{self._t(entry.label)}: {self._t('on' if nxt else 'off')}"
        elif entry.kind == "action" and not cycle_only:
            self._run_route_diag()
        elif entry.kind in ("edit", "secret") and not cycle_only:
            self.sys_edit_target = entry
            init_val = "" if entry.kind == "secret" else str(self.cfg.get(*entry.path, default=""))
            self.ime.open(init_val, pinyin=False)

    def _run_route_diag(self) -> None:
        self.status_msg = self._t("diag_ing")
        self._dirty = True

        def _job() -> None:
            llm_u = str(self.cfg.get("llm", "base_url", default="https://api.deepseek.com/v1"))
            r1 = check_endpoint(llm_u, timeout=2.5)
            tts_p = str(self.cfg.get("tts", "provider", default="fish"))
            stt_p = str(self.cfg.get("stt", "provider", default="openai"))
            if tts_p == "qwen" or stt_p == "qwen":
                q_u = str(self.cfg.get("tts", "qwen", "base_url", default="https://dashscope.aliyuncs.com/api/v1"))
                r2 = check_endpoint(q_u, timeout=2.5)
                tag2 = "Qwen"
            else:
                fish_u = str(self.cfg.get("tts", "fish", "url", default="wss://api.fish.audio/v1/tts/live"))
                r2 = check_endpoint(fish_u, timeout=2.5)
                tag2 = "Fish"
            msg = f"LLM:{'OK' if (r1.dns_ok and r1.tcp_ok) else 'X'}({r1.tcp_ms:.0f}ms) {tag2}:{'OK' if (r2.dns_ok and r2.tcp_ok) else 'X'}({r2.tcp_ms:.0f}ms)"
            self._events_q.put({"type": "route_done", "summary": msg})

        threading.Thread(target=_job, name="cp0-diag", daemon=True).start()

    # ── Rendering (320x170) ──────────────────────────────────────────────────

    def render(self) -> None:
        content_rect = pygame.Rect(0, theme.CONTENT_TOP, theme.SCREEN_W, theme.CONTENT_H)
        if self.mode == "SLEEP":
            pygame.draw.rect(self.canvas, (3, 7, 10), self.canvas.get_rect())
            self._draw_sleep_view()
        else:
            self.portrait.draw_backdrop(self.canvas, content_rect)
            self._draw_header()
            if self.mode == "CALL":
                self._draw_call_view()
            elif self.mode == "CHAT":
                self._draw_chat_view()
            elif self.mode == "MEM":
                self._draw_mem_view()
            elif self.mode == "SYS":
                self._draw_sys_view()

        if self.ime.active:
            self._draw_ime_overlay()
        self._draw_navbar()
        if self.show_help:
            self._draw_help_overlay()
        self._flush_display()

    def _draw_header(self) -> None:
        pygame.draw.rect(self.canvas, theme.SURFACE, (0, 0, theme.SCREEN_W, theme.HEADER_H))
        pygame.draw.line(self.canvas, theme.BORDER_COLOR, (0, theme.HEADER_H - 1), (theme.SCREEN_W, theme.HEADER_H - 1))

        title = self._t("header_title")
        tf = self.fonts.pick(title, "xs")
        self.canvas.blit(self.fonts.render_cached(tf, title, theme.ACCENT_CYAN), (5, 2))

        ready = self.cfg.readiness_summary()
        llm_p = str(self.cfg.get("llm", "provider", default="deepseek")).strip().lower()
        llm_lbl = "DSK" if ready["mode"] == "desktop" else {"qwen": "QW", "deepseek": "DS"}.get(llm_p, "AI")
        tts_lbl = ready["tts_provider"].upper()
        rss = self._rss_throttled()
        right = f"{llm_lbl}|{tts_lbl}|{rss:.0f}M"
        rf = self.fonts.mono_xs
        r_surf = self.fonts.render_cached(rf, right, theme.SUCCESS if ready["llm_ok"] else theme.WARNING)
        self.canvas.blit(r_surf, (theme.SCREEN_W - r_surf.get_width() - 5, 2))

    def _draw_call_view(self) -> None:
        p_rect = pygame.Rect(4, theme.CONTENT_TOP + 4, 94, 118)
        self.portrait.draw_portrait(self.canvas, p_rect, self.fonts)

        bx = p_rect.right + 5
        bw = theme.SCREEN_W - bx - 4
        b_rect = pygame.Rect(bx, theme.CONTENT_TOP + 4, bw, 118)
        pygame.draw.rect(self.canvas, (9, 24, 29), b_rect, border_radius=4)
        _, accent = self.portrait.mood_colors()
        pygame.draw.rect(self.canvas, accent, b_rect, 1, border_radius=4)

        # Top badge row inside speech bubble
        emo_txt = f"[{self.portrait.expression.upper()}]"
        ef = self.fonts.mono_xs
        self.canvas.blit(self.fonts.render_cached(ef, emo_txt, accent), (b_rect.x + 5, b_rect.y + 3))
        if self.audio.recording:
            rec_lbl = self.fonts.render_cached(ef, "● REC", theme.DANGER)
            self.canvas.blit(rec_lbl, (b_rect.right - rec_lbl.get_width() - 5, b_rect.y + 3))
        elif self.audio.playing:
            spk_lbl = self.fonts.render_cached(ef, "▶ VOICE", theme.SUCCESS)
            self.canvas.blit(spk_lbl, (b_rect.right - spk_lbl.get_width() - 5, b_rect.y + 3))

        # Subtitle body
        sub_y = b_rect.y + 18
        if self.thinking_active and not self.current_subtitle:
            dots = "." * (1 + (int(time.monotonic() * 3) % 3))
            wait_str = self._t("thinking_wait", dots=dots)
            wf = self.fonts.pick(wait_str, "sm")
            self.canvas.blit(self.fonts.render_cached(wf, wait_str, theme.TEXT_MUTED), (b_rect.x + 6, sub_y + 16))
        else:
            body_font = self.fonts.pick(self.current_subtitle, "sm")
            lines = self.fonts.wrap_text(body_font, self.current_subtitle, b_rect.width - 10)
            vis_lines = lines[-5:]
            for idx, ln in enumerate(vis_lines):
                self.canvas.blit(
                    self.fonts.render_cached(body_font, ln, theme.TEXT_PRIMARY),
                    (b_rect.x + 6, sub_y + idx * 15),
                )

        # Bottom audio waveform / status strip inside bubble
        foot_y = b_rect.bottom - 18
        pygame.draw.line(self.canvas, theme.GRID_COLOR, (b_rect.x + 4, foot_y - 2), (b_rect.right - 4, foot_y - 2))
        lvl = self.audio.current_capture_level() if self.audio.recording else self.audio.playback_level
        if self.audio.recording or self.audio.playing or lvl > 0.02:
            bar_count = 14
            for i in range(bar_count):
                amp = max(0.15, min(1.0, lvl * (1.2 - abs(i - 6.5) * 0.1)))
                bh = int(2 + amp * 10)
                col = theme.DANGER if self.audio.recording else theme.ACCENT_CYAN
                pygame.draw.rect(self.canvas, col, (b_rect.x + 6 + i * 7, foot_y + (12 - bh) // 2, 4, bh))
            st_x = b_rect.x + 110
            st_w = b_rect.right - st_x - 4
        else:
            st_x = b_rect.x + 6
            st_w = b_rect.width - 12
        sf = self.fonts.pick(self.status_msg, "xs")
        self.canvas.blit(
            self.fonts.render_cached(sf, self.fonts.fit_text(sf, self.status_msg, st_w), theme.TEXT_MUTED),
            (st_x, foot_y + 1),
        )

    def _draw_chat_view(self) -> None:
        turns = self.store.recent_turns(30)
        show_ja = bool(self.cfg.get("ui", "show_japanese", default=False))
        rows: list[tuple[str, tuple[int, int, int]]] = []
        for t in turns:
            who = self._t("who_me") if t["role"] == "user" else self._t("who_ai")
            col = theme.ACCENT_CYAN if t["role"] == "user" else theme.TEXT_PRIMARY
            body = t["text"] if (show_ja or t["role"] == "user") else (t["zh_text"] or t["text"])
            f = self.fonts.pick(body, "xs")
            for idx, ln in enumerate(self.fonts.wrap_text(f, f"{who}: {body}", theme.SCREEN_W - 18)):
                rows.append((ln if idx == 0 else "  " + ln, col))

        if not rows:
            msg = self._t("chat_empty")
            mf = self.fonts.pick(msg, "sm")
            self.canvas.blit(self.fonts.render_cached(mf, msg, theme.TEXT_MUTED), (10, theme.CONTENT_TOP + 40))
            return

        max_rows = 7
        offset = max(0, len(rows) - max_rows - self.chat_scroll)
        vis = rows[offset : offset + max_rows]
        y = theme.CONTENT_TOP + 4
        for txt, col in vis:
            rf = self.fonts.pick(txt, "xs")
            self.canvas.blit(self.fonts.render_cached(rf, self.fonts.fit_text(rf, txt, theme.SCREEN_W - 12), col), (6, y))
            y += 15

        mode_str = self._t("chat_view_orig" if show_ja else "chat_view_sub")
        hint = self._t("chat_hint", mode=mode_str)
        hf = self.fonts.pick(hint, "xs")
        self.canvas.blit(self.fonts.render_cached(hf, hint, theme.TEXT_FAINT), (6, theme.CONTENT_BOTTOM - 14))

    def _draw_mem_view(self) -> None:
        y = theme.CONTENT_TOP + 3
        cont = BrainContinuity.load(self.store)
        st = self.store.stats()
        hdr = self._t(
            "mem_hdr",
            turns=st["turns"],
            facts=st["facts"],
            tone=cont.get("tone", 0.5),
            mood=cont.get("mood", 0.0),
        )
        hf = self.fonts.pick(hdr, "xs")
        self.canvas.blit(self.fonts.render_cached(hf, hdr, theme.ACCENT_CYAN), (6, y))
        y += 16

        # 4-bucket budget meters
        books = self.last_budget.get("books") or [
            {"used": 0, "cap": 1600},
            {"used": 0, "cap": 2600},
            {"used": 0, "cap": 3600},
            {"used": 0, "cap": 700},
        ]
        bw = (theme.SCREEN_W - 20) // 4
        for i, b in enumerate(books[:4]):
            bx = 6 + i * (bw + 2)
            ratio = min(1.0, float(b["used"]) / max(1, int(b["cap"])))
            pygame.draw.rect(self.canvas, theme.SURFACE, (bx, y, bw, 14), border_radius=2)
            pygame.draw.rect(self.canvas, theme.ACCENT, (bx, y, max(2, int(bw * ratio)), 14), border_radius=2)
            lbl = f"{self._t(f'mem_b{i}')}:{b['used']}"
            lf = self.fonts.pick(lbl, "xs")
            self.canvas.blit(self.fonts.render_cached(lf, lbl, theme.TEXT_PRIMARY), (bx + 2, y))
        y += 19

        facts = self.store.list_facts(include_candidates=False)
        if not facts:
            empty = self._t("mem_empty")
            ef = self.fonts.pick(empty, "xs")
            self.canvas.blit(self.fonts.render_cached(ef, empty, theme.TEXT_MUTED), (6, y + 10))
        else:
            for i, f_item in enumerate(facts[self.mem_scroll : self.mem_scroll + 4]):
                idx = self.mem_scroll + i
                active = idx == self.mem_cursor
                r = pygame.Rect(4, y + i * 19, theme.SCREEN_W - 8, 17)
                pygame.draw.rect(self.canvas, theme.SURFACE_ALT if active else theme.SURFACE, r, border_radius=2)
                if active:
                    pygame.draw.rect(self.canvas, theme.ACCENT_CYAN, r, 1, border_radius=2)
                line = f"{f_item['key']}: {f_item['value']}"
                lf = self.fonts.pick(line, "xs")
                self.canvas.blit(
                    self.fonts.render_cached(lf, self.fonts.fit_text(lf, line, r.width - 8), theme.TEXT_PRIMARY),
                    (r.x + 4, r.y + 2),
                )

    def _draw_sleep_view(self) -> None:
        now_str = time.strftime("%H:%M:%S")
        tf = self.fonts.ui_lg
        t_surf = self.fonts.render_cached(tf, now_str, theme.ACCENT_BRIGHT)
        self.canvas.blit(t_surf, ((theme.SCREEN_W - t_surf.get_width()) // 2, 18))

        night_on = bool(self.cfg.get("persona", "night_mode", default=False))
        night_lbl = self._t("sleep_night", state=self._t("on" if night_on else "off"))
        date_str = f"{time.strftime('%Y-%m-%d %a')} | {night_lbl}"
        df = self.fonts.pick(date_str, "xs")
        d_surf = self.fonts.render_cached(df, date_str, theme.TEXT_FAINT)
        self.canvas.blit(d_surf, ((theme.SCREEN_W - d_surf.get_width()) // 2, 46))

        sub = self.current_subtitle or self._t("sleep_default")
        sf = self.fonts.pick(sub, "xs")
        wrapped = self.fonts.wrap_text(sf, sub, theme.SCREEN_W - 28)[:2]
        for idx, ln in enumerate(wrapped):
            s_surf = self.fonts.render_cached(sf, self.fonts.fit_text(sf, ln, theme.SCREEN_W - 28), theme.TEXT_MUTED)
            self.canvas.blit(s_surf, ((theme.SCREEN_W - s_surf.get_width()) // 2, 68 + idx * 15))

        hint = (
            self._t("sleep_web_hint", url=self._web_server.url())
            if (self._web_server is not None and not night_on)
            else self._t("sleep_hint")
        )
        hf = self.fonts.pick(hint, "xs")
        h_fit = self.fonts.fit_text(hf, hint, theme.SCREEN_W - 16)
        h_surf = self.fonts.render_cached(hf, h_fit, theme.TEXT_FAINT)
        self.canvas.blit(h_surf, ((theme.SCREEN_W - h_surf.get_width()) // 2, 108))

    def _draw_sys_view(self) -> None:
        entries = self._sys_entries()
        y = theme.CONTENT_TOP + 3
        for i, entry in enumerate(entries[self.sys_scroll : self.sys_scroll + 5]):
            idx = self.sys_scroll + i
            active = idx == self.sys_cursor
            r = pygame.Rect(4, y + i * 19, theme.SCREEN_W - 8, 17)
            pygame.draw.rect(self.canvas, theme.SURFACE_ALT if active else theme.SURFACE, r, border_radius=2)
            if active:
                pygame.draw.rect(self.canvas, theme.ACCENT_CYAN, r, 1, border_radius=2)
            lbl_txt = self._t(entry.label)
            lf = self.fonts.pick(lbl_txt, "xs")
            self.canvas.blit(self.fonts.render_cached(lf, lbl_txt, theme.TEXT_PRIMARY), (8, r.y + 2))

            if entry.kind == "secret":
                val_str = mask_secret(str(self.cfg.get(*entry.path, default="")))
            elif entry.kind == "toggle":
                flag = bool(self.cfg.get(*entry.path, default=False))
                if entry.path == ("persona", "bilingual_lock"):
                    val_str = self._t("voice_bilingual_val" if flag else "voice_direct_val")
                else:
                    val_str = self._t("on" if flag else "off")
            elif entry.kind == "action":
                val_str = self._t("act_run")
            elif entry.path == ("ui", "language"):
                val_str = self._t("ui_lang_val")
            else:
                val_str = str(self.cfg.get(*entry.path, default="")) or "(empty)"
            vf = self.fonts.pick(val_str, "xs")
            v_fit = self.fonts.fit_text(vf, val_str, 155)
            v_surf = self.fonts.render_cached(vf, v_fit, theme.SUCCESS if active else theme.TEXT_MUTED)
            self.canvas.blit(v_surf, (r.right - v_surf.get_width() - 6, r.y + 2))

        diag = f"{self.route_diag_line} | Web:{self._web_server.url()}" if self._web_server else self.route_diag_line
        df = self.fonts.pick(diag, "xs")
        self.canvas.blit(
            self.fonts.render_cached(df, self.fonts.fit_text(df, diag, theme.SCREEN_W - 10), theme.WARNING),
            (5, theme.CONTENT_BOTTOM - 16),
        )

    def _draw_ime_overlay(self) -> None:
        box = pygame.Rect(4, theme.CONTENT_BOTTOM - 46, theme.SCREEN_W - 8, 44)
        pygame.draw.rect(self.canvas, (5, 16, 20), box, border_radius=4)
        pygame.draw.rect(self.canvas, theme.ACCENT_CYAN, box, 1, border_radius=4)

        mode_tag = self._t("ime_pin") if self.ime.mode_pinyin else "EN"
        if self.ime.mode_pinyin and self.ime.pinyin_buf:
            cands = self.ime.candidates_page()
            cand_line = " ".join(f"{i+1}:{ch}" for i, ch in enumerate(cands))
            top_txt = f"[{mode_tag}] {self.ime.pinyin_buf} | {cand_line}"
        else:
            top_txt = self._t("ime_top_idle", tag=mode_tag)
        tf = self.fonts.pick(top_txt, "xs")
        self.canvas.blit(
            self.fonts.render_cached(tf, self.fonts.fit_text(tf, top_txt, box.width - 8), theme.ACCENT_CYAN),
            (box.x + 4, box.y + 3),
        )

        prompt_line = "> " + self.ime.text + "_"
        pf = self.fonts.pick(prompt_line, "sm")
        self.canvas.blit(
            self.fonts.render_cached(pf, self.fonts.fit_text(pf, prompt_line, box.width - 8), theme.TEXT_PRIMARY),
            (box.x + 4, box.y + 21),
        )

    def _draw_navbar(self) -> None:
        pygame.draw.rect(self.canvas, theme.NAV_BG, (0, theme.CONTENT_BOTTOM, theme.SCREEN_W, theme.NAVBAR_H))
        pygame.draw.line(self.canvas, theme.BORDER_COLOR, (0, theme.CONTENT_BOTTOM), (theme.SCREEN_W, theme.CONTENT_BOTTOM))

        items = [
            ("4", self._t("nav_talk" if self.mode == "CALL" else "nav_call"), "CALL"),
            ("5", self._t("nav_type" if self.mode == "CHAT" else "nav_chat"), "CHAT"),
            ("6", self._t("nav_mem"), "MEM"),
            ("7", self._t("nav_bed"), "SLEEP"),
            ("8", self._t("nav_sys"), "SYS"),
        ]
        for cx, (knum, lbl, m_id) in zip(theme.NAV_CENTERS_X, items):
            active = self.mode == m_id
            col = theme.ACCENT_CYAN if active else theme.TEXT_MUTED
            box = pygame.Rect(cx - 24, theme.NAV_ICON_Y - 10, 48, 20)
            pygame.draw.rect(self.canvas, theme.SURFACE_ALT if active else theme.SURFACE, box, border_radius=4)
            pygame.draw.rect(self.canvas, theme.ACCENT_BRIGHT if active else theme.BORDER_COLOR, box, 1, border_radius=4)
            txt_s = f"{knum}:{lbl}"
            tf = self.fonts.pick(txt_s, "xs")
            txt = self.fonts.render_cached(tf, txt_s, col)
            self.canvas.blit(txt, (cx - txt.get_width() // 2, theme.NAV_ICON_Y - txt.get_height() // 2 + 1))
            # cp0-keys bottom indicator ticks pointing to physical 4..8 keys
            pygame.draw.line(self.canvas, col, (cx, theme.SCREEN_H - 4), (cx, theme.SCREEN_H - 1), 1)

    def _draw_help_overlay(self) -> None:
        overlay = pygame.Surface((theme.SCREEN_W - 18, theme.SCREEN_H - 34))
        overlay.set_alpha(242)
        overlay.fill((6, 18, 22))
        pygame.draw.rect(overlay, theme.ACCENT_CYAN, overlay.get_rect(), 1)
        lines = [self._t(f"help_{i}") for i in range(6)]
        y = 6
        for i, ln in enumerate(lines):
            col = theme.ACCENT_CYAN if i == 0 else theme.TEXT_PRIMARY
            hf = self.fonts.pick(ln, "xs")
            overlay.blit(self.fonts.render_cached(hf, ln, col), (7, y))
            y += 19
        self.canvas.blit(overlay, (9, 17))

    def _flush_display(self) -> None:
        if self.headless:
            return
        if self.fb_backend is not None:
            self.fb_backend.present(self.canvas)
        elif self.window is not None:
            if self.scale == 1:
                self.window.blit(self.canvas, (0, 0))
            else:
                scaled = pygame.transform.scale(self.canvas, self.window.get_size())
                self.window.blit(scaled, (0, 0))
            pygame.display.flip()

    def save_screenshot(self, filename: str | None = None) -> Path:
        self.render()
        if filename is None:
            filename = f"cp0_amadeus_{self.mode.lower()}_{time.strftime('%H%M%S')}.png"
        out = self.screenshots_dir / filename
        pygame.image.save(self.canvas, str(out))
        self.status_msg = self._t("shot_saved", name=out.name)
        return out

    def loop(self) -> None:
        try:
            self.render()
            self._dirty = False
            while self.running:
                had_event = self._drain_events()
                for ev in pygame.event.get():
                    if ev.type == pygame.QUIT:
                        self.running = False
                        had_event = True
                    elif ev.type == pygame.KEYDOWN:
                        self.handle_key("down", ev.key, ev.unicode)
                        had_event = True
                    elif ev.type == pygame.KEYUP:
                        self.handle_key("up", ev.key, "")
                        had_event = True

                if self.fb_backend is not None:
                    active_anim = self.audio.playing or self.audio.recording or self.thinking_active or self.mode == "SLEEP"
                    wait_s = 0.03 if active_anim else 0.25
                    for kind, ev_key, ev_char in self.fb_backend.poll_events(timeout=wait_s):
                        self.handle_key(kind, ev_key, ev_char)
                        had_event = True

                lvl = self.audio.current_capture_level() if self.audio.recording else self.audio.playback_level
                if self.portrait.update(lvl) or self.thinking_active or self.mode == "SLEEP":
                    had_event = True

                if had_event or self._dirty:
                    self.render()
                    self._dirty = False
                elif self.fb_backend is None:
                    self.clock.tick(24 if (self.audio.playing or self.audio.recording or self.thinking_active) else 10)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        self.running = False
        self.llm.cancel()
        self.stop_speaking()
        try:
            self._tts_q.put_nowait(None)
        except Exception:
            pass
        if self._web_server is not None:
            self._web_server.stop()
        self.audio.close()
        self.store.close()
        if self.fb_backend is not None:
            self.fb_backend.close()
        pygame.quit()
