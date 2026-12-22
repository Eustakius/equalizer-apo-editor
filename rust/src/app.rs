//! Connects the window to the editor: input in, redraws out, files saved.

use crate::chain::{self, badge, filter_columns, structure};
use crate::config::{FILTER_TYPES, Kind, LINE_TYPES, Line, parse_config, read_text, renumber_filters, serialize};
use crate::dsp::{self, CHANNEL_NAMES, Complex, Grid, Note};
use crate::editor::{DiskChange, Editor};
use crate::fields::{self, Input};
use crate::graph::{self, Node, Plot};
use crate::ir;
use slint::{
    CloseRequestResponse, Color, ComponentHandle, LogicalSize, Model, ModelRc, PhysicalPosition, SharedString, Timer,
    TimerMode, VecModel, platform::Key,
};
use std::cell::RefCell;
use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::rc::{Rc, Weak};
use std::time::{Duration, Instant};

#[allow(clippy::all)]
mod ui {
    slint::include_modules!();
}
pub use ui::*;

/// While something is being dragged the file is written this often, so the
/// change is heard during the drag and not only after it.
const LIVE_WRITE: Duration = Duration::from_millis(100);
/// Edits made in quick succession are saved together.
const INSTANT_SAVE: Duration = Duration::from_millis(300);
/// Wheel and arrow steps this close together are one undo step.
const GESTURE_END: Duration = Duration::from_millis(400);
const DISK_POLL: Duration = Duration::from_millis(1000);

const MODES: [&str; 3] = ["Magnitude", "Phase", "Group delay"];
const UNITS: [&str; 3] = ["dB", "°", "ms"];
const RATES: [f64; 6] = [44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0];
const RANGES: [f64; 5] = [0.0, 6.0, 12.0, 18.0, 30.0];
const CURVE_COLOURS: [u32; 6] = [0x38bdf8, 0x34d399, 0xf59e0b, 0xa855f7, 0xec4899, 0xffffff];
const OVERLAY_COLOURS: [u32; 4] = [0xe5e7eb, 0xfbbf24, 0xa78bfa, 0xf472b6];

fn layout_channels(layout: usize) -> &'static [&'static str] {
    [&CHANNEL_NAMES[..2], &CHANNEL_NAMES[2..3], &CHANNEL_NAMES[..6], &CHANNEL_NAMES[..]][layout.min(3)]
}

pub struct Options {
    /// The file to edit. None opens a private copy of `live`.
    pub path: Option<PathBuf>,
    pub live: Option<PathBuf>,
    /// Folder for the private copy, backups and the theme choice.
    pub data: PathBuf,
}

type Shared = Rc<RefCell<State>>;

pub struct App {
    pub ui: AppWindow,
    state: Shared,
}

/// A curve kept for comparison, in the mode it was taken in.
struct Overlay {
    mode: usize,
    values: Vec<f64>,
}

struct Drag {
    row: usize,
    from: (f64, f64),
    /// Where the node was, its level, and the axes to keep while it moves.
    node: (f64, f64),
    level: f64,
    plot: Plot,
}

/// Text being typed in the inspector, tied to the line it belongs to.
struct Typing {
    line: u64,
    field: String,
    text: String,
}

struct Models {
    rows: Rc<VecModel<ChainRow>>,
    fields: Rc<VecModel<InspectorField>>,
    curves: Rc<VecModel<Curve>>,
    nodes: Rc<VecModel<GraphNode>>,
    columns: Rc<VecModel<Tick>>,
    levels: Rc<VecModel<Tick>>,
    filter_types: ModelRc<SharedString>,
    stages: ModelRc<SharedString>,
    delay_units: ModelRc<SharedString>,
}

#[derive(Default)]
struct Timers {
    live: Timer,
    instant: Timer,
    gesture: Timer,
    message: Timer,
    disk: Timer,
}

struct State {
    me: Weak<RefCell<State>>,
    ui: slint::Weak<AppWindow>,
    models: Models,
    timers: Timers,
    editor: Editor,
    data: PathBuf,
    /// Editing the private copy, which Equalizer APO does not read.
    is_copy: bool,
    last_preset: Option<PathBuf>,
    instant: bool,

    // graph
    grid: Grid,
    mode: usize,
    layout: usize,
    range: usize,
    whole_file: bool,
    size: (f64, f64),
    plot: Plot,
    nodes: Vec<Node>,
    /// Per line, what its gain is measured from.
    levels: Vec<f64>,
    /// The first channel's curve, for the readout and snapshots.
    curve: Vec<f64>,
    overlays: Vec<Overlay>,
    hover: Option<(f64, f64)>,
    drag: Option<Drag>,
    loading: HashSet<PathBuf>,
    unreadable: HashSet<PathBuf>,

    // chain
    folded: HashSet<u64>,
    search: String,
    visible: Vec<usize>,

    typing: Option<Typing>,
    /// A drag, slide or run of steps that has not become an undo step yet.
    gesture: bool,
    wrote_live: bool,
    last_live: Option<Instant>,
}

fn names<'a>(items: impl IntoIterator<Item = &'a str>) -> ModelRc<SharedString> {
    ModelRc::new(VecModel::from_iter(items.into_iter().map(SharedString::from)))
}

/// Windows draws the menus, and draws them white unless the process asks for
/// dark ones. uxtheme exports that call without a name or documentation
/// (`SetPreferredAppMode`, ordinal 135, since Windows 10 1809); where it is
/// missing the menus stay white.
fn dark_menus() {
    use std::ffi::{c_char, c_void};
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn LoadLibraryExA(name: *const c_char, file: *mut c_void, flags: u32) -> *mut c_void;
        fn GetProcAddress(module: *mut c_void, name: *const c_char) -> *mut c_void;
    }
    const SYSTEM32_ONLY: u32 = 0x800;
    const FORCE_DARK: i32 = 2;
    // SAFETY: the library is a system one and never unloaded; an ordinal is
    // passed as a small pointer value; the function takes and returns an int.
    unsafe {
        let uxtheme = LoadLibraryExA(c"uxtheme.dll".as_ptr(), std::ptr::null_mut(), SYSTEM32_ONLY);
        if uxtheme.is_null() {
            return;
        }
        let set_mode = GetProcAddress(uxtheme, std::ptr::without_provenance(135));
        if !set_mode.is_null() {
            let set_mode: unsafe extern "system" fn(i32) -> i32 = std::mem::transmute(set_mode);
            set_mode(FORCE_DARK);
        }
    }
}

/// Update a model touching only the rows that differ, so the elements showing
/// the others are left alone.
fn sync<T: Clone + PartialEq + 'static>(model: &VecModel<T>, new: Vec<T>) {
    if model.row_count() != new.len() {
        return model.set_vec(new);
    }
    for (i, item) in new.into_iter().enumerate() {
        if model.row_data(i).as_ref() != Some(&item) {
            model.set_row_data(i, item);
        }
    }
}

fn tint(rgb: u32, alpha: f32) -> Color {
    Color::from_argb_encoded(0xff00_0000 | rgb).with_alpha(alpha)
}

fn px(value: f64) -> f32 {
    value as f32
}

/// Whether Windows' "Animation effects" setting is on.
fn animations_enabled() -> bool {
    const SPI_GETCLIENTAREAANIMATION: u32 = 0x1042;
    #[link(name = "user32")]
    unsafe extern "system" {
        fn SystemParametersInfoW(action: u32, param: u32, value: *mut i32, flags: u32) -> i32;
    }
    let mut enabled = 1;
    // SAFETY: this action writes one BOOL to the pointer, which is valid here.
    let ok = unsafe { SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &mut enabled, 0) };
    ok == 0 || enabled != 0
}

/// Centre the window, smaller than usual where the screen has no room for it.
/// Windows would place it lower each time, with the status bar off the screen.
fn fit_to_screen(window: &slint::Window) {
    const SPI_GETWORKAREA: u32 = 0x30;
    #[link(name = "user32")]
    unsafe extern "system" {
        fn SystemParametersInfoW(action: u32, param: u32, value: *mut i32, flags: u32) -> i32;
        fn GetDpiForSystem() -> u32;
    }
    /// The preferred size in app.slint.
    const SIZE: (f32, f32) = (1280.0, 740.0);
    /// The menu bar comes after the size is set, and takes its height from it.
    const MENU: f32 = 20.0;
    /// What the borders, title bar and menu bar add to the size.
    const FRAME: (f32, f32) = (16.0, 38.0 + MENU);
    let mut area = [0; 4];
    // SAFETY: this action writes a RECT, which is four of these integers.
    let (ok, dpi) = unsafe { (SystemParametersInfoW(SPI_GETWORKAREA, 0, area.as_mut_ptr(), 0), GetDpiForSystem()) };
    if ok == 0 {
        return;
    }
    let scale = dpi as f32 / 96.0;
    let room = |low: i32, high: i32, frame: f32| (high - low) as f32 / scale - frame;
    let (across, down) = (room(area[0], area[2], FRAME.0), room(area[1], area[3], FRAME.1));
    let (width, height) = (SIZE.0.min(across), SIZE.1.min(down));
    let start = |low: i32, spare: f32| low + (spare / 2.0 * scale) as i32;
    window.set_size(LogicalSize::new(width, height + MENU));
    window.set_position(PhysicalPosition::new(start(area[0], across - width), start(area[1], down - height)));
}

impl App {
    pub fn start(options: Options) -> Result<App, slint::PlatformError> {
        dark_menus();
        let ui = AppWindow::new()?;
        fit_to_screen(ui.window());
        let models = Models {
            rows: Default::default(),
            fields: Default::default(),
            curves: Default::default(),
            nodes: Default::default(),
            columns: Default::default(),
            levels: Default::default(),
            filter_types: names(FILTER_TYPES.iter().map(|t| t.name)),
            stages: names(fields::STAGES),
            delay_units: names(fields::DELAY_UNITS),
        };
        ui.set_version(env!("CARGO_PKG_VERSION").into());
        ui.set_filter_types(models.filter_types.clone());
        ui.set_line_types(names(LINE_TYPES.iter().map(|(_, name)| *name)));
        ui.global::<Theme>().set_motion(if animations_enabled() { 130 } else { 0 });
        ui.global::<Theme>()
            .set_oled(std::fs::read_to_string(options.data.join("theme.txt")).is_ok_and(|t| t.trim() == "oled"));
        ui.global::<ChainData>().set_rows(models.rows.clone().into());
        ui.global::<InspectorData>().set_fields(models.fields.clone().into());
        let graph = ui.global::<GraphData>();
        graph.set_curves(models.curves.clone().into());
        graph.set_nodes(models.nodes.clone().into());
        graph.set_columns(models.columns.clone().into());
        graph.set_levels(models.levels.clone().into());
        graph.set_modes(names(MODES));
        graph.set_rates(ModelRc::new(VecModel::from_iter(RATES.map(|r| SharedString::from(format!("{r} Hz"))))));
        graph.set_layouts(names(["Stereo (L R)", "Mono (C)", "5.1 (L R C LFE RL RR)", "7.1"]));
        graph.set_ranges(names(["Auto", "±6 dB", "±12 dB", "±18 dB", "±30 dB"]));

        let state = Rc::new_cyclic(|me| {
            RefCell::new(State {
                me: me.clone(),
                ui: ui.as_weak(),
                models,
                timers: Timers::default(),
                editor: Editor::new(options.data.join("backups")),
                data: options.data.clone(),
                is_copy: false,
                last_preset: None,
                instant: true,
                grid: Grid::plot(48000.0),
                mode: 0,
                layout: 0,
                range: 0,
                whole_file: true,
                size: (1.0, 1.0),
                plot: Plot { width: 1.0, height: 1.0, low: -3.0, high: 3.0, step: 1.0 },
                nodes: vec![],
                levels: vec![],
                curve: vec![],
                overlays: vec![],
                hover: None,
                drag: None,
                loading: HashSet::new(),
                unreadable: HashSet::new(),
                folded: HashSet::new(),
                search: String::new(),
                visible: vec![],
                typing: None,
                gesture: false,
                wrote_live: false,
                last_live: None,
            })
        });
        connect(&ui, &state);
        state.borrow_mut().open_first(&options);
        let shared = state.clone();
        state.borrow().timers.disk.start(TimerMode::Repeated, DISK_POLL, move || shared.borrow_mut().poll_disk());
        Ok(App { ui, state })
    }

    pub fn run(&self) -> Result<(), slint::PlatformError> {
        self.ui.run()
    }

    /// The configuration as it stands, for tests.
    pub fn text(&self) -> String {
        serialize(&self.state.borrow().editor.lines)
    }
}

/// Hook every callback of the window up to the state.
fn connect(ui: &AppWindow, state: &Shared) {
    // `on!(object.on_event(args) => |s| body)` runs body with the state borrowed.
    macro_rules! on {
        ($target:expr, $event:ident, |$s:ident $(, $arg:ident)*| $body:expr) => {{
            let shared = state.clone();
            $target.$event(move |$($arg),*| {
                #[allow(unused_mut)]
                let mut $s = shared.borrow_mut();
                $body
            });
        }};
    }
    on!(ui, on_line_added, |s, i| s.add_line(LINE_TYPES[i as usize].0));
    on!(ui, on_line_type_picked, |s, i| s.change_kind(i));
    on!(ui, on_filter_type_picked, |s, i| s.edit_line(|line| fields::choose(line, "type", i as usize)));

    let graph = ui.global::<GraphData>();
    on!(graph, on_resized, |s, w, h| s.resize(f64::from(w), f64::from(h)));
    on!(graph, on_pressed, |s, x, y| s.graph_press(f64::from(x), f64::from(y)));
    on!(graph, on_moved, |s, x, y, fine| s.graph_move(f64::from(x), f64::from(y), fine));
    on!(graph, on_released, |s| s.graph_release());
    on!(graph, on_left, |s| s.graph_leave());
    on!(graph, on_added, |s, x, y| s.graph_add(f64::from(x), f64::from(y)));
    on!(graph, on_scrolled, |s, x, y, delta| s.graph_scroll(f64::from(x), f64::from(y), f64::from(delta)));
    on!(graph, on_menu_requested, |s, x, y| s.graph_menu(f64::from(x), f64::from(y)));
    on!(graph, on_option_changed, |s, option, index| s.set_option(&option, index as usize));

    let chain = ui.global::<ChainData>();
    on!(chain, on_select, |s, line| s.select(line as usize));
    on!(chain, on_toggle, |s, line| s.edit(|e| e.toggle(line as usize)));
    on!(chain, on_fold, |s, line| s.fold(line as usize));
    on!(chain, on_drop_at, |s, row| s.drop_at(row as usize));
    on!(chain, on_searched, |s, text| {
        s.search = text.trim().into();
        s.refresh_chain();
    });
    on!(chain, on_key, |s, text, control| s.chain_key(&text, control));

    let inspector = ui.global::<InspectorData>();
    on!(inspector, on_typed, |s, id, text| s.typed(&id, &text));
    on!(inspector, on_edited, |s| s.finish_typing());
    on!(inspector, on_picked, |s, id, i| s.edit_line(|line| fields::choose(line, &id, i as usize)));
    on!(inspector, on_nudged, |s, id, steps| s.step_line(|line| fields::nudge(line, &id, steps)));
    on!(inspector, on_grabbed, |s| {
        s.finish_edits();
        s.gesture = true;
    });
    on!(inspector, on_slid, |s, id, at| s.live_edit(|line| fields::slide(line, &id, f64::from(at))));
    on!(inspector, on_dropped, |s| s.finish_gesture());
    on!(inspector, on_type_picked, |s, i| s.change_kind(i));
    on!(inspector, on_toggled, |s| s.edit_selected(|e, row| e.toggle(row)));
    {
        let shared = state.clone();
        inspector.on_browse(move |id| browse(&shared, id.to_string()));
    }

    on!(ui, on_ir_loaded, |s, path, ok| s.ir_loaded(Path::new(path.as_str()), ok));
    let shared = state.clone();
    ui.on_command(move |name| run_command(&shared, &name));
    let shared = state.clone();
    ui.window().on_close_requested(move || {
        if try_close(&shared) { CloseRequestResponse::HideWindow } else { CloseRequestResponse::KeepWindowShown }
    });
}

// ---------------------------------------------------------------------------
// Commands
// ---------------------------------------------------------------------------
fn run_command(shared: &Shared, name: &str) {
    let mut s = shared.borrow_mut();
    s.finish_edits();
    match name {
        "save" => s.save(),
        "undo" => s.time_travel(Editor::undo),
        "redo" => s.time_travel(Editor::redo),
        "add-filter" => s.add_line("filter"),
        "bypass" => s.toggle_bypass(),
        "instant" => {
            s.instant = !s.instant;
            if s.instant && s.editor.dirty {
                s.schedule_save();
            }
            s.refresh_window();
        }
        "auto-preamp" => s.auto_preamp(),
        "toggle" => s.edit_selected(|e, row| e.toggle(row)),
        "delete" => s.edit_selected(|e, row| e.remove(row)),
        "duplicate" => s.edit_selected(|e, row| {
            let copy = e.lines[row].duplicate();
            e.insert(vec![copy]);
        }),
        "up" => s.move_selected(-1),
        "down" => s.move_selected(1),
        "copy" => {
            s.copy_line();
        }
        "cut" => {
            if s.copy_line() {
                s.edit_selected(|e, row| e.remove(row));
            }
        }
        "paste" => s.paste_lines(),
        "snapshot" => {
            let overlay = Overlay { mode: s.mode, values: s.curve.clone() };
            s.overlays.push(overlay);
            s.refresh_graph();
        }
        "clear-overlays" => {
            s.overlays.clear();
            s.refresh_graph();
        }
        "theme-fluent" | "theme-oled" => s.set_theme(name == "theme-oled"),
        "backups" => {
            let folder = s.data.join("backups");
            let _ = std::fs::create_dir_all(&folder);
            let _ = std::process::Command::new("explorer.exe").arg(folder).spawn();
        }
        "reference" => {
            let url = "https://sourceforge.net/p/equalizerapo/wiki/Configuration%20reference/";
            let _ = std::process::Command::new("explorer.exe").arg(url).spawn();
        }
        "new" | "open" | "save-as" | "load-preset" | "save-preset" | "overlay" | "quit" => {
            // These wait for a dialog, so the state must not stay borrowed.
            drop(s);
            run_dialog_command(shared, name);
        }
        _ => debug_assert!(false, "unknown command {name}"),
    }
}

fn run_dialog_command(shared: &Shared, name: &str) {
    let (base, presets, current, preset) = {
        let s = shared.borrow();
        let presets = Some(s.editor.base.join("Presets")).filter(|p| p.is_dir());
        let base = s.editor.base.clone();
        (base.clone(), presets.unwrap_or(base), s.editor.path.clone(), s.last_preset.clone())
    };
    let file_name = |path: Option<PathBuf>, fallback: &str| {
        path.and_then(|p| Some(p.file_name()?.to_string_lossy().into_owned())).unwrap_or(fallback.into())
    };
    match name {
        "new" => leave_document(shared, |shared| {
            let mut s = shared.borrow_mut();
            let result = s.editor.clear();
            s.is_copy = false;
            s.report("start a new file", result);
            s.document_opened();
        }),
        "open" => leave_document(shared, move |shared| {
            pick(shared, "Open configuration", base, None, |s, path| s.open(&path));
        }),
        "quit" => {
            if try_close(shared) {
                hide(shared);
            }
        }
        "save-as" => pick(shared, "Save configuration", base, Some(file_name(current, "config.txt")), |s, path| {
            let result = s.editor.save_as(&path);
            s.is_copy &= result.is_err();
            s.report("save the file", result);
            s.refresh_all();
        }),
        "load-preset" => pick(shared, "Load preset into the current configuration", presets, None, |s, path| {
            match read_text(&path) {
                Ok(text) => {
                    s.edit(|e| {
                        e.lines = parse_config(&text);
                        e.selected = e.lines.iter().position(|l| matches!(l.kind, Kind::Filter(_)));
                    });
                    s.message(format!("Loaded {}", path.file_name().unwrap_or_default().to_string_lossy()));
                    s.last_preset = Some(path);
                }
                Err(error) => s.report::<()>("read the preset", Err(error)),
            }
        }),
        "save-preset" => {
            pick(shared, "Save as preset", presets, Some(file_name(preset, "My preset.txt")), |s, path| {
                let mut lines = s.editor.lines.clone();
                renumber_filters(&mut lines);
                let result = std::fs::write(&path, serialize(&lines).replace('\n', "\r\n"));
                if result.is_ok() {
                    s.message(format!("Saved preset {}", path.display()));
                    s.last_preset = Some(path);
                }
                s.report("write the preset", result);
            });
        }
        _ => pick(shared, "Overlay a preset", presets, None, |s, path| match read_text(&path) {
            Ok(text) => {
                let base = path.parent().unwrap_or(Path::new(""));
                let channels = &layout_channels(s.layout)[..1];
                let run = dsp::analyse(&parse_config(&text), &s.grid, channels, base, true);
                s.overlays.push(Overlay { mode: 0, values: dsp::magnitude_db(&run.responses[0]) });
                s.refresh_graph();
            }
            Err(error) => s.report::<()>("read the preset", Err(error)),
        }),
    }
}

/// Ask for a .txt file without blocking the window, then use it. `name` makes
/// it a save dialog.
fn pick(
    shared: &Shared,
    title: &str,
    folder: PathBuf,
    name: Option<String>,
    then: impl FnOnce(&mut State, PathBuf) + 'static,
) {
    let Some(ui) = shared.borrow().ui.upgrade() else { return };
    let dialog = rfd::AsyncFileDialog::new()
        .set_parent(&ui.window().window_handle())
        .set_title(title)
        .set_directory(folder)
        .add_filter("Configuration files", &["txt"])
        .add_filter("All files", &["*"]);
    let shared = shared.clone();
    let _ = slint::spawn_local(async move {
        let picked = match name {
            Some(name) => dialog.set_file_name(name).save_file().await,
            None => dialog.pick_file().await,
        };
        if let Some(file) = picked {
            then(&mut shared.borrow_mut(), file.path().to_path_buf());
        }
    });
}

/// Pick the file an Include or Convolution line points to.
fn browse(shared: &Shared, id: String) {
    let (Some(ui), folder, is_ir) = ({
        let mut s = shared.borrow_mut();
        s.finish_edits();
        let is_ir = s.editor.current().is_some_and(|l| matches!(l.kind, Kind::Convolution(_)));
        (s.ui.upgrade(), s.editor.base.clone(), is_ir)
    }) else {
        return;
    };
    let (kind, extension) = if is_ir { ("WAV files", "wav") } else { ("Configuration files", "txt") };
    let dialog = rfd::AsyncFileDialog::new()
        .set_parent(&ui.window().window_handle())
        .set_title("Choose a file")
        .set_directory(&folder)
        .add_filter(kind, &[extension]);
    let shared = shared.clone();
    let _ = slint::spawn_local(async move {
        if let Some(file) = dialog.pick_file().await {
            // Relative when it can be, as Equalizer APO's own editor does.
            let path = file.path().strip_prefix(&folder).unwrap_or(file.path()).display().to_string();
            shared.borrow_mut().edit_line(|line| fields::set_text(line, &id, &path));
        }
    });
}

/// Run `then` once unsaved changes are saved or given up.
fn leave_document(shared: &Shared, then: impl FnOnce(&Shared) + 'static) {
    let ui = {
        let mut s = shared.borrow_mut();
        s.settle();
        s.ui.upgrade()
    };
    let Some(ui) = ui.filter(|_| shared.borrow().editor.dirty) else { return then(shared) };
    let dialog = rfd::AsyncMessageDialog::new()
        .set_parent(&ui.window().window_handle())
        .set_title("Unsaved changes")
        .set_description("The configuration has unsaved changes. Save them now?")
        .set_level(rfd::MessageLevel::Warning)
        .set_buttons(rfd::MessageButtons::YesNoCancel);
    let shared = shared.clone();
    let _ = slint::spawn_local(async move {
        let answer = dialog.show().await;
        if answer == rfd::MessageDialogResult::Yes {
            if shared.borrow().editor.path.is_none() {
                // Needs a name first; the user can repeat what they were doing.
                return run_dialog_command(&shared, "save-as");
            }
            shared.borrow_mut().save();
        }
        let saved = !shared.borrow().editor.dirty;
        if saved || answer == rfd::MessageDialogResult::No {
            then(&shared);
        }
    });
}

/// Whether the window may close now. If not, the user is being asked.
fn try_close(shared: &Shared) -> bool {
    shared.borrow_mut().settle();
    if !shared.borrow().editor.dirty {
        return true;
    }
    leave_document(shared, hide);
    false
}

fn hide(shared: &Shared) {
    let ui = shared.borrow().ui.upgrade();
    if let Some(ui) = ui {
        let _ = ui.hide();
    }
}

// ---------------------------------------------------------------------------
// The state
// ---------------------------------------------------------------------------
impl State {
    fn ui(&self) -> AppWindow {
        self.ui.upgrade().expect("callbacks run while the window exists")
    }

    /// Run `then` later, unless the same timer is started again first.
    fn after(&self, timer: &Timer, delay: Duration, then: fn(&mut State)) {
        let me = self.me.clone();
        timer.start(TimerMode::SingleShot, delay, move || {
            if let Some(state) = me.upgrade() {
                then(&mut state.borrow_mut());
            }
        });
    }

    // -- messages -----------------------------------------------------------
    fn message(&self, text: String) {
        self.ui().set_status(text.into());
        self.after(&self.timers.message, Duration::from_secs(6), |s| s.show_location());
    }

    /// The status bar's resting text: which file this is, and what editing it does.
    fn show_location(&self) {
        let text = match &self.editor.path {
            _ if self.is_copy => "Private copy of config.txt. Your sound does not change.".into(),
            Some(path) => path.display().to_string(),
            None => "Not saved yet".into(),
        };
        self.ui().set_status(text.into());
    }

    fn report<T>(&self, action: &str, result: std::io::Result<T>) {
        if let Err(error) = result {
            let dialog = rfd::AsyncMessageDialog::new()
                .set_parent(&self.ui().window().window_handle())
                .set_title("Equalizer APO Editor")
                .set_description(format!("Could not {action}.\n\n{error}"))
                .set_level(rfd::MessageLevel::Error);
            let _ = slint::spawn_local(async move {
                dialog.show().await;
            });
        }
    }

    // -- files --------------------------------------------------------------
    fn open_first(&mut self, options: &Options) {
        match (&options.path, &options.live) {
            (Some(path), _) => self.open(path),
            (None, Some(live)) => {
                let folder = self.data.join("private-copy");
                let copy = folder.join("config.txt");
                let result = std::fs::create_dir_all(&folder)
                    .and_then(|()| if copy.is_file() { Ok(0) } else { std::fs::copy(live, &copy) })
                    .and_then(|_| self.editor.open(&copy, live.parent()));
                self.is_copy = result.is_ok();
                self.report("copy the live configuration", result);
                self.document_opened();
            }
            (None, None) => self.document_opened(),
        }
    }

    fn open(&mut self, path: &Path) {
        let result = self.editor.open(path, None);
        self.is_copy &= result.is_err();
        self.report("open the file", result);
        self.document_opened();
        if self.editor.recovered {
            self.message("Bypass had been left on. Your configuration is active again.".into());
        }
    }

    fn document_opened(&mut self) {
        self.folded.clear();
        self.unreadable.clear();
        self.gesture = false;
        self.typing = None;
        self.refresh_all();
        self.show_location();
    }

    fn save(&mut self) {
        if self.editor.path.is_none() {
            let me = self.me.clone();
            // Opens a dialog, which needs the state after this borrow ends.
            return Timer::single_shot(Duration::ZERO, move || {
                if let Some(state) = me.upgrade() {
                    run_dialog_command(&state, "save-as");
                }
            });
        }
        self.write_now();
        if !self.editor.dirty {
            self.message("Saved".into());
        }
    }

    fn write_now(&mut self) {
        self.timers.live.stop();
        self.timers.instant.stop();
        self.wrote_live = false;
        let result = self.editor.save();
        self.report("write the file", result);
        self.refresh_chain();
        self.refresh_window();
    }

    fn schedule_save(&self) {
        self.after(&self.timers.instant, INSTANT_SAVE, |s| {
            // A gesture in progress saves when it ends.
            if s.instant && !s.gesture && s.editor.path.is_some() && !s.editor.bypassed() {
                s.write_now();
            }
        });
    }

    fn write_live(&mut self) {
        self.last_live = Some(Instant::now());
        self.wrote_live = true;
        // A failure shows when the gesture ends and the file is saved.
        let _ = self.editor.write_live();
    }

    fn poll_disk(&mut self) {
        if self.gesture || self.typing.is_some() || self.timers.instant.running() {
            return;
        }
        match self.editor.check_disk() {
            DiskChange::None => {}
            DiskChange::Reloaded => {
                self.refresh_all();
                self.message("Reloaded: another program changed the file".into());
            }
            DiskChange::Conflict => {
                self.refresh_window();
                self.message("Another program changed the file. Saving will replace its version.".into());
            }
        }
    }

    /// Before leaving a document: finish everything that is still pending.
    fn settle(&mut self) {
        self.finish_edits();
        if self.editor.bypassed() {
            self.toggle_bypass();
        }
        if self.instant && self.editor.dirty && self.editor.path.is_some() {
            self.write_now();
        }
    }

    // -- edits --------------------------------------------------------------
    /// Anything half-done becomes its own undo step before the next one.
    fn finish_edits(&mut self) {
        self.finish_typing();
        self.finish_gesture();
    }

    fn typed(&mut self, field: &str, text: &str) {
        if self.gesture {
            self.finish_gesture();
        }
        if let Some(line) = self.editor.current() {
            self.typing = Some(Typing { line: line.id, field: field.into(), text: text.into() });
        }
    }

    /// Apply typed text to the line it was typed for, wherever that is now.
    fn finish_typing(&mut self) {
        if let Some(typing) = self.typing.take() {
            self.edit(|e| {
                if let Some(line) = e.lines.iter_mut().find(|l| l.id == typing.line) {
                    fields::set_text(line, &typing.field, &typing.text);
                }
            });
        }
    }

    fn finish_gesture(&mut self) {
        if !self.gesture {
            return;
        }
        self.gesture = false;
        self.timers.gesture.stop();
        self.timers.live.stop();
        self.editor.commit();
        // A drag that came back to where it began still has to be written
        // when its last live write was somewhere else.
        if self.instant && (self.editor.dirty || self.wrote_live) && self.editor.path.is_some() && !self.editor.bypassed() {
            self.write_now();
        }
        self.refresh_all();
    }

    /// One undoable change.
    fn edit(&mut self, change: impl FnOnce(&mut Editor)) {
        self.finish_edits();
        change(&mut self.editor);
        if self.editor.commit() && self.instant {
            self.schedule_save();
        }
        self.reveal_selected();
        self.refresh_all();
    }

    fn edit_selected(&mut self, change: impl FnOnce(&mut Editor, usize)) {
        self.finish_edits();
        if let Some(row) = self.editor.selected {
            self.edit(|e| change(e, row));
        }
    }

    fn edit_line(&mut self, change: impl FnOnce(&mut Line)) {
        self.edit(|e| {
            if let Some(line) = e.current() {
                change(line);
            }
        });
    }

    /// A change inside a gesture: drawn and written now, undoable at the end.
    fn live_edit(&mut self, change: impl FnOnce(&mut Line)) {
        let Some(line) = self.editor.current() else { return };
        change(line);
        self.gesture = true;
        self.refresh_graph();
        self.refresh_chain();
        self.refresh_inspector();
        if !self.instant {
            return;
        }
        match self.last_live.map(|at| at.elapsed()).filter(|age| *age < LIVE_WRITE) {
            None => self.write_live(),
            Some(age) if !self.timers.live.running() => {
                self.after(&self.timers.live, LIVE_WRITE - age, State::write_live);
            }
            Some(_) => {}
        }
    }

    /// Like `live_edit`, for steps with no clear end: a pause ends them.
    fn step_line(&mut self, change: impl FnOnce(&mut Line)) {
        self.finish_typing();
        self.live_edit(change);
        self.after(&self.timers.gesture, GESTURE_END, State::finish_gesture);
    }

    fn time_travel(&mut self, step: fn(&mut Editor) -> bool) {
        if step(&mut self.editor) {
            if self.instant {
                self.schedule_save();
            }
            self.refresh_all();
        }
    }

    fn add_line(&mut self, key: &str) {
        self.edit(|e| e.insert(vec![Line::new(Kind::new(key))]));
        self.show_selected();
    }

    fn change_kind(&mut self, index: i32) {
        if let Some((key, _)) = LINE_TYPES.get(index as usize) {
            self.edit_selected(|e, row| e.change_kind(row, key));
        }
    }

    fn move_selected(&mut self, by: i32) {
        self.edit_selected(|e, row| {
            if let Some(to) = row.checked_add_signed(by as isize) {
                e.move_line(row, to);
            }
        });
        self.show_selected();
    }

    /// Drop the selected line in front of a visible row.
    fn drop_at(&mut self, row: usize) {
        self.finish_edits();
        let target = self.visible.get(row).copied().unwrap_or(self.editor.lines.len());
        self.edit_selected(|e, from| e.move_line(from, if target > from { target - 1 } else { target }));
    }

    fn copy_line(&mut self) -> bool {
        let Some(text) = self.editor.current().map(|line| line.to_text()) else { return false };
        match arboard::Clipboard::new().and_then(|mut c| c.set_text(text)) {
            Ok(()) => true,
            Err(error) => {
                self.message(format!("Could not copy: {error}"));
                false
            }
        }
    }

    fn paste_lines(&mut self) {
        if let Ok(text) = arboard::Clipboard::new().and_then(|mut c| c.get_text()) {
            self.edit(|e| e.insert(parse_config(&text)));
            self.show_selected();
        }
    }

    fn auto_preamp(&mut self) {
        let channels = layout_channels(self.layout);
        let (preamp, peak) = dsp::auto_preamp(&self.editor.lines, self.grid.fs, channels, &self.editor.base);
        // Rounded down, so rounding never eats into the headroom.
        let preamp = (preamp * 10.0).floor() / 10.0;
        self.edit(|e| e.set_preamp(preamp));
        self.message(format!("Preamp set to {preamp:.1} dB for a peak of {peak:+.1} dB"));
    }

    fn toggle_bypass(&mut self) {
        if self.editor.path.is_none() {
            return self.message("Save the configuration before using Bypass".into());
        }
        if self.editor.bypassed() {
            match self.editor.end_bypass() {
                Ok(edited) => {
                    if edited && self.instant {
                        self.write_now();
                    }
                    self.message("Bypass off".into());
                }
                Err(error) => self.report::<()>("turn Bypass off", Err(error)),
            }
        } else {
            if self.instant && self.editor.dirty {
                self.write_now();
            }
            let result = self.editor.start_bypass();
            if result.is_ok() {
                self.message("Bypass on: every processing line is switched off in the file".into());
            }
            self.report("turn Bypass on", result);
        }
        self.refresh_all();
    }

    fn set_theme(&mut self, oled: bool) {
        self.ui().global::<Theme>().set_oled(oled);
        let _ = std::fs::create_dir_all(&self.data)
            .and_then(|()| std::fs::write(self.data.join("theme.txt"), if oled { "oled" } else { "fluent" }));
    }

    // -- chain --------------------------------------------------------------
    fn select(&mut self, line: usize) {
        self.finish_edits();
        if self.editor.selected != Some(line) && line < self.editor.lines.len() {
            self.editor.selected = Some(line);
            self.refresh_all();
        }
    }

    /// Unfold whatever hides the selected line.
    fn reveal_selected(&mut self) {
        if let Some(row) = self.editor.selected {
            for (start, end) in structure(&self.editor.lines).ends {
                if start < row && row <= end {
                    self.folded.remove(&self.editor.lines[start].id);
                }
            }
        }
    }

    fn show_selected(&self) {
        if let Some(row) = self.selected_row() {
            self.ui().invoke_show_row(row as i32);
        }
    }

    fn selected_row(&self) -> Option<usize> {
        self.visible.iter().position(|line| Some(*line) == self.editor.selected)
    }

    fn fold(&mut self, line: usize) {
        let id = self.editor.lines[line].id;
        if !self.folded.remove(&id) {
            self.folded.insert(id);
        }
        self.refresh_chain();
    }

    fn chain_key(&mut self, text: &str, control: bool) -> bool {
        let is = |key: Key| text == SharedString::from(key).as_str();
        let last = self.visible.len().saturating_sub(1);
        let row = self.selected_row();
        let target = if is(Key::UpArrow) {
            if control {
                self.move_selected(-1);
                return true;
            }
            row.map_or(last, |r| r.saturating_sub(1))
        } else if is(Key::DownArrow) {
            if control {
                self.move_selected(1);
                return true;
            }
            row.map_or(0, |r| r + 1)
        } else if is(Key::Home) {
            0
        } else if is(Key::End) {
            last
        } else if is(Key::PageUp) {
            row.map_or(0, |r| r.saturating_sub(10))
        } else if is(Key::PageDown) {
            row.map_or(0, |r| r + 10)
        } else {
            if text == " " {
                self.edit_selected(|e, row| e.toggle(row));
            } else if is(Key::Delete) && !control {
                self.edit_selected(|e, row| e.remove(row));
            } else if is(Key::LeftArrow) || is(Key::RightArrow) {
                self.fold_or_climb(is(Key::LeftArrow));
            } else {
                return false;
            }
            return true;
        };
        if let Some(line) = self.visible.get(target.min(last)).copied() {
            self.select(line);
            self.show_selected();
        }
        true
    }

    /// Left folds a block, or goes to the block's header; Right unfolds.
    fn fold_or_climb(&mut self, left: bool) {
        let Some(line) = self.editor.selected else { return };
        let ends = structure(&self.editor.lines).ends;
        let folded = self.folded.contains(&self.editor.lines[line].id);
        if ends.contains_key(&line) && folded != left {
            self.fold(line);
        } else if left && let Some((header, _)) = ends.range(..line).rev().find(|(_, end)| **end >= line) {
            self.select(*header);
            self.show_selected();
        }
    }

    // -- graph input ----------------------------------------------------------
    fn resize(&mut self, width: f64, height: f64) {
        if width > 1.0 && height > 1.0 && self.size != (width, height) {
            self.size = (width, height);
            self.refresh_graph();
        }
    }

    fn set_option(&mut self, option: &str, index: usize) {
        match option {
            "mode" => self.mode = index,
            "rate" => self.grid = Grid::plot(RATES[index.min(5)]),
            "layout" => self.layout = index,
            "range" => self.range = index,
            _ => self.whole_file = index != 0,
        }
        self.refresh_graph();
    }

    fn node_at(&self, x: f64, y: f64) -> Option<usize> {
        if self.mode == 0 { self.plot.node_at(&self.nodes, x, y) } else { None }
    }

    fn graph_press(&mut self, x: f64, y: f64) {
        let Some(row) = self.node_at(x, y) else { return };
        self.select(row);
        self.reveal_selected();
        self.refresh_chain();
        self.show_selected();
        if let Some(node) = self.nodes.iter().find(|n| n.row == row) {
            let at = (self.plot.x(node.freq), self.plot.y(node.value));
            self.drag = Some(Drag { row, from: (x, y), node: at, level: node.level, plot: self.plot });
        }
    }

    fn graph_move(&mut self, x: f64, y: f64, fine: bool) {
        self.hover = Some((x, y));
        let Some(Drag { row, from, node, level, plot }) = self.drag else { return self.refresh_hover() };
        if self.editor.selected != Some(row) || (x, y) == from {
            return;
        }
        let scale = if fine { 0.2 } else { 1.0 };
        let freq = plot.freq(node.0 + (x - from.0) * scale).clamp(10.0, 24000.0);
        let value = plot.value(node.1 + (y - from.1) * scale).clamp(plot.low, plot.high) - level;
        self.live_edit(|line| {
            if let Kind::Filter(f) = &mut line.kind {
                f.fc = fields::round_frequency(freq);
                if f.spec().gain {
                    f.gain = (value * 10.0).round() / 10.0;
                }
            }
        });
    }

    fn graph_release(&mut self) {
        if self.drag.take().is_some() {
            self.finish_gesture();
        }
    }

    fn graph_leave(&mut self) {
        if self.drag.is_none() {
            self.hover = None;
            self.refresh_hover();
        }
    }

    fn graph_add(&mut self, x: f64, y: f64) {
        if self.mode != 0 || self.node_at(x, y).is_some() {
            return;
        }
        let fc = fields::round_frequency(self.plot.freq(x));
        let gain = ((self.plot.value(y) - self.selected_level()) * 10.0).round() / 10.0;
        self.edit(|e| {
            e.insert(vec![Line::new(Kind::new("filter"))]);
            if let Some(filter) = e.selected.and_then(|row| e.filter_mut(row)) {
                (filter.fc, filter.gain) = (fc, gain);
            }
        });
        self.show_selected();
    }

    /// The level of the selected line, where a new one after it will be too.
    fn selected_level(&self) -> f64 {
        self.editor.selected.and_then(|row| self.levels.get(row)).or(self.levels.last()).copied().unwrap_or(0.0)
    }

    /// The wheel narrows or widens the filter under the pointer.
    fn graph_scroll(&mut self, x: f64, y: f64, delta: f64) -> bool {
        let Some(row) = self.node_at(x, y) else { return false };
        if self.editor.selected != Some(row) {
            self.select(row);
        }
        // Slint reports 60 px for one notch of a wheel, less for a touchpad.
        let factor = 1.12f64.powf(delta / 60.0);
        self.step_line(|line| {
            if let Kind::Filter(f) = &mut line.kind
                && f.spec().q
            {
                let round = |value: f64| (value * 100.0).round() / 100.0;
                match &mut f.bw_oct {
                    Some(bw) => *bw = round((*bw / factor).clamp(0.01, 20.0)),
                    None => f.q = round((f.q * factor).clamp(0.05, 30.0)),
                }
            }
        });
        true
    }

    fn graph_menu(&mut self, x: f64, y: f64) -> bool {
        let row = self.node_at(x, y);
        if let Some(row) = row {
            self.select(row);
        }
        row.is_some()
    }

    // -- drawing --------------------------------------------------------------
    fn refresh_all(&mut self) {
        self.refresh_graph();
        self.refresh_chain();
        self.refresh_inspector();
        self.refresh_window();
    }

    fn refresh_window(&self) {
        let ui = self.ui();
        let name = self.editor.path.as_deref().and_then(Path::file_name).map(|n| n.to_string_lossy());
        let name = name.as_deref().unwrap_or("Untitled");
        let copy = if self.is_copy { " (private copy)" } else { "" };
        let star = if self.editor.dirty { "*" } else { "" };
        ui.set_document(format!("{star}{name}{copy}").into());
        ui.set_can_undo(self.editor.can_undo() || self.gesture);
        ui.set_can_redo(self.editor.can_redo());
        ui.set_instant(self.instant);
        ui.set_bypassed(self.editor.bypassed());
        let active = self.editor.lines.iter().filter(|l| l.enabled && matches!(l.kind, Kind::Filter(_))).count();
        ui.set_counts(format!("{} lines  ·  {active} active filters", self.editor.lines.len()).into());
    }

    fn refresh_chain(&mut self) {
        let lines = &self.editor.lines;
        let shape = structure(lines);
        let searching = !self.search.is_empty();
        self.visible.clear();
        let mut row = 0;
        while row < lines.len() {
            if !searching || chain::matches(&lines[row], &self.search) {
                self.visible.push(row);
            }
            let folded = !searching && self.folded.contains(&lines[row].id);
            row = shape.ends.get(&row).filter(|_| folded).copied().unwrap_or(row) + 1;
        }
        let rows = self.visible.iter().map(|&row| {
            let line = &lines[row];
            let columns = filter_columns(line);
            let is_filter = columns.is_some();
            let [text, freq, gain, q] =
                columns.unwrap_or_else(|| [chain::describe(line), String::new(), String::new(), String::new()]);
            ChainRow {
                line: row as i32,
                badge: badge(line).into(),
                is_filter,
                text: text.into(),
                freq: freq.into(),
                gain: gain.into(),
                q: q.into(),
                depth: if searching { 0 } else { shape.depths[row] as i32 },
                enabled: line.enabled && !matches!(line.kind, Kind::Comment(_)),
                can_toggle: !matches!(line.kind, Kind::Blank | Kind::Comment(_)),
                foldable: !searching && shape.ends.contains_key(&row),
                folded: self.folded.contains(&line.id),
            }
        });
        sync(&self.models.rows, rows.collect());
        let ui = self.ui();
        let data = ui.global::<ChainData>();
        data.set_lines(lines.len() as i32);
        data.set_selected(self.editor.selected.map_or(-1, |row| row as i32));
        data.set_selected_row(self.selected_row().map_or(-1, |row| row as i32));
    }

    fn refresh_inspector(&mut self) {
        let ui = self.ui();
        let data = ui.global::<InspectorData>();
        let line = self.editor.selected.and_then(|row| self.editor.lines.get(row));
        data.set_active(line.is_some());
        let Some(line) = line else { return self.models.fields.set_vec(vec![]) };
        let title = match &line.kind {
            Kind::Filter(f) => format!("Filter {}", f.index),
            kind => kind.display_name().into(),
        };
        data.set_title(title.into());
        data.set_summary(line.to_text().into());
        data.set_enabled(line.enabled);
        data.set_can_toggle(!matches!(line.kind, Kind::Blank | Kind::Comment(_)));
        data.set_line_type(LINE_TYPES.iter().position(|(key, _)| *key == line.kind.key()).map_or(-1, |i| i as i32));

        let new: Vec<InspectorField> = fields::fields(line).into_iter().map(|f| self.inspector_field(f)).collect();
        let ids = |fields: &[InspectorField]| fields.iter().map(|f| f.id.clone()).collect::<Vec<_>>();
        let old: Vec<InspectorField> = self.models.fields.iter().collect();
        if ids(&old) != ids(&new) {
            // The field with the keyboard is about to go away with its row.
            if old.iter().any(|f| f.id == ui.global::<Focus>().get_field()) {
                ui.global::<Focus>().set_field("".into());
            }
            self.models.fields.set_vec(new);
        } else {
            sync(&self.models.fields, new);
        }
    }

    fn inspector_field(&self, field: fields::Field) -> InspectorField {
        let mut out = InspectorField {
            id: field.id.into(),
            label: field.label.into(),
            text: field.text.into(),
            hint: field.hint.into(),
            kind: InputKind::Text,
            index: -1,
            ..Default::default()
        };
        match field.input {
            Input::Text => {}
            Input::Path => out.kind = InputKind::Path,
            Input::Number { unit, slider } => {
                out.kind = InputKind::Number;
                out.unit = unit.into();
                if let Some((position, origin)) = slider {
                    (out.slider, out.position, out.origin) = (true, position as f32, origin as f32);
                }
            }
            Input::Choice { index } => {
                out.kind = InputKind::Choice;
                out.index = index.map_or(-1, |i| i as i32);
                out.options = match field.id {
                    "type" => self.models.filter_types.clone(),
                    "stage" => self.models.stages.clone(),
                    _ => self.models.delay_units.clone(),
                };
            }
        }
        out
    }

    fn refresh_graph(&mut self) {
        let channels = layout_channels(self.layout);
        let lines = &self.editor.lines;
        let run = dsp::analyse(lines, &self.grid, channels, &self.editor.base, false);
        let peak = dsp::peak_db(&run.responses);
        let flat = run.responses.iter().all(|r| {
            let (low, high) = dsp::magnitude_db(r).iter().fold((f64::MAX, f64::MIN), |(l, h), v| (l.min(*v), h.max(*v)));
            high - low < 0.05
        });
        let shown = match self.editor.selected {
            Some(row) if !self.whole_file => {
                dsp::analyse(&lines[..=row], &self.grid, channels, &self.editor.base, false).responses
            }
            _ => run.responses,
        };
        let freqs = &self.grid.freqs;
        let mode = self.mode;
        let to_mode = |response: &Vec<Complex>| match mode {
            0 => dsp::magnitude_db(response),
            1 => dsp::phase_degrees(response),
            _ => dsp::group_delay_ms(response, freqs),
        };
        // Channels that look the same are drawn once, under both names.
        let mut curves: Vec<(String, Vec<f64>)> = Vec::new();
        for (name, values) in channels.iter().zip(shown.iter().map(to_mode)) {
            let same = |other: &Vec<f64>| other.iter().zip(&values).all(|(a, b)| (a - b).abs() < 0.01);
            match curves.iter_mut().find(|(_, other)| same(other)) {
                Some((names, _)) => *names += &format!(" {name}"),
                None => curves.push((name.to_string(), values)),
            }
        }

        self.levels = graph::levels(lines);
        self.nodes = if mode == 0 { graph::nodes(lines, &self.levels) } else { vec![] };
        let overlays: Vec<&Overlay> = self.overlays.iter().filter(|o| o.mode == mode).collect();
        let (low, high, step) = match (&self.drag, RANGES[self.range.min(4)]) {
            (Some(drag), _) => (drag.plot.low, drag.plot.high, drag.plot.step),
            (None, limit) if limit > 0.0 && mode == 0 => graph::fixed_range(limit),
            _ => {
                let all = curves.iter().map(|c| &c.1).chain(overlays.iter().map(|o| &o.values));
                graph::auto_range(all.flatten().copied().chain(self.nodes.iter().map(|n| n.value)))
            }
        };
        let old_plot = self.plot;
        self.plot = Plot { width: self.size.0, height: self.size.1, low, high, step };
        let plot = &self.plot;

        let selected = self.editor.selected.and_then(|row| lines.get(row));
        let level = self.selected_level();
        let contribution = selected
            .filter(|line| mode == 0 && !matches!(line.kind, Kind::Preamp(_) | Kind::Delay(..)))
            .and_then(|line| dsp::line_response(line, &self.grid))
            .map(|h| dsp::magnitude_db(&h).iter().map(|v| v + level).collect::<Vec<f64>>());

        let bypassed = self.editor.bypassed();
        let mut drawn: Vec<Curve> = overlays
            .iter()
            .enumerate()
            .map(|(i, overlay)| Curve {
                name: "".into(),
                path: plot.curve(freqs, &overlay.values).into(),
                tint: tint(OVERLAY_COLOURS[i % OVERLAY_COLOURS.len()], 0.8),
                dashed: true,
                thickness: 1.5,
            })
            .collect();
        drawn.extend(curves.iter().enumerate().map(|(i, (name, values))| Curve {
            name: if curves.len() > 1 { name.into() } else { "".into() },
            path: plot.curve(freqs, values).into(),
            tint: tint(CURVE_COLOURS[i % CURVE_COLOURS.len()], if bypassed { 0.35 } else { 1.0 }),
            dashed: bypassed,
            thickness: 2.0,
        }));

        let ui = self.ui();
        let data = ui.global::<GraphData>();
        if old_plot != *plot {
            let (minor, major) = plot.grid();
            data.set_grid_minor(minor.into());
            data.set_grid_major(major.into());
            data.set_zero(px(plot.y(0.0)));
            let columns = graph::FREQUENCY_LABELS.iter();
            sync(
                &self.models.columns,
                columns.map(|(f, label)| Tick { position: px(plot.x(*f)), label: (*label).into() }).collect(),
            );
            let levels = plot.levels().into_iter();
            sync(
                &self.models.levels,
                levels.map(|v| Tick { position: px(plot.y(v)), label: crate::config::fmt_num(v).into() }).collect(),
            );
        }
        let (area, line) = contribution
            .map(|values| (plot.area(freqs, &values, level), plot.curve(freqs, &values)))
            .unwrap_or_default();
        data.set_area(area.into());
        data.set_area_line(line.into());
        data.set_magnitude(mode == 0);
        data.set_title(format!("{} ({})", MODES[mode], UNITS[mode]).into());
        data.set_note(run.notes.iter().find_map(describe_note).unwrap_or_default().into());
        data.set_bypassed(bypassed);
        data.set_whole_file(self.whole_file);
        data.set_overlays(self.overlays.len() as i32);
        sync(&self.models.curves, drawn);
        self.curve = curves.into_iter().next().map(|c| c.1).unwrap_or_default();
        self.load_irs(&run.notes);
        self.refresh_hover();

        let (state, text) = if bypassed {
            (PeakState::Bypass, "Bypassed".into())
        } else {
            let state = match peak {
                p if p > 0.05 => PeakState::Clip,
                p if p > -0.25 && !flat => PeakState::Warn,
                _ => PeakState::Ok,
            };
            // Adding zero turns -0.0 into 0.0.
            (state, format!("Peak {:+.1} dB", (peak * 10.0).round() / 10.0 + 0.0))
        };
        ui.set_peak_state(state);
        ui.set_peak_text(text.into());
    }

    /// Nodes and the readout: everything that follows the pointer.
    fn refresh_hover(&mut self) {
        let hovered = self.hover.and_then(|(x, y)| self.node_at(x, y));
        let nodes = self.nodes.iter().map(|node| GraphNode {
            x: px(self.plot.x(node.freq)),
            y: px(self.plot.y(node.value)),
            label: node.label.to_string().into(),
            enabled: node.enabled,
            selected: Some(node.row) == self.editor.selected,
            hovered: Some(node.row) == hovered,
        });
        sync(&self.models.nodes, nodes.collect());
        let ui = self.ui();
        let data = ui.global::<GraphData>();
        data.set_over_node(hovered.is_some() || self.drag.is_some());
        let inside = |(x, _): &(f64, f64)| (0.0..=self.plot.width).contains(x);
        let Some((x, _)) = self.hover.filter(inside).filter(|_| !self.curve.is_empty()) else {
            return data.set_hover(false);
        };
        let at = x / self.plot.width * (self.curve.len() - 1) as f64;
        let (i, fraction) = (at as usize, at.fract());
        let next = self.curve[(i + 1).min(self.curve.len() - 1)];
        let value = self.curve[i] + (next - self.curve[i]) * fraction;
        data.set_hover(true);
        data.set_hover_x(px(x));
        data.set_hover_y(px(self.plot.y(value).clamp(-10.0, self.plot.height + 10.0)));
        let freq = graph::format_frequency(self.plot.freq(x));
        data.set_hover_text(format!("{freq}   {value:+.1} {}", UNITS[self.mode]).into());
    }

    /// Transform impulse responses off the UI thread, then draw again.
    fn load_irs(&mut self, notes: &[Note]) {
        for note in notes {
            let Note::PendingIr(path) = note else { continue };
            if self.unreadable.contains(path) || !self.loading.insert(path.clone()) {
                continue;
            }
            let (path, ui) = (path.clone(), self.ui.clone());
            std::thread::spawn(move || {
                let ok = ir::load(&path).is_ok();
                let _ = ui.upgrade_in_event_loop(move |ui| {
                    ui.invoke_ir_loaded(path.to_string_lossy().as_ref().into(), ok);
                });
            });
        }
    }

    fn ir_loaded(&mut self, path: &Path, ok: bool) {
        self.loading.remove(path);
        if !ok {
            self.unreadable.insert(path.into());
        }
        self.refresh_graph();
    }
}

fn describe_note(note: &Note) -> Option<String> {
    let name = |path: &Path| path.file_name().unwrap_or_default().to_string_lossy().into_owned();
    Some(match note {
        Note::PendingIr(path) => format!("Reading {}...", name(path)),
        Note::MissingFile(path) => format!("Not found: {path}"),
        Note::BadFile(path) => format!("Cannot read: {path}"),
        Note::IncludeLoop(path) => format!("Includes itself: {path}"),
        Note::UndeterminedIf(expression) => format!("Assumed true: If {expression}"),
    })
}
