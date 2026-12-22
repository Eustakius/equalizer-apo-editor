//! Times the analysis and a drag of 180 steps in the real window:
//! `bench <config copy> [milliseconds between steps]`. The file is written to,
//! so give it a copy.

use apoeditor::app::{App, GraphData, Options};
use apoeditor::{config, dsp};
use slint::platform::{PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, Model, PhysicalSize, RenderingState, Timer, TimerMode};
use std::cell::RefCell;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::{Duration, Instant};

const STEPS: usize = 180;

fn summary(name: &str, mut ms: Vec<f64>) {
    ms.sort_by(f64::total_cmp);
    let at = |share: f64| ms[((ms.len() - 1) as f64 * share) as usize];
    println!("{name}: median {:.2} ms, p95 {:.2} ms, worst {:.2} ms ({} samples)", at(0.5), at(0.95), at(1.0), ms.len());
}

/// Processor time this process has used, in milliseconds.
fn processor_ms() -> f64 {
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentProcess() -> isize;
        fn GetProcessTimes(process: isize, start: *mut u64, end: *mut u64, kernel: *mut u64, user: *mut u64) -> i32;
    }
    let (mut start, mut end, mut kernel, mut user) = (0, 0, 0, 0);
    // SAFETY: four valid pointers to 64-bit file times.
    unsafe { GetProcessTimes(GetCurrentProcess(), &mut start, &mut end, &mut kernel, &mut user) };
    (kernel + user) as f64 / 10_000.0
}

fn main() {
    let pace = std::env::args().nth(2).and_then(|n| n.parse().ok()).unwrap_or(16);
    let path = PathBuf::from(std::env::args().nth(1).expect("a copy of a config"));
    let mut lines = config::parse_config(&config::read_text(&path).unwrap());
    let filter = lines.iter().position(|l| matches!(l.kind, config::Kind::Filter(_))).unwrap();
    let grid = dsp::Grid::plot(48000.0);
    let base = path.parent().unwrap().to_path_buf();
    let times = (0..200)
        .map(|i| {
            if let config::Kind::Filter(f) = &mut lines[filter].kind {
                f.gain = f64::from(i) * 0.1;
            }
            let start = Instant::now();
            let run = dsp::analyse(&lines, &grid, &["L", "R"], &base, true);
            std::hint::black_box((dsp::peak_db(&run.responses), run.responses.iter().map(|r| dsp::magnitude_db(r)).collect::<Vec<_>>()));
            start.elapsed().as_secs_f64() * 1000.0
        })
        .collect::<Vec<_>>();
    println!("analysis, first run: {:.2} ms", times[0]);
    summary("analysis", times[1..].to_vec());

    let data = path.with_file_name("bench-data");
    let app = Rc::new(App::start(Options { path: Some(path.clone()), live: None, data }).unwrap());
    app.ui.window().set_size(PhysicalSize::new(1900, 1000));
    let (paints, begun, edits) = (Rc::new(RefCell::new(vec![])), RefCell::new(None), Rc::new(RefCell::new(vec![])));
    let painted = paints.clone();
    // The software renderer has no such notifications.
    let notified = app
        .ui
        .window()
        .set_rendering_notifier(move |state, _| match state {
            RenderingState::BeforeRendering => *begun.borrow_mut() = Some(Instant::now()),
            RenderingState::AfterRendering => {
                if let Some(start) = begun.borrow_mut().take() {
                    painted.borrow_mut().push(start.elapsed().as_secs_f64() * 1000.0);
                }
            }
            _ => {}
        })
        .is_ok();

    let ticker = Rc::new(Timer::default());
    let (shared, tick, moved, drawn) = (app.clone(), ticker.clone(), edits.clone(), paints.clone());
    let (mut step, mut at, mut writes, mut last) = (0, LogicalPosition::default(), 0, String::new());
    let (mut start, mut used) = (Instant::now(), 0.0);
    let button = PointerEventButton::Left;
    Timer::single_shot(Duration::from_millis(1000), move || {
        let again = tick.clone();
        tick.start(TimerMode::Repeated, Duration::from_millis(pace), move || {
            let window = shared.ui.window();
            if step == 0 {
                let node = shared.ui.global::<GraphData>().get_nodes().iter().find(|n| n.label == "1").unwrap();
                // Page, card and plot offsets, as laid out in app.slint.
                at = LogicalPosition::new(86.0 + 8.0 + 8.0 + 44.0 + node.x, 48.0 + 8.0 + 8.0 + 32.0 + 6.0 + 6.0 + node.y);
                window.dispatch_event(WindowEvent::PointerMoved { position: at });
                window.dispatch_event(WindowEvent::PointerPressed { position: at, button });
                drawn.borrow_mut().clear();
                last = std::fs::read_to_string(&path).unwrap();
                (start, used) = (Instant::now(), processor_ms());
            }
            step += 1;
            at.x += 3.0;
            at.y += (step as f32 / 9.0).sin() * 3.0;
            let now = Instant::now();
            window.dispatch_event(WindowEvent::PointerMoved { position: at });
            moved.borrow_mut().push(now.elapsed().as_secs_f64() * 1000.0);
            let text = std::fs::read_to_string(&path).unwrap();
            writes += usize::from(text != last);
            last = text;
            if step == STEPS {
                again.stop();
                let seconds = start.elapsed().as_secs_f64();
                println!(
                    "drag, {STEPS} steps every {pace} ms: took {seconds:.2} s, {writes} live writes, {:.1} ms of processor time a step",
                    (processor_ms() - used) / STEPS as f64
                );
                window.dispatch_event(WindowEvent::PointerReleased { position: at, button });
                shared.ui.hide().unwrap();
            }
        });
    });
    app.run().unwrap();
    summary("drag step, recompute", edits.take());
    if notified {
        summary("drag step, draw", paints.take());
    }
}
