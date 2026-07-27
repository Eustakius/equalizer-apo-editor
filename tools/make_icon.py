"""Render docs/ApoEditor.ico from the drawn application icon.

    python tools/make_icon.py

Writes a real multi-resolution ICO so Windows has a crisp image at every size
it asks for. Small sizes are stored as 32-bit BMP (DIB), which every shell
version renders; 128 and 256 are stored as PNG, which is how large icons have
been carried since Vista and keeps the file small.

No image library needed -- Qt rasterises, and the container is assembled here.
"""

from __future__ import annotations

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QGuiApplication, QImage

from apoeditor.ui.icons import app_pixmap

BMP_SIZES = (16, 20, 24, 32, 40, 48, 64)
PNG_SIZES = (128, 256)


def _to_image(size: int) -> QImage:
    return app_pixmap(size).toImage().convertToFormat(QImage.Format_ARGB32)


def _png_bytes(size: int) -> bytes:
    # The QByteArray must outlive the QBuffer wrapping it, so bind it to a
    # name rather than passing a temporary.
    storage = QByteArray()
    buffer = QBuffer(storage)
    buffer.open(QIODevice.WriteOnly)
    _to_image(size).save(buffer, "PNG")
    buffer.close()
    return bytes(storage)


def _dib_bytes(size: int) -> bytes:
    """A 32-bit bottom-up DIB plus the AND mask an ICO entry requires."""
    image = _to_image(size)
    rows = []
    for y in range(size - 1, -1, -1):  # bottom-up
        row = bytearray()
        for x in range(size):
            pixel = image.pixelColor(x, y)
            row += bytes(
                (pixel.blue(), pixel.green(), pixel.red(), pixel.alpha())
            )
        rows.append(bytes(row))
    pixels = b"".join(rows)

    # 1bpp AND mask, rows padded to 4 bytes. Zero means "use the alpha".
    mask_row = ((size + 31) // 32) * 4
    mask = b"\x00" * (mask_row * size)

    header = struct.pack(
        "<IiiHHIIiiII",
        40,          # biSize
        size,        # biWidth
        size * 2,    # biHeight - XOR and AND stacked
        1,           # biPlanes
        32,          # biBitCount
        0,           # biCompression (BI_RGB)
        len(pixels) + len(mask),
        0, 0, 0, 0,
    )
    return header + pixels + mask


def main() -> int:
    # QPixmap needs a GUI application instance, even off-screen.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)

    entries = [(size, _dib_bytes(size), False) for size in BMP_SIZES]
    entries += [(size, _png_bytes(size), True) for size in PNG_SIZES]

    out = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "docs", "ApoEditor.ico",
    )
    os.makedirs(os.path.dirname(out), exist_ok=True)

    header = struct.pack("<HHH", 0, 1, len(entries))  # reserved, type=icon, count
    offset = len(header) + 16 * len(entries)
    directory, payload = b"", b""
    for size, data, _is_png in entries:
        directory += struct.pack(
            "<BBBBHHII",
            0 if size >= 256 else size,   # 0 means 256
            0 if size >= 256 else size,
            0,   # colours in palette
            0,   # reserved
            1,   # colour planes
            32,  # bits per pixel
            len(data),
            offset,
        )
        payload += data
        offset += len(data)

    with open(out, "wb") as handle:
        handle.write(header + directory + payload)

    print(f"{out}  ({len(header + directory + payload) / 1024:.1f} KB)")
    print("sizes: " + ", ".join(str(s) for s, _d, _p in entries))
    return 0


if __name__ == "__main__":
    sys.exit(main())
