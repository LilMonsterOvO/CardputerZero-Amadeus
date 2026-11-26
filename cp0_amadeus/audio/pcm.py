"""PCM16LE WAV parsing, NumPy resampling, 90Hz high-pass, lip-sync envelope & chime synth."""
from __future__ import annotations

import io
import math
import struct
import wave
import numpy as np


def parse_wav_bytes(raw: bytes, default_rate: int = 24000) -> tuple[int, bytes]:
    """Parse WAV header safely (even with 0x7fffff9b streaming size placeholder), returning (rate, mono_pcm16)."""
    if len(raw) < 12 or raw[:4] != b"RIFF":
        return default_rate, raw
    rate = default_rate
    channels = 1
    pos = 12
    data_start = 44 if len(raw) > 44 else len(raw)
    data_end = len(raw)
    while pos + 8 <= len(raw):
        cid = raw[pos : pos + 4]
        sz = struct.unpack("<I", raw[pos + 4 : pos + 8])[0]
        if cid == b"fmt " and pos + 24 <= len(raw):
            channels = struct.unpack("<H", raw[pos + 10 : pos + 12])[0] or 1
            r = struct.unpack("<I", raw[pos + 12 : pos + 16])[0]
            if 8000 <= r <= 192000:
                rate = int(r)
        elif cid == b"data":
            data_start = pos + 8
            if 0 < sz < 0x70000000 and data_start + sz <= len(raw):
                data_end = data_start + sz
            break
        if sz == 0 or pos + 8 + sz > len(raw) + 1:
            break
        pos += 8 + sz + (sz & 1)
    pcm = raw[data_start:data_end]
    if channels == 2 and len(pcm) >= 4:
        arr = np.frombuffer(pcm[: len(pcm) & ~3], dtype="<i2").reshape(-1, 2)
        pcm = arr.mean(axis=1).astype("<i2").tobytes()
    else:
        pcm = pcm[: len(pcm) & ~1]
    return rate, pcm


def pcm16_to_wav_bytes(pcm: bytes, sample_rate: int = 16000, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm[: len(pcm) & ~1])
    return buf.getvalue()


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Fast NumPy linear resampler for PCM16LE mono audio."""
    if not pcm or src_rate == dst_rate or src_rate <= 0 or dst_rate <= 0:
        return pcm
    even = len(pcm) & ~1
    if even == 0:
        return b""
    samples = np.frombuffer(pcm[:even], dtype="<i2").astype(np.float32)
    out_len = max(1, int(round(samples.size * dst_rate / float(src_rate))))
    x_old = np.linspace(0.0, 1.0, num=samples.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
    resampled = np.interp(x_new, x_old, samples)
    return np.clip(np.round(resampled), -32768, 32767).astype("<i2").tobytes()


def highpass_90hz(pcm: bytes, sample_rate: int = 16000) -> bytes:
    """First-order 90 Hz high-pass filter removing hand/desk rumble (ported from LocalAsr.java)."""
    even = len(pcm) & ~1
    if even < 4:
        return pcm
    x = np.frombuffer(pcm[:even], dtype="<i2").astype(np.float32)
    rc = 1.0 / (2.0 * math.pi * 90.0)
    dt = 1.0 / float(sample_rate)
    alpha = rc / (rc + dt)
    y = np.empty_like(x)
    prev_x = 0.0
    prev_y = 0.0
    for i in range(x.size):
        cur = float(x[i])
        out = alpha * (prev_y + cur - prev_x)
        y[i] = out
        prev_x = cur
        prev_y = out
    return np.clip(np.round(y), -32768, 32767).astype("<i2").tobytes()


def compute_rms_level(pcm: bytes) -> float:
    """Return normalized speech amplitude 0..1 for lip-sync mouth openness."""
    even = len(pcm) & ~1
    if even < 2:
        return 0.0
    arr = np.frombuffer(pcm[:even], dtype="<i2").astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(np.square(arr))))
    return min(1.0, rms * 3.8)


def synthesize_ring_wav(sample_rate: int = 22050) -> bytes:
    """Generate a crisp Steins;Gate 0 Amadeus call-connect digital chime WAV."""
    notes = [
        (880.0, 0.09, 0.28),
        (1174.66, 0.09, 0.28),
        (1318.51, 0.14, 0.30),
        (0.0, 0.06, 0.0),
        (1760.0, 0.22, 0.25),
    ]
    pieces: list[np.ndarray] = []
    for freq, dur, amp in notes:
        n = int(sample_rate * dur)
        t = np.arange(n, dtype=np.float32) / float(sample_rate)
        if freq <= 0:
            pieces.append(np.zeros(n, dtype=np.float32))
            continue
        env = np.minimum(1.0, t / 0.008) * np.exp(-t * 6.5)
        sig = amp * env * (0.75 * np.sin(2.0 * np.pi * freq * t) + 0.25 * np.sin(4.0 * np.pi * freq * t))
        pieces.append(sig)
    full = np.concatenate(pieces)
    pcm = np.clip(np.round(full * 32767.0), -32768, 32767).astype("<i2").tobytes()
    return pcm16_to_wav_bytes(pcm, sample_rate=sample_rate)
