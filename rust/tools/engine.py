"""Compares the Rust core with Equalizer APO itself on the live configuration.

Sends an impulse through Benchmark.exe, the offline runner that comes with
Equalizer APO. It reads the installed config.txt and changes nothing.
"""

import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(ROOT))

from apoeditor import paths  # noqa: E402

APO, LIVE = paths.find_install_dir(), paths.default_config_path()
TARGET = os.environ.get("CARGO_TARGET_DIR") or os.path.join(ROOT, "target")
RATE, SIZE, LEVEL = 48000, 1 << 16, 0.7


def read_wav(path):
    data = open(path, "rb").read()
    at, fmt, payload = 12, None, None
    while at + 8 <= len(data):
        name, size = data[at:at + 4], struct.unpack_from("<I", data, at + 4)[0]
        if name == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", data, at + 8)
        elif name == b"data":
            payload = data[at + 8:at + 8 + size]
        at += 8 + size + (size & 1)
    kind = np.float32 if fmt[5] == 32 and fmt[0] != 1 else {16: np.int16, 32: np.int32}[fmt[5]]
    samples = np.frombuffer(payload, dtype=kind).astype(float)
    if kind is not np.float32:
        samples /= np.iinfo(kind).max
    return samples.reshape(-1, fmt[1])


with tempfile.TemporaryDirectory() as folder:
    source, result = os.path.join(folder, "in.wav"), os.path.join(folder, "out.wav")
    # The result is written as 16-bit, so loud enough to stay clear of its
    # rounding, with room left for boosts. Scaled back afterwards.
    signal = np.zeros((SIZE, 2), dtype="<f4")
    signal[0] = LEVEL
    body = signal.tobytes()
    with open(source, "wb") as handle:
        handle.write(b"RIFF" + struct.pack("<I", 36 + len(body)) + b"WAVEfmt " +
                     struct.pack("<IHHIIHH", 16, 3, 2, RATE, RATE * 8, 8, 32) +
                     b"data" + struct.pack("<I", len(body)) + body)
    subprocess.run([os.path.join(APO, "Benchmark.exe"), "-i", source, "-o", result, "--nopause"],
                   check=True, timeout=50, stdout=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    heard = read_wav(result)[:SIZE] / LEVEL
    dump = os.path.join(TARGET, "debug", "examples", "dump.exe")
    subprocess.run([dump, folder, LIVE], check=True)
    ours = np.frombuffer(open(os.path.join(folder, "0.bin"), "rb").read())

freqs = np.logspace(np.log10(20), np.log10(20000), 1024)
bins = np.fft.rfftfreq(SIZE, 1 / RATE)
print("engine output:", heard.shape, "samples; our peak", round(ours[0], 2), "dB")
worst = 0
for channel, name in enumerate("LR"):
    spectrum = np.fft.rfft(heard[:, channel], SIZE)
    real = np.interp(freqs, bins, spectrum.real) + 1j * np.interp(freqs, bins, spectrum.imag)
    engine = 20 * np.log10(np.abs(real) + 1e-12)
    mine = ours[1 + channel * 3 * 1024:][:1024]
    difference = np.abs(engine - mine)
    worst = max(worst, difference.max())
    print(f"{name}: engine peak {engine.max():.2f} dB, ours {mine.max():.2f} dB, "
          f"difference median {np.median(difference):.3f}, worst {difference.max():.3f} dB "
          f"at {freqs[difference.argmax()]:.0f} Hz")
sys.exit(1 if worst > 0.5 else 0)
