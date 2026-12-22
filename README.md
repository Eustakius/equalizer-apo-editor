# Configuration Editor for Equalizer APO

A replacement for Equalizer APO's `Editor.exe`: an interactive EQ graph,
headphone corrections, presets and per-device profiles, built for machines
where the stock editor crashes on startup and useful everywhere else.

There are two versions, with the same layout:

**Full version**: every feature. Built with Python and PySide6, the same Qt
toolkit the stock editor uses, so it behaves like a native Windows application
rather than an approximation.

![Full version: dragging a filter on the response graph](docs/demo.gif)

**Rust version**: the Editor page only so far, rebuilt in Rust and
[Slint](https://slint.dev). It opens almost at once and uses a fraction of the
memory.

![Rust version: a filter is dragged until it clips, then Auto preamp fixes it](docs/demo-rust.gif)

## Why this exists

On some systems `Editor.exe` dies immediately with an access violation
(`0xC0000005`), even against an empty `config.txt`. On the machine this was
written for, it still crashes after a clean reinstall of Equalizer APO 1.4.2
with correct registry paths, so it is not a configuration problem and a
reinstall does not fix it.

Equalizer APO's audio engine is entirely independent of its editor: the driver
just reads `config.txt`. So a broken editor does not stop you equalising; it
only stops you editing comfortably. This replaces that one piece, and then goes
further than the original.

## Which version?

| | Full version | Rust version |
|---|---|---|
| Editor page: graph, processing chain, inspector, Auto preamp, Bypass, presets | ✓ | ✓ |
| AutoEQ, Library, Devices, Health and Measure pages | ✓ | not yet |
| Import, Export, Restore backup, Share, Account, command palette, hotkeys | ✓ | not yet |
| A slider beside every number, on/off switches, a Peak meter that fixes clipping when clicked | | ✓ |
| Window appears after | 1.1 s | 0.1 s |
| Memory | 90 MB | 13 MB |
| Size on disk | 71 MB | 15 MB |

Measured on one laptop (median of 7 starts of each, lean build of the full version)
with [`rust/tools/startup.py`](rust/tools/startup.py). Both edit the same
`config.txt`, both show the same curves, and Equalizer APO does the audio either
way, so the sound does not depend on the version. Not sure? Take the full one.

## Installing

### Installer (recommended, no Python needed)

Download `ApoEditorPro-Setup-<version>.exe` from the
[latest release](https://github.com/Eustakius/equalizer-apo-editor/releases/latest)
and run it. It:

- **asks which version you want**, full or Rust. The one you pick replaces the
  one you have, along with its shortcuts; your configuration, presets and
  backups stay. Run it again to switch back;
- installs per user to `%LOCALAPPDATA%\Programs\ApoEditor`, without admin
  rights, and upgrades an earlier install in place;
- **bundles Equalizer APO 1.4.2** (the unmodified official installer) and
  offers it only when needed: *Install* when Equalizer APO is missing, *Update*
  when yours is older, nothing when it is current. Equalizer APO's own setup
  then runs with administrator rights and ends in its device selector;
- can point Equalizer APO's "Configuration Editor" Start-menu entry at this
  editor, and puts the original back when you uninstall;
- finds older copies of this editor on the PC and can remove them.

Uninstalling the editor does not uninstall Equalizer APO; use Equalizer APO's
own uninstaller for that. Equalizer APO is a separate GPL program; its notice
is installed to `licenses\EqualizerAPO-NOTICE.txt`.

### Portable build

| Download | Size | For |
|---|---|---|
| `ApoEditor-win64.zip` | ~30 MB | Everything except the Measure page |
| `ApoEditorPro-win64.zip` | ~43 MB | Adds the live analyzer and microphone measurement |
| `ApoEditorRust-win64.zip` | ~7 MB | The Rust version |

Extract it anywhere and run `ApoEditor.exe`, `ApoEditorPro.exe` or
`ApoEditorRust.exe`. Keep the `_internal` folder next to the exe, where there is
one. The portable builds need an existing Equalizer APO installation. To try the
Rust version without touching your sound, start it with `--copy`: it then edits
a private copy of your configuration.

All are unsigned, so SmartScreen warns on first run: **More info → Run
anyway**. The release notes and `SHA256SUMS.txt` list the checksums. winget
and Scoop manifests are in [`packaging/`](packaging/README.md).

### From source

Requires Python 3.10+ and an existing Equalizer APO installation.

```bat
git clone https://github.com/Eustakius/equalizer-apo-editor.git
cd equalizer-apo-editor
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

For the Pro features, install `requirements-pro.txt` instead (it adds numpy
and soundcard). Then run `ConfigurationEditor.bat`, or:

```bat
.venv\Scripts\pythonw run.py [path\to\config.txt]
```

`Install.bat` does the venv, the standalone build and a desktop shortcut from
a menu.

### Building the standalone yourself

```bat
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\python -m PyInstaller --noconfirm --clean ApoEditor.spec
.venv\Scripts\python -m PyInstaller --noconfirm --clean ApoEditorPro.spec
```

`ApoEditor.spec` strips the Qt modules this application never touches (QML,
Quick, WebEngine, Pdf, Network, and the ~20 MB `opengl32sw.dll` software
OpenGL fallback), which takes the build from roughly 150 MB to about 70 MB.
`ApoEditorPro.spec` runs the same recipe with numpy and soundcard kept.

With no argument the editor opens the `config.txt` of your Equalizer APO
installation, located via the `HKLM\SOFTWARE\EqualizerAPO` registry key.

### Building the installer

Needs [Inno Setup 6](https://jrsoftware.org/isinfo.php), and Rust for the
[Rust version](rust/README.md). The bundled Equalizer APO installer is not in
git: download `EqualizerAPO-x64-1.4.2.exe` from the official release page
(<https://sourceforge.net/projects/equalizerapo/files/>) into
`installer\vendor\`, then build the Pro standalone and run:

```bat
python rust\tools\package.py
iscc /DFlavor=Pro installer\ApoEditor.iss
```

The installer lands in `dist\`.

## Features

### Editor

- **Interactive graph.** Every filter is a node: drag it for frequency and gain,
  scroll over it for Q (Shift for fine steps), right-click for its type,
  double-click empty space to add a peaking filter. In instant mode the file
  is written while you drag, so you hear the change; the whole drag is one
  undo step.
- **The selected line's own curve** is shaded under the total, the zone above
  0 dB is tinted as the clipping zone, and a hover readout shows frequency and
  level. Magnitude, phase and group delay, per channel, at any sample rate.
- **Whole-chain analysis.** `Copy` is modelled as a channel mix, with the channels
  it creates (`Copy: Echo=L`) processed on their own as in Equalizer APO; `Include` files
  are followed, `If`/`ElseIf`/`Else` arms are chosen from the sample rate and
  channel count, and `Convolution` impulse responses are read and transformed
  in the background.
- **Peak meter and Auto preamp** (`Ctrl+Shift+P`): the preamp is set from the
  chain's measured peak so nothing clips. Only the main preamp changes: one that
  keeps an echo or a single channel quiet stays as it is.
- **Compare**: snapshot the curve for A/B, or overlay a measurement or target
  CSV (REW, AutoEQ, Squiglink exports) or another preset.
- **Processing chain** as a compact list: nesting for Device/Channel/Stage/If
  blocks, which collapse; search (`Ctrl+F`); drag to reorder; Space toggles a
  line, Delete removes it, `Ctrl+Up/Down` moves it. The selected line is
  edited in the inspector. Files of any length open, because rows are painted
  rather than built from widgets.
- **Every directive in the configuration reference**: `Preamp`, `Filter` (all
  types plus custom IIR coefficients), `GraphicEQ`, `Convolution`, `Copy`,
  `Delay`, `Device`, `Channel`, `Stage`, `Include`,
  `If`/`ElseIf`/`Else`/`EndIf`, `Eval`, and comments.
- **Nothing is ever lost**: directives the parser does not recognise are kept
  verbatim, so saving a file from a newer Equalizer APO version cannot discard
  anything.
- **Command palette** (`Ctrl+K`): every command, preset and headphone model.

### Pages

- **AutoEQ**: search the ~8,000 measured headphones Peace installs, preview the
  correction, stack a voicing, apply it or save it as a preset.
- **Library**: load presets, compare them on the graph, or add one as a layer
  (an `Include` line), so a correction and a voicing switch on and off
  independently.
- **Devices**: install Equalizer APO on endpoints, and pick a preset per device:
  the editor writes `Device:` blocks so the EQ follows your output.
- **Health**: finds the silent failures (moved install folder, no device with
  the APO, missing Include or IR files, a clipping chain) and says how to fix
  each.
- **Measure** (Pro): a live spectrum of whatever is playing, drawn behind the EQ
  curve, and a log-sweep microphone measurement with automatic filter fitting
  towards a flat or loaded target.

### Safety nets and convenience

- **Bypass** (`Ctrl+B`) swaps in a passthrough file for A/B listening and puts
  your configuration back when you turn it off or close the editor.
- **Backups** of the file on every open and before anything replaces it
  (presets, imports, AutoEQ, bypass), 30 kept; File ▸ Restore backup.
- **Reloads** when Peace or another program changes the file.
- **Import** REW filter settings, Peace presets, Wavelet/AutoEQ GraphicEQ;
  **export** to AutoEQ ParametricEQ, Wavelet GraphicEQ, or APO with Includes
  inlined.
- **Share to phone**: a read-only, token-protected link (and QR code with the
  optional `qrcode` package) that the APOM Android app fetches the preset from
  over Wi-Fi. It stops after 10 minutes.
- **Tray icon and global hotkeys** (Preferences): switch presets and toggle
  bypass from anywhere; optionally keep running in the tray.
- **Update check**, off by default (Preferences): asks GitHub at most once a day
  and only ever shows a notice.

## Notes from building this

Things that cost real time, documented so they cost you none:

- **`Copy:` is addition-only.** There is no subtraction operator. A negative
  coefficient must be written `+-`, exactly as the manual's own example does:
  `Copy: L=R+-6dB*C`. A bare `-` fails to parse and the command silently drops
  your audio. A stereo widener is therefore
  `Copy: L=1.075*L+-0.075*R R=1.075*R+-0.075*L`, not the `-0.075` form.
- **`Copy: L=R R=L` swaps your channels.** Obvious in hindsight, alarming when
  it happens mid-track. A new `Copy` row in this editor defaults to the inert
  `L=L R=R` for that reason.
- **A moved installation folder breaks everything silently.** Equalizer APO
  stores `InstallPath` and `ConfigPath` in the registry. Rename the folder and
  the driver keeps reading a path that no longer exists: no error, no audio
  processing, and the stock editor crashes on startup. Reinstall rather than
  rename, and watch the installer's path field: it pre-fills from the stale
  registry value. The Health page checks for this.
- **`LSC` and `HSC` take a Q, not a slope**: `Filter 1: ON LSC Fc 105 Hz
  Gain -2.7 dB Q 0.7`. This is the form AutoEQ exports, so getting it wrong
  breaks the most common import path there is.
- **Numbers always use `.` as the decimal separator**, regardless of Windows
  regional settings. The editor forces the C locale in its spin boxes so that
  what you see matches what is written to the file.
- **Smooth spectra on power, not dB.** Averaging dB values across a band drags
  a pure tone down by 20 dB; the analyzer sums band power instead, so a
  full-scale sine reads 0 dBFS.

## Presets

Two independent layers, which is the useful way to think about EQ:

1. **A device correction**: measured, model-specific, makes your headphones
   neutral.
2. **A voicing**: a taste choice, device-independent, applied on top.

The AutoEQ page builds the first; the Library page stacks the second as a
layer.

### Voicings

`presets/voicing/` holds ready use-case tone shapes. Each is safe on its own or
stacked after a correction.

| Voicing | For |
|---|---|
| `Reference` | No colouration: the A/B baseline |
| `Cinematic` | Film and TV: LFE weight, dialogue clear of the bass, ambience |
| `Music - Warm` | Long listening without fatigue |
| `Music - Balanced` | A light touch for already-neutral gear |
| `Bass Boost` | Electronic and action, with a lower-mid cut to stay defined |
| `Vocal and Podcast` | Speech intelligibility |
| `Gaming - Positional` | Footsteps over explosions |
| `Night - Low Volume` | Loudness compensation for quiet listening |

Every preamp is computed by running the chain through this project's analysis
engine and cancelling the measured peak, so none of them can clip. Regenerate
or edit them with `python tools/build_voicings.py`.

### From the command line

The AutoEQ page has a command-line twin:

```bat
python tools\autoeq_import.py --search "hd 600"
python tools\autoeq_import.py --model "Sennheiser HD 600"
python tools\autoeq_import.py --model "Sennheiser HD 600" --voicing Cinematic
```

The last form merges both layers into one file and recomputes the preamp for
the combined chain. Output goes to your `config\Presets\` folder by default.
The recomputed preamp lands within 0.3 dB of the value AutoEQ itself
publishes, which is a reasonable cross-check on the filter maths in
`apoeditor/dsp/`.

### On "Harman" and "Dolby Atmos" presets

The **Harman target** is a real, research-backed curve, and it is what the
AutoEQ corrections above already target: there is nothing extra to enable. To
see a target on the graph, load its CSV through Compare.

**Atmos cannot be reproduced with an equaliser.** It is object-based spatial
audio requiring a renderer that positions sources in three dimensions; an EQ
only changes level per frequency and has no mechanism to place a sound above
you. Any "Atmos preset" for a parametric EQ is marketing. The `Cinematic`
voicing complements Atmos content but does not create it.

### Examples

`examples/` contains presets for the Kinera Celest Wyvern family, each with a
`Reference` version (plain Harman correction) and a `Music and Cinema` version.
`Kinera Celest Wyvern - Warm with Colour.txt` is a worked example of the two
layers combined and then tuned by ear over several listening sessions.

## Layout

```
apoeditor/
  config/     line model, parser and serializer for the config grammar
  dsp/        biquads, whole-chain analysis, convolution IRs, overlay curves
  formats/    REW / Peace / Wavelet import and export
  pro/        optional numpy features: analyzer, sweep measurement, PEQ fit
  ui/         window, chain view, inspector, graph, pages, tray, dialogs
  autoeq.py   the AutoEQ/OPRA catalogue Peace installs
  backup.py   rotating backups      health.py  Health page checks
  devices.py  APO device registration      share.py   phone share server
  settings.py preferences           update.py  opt-in release check
  paths.py    locates the Equalizer APO installation
presets/voicing/   device-independent use-case tone shapes
rust/              the Rust version, with its own README
installer/         Inno Setup script for both versions, and its CI test
tools/             autoeq_import.py, build_voicings.py, make_icon.py
tests/             one script per area, plus offscreen GUI tests
packaging/         winget and Scoop manifests
.github/workflows/ CI: tests on every push, builds and releases on v* tags
```

## Tests

Each test is a plain script that exits non-zero on failure:

```bat
for %t in (tests\test_*.py) do .venv\Scripts\python %t
```

GUI tests run offscreen on temporary files, with their own settings scope and
data folder, so they never touch your configuration or preferences. The Pro
tests skip when numpy/soundcard are absent. `test_gui_convolution.py` drives
the author's own install and skips elsewhere.

`test_dsp.py` asserts the defining property of each filter type: a peaking
filter reaching its gain at centre, a Butterworth low-pass sitting at −3 dB at
Fc, a Q=0.707 shelf not overshooting while a high-Q one does. A wrong
coefficient formula fails in the suite rather than in someone's ears.

## Limitations

- `If:` conditions are evaluated with `sampleRate` and `channelCount` only;
  conditions on device names or functions are treated as true, and noted.
- `Copy` analysis assumes the same test signal on every input channel.
- Peace import reads the "All" speaker target, and of Peace's numbered filter
  types only the low and high shelves (14, 15) are known; other bands are
  skipped with a warning.
- No target curve is bundled; overlays come from your own files.
- The ParametricEQ export has no channels: filters that belong to an echo or to
  one channel are written as if they applied to everything.
- Windows only, since Equalizer APO is.

## Credits

- [Equalizer APO](https://sourceforge.net/projects/equalizerapo/) by jthedering,
  GPLv2. This project is an independent editor and shares no code with it.
  The installer bundles the unmodified official Equalizer APO installer; its
  source is at <https://sourceforge.net/p/equalizerapo/code/>.
- [AutoEQ](https://github.com/jaakkopasanen/AutoEq) by Jaakko Pasanen, for the
  measurement-derived corrections the example presets are decoded from.
- [SoundCard](https://github.com/bastibe/SoundCard) by Bastian Bechtold, for
  WASAPI capture in the Pro build.
- [Slint](https://slint.dev), the user interface toolkit of the Rust version.
- Filter coefficients follow Robert Bristow-Johnson's Audio EQ Cookbook.

## License

MIT; see [LICENSE](LICENSE).
