"""Half-duplex AudioEngine for CardputerZero ALSA (ES8389) & Windows PC simulation."""
from __future__ import annotations

import ctypes
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Callable

from cp0_amadeus.audio.pcm import compute_rms_level, highpass_90hz, resample_pcm16


class _WinmmRecorder:
    """Minimal zero-dependency Windows waveIn microphone recorder via winmm.dll."""

    class _WAVEFORMATEX(ctypes.Structure):
        _fields_ = [
            ("wFormatTag", ctypes.c_uint16),
            ("nChannels", ctypes.c_uint16),
            ("nSamplesPerSec", ctypes.c_uint32),
            ("nAvgBytesPerSec", ctypes.c_uint32),
            ("nBlockAlign", ctypes.c_uint16),
            ("wBitsPerSample", ctypes.c_uint16),
            ("cbSize", ctypes.c_uint16),
        ]

    class _WAVEHDR(ctypes.Structure):
        _fields_ = [
            ("lpData", ctypes.c_char_p),
            ("dwBufferLength", ctypes.c_uint32),
            ("dwBytesRecorded", ctypes.c_uint32),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", ctypes.c_uint32),
            ("dwLoops", ctypes.c_uint32),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]

    def __init__(self, sample_rate: int = 16000) -> None:
        self.sample_rate = sample_rate
        self._winmm = ctypes.windll.winmm
        self._handle = ctypes.c_void_p()
        self._running = False
        self._thread: threading.Thread | None = None
        self._chunks: list[bytes] = []
        self._level = 0.0

    def start(self) -> bool:
        fmt = self._WAVEFORMATEX(1, 1, self.sample_rate, self.sample_rate * 2, 2, 16, 0)
        rc = self._winmm.waveInOpen(ctypes.byref(self._handle), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0)
        if rc != 0:
            return False
        self._chunks.clear()
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="winmm-rec", daemon=True)
        self._thread.start()
        return True

    def _loop(self) -> None:
        chunk_bytes = (self.sample_rate // 10) * 2
        bufs = [ctypes.create_string_buffer(chunk_bytes) for _ in range(3)]
        hdrs = [
            self._WAVEHDR(ctypes.cast(b, ctypes.c_char_p), chunk_bytes, 0, 0, 0, 0, None, 0)
            for b in bufs
        ]
        for h in hdrs:
            self._winmm.waveInPrepareHeader(self._handle, ctypes.byref(h), ctypes.sizeof(h))
            self._winmm.waveInAddBuffer(self._handle, ctypes.byref(h), ctypes.sizeof(h))
        self._winmm.waveInStart(self._handle)
        while self._running:
            for i, h in enumerate(hdrs):
                if h.dwFlags & 0x01:  # WHDR_DONE
                    n = int(h.dwBytesRecorded)
                    if n > 0:
                        raw = bufs[i].raw[:n]
                        self._chunks.append(raw)
                        self._level = compute_rms_level(raw)
                    h.dwFlags = 0
                    h.dwBytesRecorded = 0
                    self._winmm.waveInPrepareHeader(self._handle, ctypes.byref(h), ctypes.sizeof(h))
                    self._winmm.waveInAddBuffer(self._handle, ctypes.byref(h), ctypes.sizeof(h))
            time.sleep(0.02)
        self._winmm.waveInStop(self._handle)
        self._winmm.waveInReset(self._handle)
        for h in hdrs:
            self._winmm.waveInUnprepareHeader(self._handle, ctypes.byref(h), ctypes.sizeof(h))
        self._winmm.waveInClose(self._handle)
        self._level = 0.0

    def stop(self) -> bytes:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        return b"".join(self._chunks)

    @property
    def level(self) -> float:
        return self._level


class AudioEngine:
    """Half-duplex audio capture/playback (ALSA on CardputerZero, pygame/winmm on Windows)."""

    def __init__(self, headless: bool = False, sample_rate: int = 16000) -> None:
        self.headless = headless
        self.sample_rate = sample_rate
        self.playback_level: float = 0.0
        self.capture_level: float = 0.0
        self.playing: bool = False
        self.recording: bool = False
        self._stop_play = threading.Event()
        self._play_proc: subprocess.Popen[bytes] | None = None
        self._rec_proc: subprocess.Popen[bytes] | None = None
        self._rec_chunks: list[bytes] = []
        self._rec_thread: threading.Thread | None = None
        self._win_rec: _WinmmRecorder | None = None
        self._mixer_ready = False
        self._alsa_out_dev: str = "default"
        self._alsa_in_dev: str = "default"
        self._init_playback()

    def _init_playback(self) -> None:
        if self.headless:
            return
        if sys.platform.startswith("linux"):
            self._alsa_out_dev = self._probe_alsa_device(capture=False)
            self._alsa_in_dev = self._probe_alsa_device(capture=True)
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=24000, size=-16, channels=1, buffer=1024)
            self._mixer_ready = True
        except Exception:
            self._mixer_ready = False

    @staticmethod
    def _probe_alsa_device(capture: bool = False) -> str:
        cmd = ["arecord" if capture else "aplay", "-l"]
        if not shutil.which(cmd[0]):
            return "default"
        try:
            out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=2.0)
            for line in out.splitlines():
                low = line.lower()
                if "es8389" in low or "card " in low:
                    import re
                    m = re.search(r"card\s+(\d+).*?device\s+(\d+)", low)
                    if m and ("es8389" in low or "codec" in low or "i2s" in low):
                        return f"plughw:{m.group(1)},{m.group(2)}"
        except Exception:
            pass
        return "default"

    @staticmethod
    def _pipewire_env() -> dict[str, str]:
        env = dict(os.environ)
        if not env.get("XDG_RUNTIME_DIR") and hasattr(os, "getuid"):
            env["XDG_RUNTIME_DIR"] = f"/run/user/{os.getuid()}"
        return env

    @classmethod
    def _has_pipewire(cls) -> bool:
        if not sys.platform.startswith("linux") or not shutil.which("pw-cat"):
            return False
        runtime_dir = cls._pipewire_env().get("XDG_RUNTIME_DIR", "")
        return bool(runtime_dir and Path(runtime_dir, "pipewire-0").exists())

    def play_wav_file(self, path: Path, volume: float = 0.85) -> None:
        if self.headless or not path.exists():
            return
        if self._mixer_ready:
            try:
                import pygame
                snd = pygame.mixer.Sound(str(path))
                snd.set_volume(max(0.0, min(1.0, volume)))
                snd.play()
                return
            except Exception:
                pass
        if self._has_pipewire():
            try:
                subprocess.Popen(
                    ["pw-cat", "--playback", f"--volume={max(0.0, min(1.0, volume)):.2f}", str(path)],
                    env=self._pipewire_env(),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass
        if sys.platform.startswith("linux") and shutil.which("aplay"):
            try:
                subprocess.Popen(
                    ["aplay", "-q", "-D", self._alsa_out_dev, str(path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                pass

    def play_pcm16(
        self,
        pcm: bytes,
        sample_rate: int = 44100,
        volume: float = 0.85,
        on_level: Callable[[float], None] | None = None,
    ) -> None:
        """Play PCM16LE mono audio synchronously while emitting real-time mouth-sync level."""
        if not pcm or self.headless:
            return
        self._stop_play.clear()
        self.playing = True
        try:
            # Enforce half-duplex guard: never capture during speaker playback
            if self.recording:
                self.stop_capture()

            if self._has_pipewire():
                vol = max(0.0, min(1.0, float(volume)))
                self._stream_pcm_proc(
                    [
                        "pw-cat",
                        "--playback",
                        "--raw",
                        f"--rate={sample_rate}",
                        "--channels=1",
                        "--format=s16",
                        f"--volume={vol:.2f}",
                        "-",
                    ],
                    pcm,
                    sample_rate,
                    on_level,
                    env=self._pipewire_env(),
                )
                return

            if sys.platform.startswith("linux") and shutil.which("aplay"):
                self._stream_pcm_proc(
                    ["aplay", "-q", "-D", self._alsa_out_dev, "-f", "S16_LE", "-c", "1", "-r", str(sample_rate)],
                    pcm,
                    sample_rate,
                    on_level,
                )
                return

            if self._mixer_ready:
                self._play_via_pygame(pcm, sample_rate, volume, on_level)
        finally:
            self.playing = False
            self.playback_level = 0.0
            if on_level is not None:
                on_level(0.0)

    def _stream_pcm_proc(
        self,
        cmd: list[str],
        pcm: bytes,
        sample_rate: int,
        on_level: Callable[[float], None] | None,
        *,
        env: dict[str, str] | None = None,
    ) -> None:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._play_proc = proc
        chunk_bytes = max(320, (sample_rate // 20) * 2)  # 50 ms frame
        try:
            assert proc.stdin is not None
            for off in range(0, len(pcm), chunk_bytes):
                if self._stop_play.is_set():
                    break
                seg = pcm[off : off + chunk_bytes]
                lvl = compute_rms_level(seg)
                self.playback_level = lvl
                if on_level is not None:
                    on_level(lvl)
                proc.stdin.write(seg)
                proc.stdin.flush()
                time.sleep(0.045)
            proc.stdin.close()
            proc.wait(timeout=2.0)
        except Exception:
            pass
        finally:
            if proc.poll() is None:
                proc.terminate()
            self._play_proc = None

    def _play_via_pygame(
        self, pcm: bytes, sample_rate: int, volume: float, on_level: Callable[[float], None] | None
    ) -> None:
        import pygame

        mixer_info = pygame.mixer.get_init()
        target_sr = mixer_info[0] if mixer_info else 24000
        play_pcm = resample_pcm16(pcm, sample_rate, target_sr) if sample_rate != target_sr else pcm
        from cp0_amadeus.audio.pcm import pcm16_to_wav_bytes

        wav_io = io.BytesIO(pcm16_to_wav_bytes(play_pcm, sample_rate=target_sr))
        snd = pygame.mixer.Sound(file=wav_io)
        snd.set_volume(max(0.0, min(1.0, volume)))
        ch = snd.play()
        total_sec = len(play_pcm) / (2.0 * target_sr)
        chunk_bytes = max(320, (target_sr // 20) * 2)
        t0 = time.monotonic()
        while ch is not None and ch.get_busy() and not self._stop_play.is_set():
            elapsed = time.monotonic() - t0
            idx = int(elapsed * target_sr) * 2
            seg = play_pcm[idx : idx + chunk_bytes]
            lvl = compute_rms_level(seg)
            self.playback_level = lvl
            if on_level is not None:
                on_level(lvl)
            if elapsed > total_sec + 0.5:
                break
            time.sleep(0.03)
        if self._stop_play.is_set() and ch is not None:
            ch.stop()

    def stop_playback(self) -> None:
        self._stop_play.set()
        if self._play_proc is not None and self._play_proc.poll() is None:
            try:
                self._play_proc.terminate()
            except Exception:
                pass
        if self._mixer_ready:
            try:
                import pygame
                pygame.mixer.stop()
            except Exception:
                pass

    # ── Microphone Capture (Push-to-Talk) ────────────────────────────────────

    def start_capture(self) -> tuple[bool, str]:
        if self.headless:
            return False, "无头模式无麦克风"
        if self.playing:
            self.stop_playback()
        if self.recording:
            return True, ""
        self._rec_chunks = []

        if sys.platform.startswith("linux"):
            if not shutil.which("arecord"):
                return False, "缺少 arecord（alsa-utils）"
            try:
                self._rec_proc = subprocess.Popen(
                    [
                        "arecord",
                        "-q",
                        "-D",
                        self._alsa_in_dev,
                        "-f",
                        "S16_LE",
                        "-c",
                        "1",
                        "-r",
                        str(self.sample_rate),
                        "-t",
                        "raw",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                self.recording = True
                self._rec_thread = threading.Thread(target=self._alsa_read_loop, daemon=True)
                self._rec_thread.start()
                return True, ""
            except Exception as err:
                return False, f"arecord 启动失败: {err}"

        if sys.platform == "win32":
            rec = _WinmmRecorder(sample_rate=self.sample_rate)
            if rec.start():
                self._win_rec = rec
                self.recording = True
                return True, ""
            return False, "Windows 麦克风打开失败"

        return False, "当前平台不支持录音"

    def _alsa_read_loop(self) -> None:
        proc = self._rec_proc
        if proc is None or proc.stdout is None:
            return
        chunk = (self.sample_rate // 10) * 2
        while self.recording and proc.poll() is None:
            data = proc.stdout.read(chunk)
            if not data:
                break
            self._rec_chunks.append(data)
            self.capture_level = compute_rms_level(data)
        self.capture_level = 0.0

    def current_capture_level(self) -> float:
        if self._win_rec is not None:
            return self._win_rec.level
        return self.capture_level

    def stop_capture(self) -> bytes:
        if not self.recording:
            return b""
        self.recording = False
        raw = b""
        if self._rec_proc is not None:
            try:
                self._rec_proc.terminate()
                self._rec_proc.wait(timeout=1.0)
            except Exception:
                pass
            if self._rec_thread is not None:
                self._rec_thread.join(timeout=1.0)
            self._rec_proc = None
            raw = b"".join(self._rec_chunks)
        elif self._win_rec is not None:
            raw = self._win_rec.stop()
            self._win_rec = None
        self.capture_level = 0.0
        return highpass_90hz(raw, sample_rate=self.sample_rate) if raw else b""

    def close(self) -> None:
        self.stop_playback()
        if self.recording:
            self.stop_capture()
