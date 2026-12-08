"""Frequency response of convolution impulse responses, in pure Python.

The IR is read with a small RIFF reader (the stdlib ``wave`` module only
handles integer PCM, and IRs are very often 32-bit float), transformed once
with a radix-2 FFT and cached. The analysis graph then interpolates the
spectrum at its own log-spaced frequencies, which is cheap.

A long room IR takes around a second to transform, so the UI calls `load`
from a worker thread and uses `cached` from the paint path.
"""

from __future__ import annotations

import cmath
import math
import os
import struct
import threading
from array import array

#: Longest IR that is analysed; anything after ~5 s at 48 kHz is dropped.
MAX_SAMPLES = 1 << 18
#: Longest FFT. Short IRs are zero-padded towards this for low-frequency detail.
MAX_FFT = 1 << 19

_FORMAT_PCM = 1
_FORMAT_FLOAT = 3
_FORMAT_EXTENSIBLE = 0xFFFE

_cache: dict[tuple[str, float, int], "Spectra"] = {}
_lock = threading.Lock()


class Spectra:
    """One-sided spectra of every channel of an impulse response."""

    def __init__(self, rate: int, size: int, bins: list[list[complex]]) -> None:
        self.rate = rate
        self.size = size
        self.bins = bins

    @property
    def channel_count(self) -> int:
        return len(self.bins)

    def response(self, channel: int, freqs) -> list[complex]:
        """Interpolate the channel's spectrum at the given frequencies.

        Frequencies are physical (Hz) and mapped with the IR's own sample
        rate, so the curve is right even when the device runs at another
        rate and Equalizer APO resamples the IR.
        """
        spectrum = self.bins[channel % len(self.bins)]
        last = len(spectrum) - 1
        scale = self.size / float(self.rate)
        out = []
        for freq in freqs:
            position = freq * scale
            if position >= last:
                out.append(spectrum[last])
                continue
            index = int(position)
            fraction = position - index
            out.append(spectrum[index] * (1.0 - fraction) + spectrum[index + 1] * fraction)
        return out


# ---------------------------------------------------------------------------
# WAV reading
# ---------------------------------------------------------------------------
def read_wav(path: str) -> tuple[int, list[list[float]]]:
    """Return (sample rate, per-channel samples) for a PCM or float WAV."""
    with open(path, "rb") as handle:
        data = handle.read()
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")

    fmt = None
    payload = None
    offset = 12
    while offset + 8 <= len(data):
        chunk_id = data[offset:offset + 4]
        (size,) = struct.unpack_from("<I", data, offset + 4)
        body = data[offset + 8:offset + 8 + size]
        if chunk_id == b"fmt ":
            fmt = body
        elif chunk_id == b"data":
            payload = body
        offset += 8 + size + (size & 1)
    if fmt is None or payload is None or len(fmt) < 16:
        raise ValueError("missing fmt or data chunk")

    audio_format, channels, rate, _byte_rate, block_align, bits = struct.unpack_from(
        "<HHIIHH", fmt
    )
    if audio_format == _FORMAT_EXTENSIBLE and len(fmt) >= 26:
        # The real format is the first two bytes of the sub-format GUID.
        (audio_format,) = struct.unpack_from("<H", fmt, 24)
    if channels < 1 or block_align < 1:
        raise ValueError("invalid channel layout")

    frames = min(len(payload) // block_align, MAX_SAMPLES)
    payload = payload[: frames * block_align]
    samples = _decode(payload, audio_format, bits)
    return rate, [samples[c::channels] for c in range(channels)]


def _decode(payload: bytes, audio_format: int, bits: int) -> list[float]:
    if audio_format == _FORMAT_FLOAT:
        if bits == 32:
            return list(array("f", payload))
        if bits == 64:
            return list(array("d", payload))
    elif audio_format == _FORMAT_PCM:
        if bits == 8:
            return [(b - 128) / 128.0 for b in payload]
        if bits == 16:
            return [s / 32768.0 for s in array("h", payload)]
        if bits == 24:
            # Widen to little-endian int32 with a zero low byte: value << 8.
            count = len(payload) // 3
            widened = bytearray(count * 4)
            widened[1::4] = payload[0::3]
            widened[2::4] = payload[1::3]
            widened[3::4] = payload[2::3]
            return [s / 2147483648.0 for s in array("i", bytes(widened))]
        if bits == 32:
            return [s / 2147483648.0 for s in array("i", payload)]
    raise ValueError(f"unsupported WAV format {audio_format} / {bits}-bit")


# ---------------------------------------------------------------------------
# FFT
# ---------------------------------------------------------------------------
def _fft(values: list[complex]) -> list[complex]:
    """Iterative in-place radix-2 FFT; len(values) must be a power of two."""
    n = len(values)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            values[i], values[j] = values[j], values[i]

    length = 2
    while length <= n:
        half = length // 2
        step = cmath.exp(-2j * math.pi / length)
        twiddles = [1 + 0j] * half
        for k in range(1, half):
            twiddles[k] = twiddles[k - 1] * step
        for start in range(0, n, length):
            for k in range(half):
                a = start + k
                b = a + half
                t = values[b] * twiddles[k]
                values[b] = values[a] - t
                values[a] = values[a] + t
        length <<= 1
    return values


def _next_power_of_two(value: int) -> int:
    return 1 << max(int(value) - 1, 1).bit_length()


def spectra_from_samples(rate: int, channels: list[list[float]]) -> Spectra:
    longest = max((len(c) for c in channels), default=1)
    # Zero-pad to at least rate/4 so bins are ~4 Hz apart at the low end.
    size = min(max(_next_power_of_two(longest), _next_power_of_two(rate // 4)), MAX_FFT)
    bins = []
    for samples in channels:
        buffer = [complex(s, 0.0) for s in samples[:size]]
        buffer.extend([0j] * (size - len(buffer)))
        bins.append(_fft(buffer)[: size // 2 + 1])
    return Spectra(rate, size, bins)


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------
def _key(path: str) -> tuple[str, float, int] | None:
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return os.path.normcase(os.path.abspath(path)), stat.st_mtime, stat.st_size


def cached(path: str) -> Spectra | None:
    """The spectra if `load` has already processed this exact file version."""
    key = _key(path)
    if key is None:
        return None
    with _lock:
        return _cache.get(key)


def load(path: str) -> Spectra:
    """Read and transform an IR (blocking). Raises OSError or ValueError."""
    key = _key(path)
    if key is None:
        raise OSError(f"cannot read {path}")
    with _lock:
        hit = _cache.get(key)
    if hit is not None:
        return hit
    rate, channels = read_wav(path)
    spectra = spectra_from_samples(rate, channels)
    with _lock:
        _cache[key] = spectra
    return spectra
