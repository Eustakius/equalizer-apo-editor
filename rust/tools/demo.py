"""Records docs/demo-rust.gif from the real window, driven by examples/drive.rs.

    .venv\\Scripts\\python rust\\tools\\demo.py <scratch folder>

Needs ffmpeg and a desktop session. The window works on a demo file of its own.
"""

import math
import os
import subprocess
import sys
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtGui import QRadialGradient

import capture

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.environ.get("CARGO_TARGET_DIR") or os.path.join(ROOT, "target")
OUT = os.path.join(os.path.dirname(ROOT), "docs", "demo-rust.gif")
WIDTH, HEIGHT, FPS = 1200, 705, 20
WINDOW = (1080, 600)
CONFIG = """\
Preamp: -7 dB
Filter 1: ON LSC Fc 105 Hz Gain 4 dB Q 0.7
Filter 2: ON PK Fc 280 Hz Gain -2.5 dB Q 1.2
Filter 3: ON PK Fc 1600 Hz Gain -3.5 dB Q 1.1
Filter 4: ON PK Fc 5700 Hz Gain 3 dB Q 1.4
Filter 5: ON HSC Fc 10000 Hz Gain 1.5 dB Q 0.7
"""
ARROW = [(0, 0), (0, 17), (4, 13.4), (6.6, 19.4), (9.2, 18.3), (6.6, 12.4), (12, 12.4)]


class Recorder:
    def __init__(self, scratch):
        self.folder = os.path.join(scratch, "frames")
        os.makedirs(self.folder, exist_ok=True)
        for name in os.listdir(self.folder):
            os.remove(os.path.join(self.folder, name))
        config = os.path.join(scratch, "config.txt")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write(CONFIG)
        drive = os.path.join(TARGET, "debug", "examples", "drive.exe")
        # A bare name, because the status bar shows the path.
        self.process = subprocess.Popen([drive, os.path.basename(config)], cwd=scratch, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        while not (window := capture.main_window(self.process.pid)):
            time.sleep(0.05)
        self.window, self.count, self.pressed = window, 0, False
        self.send(f"size {WINDOW[0]} {WINDOW[1]}")
        self.at = (WINDOW[0] * 0.8, WINDOW[1] * 0.85)
        time.sleep(0.8)
        self.backdrop = backdrop()

    def send(self, command):
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()
        return self.process.stdout.readline().strip()

    def frame(self):
        time.sleep(0.03)  # until the window has drawn the last change
        shot = capture.picture(self.window)
        # Logical size of the content is known, so the frame around it follows.
        scale = capture.user32.GetDpiForWindow(self.window) / 96
        side = (shot.width() - WINDOW[0] * scale) / 2
        # The menu bar is part of the picture, the title bar is not.
        top = round(shot.height() - side - WINDOW[1] * scale - 20 * scale)
        shot = shot.copy(round(side), top, round(WINDOW[0] * scale), round(shot.height() - side) - top)
        width = 1020
        height = round(shot.height() * width / shot.width())
        left, up = (WIDTH - width) / 2, 30
        image = QImage(self.backdrop)
        painter = QPainter(image)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(left, up, width, height), 8, 8)
        painter.setClipPath(clip)
        painter.drawImage(QPointF(left, up), shot.scaled(width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        painter.setClipping(False)
        painter.setPen(QPen(QColor(255, 255, 255, 38), 1))
        painter.drawPath(clip)
        ratio = width / WINDOW[0]
        tip = QPointF(left + self.at[0] * ratio, up + height - (WINDOW[1] - self.at[1]) * ratio)
        if self.pressed:
            painter.setPen(QPen(QColor(56, 189, 248, 200), 2))
            painter.setBrush(QColor(56, 189, 248, 50))
            painter.drawEllipse(tip, 17, 17)
        painter.setPen(QPen(QColor(0, 0, 0), 1))
        painter.setBrush(QColor(255, 255, 255))
        painter.drawPolygon(QPolygonF([tip + QPointF(x, y) for x, y in ARROW]))
        painter.end()
        image.save(os.path.join(self.folder, f"{self.count:04}.png"))
        self.count += 1

    def hold(self, seconds):
        for _ in range(round(seconds * FPS)):
            self.frame()

    def glide(self, x, y, seconds):
        """Move the pointer there, starting and stopping gently."""
        (x0, y0), steps = self.at, max(1, round(seconds * FPS))
        for i in range(1, steps + 1):
            part = (1 - math.cos(math.pi * i / steps)) / 2
            self.at = (x0 + (x - x0) * part, y0 + (y - y0) * part)
            self.send(f"move {self.at[0]:.2f} {self.at[1]:.2f}")
            self.frame()

    def press(self, down):
        self.pressed = down
        self.send("press" if down else "release")
        self.hold(0.15)

    def node(self, number):
        return tuple(map(float, self.send(f"node {number}").split()))


def backdrop():
    image = QImage(WIDTH, HEIGHT, QImage.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    base = QLinearGradient(0, 0, WIDTH, HEIGHT)
    base.setColorAt(0, QColor(5, 8, 13))
    base.setColorAt(1, QColor(14, 10, 26))
    painter.fillRect(image.rect(), base)
    glow = QRadialGradient(WIDTH / 2, -60, 620)
    glow.setColorAt(0, QColor(20, 90, 120, 150))
    glow.setColorAt(1, QColor(20, 90, 120, 0))
    painter.fillRect(image.rect(), glow)

    def text(pixels, colour, box, align, words, weight=QFont.Normal):
        font = QFont("Segoe UI", weight=weight)
        font.setPixelSize(pixels)
        painter.setFont(font)
        painter.setPen(QColor(colour))
        painter.drawText(box, align | Qt.AlignVCenter, words)

    text(26, "#f3f6fa", QRectF(90, 634, 700, 34), Qt.AlignLeft, "ApoEditor 2.1, Rust version", QFont.DemiBold)
    text(16, "#9aa7b5", QRectF(90, 668, 700, 24), Qt.AlignLeft, "Same layout, native and light. Open source for Equalizer APO.")
    text(18, "#38bdf8", QRectF(610, 634, 500, 34), Qt.AlignRight, "github.com/Eustakius/equalizer-apo-editor")
    painter.end()
    return image


def main():
    scratch = os.path.abspath(sys.argv[1])
    app = QGuiApplication(sys.argv[:1])  # noqa: F841 - text needs it
    recorder = Recorder(scratch)
    try:
        if len(sys.argv) > 2:  # one picture, to check positions
            return recorder.frame()
        recorder.hold(0.4)
        x, y = recorder.node(3)
        recorder.glide(x, y, 0.8)
        recorder.press(True)
        recorder.glide(x - 90, y - 60, 0.9)
        recorder.glide(x + 70, y - 98, 1.1)
        recorder.press(False)
        recorder.hold(0.5)
        recorder.glide(*AUTO_PREAMP, 0.8)
        recorder.press(True)
        recorder.press(False)
        recorder.hold(1.1)
        x, y = recorder.node(3)
        recorder.glide(x, y, 0.7)
        recorder.press(True)
        recorder.glide(x - 40, y + 45, 1.0)
        recorder.press(False)
        recorder.hold(0.8)
    finally:
        recorder.send("quit")
        recorder.process.wait(10)
    palette = "split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", os.path.join(recorder.folder, "%04d.png"),
                    "-filter_complex", palette, OUT], check=True)
    print(f"{OUT}: {recorder.count} frames, {os.path.getsize(OUT) // 1024} KB")


#: The Auto preamp button, in the window's own coordinates.
AUTO_PREAMP = (975, 26)

if __name__ == "__main__":
    main()
