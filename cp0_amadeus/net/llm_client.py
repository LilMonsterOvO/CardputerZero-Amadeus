"""DeepSeek / OpenAI-compatible SSE streaming LLM client + ThinkingPolicy integration."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import socket
import ssl
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.request

from cp0_amadeus.memory.prompt import ThinkingPolicy


@dataclass
class LlmResult:
    ok: bool = False
    text: str = ""
    error: str = ""
    error_code: str = ""
    thinking_enabled: bool = False
    thinking_reason: str = ""
    elapsed_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)


class LlmClient:
    """Streaming SSE chat completions client compatible with DeepSeek & OpenAI /v1."""

    def __init__(self) -> None:
        self._cancel_event = threading.Event()
        self._active_resp: Any = None

    def cancel(self) -> None:
        self._cancel_event.set()
        resp = self._active_resp
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

    def stream_chat(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        user_text: str = "",
        thinking_mode: str = "auto",
        temperature: float = 0.85,
        timeout_sec: float = 45.0,
        on_delta: Callable[[str], None] | None = None,
    ) -> LlmResult:
        self._cancel_event.clear()
        start = time.perf_counter()

        base = (base_url or "").strip().rstrip("/")
        key = (api_key or "").strip()
        mdl = (model or "").strip()
        if not key:
            return LlmResult(ok=False, error="未配置大模型 API Key", error_code="no_key")
        if not base or not mdl:
            return LlmResult(ok=False, error="未配置服务端地址或模型名", error_code="no_url")

        decision = ThinkingPolicy.decide(user_text, thinking_mode)
        send_thinking_flag = self._should_send_thinking_field(mdl, thinking_mode)
        res = self._do_request(
            url=f"{base}/chat/completions",
            api_key=key,
            model=mdl,
            messages=messages,
            thinking=decision.thinking,
            thinking_reason=decision.reason,
            include_thinking_param=send_thinking_flag,
            temperature=temperature,
            timeout_sec=timeout_sec,
            on_delta=on_delta,
        )
        # Fallback if provider rejects `thinking` field on non-thinking model
        if (
            not res.ok
            and send_thinking_flag
            and res.error_code == "http_400"
            and ("thinking" in res.error.lower() or "enable_thinking" in res.error.lower())
        ):
            res = self._do_request(
                url=f"{base}/chat/completions",
                api_key=key,
                model=mdl,
                messages=messages,
                thinking=decision.thinking,
                thinking_reason=decision.reason,
                include_thinking_param=False,
                temperature=temperature,
                timeout_sec=timeout_sec,
                on_delta=on_delta,
            )
        res.elapsed_ms = (time.perf_counter() - start) * 1000.0
        return res

    @staticmethod
    def _should_send_thinking_field(model: str, thinking_mode: str) -> bool:
        m = model.lower()
        if any(tok in m for tok in ("reasoner", "r1", "v4", "thinking")):
            return True
        return thinking_mode in ("always", "never")

    def _do_request(
        self,
        *,
        url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        thinking: bool,
        thinking_reason: str,
        include_thinking_param: bool,
        temperature: float,
        timeout_sec: float,
        on_delta: Callable[[str], None] | None,
    ) -> LlmResult:
        body: dict[str, Any] = {
            "model": model,
            "stream": True,
            "messages": messages,
            "stream_options": {"include_usage": True},
        }
        if "reasoner" not in model.lower():
            body["temperature"] = temperature
        if include_thinking_param:
            low_url = url.lower()
            if "dashscope" in low_url or "aliyuncs.com" in low_url or "/compatible-mode/" in low_url:
                body["enable_thinking"] = bool(thinking)
            else:
                body["thinking"] = {"type": "enabled" if thinking else "disabled"}

        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "cp0-amadeus/0.1",
            },
        )
        result = LlmResult(thinking_enabled=thinking, thinking_reason=thinking_reason)
        chunks: list[str] = []
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                self._active_resp = resp
                for raw_line in resp:
                    if self._cancel_event.is_set():
                        result.error = "对话已取消"
                        result.error_code = "cancelled"
                        return result
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        event = json.loads(data_str)
                    except Exception:
                        continue
                    if isinstance(event.get("usage"), dict):
                        result.usage.update(event["usage"])
                    delta = self._extract_delta(event)
                    if delta:
                        chunks.append(delta)
                        if on_delta is not None:
                            on_delta(delta)
        except urllib.error.HTTPError as err:
            err_body = ""
            try:
                err_body = err.read(400).decode("utf-8", errors="replace")
            except Exception:
                pass
            result.error_code = f"http_{err.code}"
            result.error = f"HTTP {err.code}: {err_body[:160] or err.reason}"
            return result
        except (socket.timeout, TimeoutError):
            result.error_code = "timeout"
            result.error = "大模型请求超时"
            return result
        except ssl.SSLError as err:
            result.error_code = "tls"
            result.error = f"TLS 握手失败: {err}"
            return result
        except Exception as err:
            result.error_code = "offline"
            result.error = f"网络异常: {err}"
            return result
        finally:
            self._active_resp = None

        text = "".join(chunks)
        if not text:
            result.error_code = "no_text"
            result.error = "模型返回为空"
            return result
        result.ok = True
        result.text = text
        return result

    @staticmethod
    def _extract_delta(event: dict[str, Any]) -> str:
        choices = event.get("choices") or []
        if not choices:
            return ""
        c0 = choices[0] or {}
        delta = c0.get("delta") or {}
        if isinstance(delta, dict) and delta.get("content"):
            return str(delta["content"])
        msg = c0.get("message") or {}
        if isinstance(msg, dict) and msg.get("content"):
            return str(msg["content"])
        return ""
