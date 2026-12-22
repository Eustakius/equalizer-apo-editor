//! Drives the real window with real pointer and key events on a throwaway
//! file, and checks what ends up on disk. Needs a desktop session.

use apoeditor::app::{App, ChainData, GraphData, InspectorData, Options};
use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, Model, SharedString, Timer, TimerMode};
use std::cell::RefCell;
use std::fs;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::Duration;

const CHAIN: &str = "Preamp: -6 dB\r\nFilter 1: ON PK Fc 100 Hz Gain 3 dB Q 1\r\n\
    Filter 2: ON PK Fc 1000 Hz Gain 8 dB Q 1\r\nDevice: all\r\nChannel: L\r\nDelay: 1 ms\r\n";

struct Test {
    app: App,
    file: PathBuf,
    /// Distinct versions of the file seen while waiting.
    versions: RefCell<Vec<String>>,
}

impl Test {
    fn send(&self, event: WindowEvent) {
        self.app.ui.window().dispatch_event(event);
    }
    fn disk(&self) -> String {
        fs::read_to_string(&self.file).unwrap()
    }
    /// The window position of a filter's node.
    fn node(&self, label: &str) -> LogicalPosition {
        let ui = &self.app.ui;
        let node = ui.global::<GraphData>().get_nodes().iter().find(|n| n.label == label).unwrap();
        // Page, card and plot offsets, as laid out in app.slint.
        LogicalPosition::new(86.0 + 8.0 + 8.0 + 44.0 + node.x, 48.0 + 8.0 + 8.0 + 32.0 + 6.0 + 6.0 + node.y)
    }
    fn press(&self, at: LogicalPosition) {
        self.send(WindowEvent::PointerMoved { position: at });
        self.send(WindowEvent::PointerPressed { position: at, button: PointerEventButton::Left });
    }
    fn release(&self, at: LogicalPosition) {
        self.send(WindowEvent::PointerReleased { position: at, button: PointerEventButton::Left });
    }
    /// The middle of a row of the chain, as long as it is not scrolled.
    fn row(&self, row: usize) -> LogicalPosition {
        LogicalPosition::new(420.0, 402.0 + 30.0 * row as f32)
    }
    fn drag_row(&self, from: usize, to: usize, button: PointerEventButton) {
        let (from, to) = (self.row(from), self.row(to));
        self.send(WindowEvent::PointerMoved { position: from });
        self.send(WindowEvent::PointerPressed { position: from, button });
        for i in 1..=4 {
            let y = from.y + (to.y - from.y) * i as f32 / 4.0;
            self.send(WindowEvent::PointerMoved { position: LogicalPosition::new(from.x, y) });
        }
        self.send(WindowEvent::PointerReleased { position: to, button });
    }
    fn click(&self, x: f32, y: f32) {
        let at = LogicalPosition::new(x, y);
        self.press(at);
        self.release(at);
    }
    fn key(&self, text: impl Into<SharedString>) {
        let text = text.into();
        self.send(WindowEvent::KeyPressed { text: text.clone() });
        self.send(WindowEvent::KeyReleased { text });
    }
    fn control(&self, key: impl Into<SharedString>) {
        self.send(WindowEvent::KeyPressed { text: Key::Control.into() });
        self.key(key);
        self.send(WindowEvent::KeyReleased { text: Key::Control.into() });
    }
    fn command(&self, name: &str) {
        self.app.ui.invoke_command(name.into());
    }
    fn field(&self, id: &str) -> String {
        let fields = self.app.ui.global::<InspectorData>().get_fields();
        fields.iter().find(|f| f.id == id).map(|f| f.text.to_string()).unwrap_or_default()
    }
}

type Step = (&'static str, u64, fn(&Test));

/// (what it checks, milliseconds to wait before it, the step)
const STEPS: &[Step] = &[
    ("the first filter is selected", 500, |t| {
        assert_eq!(t.app.ui.global::<ChainData>().get_selected(), 1);
        assert_eq!(t.field("fc"), "100");
        assert_eq!(t.disk(), CHAIN, "opening a file must not change it");
    }),
    ("pressing a node selects its line", 100, |t| {
        let at = t.node("2");
        t.press(at);
        assert_eq!(t.app.ui.global::<ChainData>().get_selected(), 2);
    }),
    ("dragging moves the filter", 50, |t| {
        t.versions.borrow_mut().clear();
        let from = t.node("2");
        for i in 1..=5 {
            t.send(WindowEvent::PointerMoved { position: LogicalPosition::new(from.x + i as f32 * 12.0, from.y + i as f32 * 4.0) });
        }
        assert_ne!(t.field("fc"), "1000");
        assert_ne!(t.field("gain"), "8.0");
    }),
    ("more dragging", 160, |t| {
        let from = t.node("2");
        t.send(WindowEvent::PointerMoved { position: LogicalPosition::new(from.x + 30.0, from.y + 10.0) });
    }),
    ("more dragging", 160, |t| {
        let from = t.node("2");
        t.send(WindowEvent::PointerMoved { position: LogicalPosition::new(from.x + 30.0, from.y + 10.0) });
    }),
    ("the file follows during the drag", 160, |t| {
        let seen = t.versions.borrow().len();
        assert!(seen >= 3, "only {seen} versions were written during the drag");
        let at = t.node("2");
        t.release(at);
        assert!(t.app.ui.get_can_undo());
    }),
    ("one undo takes the whole drag back", 100, |t| {
        t.command("undo");
        assert_eq!(t.field("fc"), "1000");
        assert!(!t.app.ui.get_can_undo());
    }),
    ("undo reaches the file", 500, |t| assert_eq!(t.disk(), CHAIN)),
    ("dragging a row moves its line", 50, |t| {
        t.drag_row(2, 0, PointerEventButton::Left);
        assert!(t.app.text().starts_with("Filter 2"), "{}", t.app.text());
        t.command("undo");
        assert_eq!(t.app.text(), CHAIN.replace("\r\n", "\n"));
    }),
    ("only the left button drags", 50, |t| {
        t.drag_row(2, 0, PointerEventButton::Middle);
        assert_eq!(t.app.text(), CHAIN.replace("\r\n", "\n"));
    }),
    ("double-click adds a filter", 50, |t| {
        let at = t.node("1");
        t.click(at.x + 300.0, at.y - 40.0);
        t.click(at.x + 300.0, at.y - 40.0);
        assert_eq!(t.app.text().matches("Filter").count(), 3, "{}", t.app.text());
        t.command("undo");
        assert_eq!(t.app.text().matches("Filter").count(), 2);
    }),
    ("the wheel changes Q as one step", 100, |t| {
        let position = t.node("1");
        for _ in 0..3 {
            t.send(WindowEvent::PointerScrolled { position, delta_x: 0.0, delta_y: 60.0 });
        }
        assert_eq!(t.field("q"), "1.40");
    }),
    ("the wheel's step ends by itself", 600, |t| {
        assert!(t.disk().contains("Q 1.4"), "{}", t.disk());
        t.command("undo");
        assert_eq!(t.field("q"), "1.00");
    }),
    ("keys move, switch and fold in the chain", 100, |t| {
        // The first row of the list.
        t.click(400.0, t.app.ui.window().size().to_logical(t.app.ui.window().scale_factor()).height * 0.5 + 95.0);
        let chain = t.app.ui.global::<ChainData>();
        let before = chain.get_selected();
        t.key(Key::DownArrow);
        assert_eq!(chain.get_selected(), before + 1);
        t.key(Key::Home);
        assert_eq!(chain.get_selected(), 0);
        t.key(" ");
        assert!(t.app.text().starts_with("# Preamp"));
        t.key(" ");
        for _ in 0..3 {
            t.key(Key::DownArrow);
        }
        let rows = chain.get_rows().row_count();
        t.key(Key::LeftArrow);
        assert_eq!(chain.get_rows().row_count(), rows - 2, "Device folds its two lines");
        t.key(Key::RightArrow);
        assert_eq!(chain.get_rows().row_count(), rows);
    }),
    ("typing in a field changes only the line it is for", 100, |t| {
        t.app.ui.global::<ChainData>().invoke_select(1);
        t.app.ui.global::<InspectorData>().invoke_typed("gain".into(), "-4,2".into());
        // Another line is picked before the field reports it is done.
        t.app.ui.global::<ChainData>().invoke_select(2);
        t.app.ui.global::<InspectorData>().invoke_edited();
        assert!(t.app.text().contains("Filter 1: ON PK Fc 100 Hz Gain -4.2 dB"), "{}", t.app.text());
        assert!(t.app.text().contains("Filter 2: ON PK Fc 1000 Hz Gain 8 dB"), "{}", t.app.text());
    }),
    ("bypass switches processing off in the file", 500, |t| {
        t.command("bypass");
        assert!(t.disk().contains("Filter 2: OFF") && t.disk().contains("# Preamp"), "{}", t.disk());
        assert_eq!(t.app.ui.get_peak_text(), "Bypassed");
        t.command("bypass");
        assert!(t.disk().contains("Filter 2: ON"));
    }),
    ("auto preamp ends the clipping", 100, |t| {
        t.command("auto-preamp");
        assert!(t.app.ui.get_peak_text().contains("-0.3"), "{}", t.app.ui.get_peak_text());
    }),
    ("Ctrl+Z undoes from the chain", 100, |t| {
        t.click(400.0, 480.0);
        let before = t.app.text();
        t.control("z");
        assert_ne!(t.app.text(), before);
    }),
    ("an outside change is picked up", 500, |t| fs::write(&t.file, "Preamp: -1 dB\r\n").unwrap()),
    ("the outside change is shown", 1300, |t| {
        assert_eq!(t.app.text(), "Preamp: -1 dB\n");
        assert_eq!(t.disk(), "Preamp: -1 dB\r\n");
    }),
];

/// Each step starts its own wait, so a slow start delays them all equally.
fn run_from(test: Rc<Test>, index: usize) {
    let Some((name, wait, step)) = STEPS.get(index) else { return test.app.ui.hide().unwrap() };
    Timer::single_shot(Duration::from_millis(*wait), move || {
        eprintln!("- {name}");
        step(&test);
        run_from(test, index + 1);
    });
}

fn main() {
    // A panic inside a window callback would otherwise leave the window open.
    let report = std::panic::take_hook();
    std::panic::set_hook(Box::new(move |info| {
        report(info);
        std::process::exit(1);
    }));
    let folder = std::env::temp_dir().join(format!("apoeditor-window-{}", std::process::id()));
    fs::create_dir_all(&folder).unwrap();
    let file = folder.join("config.txt");
    fs::write(&file, CHAIN).unwrap();
    let app = App::start(Options { path: Some(file.clone()), live: None, data: folder.join("data") }).unwrap();
    let test = Rc::new(Test { app, file, versions: Default::default() });

    let watch = Timer::default();
    let watched = test.clone();
    watch.start(TimerMode::Repeated, Duration::from_millis(15), move || {
        let text = watched.disk();
        let mut versions = watched.versions.borrow_mut();
        if versions.last() != Some(&text) {
            versions.push(text);
        }
    });

    run_from(test.clone(), 0);
    test.app.run().unwrap();
    fs::remove_dir_all(&folder).unwrap();
    eprintln!("window test: {} steps passed", STEPS.len());
}
