# Configuration Editor for Equalizer APO

A drop-in replacement for Equalizer APO's `Editor.exe`, for machines where the
stock editor crashes on startup.

![The editor](docs/screenshot.png)

Built with Python and PySide6 — the same Qt toolkit the stock editor uses — so
it behaves like a native Windows application rather than an approximation.

## Why this exists

On some systems `Editor.exe` dies immediately with an access violation
(`0xC0000005`), even against an empty `config.txt`. On the machine this was
written for, it still crashes after a clean reinstall of Equalizer APO 1.4.2
with correct registry paths, so it is not a configuration problem and a
reinstall does not fix it.

Equalizer APO's audio engine is entirely independent of its editor: the driver
just reads `config.txt`. So a broken editor does not stop you equalising — it
only stops you editing comfortably. This replaces that one piece.

## Installing

### Standalone build — no Python needed

Download `ApoEditor-win64.zip` from the
[latest release](https://github.com/Eustakius/equalizer-apo-editor/releases/latest),
extract it anywhere, and run `ApoEditor.exe`.

It is unsigned, so SmartScreen will warn on first run — **More info → Run
anyway**. About 60 MB extracted.

### From source

Requires Python 3.10+ and an existing Equalizer APO installation.

```bat
git clone https://github.com/Eustakius/equalizer-apo-editor.git
cd equalizer-apo-editor
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

Then run `ConfigurationEditor.bat`, or:

```bat
.venv\Scripts\pythonw run.py [path\to\config.txt]
```

PySide6 is the only dependency — the response maths is pure Python.

### Building the standalone yourself

```bat
.venv\Scripts\python -m pip install pyinstaller
.venv\Scripts\python -m PyInstaller --noconfirm --clean ApoEditor.spec
```

`ApoEditor.spec` strips the Qt modules this application never touches (QML,
Quick, WebEngine, Pdf, Network, and the ~20 MB `opengl32sw.dll` software
OpenGL fallback), which takes the build from roughly 150 MB to about 60 MB.

With no argument it opens the `config.txt` of your Equalizer APO installation,
located via the `HKLM\SOFTWARE\EqualizerAPO` registry key.

This project does **not** bundle Equalizer APO. Get it from the official
release page: <https://sourceforge.net/projects/equalizerapo/files/>

## Features

- **Every directive in the configuration reference** — `Preamp`, `Filter` (all
  types plus custom IIR coefficients), `GraphicEQ`, `Convolution`, `Copy`,
  `Delay`, `Device`, `Channel`, `Stage`, `Include`, `If`/`ElseIf`/`Else`/`EndIf`,
  `Eval`, and comments.
- **Live analysis panel** — magnitude, phase and group delay on a log frequency
  axis, per channel, at a selectable sample rate.
- **Instant mode** — every change is written straight to the file, so Equalizer
  APO applies it as you drag a value.
- **Load preset** (`Ctrl+L`) — pulls a preset's contents into the file you are
  editing, *keeping the current path*. Unlike Open, this means the preset lands
  in `config.txt` and actually takes effect.
- **Undo/redo**, line cut/copy/paste, reordering, and automatic filter
  renumbering on save.
- **Nothing is ever lost** — directives the parser does not recognise are kept
  verbatim, so saving a file from a newer Equalizer APO version cannot discard
  anything.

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
  the driver keeps reading a path that no longer exists — no error, no audio
  processing, and the stock editor crashes on startup. Reinstall rather than
  rename, and watch the installer's path field: it pre-fills from the stale
  registry value.
- **`LSC` and `HSC` take a Q, not a slope** — `Filter 1: ON LSC Fc 105 Hz
  Gain -2.7 dB Q 0.7`. This is the form AutoEQ exports, so getting it wrong
  breaks the most common import path there is.
- **Numbers always use `.` as the decimal separator**, regardless of Windows
  regional settings. The editor forces the C locale in its spin boxes so that
  what you see matches what is written to the file.
- **Beware very large config files.** The AutoEQ databases shipped with Peace
  live in `config\` and are millions of lines long. Any editor that builds a
  widget per line will hang on them, so this one asks for confirmation above
  2000 lines.

## Presets

Two independent layers, which is the useful way to think about EQ:

1. **A device correction** — measured, model-specific, makes your headphones
   neutral.
2. **A voicing** — a taste choice, device-independent, applied on top.

### Voicings

`presets/voicing/` holds ready use-case tone shapes. Each is safe on its own or
stacked after a correction.

| Voicing | For |
|---|---|
| `Reference` | No colouration — the A/B baseline |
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

### A correction for your own headphones

Peace ships compressed AutoEQ and OPRA databases in Equalizer APO's config
directory — **8,200 measured models** on a typical install. `tools/autoeq_import.py`
decodes them into normal APO presets:

```bat
python tools\autoeq_import.py --search "hd 600"
python tools\autoeq_import.py --model "Sennheiser HD 600"
python tools\autoeq_import.py --model "Sennheiser HD 600" --voicing Cinematic
```

The last form merges both layers into one file and recomputes the preamp for the
combined chain. Output goes to your `config\Presets\` folder by default.

The recomputed preamp lands within 0.3 dB of the value AutoEQ itself publishes,
which is a reasonable cross-check on the filter maths in `apoeditor/dsp/`.

### On "Harman" and "Dolby Atmos" presets

The **Harman target** is a real, research-backed curve, and it is what the
AutoEQ corrections above already target — there is nothing extra to enable.

**Atmos cannot be reproduced with an equaliser.** It is object-based spatial
audio requiring a renderer that positions sources in three dimensions; an EQ
only changes level per frequency and has no mechanism to place a sound above
you. Any "Atmos preset" for a parametric EQ is marketing. The `Cinematic`
voicing complements Atmos content but does not create it — for actual
spatialisation you need Dolby Access or a similar renderer, alongside this.

### Examples

`examples/` contains presets for the Kinera Celest Wyvern family, each with a
`Reference` version (plain Harman correction) and a `Music and Cinema` version.
`Kinera Celest Wyvern - Warm with Colour.txt` is a worked example of the two
layers combined and then tuned by ear over several listening sessions.

## Layout

```
apoeditor/
  config/     line model, parser and serializer for the config grammar
  dsp/        biquad coefficients and the response calculation
  ui/         main window, per-line editors, analysis panel, icons
  paths.py    locates the Equalizer APO installation
presets/
  voicing/    device-independent use-case tone shapes
tools/
  autoeq_import.py   decode the AutoEQ database into APO presets
  build_voicings.py  regenerate presets/voicing/
tests/        parser and filter-maths checks
examples/     worked example presets
run.py            entry point for source runs and the packaged build
ApoEditor.spec    PyInstaller recipe for the lean standalone build
```

## Tests

```bat
.venv\Scripts\python tests\test_config.py
.venv\Scripts\python tests\test_dsp.py
```

`test_dsp.py` asserts the defining property of each filter type — a peaking
filter reaching its gain at centre, a Butterworth low-pass sitting at −3 dB at
Fc, a Q=0.707 shelf not overshooting while a high-Q one does — so a wrong
coefficient formula fails in the suite rather than in someone's ears.
`test_config.py` covers the grammar, including that a real AutoEQ export
round-trips byte for byte.

## Limitations

- `Copy` lines are shown and edited but are not modelled in the analysis graph.
- Convolution impulse responses are not read, so they do not appear in the graph.
- Windows only, since Equalizer APO is.

## Credits

- [Equalizer APO](https://sourceforge.net/projects/equalizerapo/) by jthedering,
  GPLv2. This project is an independent editor and shares no code with it.
- [AutoEQ](https://github.com/jaakkopasanen/AutoEq) by Jaakko Pasanen, for the
  measurement-derived corrections the example presets are decoded from.
- Filter coefficients follow Robert Bristow-Johnson's Audio EQ Cookbook.

## License

MIT — see [LICENSE](LICENSE).
