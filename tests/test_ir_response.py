"""Convolution IR reading and response. Run with: python tests/test_ir_response.py

Each IR is one whose spectrum is known in closed form, so a wrong WAV decoder
or FFT shows up as a wrong curve.
"""

import math
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis, convolution

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def write_wav(path, rate, channels, fmt, bits):
    """Write interleaved samples (floats in -1..1) as PCM or float WAV."""
    frames = len(channels[0])
    count = len(channels)
    body = bytearray()
    for i in range(frames):
        for c in range(count):
            value = channels[c][i]
            if fmt == 3 and bits == 32:
                body += struct.pack("<f", value)
            elif bits == 16:
                body += struct.pack("<h", max(-32768, min(32767, round(value * 32767))))
            elif bits == 24:
                raw = max(-(1 << 23), min((1 << 23) - 1, round(value * ((1 << 23) - 1))))
                body += struct.pack("<i", raw)[:3]
            elif bits == 32:
                body += struct.pack("<i", round(value * 2147483647))
    block = count * bits // 8
    header = struct.pack("<HHIIHH", fmt, count, rate, rate * block, block, bits)
    data = (b"WAVE" + b"fmt " + struct.pack("<I", len(header)) + header
            + b"data" + struct.pack("<I", len(body)) + bytes(body))
    with open(path, "wb") as handle:
        handle.write(b"RIFF" + struct.pack("<I", len(data)) + data)


def main():
    freqs = analysis.log_frequencies(20.0, 20000.0, 64)
    with tempfile.TemporaryDirectory() as folder:
        for fmt, bits in ((1, 16), (1, 24), (1, 32), (3, 32)):
            path = os.path.join(folder, f"delta_{fmt}_{bits}.wav")
            impulse = [0.5] + [0.0] * 99
            write_wav(path, 48000, [impulse], fmt, bits)
            rate, channels = convolution.read_wav(path)
            check(f"reads {'float' if fmt == 3 else 'PCM'} {bits}-bit",
                  rate == 48000 and abs(channels[0][0] - 0.5) < 1e-3,
                  f"{channels[0][0]:.5f}")

        # A half-amplitude delta is flat at -6.02 dB.
        path = os.path.join(folder, "delta.wav")
        write_wav(path, 48000, [[0.5] + [0.0] * 99], 3, 32)
        spectra = convolution.load(path)
        mags = analysis.magnitude_db(spectra.response(0, freqs))
        check("delta IR is flat", all(abs(m + 6.0206) < 0.01 for m in mags),
              f"{min(mags):+.3f}..{max(mags):+.3f}")

        # Two-tap average: |H| = |cos(pi f / fs)|.
        path = os.path.join(folder, "average.wav")
        write_wav(path, 48000, [[0.5, 0.5] + [0.0] * 98], 3, 32)
        spectra = convolution.load(path)
        response = spectra.response(0, freqs)
        worst = max(
            abs(abs(h) - abs(math.cos(math.pi * f / 48000)))
            for f, h in zip(freqs, response)
        )
        check("two-tap average matches cos(pi f/fs)", worst < 1e-3, f"max error {worst:.2e}")

        # Stereo IR: right channel silent -> right output silent.
        path = os.path.join(folder, "stereo.wav")
        write_wav(path, 48000, [[1.0] + [0.0] * 9, [0.0] * 10], 3, 32)
        result = analysis.compute_response(
            parse_config("Convolution: stereo.wav"), freqs, base_dir=folder,
            compute_ir=True,
        )
        check("IR channels map to output channels",
              abs(analysis.magnitude_db(result["L"])[10]) < 0.01
              and analysis.magnitude_db(result["R"])[10] < -200)

        # The first selected channel gets the first IR channel, whichever it is.
        result = analysis.compute_response(
            parse_config("Channel: R\nConvolution: stereo.wav"), freqs, base_dir=folder,
            compute_ir=True,
        )
        check("IR channels count from the first selected channel",
              abs(analysis.magnitude_db(result["R"])[10]) < 0.01,
              f"{analysis.magnitude_db(result['R'])[10]:+.1f}")

        # Not yet transformed and not asked to: skipped and noted as pending.
        path = os.path.join(folder, "pending.wav")
        write_wav(path, 48000, [[1.0, 0.0]], 1, 16)
        notes = []
        analysis.compute_response(
            parse_config("Convolution: pending.wav"), freqs, base_dir=folder, notes=notes
        )
        check("untransformed IR is reported as pending",
              any(kind == analysis.NOTE_PENDING_IR for kind, _ in notes), str(notes))

        bad = os.path.join(folder, "bad.wav")
        with open(bad, "wb") as handle:
            handle.write(b"not a wav")
        notes = []
        analysis.compute_response(
            parse_config("Convolution: bad.wav"), freqs, base_dir=folder, notes=notes,
            compute_ir=True,
        )
        check("unreadable IR is noted", any(k == analysis.NOTE_BAD_FILE for k, _ in notes))

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
