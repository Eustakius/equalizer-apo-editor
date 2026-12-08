# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Pro build (live analyzer, measurement).

    pip install -r requirements-pro.txt
    pyinstaller ApoEditorPro.spec

It is ApoEditor.spec with PRO set, so the two builds never drift apart.
"""

PRO = True
with open("ApoEditor.spec", encoding="utf-8") as _spec:
    exec(compile(_spec.read(), "ApoEditor.spec", "exec"))
