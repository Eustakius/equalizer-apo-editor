# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for a lean standalone build.

    pyinstaller ApoEditor.spec

PyInstaller's PySide6 hook collects the whole of Qt by default, which lands
around 150 MB. This is a widget-only application: no QML, no 3D, no web
engine, no networking, and the response maths is pure Python. Everything
below is dropped because nothing in apoeditor/ imports it.

ApoEditorPro.spec sets PRO and runs this file: the Pro build keeps numpy and
soundcard for the Measure page, everything else is identical.
"""

import os

PRO = globals().get("PRO", False)
NAME = "ApoEditorPro" if PRO else "ApoEditor"

# Python modules never reached from apoeditor/.
EXCLUDED_MODULES = [
    # Qt bindings we do not import
    "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuickWidgets", "PySide6.QtQuickControls2",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets",
    "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets",
    "PySide6.QtDBus", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtUiTools", "PySide6.QtSerialPort", "PySide6.QtBluetooth",
    "PySide6.QtPositioning", "PySide6.QtSensors", "PySide6.QtNfc",
    "PySide6.QtSvg", "PySide6.QtSvgWidgets", "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech", "PySide6.QtStateMachine", "PySide6.QtConcurrent",
    # The response maths is pure Python, so no numerical stack is needed.
    "numpy", "soundcard", "cffi", "scipy", "matplotlib", "pandas",
    # Standard library we never touch
    # (http, email and html stay: the phone share server uses http.server.)
    "tkinter", "unittest", "pydoc", "doctest", "pdb", "sqlite3",
    "xml", "ftplib", "distutils",
    "setuptools", "pip", "lib2to3", "asyncio", "multiprocessing",
]

if PRO:
    # The Measure page: numpy for the FFTs, soundcard (cffi) for WASAPI capture.
    # cffi's build hooks alias distutils, which fails if it is excluded.
    EXCLUDED_MODULES = [
        m for m in EXCLUDED_MODULES
        if m not in ("numpy", "soundcard", "cffi", "distutils", "setuptools")
    ]

# Shared libraries the hook drags in regardless of the module excludes.
# opengl32sw.dll alone is ~20 MB of software OpenGL fallback that a
# QPainter-based widget application never calls.
EXCLUDED_BINARIES = {
    "opengl32sw.dll",
    "qt6quick.dll", "qt6qml.dll", "qt6qmlmodels.dll", "qt6qmlmeta.dll",
    "qt6qmlworkerscript.dll", "qt6quickcontrols2.dll", "qt6quicktemplates2.dll",
    "qt6pdf.dll", "qt6network.dll", "qt6opengl.dll", "qt6svg.dll",
    "qt6virtualkeyboard.dll", "qt6multimedia.dll", "qt6charts.dll",
    # (Python's OpenSSL DLLs stay: the opt-in update check uses HTTPS.)
    "d3dcompiler_47.dll",
}

# Qt plugin directories that only matter to the modules above.
EXCLUDED_PLUGIN_DIRS = (
    "qml", "tls", "networkinformation", "multimedia", "sqldrivers",
    "position", "sensors", "virtualkeyboard", "webview", "renderers",
)


def _keep(entry):
    name = os.path.basename(entry[0]).lower()
    if name in EXCLUDED_BINARIES:
        return False
    parts = entry[0].replace("\\", "/").lower().split("/")
    return not any(part in EXCLUDED_PLUGIN_DIRS for part in parts)


a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=[],
    # Voicings for the AutoEQ page, found through apoeditor.paths.resource_path.
    datas=[("presets", "presets")],
    hiddenimports=["apoeditor.pro.ui", "soundcard"] if PRO else [],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=2,
)

a.binaries = [entry for entry in a.binaries if _keep(entry)]
a.datas = [entry for entry in a.datas if _keep(entry)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="docs/ApoEditor.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=NAME,
    contents_directory="lib",
)
