"""Picture of a running window as Windows shows it, title bar and menus included.

    capture.py <process id> <output.png>

The window draws itself into the picture, so nothing else on the screen can end
up in it. Pop-up menus are windows of their own and are not included.
"""
import ctypes
import sys
from ctypes import wintypes

from PySide6.QtGui import QImage

RENDER_FULL_CONTENT = 2
user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
for function in (user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject):
    function.restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.DeleteObject.argtypes = gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
user32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.PrintWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.UINT]


def main_window(pid):
    """The widest visible window of a process, or None."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        owner, rect = wintypes.DWORD(), wintypes.RECT()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            # A tiny helper window comes before the real one.
            if rect.right - rect.left > 200:
                found.append((rect.right - rect.left, hwnd))
        return True

    user32.EnumWindows(visit, 0)
    return max(found)[1] if found else None


def picture(hwnd):
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    old = gdi32.SelectObject(memory, bitmap)
    drawn = user32.PrintWindow(hwnd, memory, RENDER_FULL_CONTENT)
    header = (ctypes.c_uint32 * 10)(40, width, (-height) & 0xFFFFFFFF, 1 | 32 << 16)
    pixels = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(memory, bitmap, 0, height, pixels, header, 0)
    gdi32.SelectObject(memory, old)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(None, screen)
    if not drawn:
        raise OSError("the window could not be drawn")
    return QImage(pixels, width, height, width * 4, QImage.Format.Format_RGB32).copy()


if __name__ == "__main__":
    window = main_window(int(sys.argv[1]))
    if window is None:
        sys.exit("that process has no visible window")
    picture(window).save(sys.argv[2])
