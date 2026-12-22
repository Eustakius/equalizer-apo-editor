# Configuration Editor for Equalizer APO, Rust version

The Editor page of the [full version](../README.md), rebuilt in Rust and
[Slint](https://slint.dev) with the same layout. Equalizer APO itself still does
all the audio work; this only edits its configuration files.

![Dragging a filter until it clips, then Auto preamp](../docs/demo-rust.gif)

Not here yet: the other pages (Library, AutoEQ, Devices, Measure, Health,
Account), Import, Export, Restore backup, Preferences, Share, the command
palette and the Devices menu.

## Running

- `ApoEditorRust.exe` edits the configuration Equalizer APO is using.
- `ApoEditorRust.exe path\to\config.txt` edits that file.
- `ApoEditorRust.exe --copy` edits a private copy of the live configuration, so
  nothing you do changes the sound.

The original is copied to `%LOCALAPPDATA%\ApoEditor\backups` before the first
change to a file (File ▸ Open backup folder). If the program ends while Bypass is
on, opening the file again puts the configuration back.

## What is in it

`src` has no user interface code except in `app.rs`:

| File | Purpose |
|---|---|
| `config.rs`, `condition.rs` | Configuration lines, `If` expressions |
| `dsp.rs`, `ir.rs` | Curves, peak, Auto preamp, impulse responses |
| `chain.rs`, `graph.rs`, `fields.rs` | What the chain, graph and inspector show |
| `editor.rs` | The open file: undo, saving, backups, bypass |
| `paths.rs` | Finds Equalizer APO's configuration and the data folder |
| `app.rs`, `ui/` | The window |

## Building and checking

Needs Rust 1.95 or newer with the MSVC toolchain, which includes the Windows SDK.
From this folder, with the full version's `.venv` set up:

```powershell
python tools\package.py                # builds into ..\dist\ApoEditorRust
cargo test                             # the window test needs a desktop session
cargo build --examples
..\.venv\Scripts\python tools\parity.py ..\examples ..\presets\voicing
..\.venv\Scripts\python tools\engine.py
```

- `tools/parity.py` compares saved text, chain rows and curves with the full
  version, on the given configurations and on generated ones.
- `tools/engine.py` compares the live configuration's curve with Equalizer APO
  itself, through its offline `Benchmark.exe`. It changes nothing. Needs numpy.
- `tools/startup.py` and `examples/bench.rs` measure speed and memory.
- `tools/demo.py` records the picture above.

## Drawing

Slint's software renderer draws the window. With OpenGL (`renderer-femtovg`)
dragging is smoother, about 136 steps a second instead of 96, but the graphics
driver it loads takes the private memory from 12 MB to 91 MB and the start from
0.1 s to 0.3 s. The software renderer ignores rotation, so turned icons are
files of their own.

## Licence

MIT, like the rest of this repository. Slint is used under its
[Royalty-free licence](https://github.com/slint-ui/slint/blob/master/LICENSES/LicenseRef-Slint-Royalty-free-2.0.md);
the licences of every library in the program are in its `licenses` folder.
