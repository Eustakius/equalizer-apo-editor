//! Runs the real window on throwaway copies and saves pictures of it:
//! `shots <output folder> <config> [oled]`. Pictures are written as .ppm.

use apoeditor::app::{App, GraphData, Options};
use slint::platform::{PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, LogicalSize, Timer};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::Duration;

fn save(app: &App, path: PathBuf) {
    let picture = app.ui.window().take_snapshot().expect("snapshot");
    let mut data = format!("P6 {} {} 255\n", picture.width(), picture.height()).into_bytes();
    data.extend(picture.as_slice().iter().flat_map(|p| [p.r, p.g, p.b]));
    std::fs::write(path, data).unwrap();
}

fn main() {
    let mut args = std::env::args().skip(1);
    let out = PathBuf::from(args.next().expect("output folder"));
    let config = PathBuf::from(args.next().expect("config"));
    let oled = args.next().is_some();
    let data = out.join(if oled { "data-oled" } else { "data" });
    std::fs::create_dir_all(&data).unwrap();
    std::fs::write(data.join("theme.txt"), if oled { "oled" } else { "fluent" }).unwrap();
    let copy = data.join("shown.txt");
    std::fs::copy(&config, &copy).unwrap();
    let app = Rc::new(App::start(Options { path: Some(copy), live: None, data }).unwrap());
    app.ui.window().set_size(LogicalSize::new(1280.0, 740.0));

    let suffix = if oled { "-oled" } else { "" };
    let name = move |stem: &str| Path::new(&out).join(format!("{stem}{suffix}.ppm"));
    let at = |x, y| LogicalPosition::new(x, y);
    let steps: Vec<Box<dyn Fn(&App)>> = vec![
        Box::new(|_| {}),
        Box::new({ let name = name.clone(); move |app| save(app, name("editor")) }),
        // Hover over the middle of the graph, then open the Add menu.
        Box::new(move |app| app.ui.window().dispatch_event(WindowEvent::PointerMoved { position: at(700.0, 250.0) })),
        Box::new({ let name = name.clone(); move |app| save(app, name("hover")) }),
        Box::new(|app| app.ui.global::<GraphData>().invoke_option_changed("mode".into(), 1)),
        Box::new({ let name = name.clone(); move |app| save(app, name("phase")) }),
        Box::new(|app| app.ui.set_page(1)),
        Box::new({ let name = name.clone(); move |app| save(app, name("library")) }),
        Box::new(|app| app.ui.set_about_open(true)),
        Box::new({ let name = name.clone(); move |app| save(app, name("about")) }),
        Box::new(move |app| {
            let button = PointerEventButton::Left;
            app.ui.window().dispatch_event(WindowEvent::PointerReleased { position: at(0.0, 0.0), button });
            app.ui.hide().unwrap();
        }),
    ];
    for (i, step) in steps.into_iter().enumerate() {
        let app = app.clone();
        Timer::single_shot(Duration::from_millis(600 + 250 * i as u64), move || step(&app));
    }
    app.run().unwrap();
}
