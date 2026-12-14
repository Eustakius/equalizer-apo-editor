"""Bypass, file watching, backups, import/export, pages. Offscreen.

Run with: python tests/test_gui_workflow.py
Works on a temporary config folder; settings and backups go to temporary places.
"""

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APOEDITOR_SETTINGS_ORG"] = "ApoEditorTests"
os.environ.setdefault("APOEDITOR_DATA_DIR", tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from apoeditor import backup
from apoeditor.config.parser import parse_config
from apoeditor.ui.mainwindow import BYPASS_NOTE, MainWindow
from apoeditor.ui.pages import read_profiles, write_profiles

app = QApplication.instance() or QApplication(sys.argv)

FAILURES = []

CONFIG = "Preamp: -4 dB\nFilter 1: ON PK Fc 1000 Hz Gain 3 dB Q 1\nChannel: L\nCopy: L=L R=R\n"


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read().replace("\r\n", "\n")


def write(path, text):
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def main():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "config.txt")
        write(path, CONFIG)
        win = MainWindow(path)
        win.instant_action.setChecked(True)  # other tests may have saved it off
        check("opening takes a backup", len(backup.list_backups(path)) == 1)

        # -- bypass ------------------------------------------------------
        win.bypass_action.setChecked(True)
        on_disk = read(path)
        check("bypass writes a passthrough file",
              BYPASS_NOTE in on_disk and "Filter 1: OFF" in on_disk and "# Preamp" in on_disk
              and "Channel: L" in on_disk, on_disk)
        check("bypass leaves the editor's chain alone", win.lines[1].enabled)
        win.bypass_action.setChecked(False)
        check("bypass off restores the file", read(path) == CONFIG, read(path))

        win.bypass_action.setChecked(True)
        win.lines[1].gain = 5.0
        win._commit()
        win._instant_save()
        check("edits during bypass are not written", "OFF" in read(path))
        win.bypass_action.setChecked(False)
        check("bypass off writes edits made meanwhile", "Gain 5 dB" in read(path), read(path))

        # -- external change ---------------------------------------------
        write(path, "Preamp: -9 dB\n")
        win._on_file_changed()
        check("external change reloads a clean editor",
              len(win.lines) == 1 and win.lines[0].gain == -9)
        win.save()
        before = len(win.lines)
        win._on_file_changed()
        check("own saves are ignored by the watcher", len(win.lines) == before)

        # -- import / export ---------------------------------------------
        peace = os.path.join(folder, "x.peace")
        write(peace, "[Equalizer]\nPreAmp=-2\nFilter1=PK 500 3 1.0\n")
        from apoeditor import formats

        lines, _ = formats.import_text(read(peace), peace)
        win.replace_lines(lines, "Imported")
        check("import replaces the chain", [l.key for l in win.lines] == ["preamp", "filter"])
        win.undo()
        check("import is undoable", win.lines[0].gain == -9)

        # -- library layer -------------------------------------------------
        page = win.library_page
        page.refresh()
        voicing_rows = [i for i in range(page.list.count())
                        if (page.list.item(i).data(0x0100) or ("", ""))[1] == "voicing"]
        check("library lists bundled voicings", bool(voicing_rows))
        page.list.setCurrentRow(voicing_rows[0])
        page.add_layer()
        layer = win.lines[-1]
        check("voicing added as an Include layer", layer.key == "include"
              and layer.path.startswith(os.path.join("Presets", "Voicings")), layer.path)
        check("voicing copied where APO can read it",
              os.path.isfile(os.path.join(folder, layer.path)))

        # -- device profiles ---------------------------------------------
        base = parse_config("Preamp: -3 dB\n")
        written = write_profiles(base, [('"Headphones" {abc}', "Presets\\HD600.txt")])
        check("profiles block written", [l.key for l in written] ==
              ["preamp", "comment", "device", "include", "device", "comment"])
        check("profiles read back", read_profiles(written) == {'"Headphones" {abc}': "Presets\\HD600.txt"})
        rewritten = write_profiles(written, [])
        check("profiles block removed cleanly", [l.key for l in rewritten] == ["preamp"])

        # -- AutoEQ page (only when Peace's databases are installed) ------
        catalogue = win.autoeq_page.ensure_loaded()
        check("AutoEQ page loads without databases", catalogue is not None)

        # -- load a preset, save it straight back out as a preset -----------
        from unittest.mock import patch

        presets = os.path.join(folder, "Presets")
        os.makedirs(presets, exist_ok=True)
        source = os.path.join(presets, "Warm.txt")
        write(source, "Preamp: -2 dB\nFilter 1: ON PK Fc 200 Hz Gain 2 dB Q 1\n")
        win.load_preset_path(source)
        suggested = {}

        def fake_dialog(_parent, _title, start, _filter):
            suggested["start"] = start
            return os.path.join(presets, "Warm copy"), ""

        with patch("apoeditor.ui.mainwindow.QFileDialog.getSaveFileName", side_effect=fake_dialog):
            check("save as preset reports success", win.save_as_preset())
        check("save as preset suggests the loaded preset's name in the presets folder",
              suggested.get("start") == os.path.join(presets, "Warm.txt"), str(suggested))
        check("save as preset adds .txt and writes the chain",
              "Filter 1: ON PK Fc 200 Hz Gain 2 dB Q 1" in read(os.path.join(presets, "Warm copy.txt")))

        # -- health page ---------------------------------------------------
        from PySide6.QtCore import QThreadPool

        from apoeditor import health

        win.health_page.run()
        QThreadPool.globalInstance().waitForDone(30000)
        app.processEvents()
        check("health checks run in the background and report",
              win.health_page.list.count() > 0 and not win.health_page._running)
        win.health_page._show([health.Finding(health.ERROR, "Broken", "x", "fix it")])
        check("an error tints the sidebar badge", win._health_colour == win.current_theme.danger)
        win.health_page._show([health.Finding(health.OK, "Fine")])
        check("all-clear removes the badge", win._health_colour is None)

        # -- bypass shows on the graph and the peak meter --------------------
        win.load(path)
        win._on_peak(1.7)
        win.bypass_action.setChecked(True)
        check("bypass dims the graph", win.analysis.graph.bypassed)
        check("bypass neutralises the peak meter",
              win.peak_label.text() == "Bypassed"
              and win.peak_label.property("state") == "bypass", win.peak_label.text())
        win.bypass_action.setChecked(False)
        check("bypass off restores graph and meter",
              not win.analysis.graph.bypassed and win.peak_label.text() == "Peak +1.7 dB",
              win.peak_label.text())

        # -- peak meter: Auto preamp's headroom reads as fine ----------------
        win.analysis.graph.curves = {"L": [-3.0, -0.3]}
        win._on_peak(-0.3)
        check("peak at Auto preamp's -0.3 dB is ok", win.peak_label.property("state") == "ok")
        win._on_peak(-0.1)
        check("peak just under 0 dB warns", win.peak_label.property("state") == "warn")
        win.analysis.graph.curves = {"L": [0.0, 0.0]}
        win._on_peak(0.0)
        check("a flat chain at 0 dB is unity, not a warning",
              win.peak_label.property("state") == "ok")

        # -- instant mode says its state in words ----------------------------
        win.instant_action.setChecked(False)
        check("instant off is labelled", win.instant_button.text() == "Instant: off",
              win.instant_button.text())
        win.instant_action.setChecked(True)
        check("instant on is labelled", win.instant_button.text() == "Instant: on",
              win.instant_button.text())

        # -- a bypass left on by a crash is offered back ---------------------
        from PySide6.QtWidgets import QMessageBox

        from apoeditor.ui import mainwindow as mw

        write(path, CONFIG)
        win.load(path)  # backs up the clean file
        write(path, win.bypass_text())  # what a crash during bypass leaves
        asked = []
        original_question = mw.QMessageBox.question
        mw.QMessageBox.question = lambda *a, **k: asked.append(a) or QMessageBox.Yes
        try:
            win.load(path)
        finally:
            mw.QMessageBox.question = original_question
        check("reopening a bypassed file asks to restore", len(asked) == 1)
        check("restoring brings the pre-bypass file back", read(path) == CONFIG, read(path))
        check("the editor shows the restored chain", win.lines[1].enabled)

        # -- a disabled primary button does not look clickable ---------------
        button = win.library_page.load_button
        win.library_page.list.setCurrentRow(-1)
        win.show_page("library")
        app.processEvents()
        check("library load is disabled without a selection", not button.isEnabled())
        image = button.grab().toImage()
        centre = image.pixelColor(image.width() // 2, 2)
        accent = QColor(win.current_theme.accent_deep)
        check("disabled primary drops the accent fill",
              abs(centre.red() - accent.red()) + abs(centre.green() - accent.green())
              + abs(centre.blue() - accent.blue()) > 60, centre.name())

        win.dirty = False
        win.quit()

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
