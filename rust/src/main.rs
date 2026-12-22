//! `ApoEditorRust.exe [config.txt]` edits that file, or without one the
//! configuration Equalizer APO is using. `--copy` opens a private copy of it
//! instead, to try things out without changing the sound.

#![windows_subsystem = "windows"]

use apoeditor::{app, paths};
use std::path::PathBuf;

fn main() -> Result<(), slint::PlatformError> {
    let argument = std::env::args_os().nth(1);
    let live = paths::live_config();
    let path = match argument {
        Some(flag) if flag == "--copy" => None,
        Some(file) => Some(PathBuf::from(file)),
        None => live.clone(),
    };
    app::App::start(app::Options { path, live, data: paths::data_dir() })?.run()
}
