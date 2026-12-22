//! Lets a script operate the real window: `drive <config>`, then one command
//! per line on standard input, each answered with a line once it has run.
//!
//! `size W H`, `move X Y`, `press`, `release`, `node N` (answers with the
//! position of filter N's node), `command NAME` and `quit`. In logical pixels.

use apoeditor::app::{App, AppWindow, GraphData, Options};
use slint::platform::{PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, LogicalSize, Model};
use std::cell::Cell;
use std::path::PathBuf;

thread_local!(static POINTER: Cell<LogicalPosition> = Cell::default());

fn run(ui: &AppWindow, line: &str) -> String {
    let words: Vec<&str> = line.split_whitespace().collect();
    let number = |i: usize| words[i].parse::<f32>().expect("a number");
    let (position, button) = (POINTER.get(), PointerEventButton::Left);
    match words[0] {
        "size" => ui.window().set_size(LogicalSize::new(number(1), number(2))),
        "move" => {
            let position = LogicalPosition::new(number(1), number(2));
            POINTER.set(position);
            ui.window().dispatch_event(WindowEvent::PointerMoved { position });
        }
        "press" => ui.window().dispatch_event(WindowEvent::PointerPressed { position, button }),
        "release" => ui.window().dispatch_event(WindowEvent::PointerReleased { position, button }),
        "command" => ui.invoke_command(words[1].into()),
        "node" => {
            let node = ui.global::<GraphData>().get_nodes().iter().find(|n| n.label == words[1]).expect("a filter");
            // Page, card and plot offsets, as laid out in app.slint.
            return format!("{} {}", 146.0 + node.x, 108.0 + node.y);
        }
        "quit" => ui.hide().unwrap(),
        other => panic!("unknown command {other}"),
    }
    "ok".into()
}

fn main() {
    let path = PathBuf::from(std::env::args_os().nth(1).expect("config"));
    let data = path.with_file_name("drive-data");
    let app = App::start(Options { path: Some(path), live: None, data }).unwrap();
    let ui = app.ui.as_weak();
    std::thread::spawn(move || {
        for line in std::io::stdin().lines() {
            let line = line.unwrap();
            ui.upgrade_in_event_loop(move |ui| println!("{}", run(&ui, &line))).unwrap();
        }
    });
    app.run().unwrap();
}
