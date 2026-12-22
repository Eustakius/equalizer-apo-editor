//! Geometry of the response graph: axes, curves as SVG path commands, and
//! what is under the pointer. Coordinates are pixels inside the plot area.

use crate::config::{Kind, Line};
use crate::dsp::CHANNEL_NAMES;
use std::fmt::Write;

const LOW_HZ: f64 = 20.0;
const HIGH_HZ: f64 = 20000.0;
const NODE_HIT: f64 = 10.0;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Plot {
    pub width: f64,
    pub height: f64,
    pub low: f64,
    pub high: f64,
    pub step: f64,
}

impl Plot {
    pub fn x(&self, freq: f64) -> f64 {
        (freq.max(1e-3) / LOW_HZ).ln() / (HIGH_HZ / LOW_HZ).ln() * self.width
    }
    pub fn freq(&self, x: f64) -> f64 {
        LOW_HZ * (HIGH_HZ / LOW_HZ).powf(x / self.width.max(1.0))
    }
    pub fn y(&self, value: f64) -> f64 {
        (self.high - value) / (self.high - self.low) * self.height
    }
    pub fn value(&self, y: f64) -> f64 {
        self.high - y / self.height.max(1.0) * (self.high - self.low)
    }

    /// A curve as path commands. Points closer than a pixel are merged,
    /// keeping each pixel's extremes so narrow notches stay visible.
    pub fn curve(&self, freqs: &[f64], values: &[f64]) -> String {
        let mut out = String::with_capacity(freqs.len() * 12);
        // Far outside the plot the exact position does not matter.
        let place = |value: f64| self.y(value).clamp(-4.0 * self.height, 5.0 * self.height);
        let mut push = |x: f64, y: f64| {
            let command = if out.is_empty() { 'M' } else { 'L' };
            write!(out, "{command}{x:.1} {y:.2}").unwrap();
        };
        let mut i = 0;
        while i < freqs.len() {
            let x = self.x(freqs[i]);
            let mut end = i + 1;
            while end < freqs.len() && self.x(freqs[end]) < x + 1.0 {
                end += 1;
            }
            let first = place(values[i]);
            push(x, first);
            if end - i > 1 {
                let (low, high) = values[i..end]
                    .iter()
                    .fold((f64::MAX, f64::MIN), |(low, high), v| (low.min(place(*v)), high.max(place(*v))));
                for y in [low, high] {
                    if (y - first).abs() > 1.0 {
                        push(x, y);
                    }
                }
            }
            i = end;
        }
        if let Some(last) = values.last() {
            push(self.x(freqs[freqs.len() - 1]), place(*last));
        }
        out
    }

    /// The area between a curve and a level.
    pub fn area(&self, freqs: &[f64], values: &[f64], level: f64) -> String {
        let y = self.y(level);
        format!("{}L{:.1} {y:.2}L{:.1} {y:.2}Z", self.curve(freqs, values), self.width, self.x(freqs[0]))
    }

    /// (minor, major) grid lines.
    pub fn grid(&self) -> (String, String) {
        let (mut minor, mut major) = (String::new(), String::new());
        for decade in [10.0, 100.0, 1000.0, 10000.0] {
            for i in 1..10 {
                let freq = decade * f64::from(i);
                if freq > LOW_HZ && freq < HIGH_HZ {
                    let out = if is_labelled(freq) { &mut major } else { &mut minor };
                    let x = self.x(freq).round() + 0.5;
                    write!(out, "M{x} 0V{}", self.height).unwrap();
                }
            }
        }
        for value in self.levels() {
            if value != 0.0 {
                write!(major, "M0 {0}H{1}", self.y(value).round() + 0.5, self.width).unwrap();
            }
        }
        (minor, major)
    }

    /// The values that get a horizontal line and a label.
    pub fn levels(&self) -> Vec<f64> {
        let first = (self.low / self.step - 1e-9).ceil() as i64;
        let last = (self.high / self.step + 1e-9).floor() as i64;
        (first..=last).map(|i| i as f64 * self.step).collect()
    }

    pub fn node_at(&self, nodes: &[Node], x: f64, y: f64) -> Option<usize> {
        nodes
            .iter()
            .map(|n| (n.row, (self.x(n.freq) - x).hypot(self.y(n.value) - y)))
            .filter(|(_, distance)| *distance <= NODE_HIT)
            .min_by(|a, b| a.1.total_cmp(&b.1))
            .map(|(row, _)| row)
    }
}

fn is_labelled(freq: f64) -> bool {
    FREQUENCY_LABELS.iter().any(|(f, _)| *f == freq)
}

pub const FREQUENCY_LABELS: [(f64, &str); 10] = [
    (20.0, "20"),
    (50.0, "50"),
    (100.0, "100"),
    (200.0, "200"),
    (500.0, "500"),
    (1000.0, "1k"),
    (2000.0, "2k"),
    (5000.0, "5k"),
    (10000.0, "10k"),
    (20000.0, "20k"),
];

/// Tick spacing that reads naturally on an axis.
fn nice_step(span: f64) -> f64 {
    let step = 10f64.powf((span.max(1e-6) / 4.0).log10().floor());
    let multiplier = [1.0, 2.0, 2.5, 5.0, 10.0].into_iter().find(|m| span / (step * m) <= 6.0);
    step * multiplier.unwrap_or(10.0)
}

/// (low, high, step) that shows every value, at least +-3 around zero.
pub fn auto_range(values: impl Iterator<Item = f64>) -> (f64, f64, f64) {
    // A null reaches -240 dB; following it would flatten everything else.
    let (low, high) = values
        .filter(|v| v.is_finite() && *v > -120.0)
        .fold((-3.0, 3.0), |(low, high): (f64, f64), v| (low.min(v), high.max(v)));
    let step = nice_step(high - low);
    ((low / step).floor() * step, (high / step).ceil() * step, step)
}

pub fn fixed_range(limit: f64) -> (f64, f64, f64) {
    (-limit, limit, nice_step(2.0 * limit))
}

/// A filter's handle on the graph.
#[derive(Clone, Debug, PartialEq)]
pub struct Node {
    pub row: usize,
    pub freq: f64,
    pub value: f64,
    /// What the value is measured from.
    pub level: f64,
    pub enabled: bool,
    pub label: u32,
}

/// The level each line works at: the Preamps on its path added up. Lines for
/// virtual channels, such as an echo made with `Copy`, have a level of their
/// own below the main one.
pub fn levels(lines: &[Line]) -> Vec<f64> {
    let is_real = |names: &str| {
        let mut names = names.split([',', ' ']).filter(|n| !n.is_empty()).peekable();
        names.peek().is_none()
            || names.any(|n| {
                n.eq_ignore_ascii_case("all")
                    || n.parse::<u32>().is_ok()
                    || CHANNEL_NAMES.iter().any(|real| real.eq_ignore_ascii_case(n))
            })
    };
    // Path 0 is the main one.
    let (mut sums, mut path) = (vec![0.0], 0);
    let paths: Vec<usize> = lines
        .iter()
        .map(|line| {
            match &line.kind {
                Kind::Channel(names) if line.enabled && is_real(names) => path = 0,
                Kind::Channel(_) if line.enabled => {
                    path = sums.len();
                    sums.push(0.0);
                }
                Kind::Preamp(gain) if line.enabled => sums[path] += gain,
                _ => {}
            }
            path
        })
        .collect();
    paths.into_iter().map(|path| if path == 0 { sums[0] } else { sums[0] + sums[path] }).collect()
}

pub fn nodes(lines: &[Line], levels: &[f64]) -> Vec<Node> {
    lines
        .iter()
        .zip(levels)
        .enumerate()
        .filter_map(|(row, (line, level))| {
            let Kind::Filter(f) = &line.kind else { return None };
            let spec = f.spec();
            spec.fc.then(|| Node {
                row,
                freq: f.fc,
                value: level + if spec.gain { f.gain } else { 0.0 },
                level: *level,
                enabled: line.enabled,
                label: f.index,
            })
        })
        .collect()
}

pub fn format_frequency(freq: f64) -> String {
    if freq >= 1000.0 { format!("{:.2} kHz", freq / 1000.0) } else { format!("{freq:.0} Hz") }
}

#[cfg(test)]
mod tests {
    use super::*;

    const PLOT: Plot = Plot { width: 1000.0, height: 300.0, low: -15.0, high: 5.0, step: 5.0 };

    #[test]
    fn positions_convert_both_ways() {
        for freq in [20.0, 440.0, 20000.0] {
            assert!((PLOT.freq(PLOT.x(freq)) - freq).abs() < 1e-6);
        }
        assert!((PLOT.value(PLOT.y(-6.5)) + 6.5).abs() < 1e-9);
        assert_eq!((PLOT.x(20.0), PLOT.x(20000.0), PLOT.y(5.0)), (0.0, 1000.0, 0.0));
    }

    #[test]
    fn auto_range_covers_the_curve_and_ignores_silence() {
        assert_eq!(auto_range([-14.6, 1.7].into_iter()), (-15.0, 5.0, 5.0));
        assert_eq!(auto_range([0.0].into_iter()), (-3.0, 3.0, 1.0));
        let (low, _, _) = auto_range([-240.0, f64::NAN, 0.0].into_iter());
        assert_eq!(low, -3.0);
        assert_eq!(PLOT.levels(), [-15.0, -10.0, -5.0, 0.0, 5.0]);
    }

    #[test]
    fn merging_points_keeps_a_narrow_notch() {
        let freqs: Vec<f64> = (0..1024).map(|i| 20.0 * 1000f64.powf(f64::from(i) / 1023.0)).collect();
        let mut values = vec![0.0; 1024];
        values[501] = -12.0;
        let narrow = Plot { width: 200.0, ..PLOT };
        let path = narrow.curve(&freqs, &values);
        assert!(path.contains(&format!("{:.2}", narrow.y(-12.0))), "{path}");
        assert!(path.len() < PLOT.curve(&freqs, &values).len());
    }

    #[test]
    fn an_echo_has_its_own_level() {
        let lines = crate::config::parse_config(
            "Preamp: -10 dB\nCopy: L2=R\nChannel: L2\nPreamp: -15 dB\nFilter 1: ON HP Fc 250 Hz\nChannel: L R\nPreamp: 1 dB\n",
        );
        assert_eq!(levels(&lines), [-9.0, -9.0, -24.0, -24.0, -24.0, -9.0, -9.0]);
    }

    #[test]
    fn the_nearest_node_wins() {
        let node = |row, freq| Node { row, freq, value: 0.0, level: 0.0, enabled: true, label: 1 };
        let nodes = [node(0, 1000.0), node(1, 1030.0)];
        let y = PLOT.y(0.0);
        assert_eq!(PLOT.node_at(&nodes, PLOT.x(1028.0), y), Some(1));
        assert_eq!(PLOT.node_at(&nodes, PLOT.x(1000.0) - 1.0, y), Some(0));
        assert_eq!(PLOT.node_at(&nodes, PLOT.x(5000.0), y), None);
    }
}
