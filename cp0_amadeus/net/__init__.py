"""Networking clients: DeepSeek/OpenAI SSE, Fish Live WSS, Qwen/OpenAI TTS, STT, and LAN Web Input."""
from __future__ import annotations

from cp0_amadeus.net.companion import DesktopCompanion, WebInputServer
from cp0_amadeus.net.llm_client import LlmClient, LlmResult
from cp0_amadeus.net.route_check import check_endpoint
from cp0_amadeus.net.stt_client import SttClient
from cp0_amadeus.net.tts_client import TtsClient, TtsResult

__all__ = [
    "DesktopCompanion",
    "LlmClient",
    "LlmResult",
    "SttClient",
    "TtsClient",
    "TtsResult",
    "WebInputServer",
    "check_endpoint",
]
