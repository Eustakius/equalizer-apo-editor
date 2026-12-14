# Product

<!-- impeccable:product-schema 1 -->

## Platform

desktop (Windows only; native Qt widgets via PySide6, not a web view)

## Users

Primary user: the author, an audio enthusiast running Equalizer APO on a Windows PC
(headphones and IEMs, including the Kinera Celest Wyvern family, plus speakers and
virtual devices such as VB-Audio and FxSound). The job: tune what they hear, quickly
and safely, while music is playing. Secondary audience: anyone who downloads the
public GitHub release because Equalizer APO's stock `Editor.exe` crashes for them.

## Product Purpose

A replacement for Equalizer APO's configuration editor. It edits `config.txt` with
an interactive frequency-response graph and applies changes live, so the user hears
each adjustment. Success: tuning feels immediate and safe (nothing clips, nothing is
lost, every change can be undone or bypassed), and the editor never becomes the
reason audio stops working.

## Positioning

The only editor that combines all of: the stock editor's complete directive coverage
and line-by-line fidelity (unknown lines kept verbatim), Peace-style presets and
per-device switching, AutoEQ headphone corrections from the databases Peace installs,
and a FabFilter-style draggable graph, without ever bundling or modifying Equalizer
APO itself.

## Operating Context

- Used while listening: Instant mode writes the file as you drag, so every gesture is
  audible. Bypass is the A/B reference.
- Familiar flows the user relies on and expects to recognise (all confirmed):
  Equalizer APO's stock editor (directive list, type dropdowns, graph), Peace (presets,
  band on/off, speaker targets), Wavelet / AutoEQ apps (pick a headphone, apply), and
  FabFilter Pro-Q / DAW EQs (big graph, draggable bands, band controls).
- Companion Android app APOM imports presets from the PC over Wi-Fi.
- Installed per user under `%LOCALAPPDATA%\Programs\ApoEditor` by a Setup.exe; the
  Equalizer APO Start-menu entry for the configuration editor opens this app.

## Capabilities and Constraints

- Every directive in the Equalizer APO configuration reference; whole-chain analysis
  (Copy, Include, If, Convolution); undo/redo; backups; bypass; file watching.
- Pages: Editor, Library, AutoEQ, Devices, Measure (Pro build only), Health.
- Must stay a lean native build (~70 MB lean, ~100 MB Pro); no web engine.
- Numbers use `.` as the decimal separator regardless of locale.
- Windows only, because Equalizer APO is.

## Evidence on Hand

- Real configs and presets: `examples/`, `presets/voicing/`, `D:\Apo\config`.
- No testimonials, user counts or benchmarks exist; none may be invented.

## Product Principles

1. Audible and safe: every change is heard immediately and can be undone, bypassed or restored.
2. Never lose the user's configuration: unknown lines survive, files are backed up.
3. Familiar first: a stock-editor, Peace or Pro-Q user should know where things are without learning.
4. Honest analysis: the graph shows what Equalizer APO will actually do, and says when it cannot.
