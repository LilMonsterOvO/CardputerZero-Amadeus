"""Audio utilities and half-duplex capture/playback drivers for ES8389 & desktop."""
from __future__ import annotations

from cp0_amadeus.audio.io import AudioEngine
from cp0_amadeus.audio.pcm import (
    compute_rms_level,
    highpass_90hz,
    parse_wav_bytes,
    pcm16_to_wav_bytes,
    resample_pcm16,
    synthesize_ring_wav,
)

__all__ = [
    "AudioEngine",
    "compute_rms_level",
    "highpass_90hz",
    "parse_wav_bytes",
    "pcm16_to_wav_bytes",
    "resample_pcm16",
    "synthesize_ring_wav",
]
