"""Qwen3-ASR / Whisper / SenseVoice OpenAI-compatible STT client & Desktop /mobile/asr proxy."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
from typing import Any
import urllib.error
import urllib.request

from cp0_amadeus.audio.pcm import pcm16_to_wav_bytes


@dataclass
class SttResult:
    ok: bool = False
    text: str = ""
    error: str = ""


class SttClient:
    """Uploads 16 kHz PCM16LE WAV to Qwen3-ASR / Whisper / desktop proxy."""

    @staticmethod
    def transcribe(
        pcm: bytes,
        *,
        sample_rate: int = 16000,
        provider: str = "openai",
        config: dict[str, Any] | None = None,
    ) -> SttResult:
        if not pcm or len(pcm) < 640:
            return SttResult(ok=False, error="录音过短")
        cfg = config or {}
        prov = (provider or "off").strip().lower()
        if prov == "off":
            return SttResult(ok=False, error="语音识别已关闭")
        wav_bytes = pcm16_to_wav_bytes(pcm, sample_rate=sample_rate)

        if prov == "desktop":
            base = str(cfg.get("desktop", {}).get("base_url", "")).strip().rstrip("/")
            token = str(cfg.get("desktop", {}).get("token", "")).strip()
            if not base:
                return SttResult(ok=False, error="未配置桌面端地址")
            return SttClient._post_multipart(
                url=f"{base}/mobile/asr",
                api_key=token,
                wav_bytes=wav_bytes,
                fields={},
                file_field="audio",
            )

        if prov == "qwen":
            return SttClient._post_qwen_asr(wav_bytes=wav_bytes, cfg=cfg)

        base = str(cfg.get("base_url", "")).strip().rstrip("/")
        model = str(cfg.get("model", "whisper-1")).strip()
        lang = str(cfg.get("language", "zh")).strip()
        api_key = str(cfg.get("api_key", "")).strip()
        if not base or not api_key:
            return SttResult(ok=False, error="未配置语音识别地址或 Key")
        fields = {"model": model}
        if lang:
            fields["language"] = lang
        return SttClient._post_multipart(
            url=f"{base}/audio/transcriptions",
            api_key=api_key,
            wav_bytes=wav_bytes,
            fields=fields,
            file_field="file",
        )

    @staticmethod
    def _post_qwen_asr(*, wav_bytes: bytes, cfg: dict[str, Any]) -> SttResult:
        qwen_cfg = cfg.get("qwen") or {}
        base = str(
            cfg.get("qwen_base_url") or "https://dashscope.aliyuncs.com/compatible-mode/v1"
        ).strip().rstrip("/")
        model = str(cfg.get("qwen_model") or "qwen3-asr-flash").strip()
        lang = str(cfg.get("language", "zh")).strip()
        api_key = str(cfg.get("api_key") or qwen_cfg.get("api_key") or "").strip()
        if not base or not model or not api_key:
            return SttResult(ok=False, error="千问 STT 缺少地址、模型或千问 Key")

        b64 = base64.b64encode(wav_bytes).decode("ascii")
        asr_opts: dict[str, Any] = {"enable_itn": True}
        if lang:
            asr_opts["language"] = lang
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_audio",
                            "input_audio": {"data": f"data:audio/wav;base64,{b64}"},
                        }
                    ],
                }
            ],
            "stream": False,
            "asr_options": asr_opts,
        }
        req = urllib.request.Request(
            f"{base}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "cp0-amadeus/0.1",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                raw = resp.read(1 << 18).decode("utf-8", errors="replace")
            data = json.loads(raw)
            msg = ((data.get("choices") or [{}])[0].get("message") or {})
            content = msg.get("content", "")
            if isinstance(content, list):
                txt = "".join(str(p.get("text") or "") for p in content if isinstance(p, dict)).strip()
            else:
                txt = str(content or "").strip()
            if not txt:
                return SttResult(ok=False, error="千问 STT 未识别出有效文字")
            return SttResult(ok=True, text=txt)
        except urllib.error.HTTPError as err:
            detail = ""
            try:
                body = json.loads(err.read(2048).decode("utf-8", errors="replace"))
                err_obj = body.get("error") or body
                detail = str(err_obj.get("code") or err_obj.get("message") or "")[:60]
            except Exception:
                pass
            suffix = f" ({detail})" if detail else ""
            return SttResult(ok=False, error=f"千问 STT HTTP {err.code}{suffix}")
        except Exception as err:
            return SttResult(ok=False, error=f"千问 STT 请求失败: {err}")

    @staticmethod
    def _post_multipart(
        *,
        url: str,
        api_key: str,
        wav_bytes: bytes,
        fields: dict[str, str],
        file_field: str = "file",
    ) -> SttResult:
        boundary = f"----cp0amadeus{os.urandom(8).hex()}"
        body = bytearray()
        for k, v in fields.items():
            body.extend(f"--{boundary}\r\n".encode("ascii"))
            body.extend(f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8"))
        body.extend(f"--{boundary}\r\n".encode("ascii"))
        body.extend(
            f'Content-Disposition: form-data; name="{file_field}"; filename="speech.wav"\r\n'
            f"Content-Type: audio/wav\r\n\r\n".encode("ascii")
        )
        body.extend(wav_bytes)
        body.extend(f"\r\n--{boundary}--\r\n".encode("ascii"))

        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "cp0-amadeus/0.1",
        }
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(url, data=bytes(body), method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                raw = resp.read(1 << 18).decode("utf-8", errors="replace")
            data = json.loads(raw) if raw.strip().startswith("{") else {"text": raw}
            txt = str(data.get("text") or data.get("transcript") or "").strip()
            if not txt:
                return SttResult(ok=False, error="未识别出有效文字")
            return SttResult(ok=True, text=txt)
        except urllib.error.HTTPError as err:
            return SttResult(ok=False, error=f"STT HTTP {err.code}")
        except Exception as err:
            return SttResult(ok=False, error=f"STT 请求失败: {err}")
