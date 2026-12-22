"""Start time and memory of the Rust version beside the full one, taking turns.

    ..\\.venv\\Scripts\\python tools\\startup.py <config copy> <scratch folder> [rounds]

"Shown" is the time until Windows reports the main window as visible.
Memory is read 2.5 seconds later. Each program is closed by its own process.
"""

import ctypes
import os
import shutil
import statistics
import subprocess
import sys
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APPS = {
    name: os.path.join(os.path.dirname(ROOT), "dist", name, f"{name}.exe") for name in ("ApoEditorRust", "ApoEditor")
}
user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]


class Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in (
            "peak_working", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged",
            "pagefile", "peak_pagefile", "private")]


def visible(pid):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window, _):
        owner, box = wintypes.DWORD(), wintypes.RECT()
        user.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(window):
            user.GetWindowRect(window, ctypes.byref(box))
            if box.right - box.left > 600 and box.bottom - box.top > 400:
                found.append(window)
        return True

    user.EnumWindows(visit, 0)
    return bool(found)


def measure(exe, config, scratch):
    file = os.path.join(scratch, "config.txt")
    shutil.copyfile(config, file)
    env = dict(os.environ, APOEDITOR_SETTINGS_ORG="ApoEditorStartupTest", APOEDITOR_DATA_DIR=scratch)
    start = time.perf_counter()
    process = subprocess.Popen([exe, file], env=env)
    try:
        while not visible(process.pid):
            if process.poll() is not None or time.perf_counter() - start > 15:
                raise SystemExit(f"{exe} showed no window")
            time.sleep(0.004)
        shown = time.perf_counter() - start
        time.sleep(2.5)
        memory = Memory(cb=ctypes.sizeof(Memory))
        kernel.K32GetProcessMemoryInfo(int(process._handle), ctypes.byref(memory), memory.cb)
        return shown, memory.private / 2**20, memory.working / 2**20
    finally:
        process.terminate()
        process.wait()


def main():
    config, scratch = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 5
    os.makedirs(scratch, exist_ok=True)
    results = {name: [] for name in APPS}
    for _ in range(rounds):
        for name, exe in APPS.items():
            results[name].append(measure(exe, config, scratch))
    for name, runs in results.items():
        shown, private, working = zip(*runs)
        print(f"{name}: shown first {shown[0]:.2f} s, median {statistics.median(shown):.2f} s "
              f"(range {min(shown):.2f}-{max(shown):.2f}); private {statistics.median(private):.0f} MB, "
              f"working set {statistics.median(working):.0f} MB; {rounds} runs")


if __name__ == "__main__":
    main()
