"""TTS client supporting Fish Audio Live WSS, Qwen TTS HTTP, OpenAI /audio/speech, and Desktop proxy."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from cp0_amadeus.audio.pcm import parse_wav_bytes
from cp0_amadeus.net.msgpack_lite import packb, unpackb
from cp0_amadeus.net.ws_lite import OP_BINARY, WebSocketClient


FISH_SAMPLE_RATE = 44100
MAX_AUDIO_BYTES = 8 * 1024 * 1024

FISH_EMOTION_TAGS: dict[str, str] = {
    "neutral": "",
    "happy": "[delight]",
    "joy": "[delight]",
    "smile": "[delight]",
    "sad": "[sad]",
    "sadness": "[sad]",
    "gentle": "[gentle]",
    "shy": "[gentle]",
    "angry": "[angry]",
    "anger": "[angry]",
    "furious": "[angry][shouting]",
    "tsundere": "[playfully defensive, slightly annoyed]",
    "smug": "[playfully defensive, slightly annoyed]",
    "flustered": "[flustered]",
    "surprised": "[surprised]",
    "surprise": "[surprised]",
}
_SOFT_TAG = "[softly, smiling]"
_SENTENCE_END_RE = re.compile(r"[。！？!?]+[」』”’）)]*")


def render_fish_emotion(text: str, emotion: str = "tsundere", continuation: bool = False) -> str:
    """Port of FishTts.renderEmotion() matching upstream desktop tts/backends/fish_audio.py."""
    val = text or ""
    emo = (emotion or "").strip().lower()
    if not emo or emo not in FISH_EMOTION_TAGS:
        return val
    val = val.replace("[", "（").replace("]", "）").replace("<|", "〈").replace("|>", "〉")
    if emo != "tsundere":
        return FISH_EMOTION_TAGS[emo] + val
    if continuation:
        return _SOFT_TAG + val
    m = _SENTENCE_END_RE.search(val)
    if m and m.end() < len(val.rstrip()):
        return FISH_EMOTION_TAGS[emo] + val[: m.end()] + _SOFT_TAG + val[m.end() :]
    return FISH_EMOTION_TAGS[emo] + val


@dataclass
class TtsResult:
    ok: bool = False
    pcm: bytes = b""
    sample_rate: int = FISH_SAMPLE_RATE
    provider: str = ""
    error: str = ""
    cancelled: bool = False
    elapsed_ms: float = 0.0


class TtsClient:
    """Thread-safe TTS client keeping persistent Fish WebSocket across sentences."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ws: WebSocketClient | None = None
        self._ws_url: str = ""
        self._ws_used_at: float = 0.0
        self._cancelled = False
        self._active_http: Any = None

    def cancel(self) -> None:
        self._cancelled = True
        ws = self._ws
        self._ws = None
        if ws is not None:
            ws.close()
        http = self._active_http
        if http is not None:
            try:
                http.close()
            except Exception:
                pass

    def close(self) -> None:
        self.cancel()

    def synthesize(
        self,
        text: str,
        *,
        provider: str,
        emotion: str = "tsundere",
        config: dict[str, Any] | None = None,
        on_audio_chunk: Callable[[bytes, int], None] | None = None,
    ) -> TtsResult:
        clean = (text or "").strip()
        if not clean:
            return TtsResult(ok=False, provider=provider, error="没有要合成的文本")
        cfg = config or {}
        prov = (provider or "off").strip().lower()
        if prov == "off":
            return TtsResult(ok=False, provider="off", error="语音输出已关闭")

        with self._lock:
            self._cancelled = False
            t0 = time.perf_counter()
            if prov == "fish":
                res = self._synth_fish(clean, emotion, cfg.get("fish", {}), on_audio_chunk)
            elif prov == "qwen":
                res = self._synth_qwen(clean, cfg.get("qwen", {}), on_audio_chunk)
            elif prov == "openai":
                res = self._synth_openai(clean, cfg.get("openai", {}), on_audio_chunk)
            elif prov == "desktop":
                res = self._synth_desktop(clean, emotion, cfg.get("desktop", {}), on_audio_chunk)
            else:
                res = TtsResult(ok=False, provider=prov, error=f"未知 TTS 引擎: {prov}")
            res.elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return res

    # ── Fish Audio Live WSS ──────────────────────────────────────────────────

    def _ensure_fish_ws(self, url: str, api_key: str, model: str) -> WebSocketClient:
        now = time.monotonic()
        if self._ws is not None and not self._ws.closed and self._ws_url == url:
            if now - self._ws_used_at < 5.0 or self._ws.ping(timeout=2.0):
                return self._ws
            self._ws.close()
            self._ws = None
        headers = {"Authorization": f"Bearer {api_key}"}
        if model:
            headers["model"] = model
        ws = WebSocketClient(url, headers=headers, connect_timeout=15.0, read_timeout=45.0)
        self._ws = ws
        self._ws_url = url
        self._ws_used_at = time.monotonic()
        return ws

    def _synth_fish(
        self,
        text: str,
        emotion: str,
        fcfg: dict[str, Any],
        on_audio_chunk: Callable[[bytes, int], None] | None,
    ) -> TtsResult:
        url = str(fcfg.get("url", "wss://api.fish.audio/v1/tts/live")).strip()
        api_key = str(fcfg.get("api_key", "")).strip()
        voice_id = str(fcfg.get("voice_id", "")).strip()
        model = str(fcfg.get("model", "s2.1-pro-free")).strip()
        latency = str(fcfg.get("latency", "low")).strip().lower()
        speed = float(fcfg.get("speed", 1.0) or 1.0)
        if not api_key:
            return TtsResult(ok=False, provider="fish", error="Fish Audio 缺少 API Key")
        if not voice_id:
            return TtsResult(ok=False, provider="fish", error="Fish Audio 缺少 voice_id")
        if latency not in ("normal", "balanced", "low"):
            latency = "low"

        kept = self._ws is not None and not self._ws.closed
        res = self._run_fish_once(text, emotion, url, api_key, voice_id, model, latency, speed, on_audio_chunk)
        # Retry once if inherited kept socket dropped before sending text
        if not res.ok and not res.cancelled and kept and res.error.startswith("wire:"):
            if self._ws is not None:
                self._ws.close()
                self._ws = None
            res = self._run_fish_once(text, emotion, url, api_key, voice_id, model, latency, speed, on_audio_chunk)
        if not res.ok and self._ws is not None:
            self._ws.close()
            self._ws = None
        else:
            self._ws_used_at = time.monotonic()
        return res

    def _run_fish_once(
        self,
        text: str,
        emotion: str,
        url: str,
        api_key: str,
        voice_id: str,
        model: str,
        latency: str,
        speed: float,
        on_audio_chunk: Callable[[bytes, int], None] | None,
    ) -> TtsResult:
        sent_text = False
        assembled = bytearray()
        carry = b""
        try:
            ws = self._ensure_fish_ws(url, api_key, model)
            start_evt = {
                "event": "start",
                "request": {
                    "text": "",
                    "reference_id": voice_id,
                    "format": "pcm",
                    "sample_rate": FISH_SAMPLE_RATE,
                    "latency": latency,
                    "prosody": {"speed": speed},
                },
            }
            ws.send_binary(packb(start_evt))
            tagged = render_fish_emotion(text, emotion=emotion, continuation=False)
            ws.send_binary(packb({"event": "text", "text": tagged}))
            sent_text = True
            ws.send_binary(packb({"event": "stop"}))

            finished = False
            while not self._cancelled:
                op, raw = ws.recv()
                if op != OP_BINARY:
                    continue
                msg = unpackb(raw)
                if not isinstance(msg, dict):
                    return TtsResult(ok=False, provider="fish", error="Fish 返回非对象帧")
                kind = msg.get("event")
                if kind == "finish":
                    reason = msg.get("reason")
                    if reason != "stop":
                        return TtsResult(ok=False, provider="fish", error=f"Fish 合成错误: {reason}")
                    finished = True
                    break
                if kind == "audio":
                    audio = msg.get("audio")
                    if not isinstance(audio, (bytes, bytearray)):
                        continue
                    buf = carry + bytes(audio)
                    even_len = len(buf) & ~1
                    carry = buf[even_len:]
                    if even_len > 0:
                        pcm = buf[:even_len]
                        if len(assembled) + len(pcm) > MAX_AUDIO_BYTES:
                            return TtsResult(ok=False, provider="fish", error="Fish 音频流超限")
                        assembled.extend(pcm)
                        if on_audio_chunk is not None:
                            on_audio_chunk(pcm, FISH_SAMPLE_RATE)

            if self._cancelled:
                return TtsResult(ok=False, provider="fish", cancelled=True, error="已取消")
            if not finished:
                return TtsResult(ok=False, provider="fish", error="Fish 会话未正常 finish")
            if not assembled:
                return TtsResult(ok=False, provider="fish", error="Fish 未返回任何音频")
            return TtsResult(ok=True, provider="fish", pcm=bytes(assembled), sample_rate=FISH_SAMPLE_RATE)
        except Exception as err:
            if self._cancelled:
                return TtsResult(ok=False, provider="fish", cancelled=True, error="已取消")
            prefix = "" if sent_text else "wire:"
            return TtsResult(ok=False, provider="fish", error=f"{prefix}Fish WebSocket 失败: {err}")

    # ── Qwen / DashScope TTS HTTP ────────────────────────────────────────────

    def _synth_qwen(
        self,
        text: str,
        qcfg: dict[str, Any],
        on_audio_chunk: Callable[[bytes, int], None] | None,
    ) -> TtsResult:
        base = str(qcfg.get("base_url", "https://dashscope.aliyuncs.com/api/v1")).strip().rstrip("/")
        model = str(qcfg.get("model", "qwen3-tts-flash")).strip()
        voice = str(qcfg.get("voice_id", "")).strip()
        api_key = str(qcfg.get("api_key", "")).strip()
        preset = model.startswith("qwen3-tts")
        if preset and not voice and "-vc" not in model and "-vd" not in model:
            voice = "Cherry"
        if not api_key or not model or not voice:
            return TtsResult(ok=False, provider="qwen", error="千问 TTS 缺少 Key/模型/音色")

        ep = "/services/aigc/multimodal-generation/generation" if preset else "/services/audio/tts/SpeechSynthesizer"
        inp: dict[str, Any] = {"text": text[:2000], "voice": voice}
        if preset:
            inp["language_type"] = "Auto"
        else:
            inp["format"] = "wav"
            inp["sample_rate"] = 24000
        req = urllib.request.Request(
            base + ep,
            data=json.dumps({"model": model, "input": inp}, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=45.0) as resp:
                self._active_http = resp
                data = json.loads(resp.read(1 << 20).decode("utf-8", errors="replace"))
            audio_obj = (data.get("output") or {}).get("audio") or {}
            url = str(audio_obj.get("url") or "").strip()
            inline = str(audio_obj.get("data") or "").strip()
            if url:
                with urllib.request.urlopen(urllib.request.Request(url), timeout=45.0) as dl:
                    raw = dl.read(MAX_AUDIO_BYTES)
            elif inline:
                raw = base64.b64decode(inline)
            else:
                return TtsResult(ok=False, provider="qwen", error="千问响应缺少音频数据")
            sr, pcm = parse_wav_bytes(raw, default_rate=24000)
            if not pcm:
                return TtsResult(ok=False, provider="qwen", error="千问返回空音频")
            if on_audio_chunk is not None:
                on_audio_chunk(pcm, sr)
            return TtsResult(ok=True, provider="qwen", pcm=pcm, sample_rate=sr)
        except urllib.error.HTTPError as err:
            detail = ""
            try:
                body = json.loads(err.read(2048).decode("utf-8", errors="replace"))
                detail = str(body.get("code") or body.get("message") or "")[:60]
            except Exception:
                pass
            suffix = f" ({detail})" if detail else ""
            return TtsResult(ok=False, provider="qwen", error=f"千问 HTTP {err.code}{suffix}")
        except Exception as err:
            return TtsResult(ok=False, provider="qwen", error=f"千问合成失败: {err}")
        finally:
            self._active_http = None

    # ── OpenAI / Self-hosted /v1/audio/speech ────────────────────────────────

    def _synth_openai(
        self,
        text: str,
        ocfg: dict[str, Any],
        on_audio_chunk: Callable[[bytes, int], None] | None,
    ) -> TtsResult:
        base = str(ocfg.get("base_url", "")).strip().rstrip("/")
        model = str(ocfg.get("model", "tts-1")).strip()
        voice = str(ocfg.get("voice", "alloy")).strip()
        api_key = str(ocfg.get("api_key", "")).strip()
        if not base or not api_key:
            return TtsResult(ok=False, provider="openai", error="OpenAI TTS 缺少地址或 Key")
        req = urllib.request.Request(
            f"{base}/audio/speech",
            data=json.dumps(
                {"model": model, "input": text[:2000], "voice": voice, "response_format": "wav"},
                ensure_ascii=False,
            ).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=45.0) as resp:
                self._active_http = resp
                raw = resp.read(MAX_AUDIO_BYTES)
            sr, pcm = parse_wav_bytes(raw, default_rate=24000)
            if not pcm:
                return TtsResult(ok=False, provider="openai", error="TTS 返回空音频")
            if on_audio_chunk is not None:
                on_audio_chunk(pcm, sr)
            return TtsResult(ok=True, provider="openai", pcm=pcm, sample_rate=sr)
        except Exception as err:
            return TtsResult(ok=False, provider="openai", error=f"OpenAI TTS 失败: {err}")
        finally:
            self._active_http = None

    # ── Desktop Companion /mobile/tts ────────────────────────────────────────

    def _synth_desktop(
        self,
        text: str,
        emotion: str,
        dcfg: dict[str, Any],
        on_audio_chunk: Callable[[bytes, int], None] | None,
    ) -> TtsResult:
        base = str(dcfg.get("base_url", "")).strip().rstrip("/")
        token = str(dcfg.get("token", "")).strip()
        if not base:
            return TtsResult(ok=False, provider="desktop", error="未配置桌面端地址")
        qs = urllib.parse.urlencode({"text": text, "emotion": emotion})
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        req = urllib.request.Request(f"{base}/mobile/tts?{qs}", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                raw = resp.read(MAX_AUDIO_BYTES)
            sr, pcm = parse_wav_bytes(raw, default_rate=24000)
            if not pcm:
                return TtsResult(ok=False, provider="desktop", error="桌面端返回空音频")
            if on_audio_chunk is not None:
                on_audio_chunk(pcm, sr)
            return TtsResult(ok=True, provider="desktop", pcm=pcm, sample_rate=sr)
        except Exception as err:
            return TtsResult(ok=False, provider="desktop", error=f"桌面端 TTS 失败: {err}")


def enroll_qwen_voice(
    audio_path: Path,
    *,
    preferred_name: str = "amadeus_voice",
    target_model: str = "qwen3-tts-vc-2026-01-22",
    base_url: str = "https://dashscope.aliyuncs.com/api/v1",
    api_key: str = "",
) -> tuple[bool, str, str]:
    """Enroll a 5-60s reference voice sample on Alibaba Cloud DashScope (`qwen-voice-enrollment`).

    Returns `(ok, voice_id, error_or_status_message)`.
    """
    p = Path(audio_path)
    if not p.is_file():
        return False, "", f"参考音频不存在: {p}"
    size = p.stat().st_size
    if size < 1024 or size > MAX_AUDIO_BYTES:
        return False, "", f"参考音频大小异常（{size} bytes，需 1 KB ~ 8 MB）"
    key = (api_key or "").strip()
    if not key:
        return False, "", "缺少千问 API Key"

    ext = p.suffix.lower().lstrip(".")
    mime_map = {"wav": "audio/wav", "mp3": "audio/mpeg", "m4a": "audio/mp4", "ogg": "audio/ogg"}
    mime = mime_map.get(ext, "audio/wav")
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", preferred_name or "amadeus_voice")[:32] or "amadeus_voice"
    base = (base_url or "https://dashscope.aliyuncs.com/api/v1").strip().rstrip("/")
    payload = {
        "model": "qwen-voice-enrollment",
        "input": {
            "action": "create",
            "target_model": target_model.strip() or "qwen3-tts-vc-2026-01-22",
            "preferred_name": safe_name,
            "audio": {"data": f"data:{mime};base64,{b64}"},
        },
    }
    req = urllib.request.Request(
        f"{base}/services/audio/tts/customization",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60.0) as resp:
            data = json.loads(resp.read(1 << 18).decode("utf-8", errors="replace"))
        voice_id = str((data.get("output") or {}).get("voice") or "").strip()
        if not voice_id:
            return False, "", "百炼未返回 voice_id"
        return True, voice_id, f"复刻音色已创建 ({target_model})"
    except urllib.error.HTTPError as err:
        detail = ""
        try:
            body = json.loads(err.read(2048).decode("utf-8", errors="replace"))
            detail = str(body.get("code") or body.get("message") or "")[:120]
        except Exception:
            pass
        return False, "", f"音色复刻 HTTP {err.code}: {detail or err.reason}"
    except Exception as err:
        return False, "", f"音色复刻失败: {err}"
