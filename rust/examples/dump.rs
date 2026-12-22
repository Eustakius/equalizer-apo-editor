//! Writes what the core makes of each config, for tools/parity.py to compare
//! with the Python app: `dump <output folder> <config>...`

use apoeditor::{chain, config, dsp};
use std::fmt::Write;
use std::path::Path;

fn main() {
    let mut args = std::env::args().skip(1);
    let out = args.next().expect("output folder");
    for (i, path) in args.enumerate() {
        let path = Path::new(&path);
        let lines = config::parse_config(&config::read_text(path).unwrap());
        std::fs::write(format!("{out}/{i}.txt"), config::serialize(&lines)).unwrap();

        let shape = chain::structure(&lines);
        let mut rows = String::new();
        for (row, line) in lines.iter().enumerate() {
            let end = shape.ends.get(&row).copied().unwrap_or(row);
            writeln!(rows, "{}|{}|{}|{}", shape.depths[row], end, chain::badge(line), chain::describe(line)).unwrap();
        }
        std::fs::write(format!("{out}/{i}.rows"), rows).unwrap();

        let base = path.parent().unwrap();
        let mut values: Vec<f64> = Vec::new();
        for (fs, channels) in [(48000.0, &dsp::CHANNEL_NAMES[..2]), (96000.0, &dsp::CHANNEL_NAMES[..])] {
            let grid = dsp::Grid::plot(fs);
            let run = dsp::analyse(&lines, &grid, channels, base, true);
            values.push(dsp::peak_db(&run.responses));
            for response in &run.responses {
                values.extend(dsp::magnitude_db(response));
                values.extend(dsp::phase_degrees(response));
                values.extend(dsp::group_delay_ms(response, &grid.freqs));
            }
        }
        let (preamp, peak) = dsp::auto_preamp(&lines, 48000.0, &["L", "R"], base);
        values.extend([preamp, peak]);
        let bytes: Vec<u8> = values.iter().flat_map(|v| v.to_le_bytes()).collect();
        std::fs::write(format!("{out}/{i}.bin"), bytes).unwrap();
    }
}
