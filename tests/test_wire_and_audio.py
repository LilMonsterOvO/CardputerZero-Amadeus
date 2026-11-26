"""Unit & local-server integration tests for msgpack_lite, ws_lite, LLM SSE, Fish/Qwen TTS, STT, and PCM."""
from __future__ import annotations

import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import socket
import struct
import sys
import threading
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cp0_amadeus.audio.pcm import (
    compute_rms_level,
    highpass_90hz,
    parse_wav_bytes,
    pcm16_to_wav_bytes,
    resample_pcm16,
    synthesize_ring_wav,
)
from cp0_amadeus.cli import main as cli_main
from cp0_amadeus.config import ConfigStore
from cp0_amadeus.net.llm_client import LlmClient
from cp0_amadeus.net.msgpack_lite import packb, unpackb
from cp0_amadeus.net.stt_client import SttClient
from cp0_amadeus.net.tts_client import TtsClient, enroll_qwen_voice, render_fish_emotion


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class TestWireAndAudio(unittest.TestCase):
    def test_msgpack_roundtrip_and_fish_tags(self) -> None:
        sample = {
            "event": "start",
            "request": {
                "text": "",
                "reference_id": "abc123",
                "format": "pcm",
                "sample_rate": 44100,
                "latency": "low",
                "prosody": {"speed": 1.0},
            },
            "neg": -42,
            "big": 100000,
            "bin": b"\x00\x01\xfe\xff",
            "arr": [True, False, None, "红莉栖"],
        }
        packed = packb(sample)
        self.assertEqual(unpackb(packed), sample)

        tagged = render_fish_emotion("第一句。第二句？", emotion="tsundere", continuation=False)
        self.assertTrue(tagged.startswith("[playfully defensive, slightly annoyed]第一句。"))
        self.assertIn("[softly, smiling]第二句？", tagged)
        self.assertEqual(
            render_fish_emotion("[测试]后续", emotion="tsundere", continuation=True),
            "[softly, smiling]（测试）后续",
        )

    def test_local_fish_websocket_tts_flow(self) -> None:
        srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(1)
        port = srv_sock.getsockname()[1]
        received_events: list[dict] = []
        fake_pcm = (np.sin(np.linspace(0, 20, 4410)) * 12000).astype("<i2").tobytes()

        def _server() -> None:
            conn, _ = srv_sock.accept()
            with conn:
                buf = b""
                while b"\r\n\r\n" not in buf:
                    buf += conn.recv(4096)
                hdr = buf.split(b"\r\n\r\n", 1)[0].decode("utf-8")
                key = ""
                for ln in hdr.split("\r\n"):
                    if ln.lower().startswith("sec-websocket-key:"):
                        key = ln.split(":", 1)[1].strip()
                accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
                conn.sendall(
                    (
                        "HTTP/1.1 101 Switching Protocols\r\n"
                        "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                    ).encode("ascii")
                )
                rx = bytearray(buf.split(b"\r\n\r\n", 1)[1])

                def _read_ws() -> bytes:
                    while len(rx) < 2:
                        rx.extend(conn.recv(4096))
                    b0, b1 = rx[0], rx[1]
                    del rx[:2]
                    length = b1 & 0x7F
                    if length == 126:
                        while len(rx) < 2:
                            rx.extend(conn.recv(4096))
                        length = struct.unpack(">H", rx[:2])[0]
                        del rx[:2]
                    mask = bytes(rx[:4])
                    del rx[:4]
                    while len(rx) < length:
                        rx.extend(conn.recv(4096))
                    data = bytes(rx[i] ^ mask[i & 3] for i in range(length))
                    del rx[:length]
                    return data

                def _send_ws(payload: bytes) -> None:
                    hdr_b = bytearray([0x82])
                    if len(payload) < 126:
                        hdr_b.append(len(payload))
                    else:
                        hdr_b.append(126)
                        hdr_b.extend(struct.pack(">H", len(payload)))
                    conn.sendall(bytes(hdr_b) + payload)

                for _ in range(3):
                    received_events.append(unpackb(_read_ws()))
                _send_ws(packb({"event": "audio", "audio": fake_pcm[:2001]}))
                _send_ws(packb({"event": "audio", "audio": fake_pcm[2001:]}))
                _send_ws(packb({"event": "finish", "reason": "stop"}))

        th = threading.Thread(target=_server, daemon=True)
        th.start()
        client = TtsClient()
        try:
            res = client.synthesize(
                "おはよう。",
                provider="fish",
                emotion="tsundere",
                config={
                    "fish": {
                        "url": f"ws://127.0.0.1:{port}/v1/tts/live",
                        "api_key": "test_key",
                        "voice_id": "0123456789abcdef0123456789abcdef",
                        "model": "s2.1-pro-free",
                    }
                },
            )
            self.assertTrue(res.ok, msg=res.error)
            self.assertEqual(res.pcm, fake_pcm)
            self.assertEqual([e["event"] for e in received_events], ["start", "text", "stop"])
        finally:
            client.close()
            srv_sock.close()

    def test_local_sse_llm_and_stt_mock_servers(self) -> None:
        captured: dict = {}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(n)
                if self.path.endswith("/chat/completions"):
                    captured["llm_req"] = json.loads(body.decode("utf-8"))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    lines = [
                        'data: {"choices":[{"delta":{"content":"[EMO normal]テスト。"}}]}\n\n',
                        'data: {"choices":[{"delta":{"content":"[ZH]测试成功。[/ZH]"}}],"usage":{"total_tokens":12}}\n\n',
                        "data: [DONE]\n\n",
                    ]
                    for ln in lines:
                        self.wfile.write(ln.encode("utf-8"))
                elif self.path.endswith("/audio/transcriptions"):
                    captured["stt_bytes"] = len(body)
                    out = json.dumps({"text": "红莉栖你好"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)

        srv = HTTPServer(("127.0.0.1", 0), Handler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{srv.server_port}/v1"
            llm = LlmClient()
            deltas: list[str] = []
            res = llm.stream_chat(
                base_url=base,
                api_key="sk-test",
                model="deepseek-chat",
                messages=[{"role": "user", "content": "hi"}],
                user_text="hi",
                on_delta=deltas.append,
            )
            self.assertTrue(res.ok, msg=res.error)
            self.assertIn("测试成功", res.text)
            self.assertEqual(res.usage.get("total_tokens"), 12)

            pcm = (np.ones(3200, dtype="<i2") * 500).tobytes()
            stt_res = SttClient.transcribe(
                pcm, sample_rate=16000, provider="openai", config={"base_url": base, "api_key": "sk-stt", "model": "whisper-1"}
            )
            self.assertTrue(stt_res.ok, msg=stt_res.error)
            self.assertEqual(stt_res.text, "红莉栖你好")
            self.assertGreater(captured["stt_bytes"], len(pcm))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_pcm_wav_resample_and_chime(self) -> None:
        ring = synthesize_ring_wav(22050)
        sr, pcm = parse_wav_bytes(ring)
        self.assertEqual(sr, 22050)
        self.assertGreater(len(pcm), 5000)

        # Simulate streaming 0x7fffff9b WAV placeholder from Qwen TTS
        fake_wav = bytearray(pcm16_to_wav_bytes(pcm[:2400], sample_rate=24000))
        struct.pack_into("<I", fake_wav, 4, 0x7FFFFF9B)
        struct.pack_into("<I", fake_wav, 40, 0x7FFFFF9B)
        sr2, pcm2 = parse_wav_bytes(bytes(fake_wav))
        self.assertEqual(sr2, 24000)
        self.assertEqual(len(pcm2), 2400)

        down = resample_pcm16(pcm2, 24000, 16000)
        self.assertAlmostEqual(len(down) / 2, (len(pcm2) / 2) * (16000 / 24000), delta=2)
        filtered = highpass_90hz(down, 16000)
        self.assertEqual(len(filtered), len(down))
        self.assertGreaterEqual(compute_rms_level(pcm), 0.01)

    def test_qwen_tts_and_qwen_asr_mock_and_readiness(self) -> None:
        import tempfile
        captured: dict = {}
        wav_sample = pcm16_to_wav_bytes((np.ones(2400, dtype="<i2") * 600).tobytes(), sample_rate=24000)

        class QwenHandler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_GET(self) -> None:
                if self.path == "/audio/out.wav":
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Content-Length", str(len(wav_sample)))
                    self.end_headers()
                    self.wfile.write(wav_sample)

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(n).decode("utf-8"))
                captured["auth"] = self.headers.get("Authorization", "")
                if self.path.endswith("/services/aigc/multimodal-generation/generation"):
                    captured["tts_req"] = payload
                    port = self.server.server_port
                    out = json.dumps({"output": {"audio": {"url": f"http://127.0.0.1:{port}/audio/out.wav"}}}).encode("utf-8")
                elif self.path.endswith("/compatible-mode/v1/chat/completions"):
                    captured["asr_req"] = payload
                    out = json.dumps({"choices": [{"message": {"content": "欢迎回到实验室"}}]}).encode("utf-8")
                else:
                    out = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        srv = HTTPServer(("127.0.0.1", 0), QwenHandler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            tts_base = f"http://127.0.0.1:{srv.server_port}/api/v1"
            asr_base = f"http://127.0.0.1:{srv.server_port}/compatible-mode/v1"
            tts = TtsClient()
            tres = tts.synthesize(
                "おはよう。",
                provider="qwen",
                config={
                    "qwen": {
                        "base_url": tts_base,
                        "model": "qwen3-tts-flash",
                        "voice_id": "",
                        "api_key": "sk-qwen-test",
                    }
                },
            )
            self.assertTrue(tres.ok, msg=tres.error)
            self.assertEqual(captured["tts_req"]["input"]["voice"], "Cherry")
            self.assertEqual(len(tres.pcm), 4800)

            mic_pcm = (np.ones(3200, dtype="<i2") * 300).tobytes()
            sres = SttClient.transcribe(
                mic_pcm,
                sample_rate=16000,
                provider="qwen",
                config={
                    "qwen_base_url": asr_base,
                    "qwen_model": "qwen3-asr-flash",
                    "language": "zh",
                    "qwen": {"api_key": "sk-qwen-test"},
                },
            )
            self.assertTrue(sres.ok, msg=sres.error)
            self.assertEqual(sres.text, "欢迎回到实验室")
            self.assertEqual(captured["asr_req"]["model"], "qwen3-asr-flash")
            audio_uri = captured["asr_req"]["messages"][0]["content"][0]["input_audio"]["data"]
            self.assertTrue(audio_uri.startswith("data:audio/wav;base64,"))
            self.assertEqual(captured["asr_req"]["asr_options"]["language"], "zh")

            with tempfile.TemporaryDirectory() as tmp:
                cfg = ConfigStore(Path(tmp))
                cfg.set("llm", "api_key", value="sk-ds")
                cfg.set("tts", "provider", value="qwen")
                cfg.set("tts", "qwen", "api_key", value="sk-qwen-test")
                cfg.set("stt", "provider", value="qwen")
                summary = cfg.readiness_summary()
                self.assertTrue(summary["llm_ok"])
                self.assertTrue(summary["tts_ok"])
                self.assertTrue(summary["stt_ok"])

            # Verify Voice Enrollment mock + DashScope single-key set-config preset
            with tempfile.TemporaryDirectory() as tmp:
                tmp_dir = Path(tmp)
                wav_path = tmp_dir / "sample.wav"
                wav_path.write_bytes(wav_sample)
                ok_v, vid, _ = enroll_qwen_voice(
                    wav_path,
                    preferred_name="kurisu-test!",
                    base_url=tts_base,
                    api_key="sk-qwen-test",
                )
                # Handler didn't capture /customization yet, verify below with dedicated check or inspect
                self.assertFalse(ok_v)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_single_qwen_key_preset_set_config_and_voice_enrollment(self) -> None:
        import io
        import tempfile
        from contextlib import redirect_stdout
        from unittest import mock

        captured: dict = {}

        class EnrollHandler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                return

            def do_POST(self) -> None:
                n = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(n).decode("utf-8"))
                if self.path.endswith("/services/audio/tts/customization"):
                    captured["enroll"] = payload
                    out = json.dumps({"output": {"voice": "qwen-vc-kurisu-001"}}).encode("utf-8")
                elif self.path.endswith("/compatible-mode/v1/chat/completions"):
                    captured["dash_llm"] = payload
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(b'data: {"choices":[{"delta":{"content":"[EMO normal]OK[ZH]\xe5\xa5\xbd[/ZH]"}}]}\n\n')
                    self.wfile.write(b"data: [DONE]\n\n")
                    return
                else:
                    out = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        srv = HTTPServer(("127.0.0.1", 0), EnrollHandler)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                cfg_dir = Path(tmp) / "cfg"
                wav_path = Path(tmp) / "kurisu_ref.wav"
                wav_path.write_bytes(pcm16_to_wav_bytes((np.ones(2400, dtype="<i2") * 300).tobytes(), sample_rate=16000))

                buf = io.StringIO()
                stdin_mock = io.StringIO(json.dumps({"preset": "qwen", "tts": {"qwen": {"api_key": "sk-only-one-qwen-key"}}}))
                with mock.patch("sys.stdin", stdin_mock), redirect_stdout(buf):
                    rc = cli_main(["--config-dir", str(cfg_dir), "set-config", "--json-stdin"])
                self.assertEqual(rc, 0)
                out = json.loads(buf.getvalue())
                self.assertTrue(out["readiness"]["llm_ok"])
                self.assertTrue(out["readiness"]["tts_ok"])
                self.assertTrue(out["readiness"]["stt_ok"])
                self.assertEqual(out["llm_provider"], "qwen")
                self.assertEqual(out["llm_model"], "qwen-plus")

                cfg = ConfigStore(cfg_dir)
                self.assertEqual(cfg.effective_llm_api_key(), "sk-only-one-qwen-key")

                ok_v, vid, _ = enroll_qwen_voice(
                    wav_path,
                    preferred_name="kurisu",
                    target_model="qwen3-tts-vc-2026-01-22",
                    base_url=f"http://127.0.0.1:{srv.server_port}/api/v1",
                    api_key="sk-only-one-qwen-key",
                )
                self.assertTrue(ok_v)
                self.assertEqual(vid, "qwen-vc-kurisu-001")
                self.assertEqual(captured["enroll"]["model"], "qwen-voice-enrollment")

                llm = LlmClient()
                res = llm.stream_chat(
                    base_url=f"http://127.0.0.1:{srv.server_port}/compatible-mode/v1",
                    api_key="sk-only-one-qwen-key",
                    model="qwen-plus",
                    messages=[{"role": "user", "content": "hi"}],
                    thinking_mode="never",
                )
                self.assertTrue(res.ok, msg=res.error)
                self.assertEqual(captured["dash_llm"].get("enable_thinking"), False)
                self.assertNotIn("thinking", captured["dash_llm"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
