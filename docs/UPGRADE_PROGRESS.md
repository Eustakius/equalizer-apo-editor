# Upgrade progress

Plan kept locally. Branch `feat/upgrade`, one commit per phase.
Read this file first when resuming.

## State
- [x] Phase 0 — device-selector WIP committed (`daae99c`)
- [x] Phase 1 — core modules: `dsp/analysis.py` (Copy, Include, If, section cache, auto preamp),
  `dsp/convolution.py`, `autoeq.py`, `formats/`, `backup.py`, `health.py`, `settings.py`,
  `paths.resource_path/registry_values`; tests `test_chain`, `test_ir_response`, `test_formats`
- [x] Phase 2 — UI shell redesign: menu bar + slim top bar, sidebar (`ui/shell.py`), virtualized chain (`ui/chain.py`), inspector (LineWidget form mode), command palette (Ctrl+K), peak meter; test `test_gui_chain`
- [x] Phase 3 — interactive graph: nodes (drag Fc/gain, wheel Q, double-click add, right-click type), contribution shading, clip zone, hover readout, range lock, Compare overlays (snapshot, CSV via `dsp/curves.py`, preset), Auto preamp; live writes mid-drag without an undo step; test `test_gui_graph`. No bundled Harman target: no real data available, overlays come from user files
- [x] Phase 4 — workflow features: pages (`ui/pages.py`: AutoEQ, Library + voicing layers, Devices + per-device profiles), Bypass (Ctrl+B, file restored on exit), file watcher, backups + Restore dialog, Import/Export, LAN share (`share.py`, `ShareDialog`), tray + global hotkeys (`ui/tray.py`), Preferences; tests `test_gui_workflow`, `test_share`. Tests isolate settings/backups via APOEDITOR_SETTINGS_ORG / APOEDITOR_DATA_DIR
- [x] Phase 5 — Health page (`HealthPage` in `ui/pages.py`): background run at startup and on page open, fixes per finding, sidebar badge tint
- [x] Phase 6 — Pro extra (`apoeditor/pro/`): numpy + soundcard (sounddevice has no high-level WASAPI loopback, checked via Context7), live analyzer on the editor graph, log-sweep measurement + PEQ fit (Measure page), `requirements-pro.txt`, `ApoEditorPro.spec` (execs ApoEditor.spec with PRO=True); tests `test_pro_dsp`, `test_gui_measure` (skip when deps absent)
- [x] Phase 7 — `update.py` (opt-in, daily, notice only), About, version 2.0.0, `.github/workflows/ci.yml` (tests + tagged lean/Pro release, signing only with SIGNING_CERT), `packaging/` winget + Scoop (hash placeholders until first release), README rewrite + new screenshot. Done here: the proposed CI session was never started

APOM receiver runs in its own session in `D:\APOM`.

## Accounts and preset sync (plan: Phase A PC, B APOM sync, C APOM parity)
- [x] A — `cloud/schema.sql` (presets + device_state, RLS), `cloud.py` (urllib REST client, DPAPI refresh
  token), `sync.py` (Presets top level + `Voicings`, index in `data_dir()/sync.json`, tombstones,
  conflict copies, sync trash), Account page (`ui/accountpage.py`), Preferences Project URL/anon key,
  active preset set on load/save and followed (30 s poll + window activation), sync on sign-in/5 min/save;
  tests `test_cloud` + `test_gui_account` against `tests/fake_supabase.py`
- [x] A live run: project `apoeditor` (ref fxjnwzvetvacgqyoomoy, ap-southeast-1, org vashorifiel) created via
  `npx supabase` CLI, schema applied, URL + publishable key baked into `cloud.DEFAULT_URL/DEFAULT_ANON_KEY`.
  Live checks (auth, refresh, sync incl. conflict/tombstone, share code signed out, RLS isolation, active
  preset) all pass; test users deleted. Publishable keys go in `apikey` only, never `Authorization`.
- Email: built-in mailer only sends to org team addresses and templates cannot be changed on free tier.
  Decided 2026-12-10: no custom SMTP (user declined Gmail SMTP); just the owner for now.
- Email links: Auth site_url + redirect allow list = `http://127.0.0.1:47615/` (pushed from
  `cloud/supabase/config.toml`). `linkcatcher.py` listens there while signed out with a pending email, takes
  the session from the URL fragment (Origin/Host checked, email must match the awaited one), signs in;
  recovery links then ask for a new password. Phase B: APOM needs its own way (deep link or local listener).
- [~] B — APOM sync data layer done in `D:\APOM\app\src\main\java\com\apom\eq\cloud\` (Cloud.kt, TokenStore.kt,
  PresetSync.kt, AuthLink.kt; tests CloudSyncTest + opt-in LiveCloudTest, run via gradle.bat with JDK 21).
  `apom://auth` is in the Supabase redirect allow list. Not done: manifest deep-link intent-filter, ViewModel
  wiring, Account screen (goes into the new UI). Android PATCH via HttpURLConnection unverified on device.
- [ ] APOM remake (user, 2026-12-10): rebuild UI/UX from scratch. Decided: all three layouts (Wavelet-style home,
  graph-first editor, slider board view), PC editor's dark look. Backend audit report: `D:\APOM\docs\BACKEND_AUDIT.md`
  (C1-C3 critical System EQ issues, H1 Android 15 boot crash, H4 convolver). Pending user choice: fix C1-C3 first
  or start UI first.
- Fixed 2026-12-10: sync judged remote changes by updated_at, so share/unshare looked like edits (PC + APOM).
- [ ] C — APOM parity (DSP Copy/Delay, AutoEQ online + fitter, editor, Measure)

Fixed: `test_gui_chain` segfaulted in ~half of runs (also on 4819417). `ChainModel.toggle_collapsed` emitted a bare
`layoutChanged`, leaving the proxy's persistent indexes dangling; collapse is now a filter invalidation.

## Settled decisions
- Heavy features (analyzer, measurement) are an optional Pro extra; lean build stays ~60 MB.
- No code signing; CI signing step only runs when a `SIGNING_CERT` secret exists.
- `Copy:` analysis assumes the same test signal on every input channel; missing source channels are silent.
- `If:` expressions are evaluated with `sampleRate` and `channelCount` only; anything else counts as
  undetermined, the first undetermined branch is taken and a note is reported.
- Convolution IRs: own RIFF reader (PCM 16/24/32, float 32/64), pure-Python radix-2 FFT, IR capped
  at 2^18 samples, evaluated at the IR's own sample rate, cached by (path, mtime).
- Peace import: codes 14 = LSC, 15 = HSC (from Peace's own preset descriptions); other codes are
  skipped with a warning. Missing code = peaking.
- `ApoEditor.spec` excludes `http`, `email`, `html` and the OpenSSL DLLs. The LAN share and update
  check need those re-included (Phase 4 / 7).

## Next steps
See unchecked phases above.
