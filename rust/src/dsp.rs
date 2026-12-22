//! Frequency response of a whole configuration, per channel.
//!
//! A port of `apoeditor/dsp/`: filters follow the Audio EQ Cookbook, `Copy`
//! is a channel mix with the same test signal on every input, `Include` is
//! followed, and `If` arms are chosen from the sample rate and channel count.

use crate::condition::evaluate_condition;
use crate::config::{Filter, Kind, Line, parse_config, read_text, regex};
use crate::ir;
use std::cell::RefCell;
use std::collections::HashMap;
use std::f64::consts::{FRAC_1_SQRT_2, PI, TAU};
use std::ops::{Add, Mul, Sub};
use std::path::{Path, PathBuf};
use std::rc::Rc;
use std::time::SystemTime;

/// Channel identifiers Equalizer APO understands, in WAVEFORMATEXTENSIBLE order.
pub const CHANNEL_NAMES: [&str; 8] = ["L", "R", "C", "LFE", "RL", "RR", "SL", "SR"];
/// How deep Include may nest before it is treated as a loop.
const MAX_INCLUDE_DEPTH: usize = 16;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Complex {
    pub re: f64,
    pub im: f64,
}

impl Complex {
    pub const ZERO: Complex = Complex::new(0.0, 0.0);
    pub const ONE: Complex = Complex::new(1.0, 0.0);

    pub const fn new(re: f64, im: f64) -> Complex {
        Complex { re, im }
    }
    /// e^(i * angle)
    pub fn unit(angle: f64) -> Complex {
        let (im, re) = angle.sin_cos();
        Complex { re, im }
    }
    pub fn abs(self) -> f64 {
        self.re.hypot(self.im)
    }
    pub fn phase(self) -> f64 {
        self.im.atan2(self.re)
    }
    fn div(self, other: Complex) -> Complex {
        let norm = other.re * other.re + other.im * other.im;
        if norm == 0.0 {
            return Complex::ZERO;
        }
        Complex::new(
            (self.re * other.re + self.im * other.im) / norm,
            (self.im * other.re - self.re * other.im) / norm,
        )
    }
}

impl Add for Complex {
    type Output = Complex;
    fn add(self, o: Complex) -> Complex {
        Complex::new(self.re + o.re, self.im + o.im)
    }
}
impl Sub for Complex {
    type Output = Complex;
    fn sub(self, o: Complex) -> Complex {
        Complex::new(self.re - o.re, self.im - o.im)
    }
}
impl Mul for Complex {
    type Output = Complex;
    fn mul(self, o: Complex) -> Complex {
        Complex::new(self.re * o.re - self.im * o.im, self.re * o.im + self.im * o.re)
    }
}
impl Mul<f64> for Complex {
    type Output = Complex;
    fn mul(self, k: f64) -> Complex {
        Complex::new(self.re * k, self.im * k)
    }
}

// ---------------------------------------------------------------------------
// Filter coefficients
// ---------------------------------------------------------------------------
type Coefficients = (Vec<f64>, Vec<f64>);

fn normalise(b: &[f64], a: &[f64]) -> Coefficients {
    (b.iter().map(|x| x / a[0]).collect(), a.iter().map(|x| x / a[0]).collect())
}

pub fn bandwidth_to_q(octaves: f64) -> f64 {
    if octaves <= 0.0 { FRAC_1_SQRT_2 } else { 1.0 / (2.0 * (2f64.ln() / 2.0 * octaves).sinh()) }
}

/// Second-order shelf; Q = 1/sqrt(2) is the flat one plain LS/HS use.
fn shelf(cos: f64, alpha: f64, gain: f64, high: bool) -> Coefficients {
    let a = 10f64.powf(gain / 40.0);
    let slope = 2.0 * a.sqrt() * alpha;
    // The high shelf is the low shelf mirrored in frequency.
    let c = if high { -cos } else { cos };
    let sign = if high { -1.0 } else { 1.0 };
    normalise(
        &[
            a * ((a + 1.0) - (a - 1.0) * c + slope),
            sign * 2.0 * a * ((a - 1.0) - (a + 1.0) * c),
            a * ((a + 1.0) - (a - 1.0) * c - slope),
        ],
        &[
            (a + 1.0) + (a - 1.0) * c + slope,
            sign * -2.0 * ((a - 1.0) + (a + 1.0) * c),
            (a + 1.0) + (a - 1.0) * c - slope,
        ],
    )
}

/// 6 dB/oct shelf: bilinear transform of the first-order analog prototype.
fn shelf_first_order(fc: f64, fs: f64, gain: f64, high: bool) -> Coefficients {
    let a = 10f64.powf(gain / 40.0);
    let k = (PI * fc / fs).tan();
    if high {
        normalise(&[a * (a + k), a * (k - a)], &[1.0 + a * k, a * k - 1.0])
    } else {
        normalise(&[a * (1.0 + a * k), a * (a * k - 1.0)], &[a + k, k - a])
    }
}

fn coefficients(f: &Filter, fs: f64) -> Option<Coefficients> {
    if f.code == "None" {
        return None;
    }
    if f.code == "IIR" {
        let (b, a) = f.coeffs.split_at(f.coeffs.len() / 2);
        return if b.is_empty() || a[0] == 0.0 { None } else { Some(normalise(b, a)) };
    }
    let fc = f.fc.max(0.1).min(fs / 2.0 - 1.0);
    let own_q = f.bw_oct.map_or(f.q, bandwidth_to_q);
    let q = match f.code {
        "LP" | "HP" | "LS" | "HS" | "LS 12dB" | "HS 12dB" => FRAC_1_SQRT_2,
        _ => own_q,
    };
    let (sin, cos) = (TAU * fc / fs).sin_cos();
    let alpha = sin / (2.0 * q.max(1e-6));
    let a = [1.0 + alpha, -2.0 * cos, 1.0 - alpha];
    Some(match f.code {
        "PK" | "Modal" => {
            let g = 10f64.powf(f.gain / 40.0);
            normalise(
                &[1.0 + alpha * g, -2.0 * cos, 1.0 - alpha * g],
                &[1.0 + alpha / g, -2.0 * cos, 1.0 - alpha / g],
            )
        }
        "LP" | "LPQ" => normalise(&[(1.0 - cos) / 2.0, 1.0 - cos, (1.0 - cos) / 2.0], &a),
        "HP" | "HPQ" => normalise(&[(1.0 + cos) / 2.0, -(1.0 + cos), (1.0 + cos) / 2.0], &a),
        "BP" => normalise(&[alpha, 0.0, -alpha], &a),
        "NO" => normalise(&[1.0, -2.0 * cos, 1.0], &a),
        "AP" => normalise(&[1.0 - alpha, -2.0 * cos, 1.0 + alpha], &a),
        "LS" | "LS 12dB" | "LSC" => shelf(cos, alpha, f.gain, false),
        "HS" | "HS 12dB" | "HSC" => shelf(cos, alpha, f.gain, true),
        "LS 6dB" => shelf_first_order(fc, fs, f.gain, false),
        "HS 6dB" => shelf_first_order(fc, fs, f.gain, true),
        _ => return None,
    })
}

// ---------------------------------------------------------------------------
// The frequency grid and single lines
// ---------------------------------------------------------------------------
/// The frequencies a curve is evaluated at, with the terms every filter reuses.
pub struct Grid {
    pub fs: f64,
    pub freqs: Vec<f64>,
    /// e^(-i*w) at each frequency.
    z: Vec<Complex>,
}

impl Grid {
    /// Evenly spaced on a log axis, as the ear and the plot want.
    pub fn log(low: f64, high: f64, count: usize, fs: f64) -> Grid {
        let (start, stop) = (low.log10(), high.log10());
        let step = (stop - start) / (count - 1) as f64;
        let freqs: Vec<f64> = (0..count).map(|i| 10f64.powf(start + i as f64 * step)).collect();
        let z = freqs.iter().map(|f| Complex::unit(-TAU * f / fs)).collect();
        Grid { fs, freqs, z }
    }

    /// The grid the graph uses.
    pub fn plot(fs: f64) -> Grid {
        Grid::log(20.0, 20000.0, 1024, fs)
    }
}

fn horner(coefficients: &[f64], z: Complex) -> Complex {
    coefficients.iter().rev().fold(Complex::ZERO, |sum, c| sum * z + Complex::new(*c, 0.0))
}

fn interpolate_db(points: &[(f64, f64)], freqs: &[f64]) -> Vec<f64> {
    let mut sorted = points.to_vec();
    sorted.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let xs: Vec<f64> = sorted.iter().map(|p| p.0.max(1e-6).log10()).collect();
    let last = xs.len() - 1;
    freqs
        .iter()
        .map(|freq| {
            let x = freq.max(1e-6).log10();
            if x <= xs[0] {
                return sorted[0].1;
            }
            if x >= xs[last] {
                return sorted[last].1;
            }
            let i = (0..last - 1).find(|i| xs[i + 1] >= x).unwrap_or(last - 1);
            let span = xs[i + 1] - xs[i];
            let (y0, y1) = (sorted[i].1, sorted[i + 1].1);
            if span == 0.0 { y0 } else { y0 + (y1 - y0) * (x - xs[i]) / span }
        })
        .collect()
}

/// Response of a line that acts the same on every selected channel (Preamp,
/// Filter, GraphicEQ, Delay), or None. Ignores the enabled flag except for
/// filters, like the original.
pub fn line_response(line: &Line, grid: &Grid) -> Option<Vec<Complex>> {
    let real = |db: f64| Complex::new(10f64.powf(db / 20.0), 0.0);
    match &line.kind {
        Kind::Preamp(gain) => Some(vec![real(*gain); grid.freqs.len()]),
        Kind::Filter(f) if line.enabled => {
            let (b, a) = coefficients(f, grid.fs)?;
            Some(grid.z.iter().map(|z| horner(&b, *z).div(horner(&a, *z))).collect())
        }
        // Realised as a linear-phase filter, so magnitude only.
        Kind::GraphicEq(points) if !points.is_empty() => {
            Some(interpolate_db(points, &grid.freqs).into_iter().map(real).collect())
        }
        Kind::Delay(value, unit) => {
            let seconds = if unit == "ms" { value / 1000.0 } else { value / grid.fs.max(1.0) };
            Some(grid.freqs.iter().map(|f| Complex::unit(-TAU * f * seconds)).collect())
        }
        _ => None,
    }
}

// ---------------------------------------------------------------------------
// Channels and Copy
// ---------------------------------------------------------------------------
/// The device's channels, then the virtual ones `Copy` has created so far.
/// `Copy: L2=R` makes a channel L2 that later lines can select and mix back;
/// only the real channels are heard.
struct Channels {
    names: Vec<String>,
    real: usize,
}

impl Channels {
    fn index(&self, token: &str) -> Option<usize> {
        if token.bytes().all(|b| b.is_ascii_digit()) {
            return token.parse::<usize>().ok().filter(|n| (1..=self.real).contains(n)).map(|n| n - 1);
        }
        self.names.iter().position(|name| name.eq_ignore_ascii_case(token))
    }
}

/// The channels a `Channel` line selects, in the device's order. Unknown names
/// are skipped, and a line with nothing else selects nothing, as in Equalizer
/// APO: the lines after it then change nothing.
fn parse_channels(text: &str, channels: &Channels) -> Vec<usize> {
    let tokens = || text.split(|c: char| c == ',' || c.is_whitespace()).filter(|t| !t.is_empty());
    if tokens().any(|token| token.eq_ignore_ascii_case("all")) {
        return (0..channels.names.len()).collect();
    }
    let mut selected: Vec<usize> = tokens().filter_map(|token| channels.index(token)).collect();
    selected.sort_unstable();
    selected.dedup();
    selected
}

/// `L=1.075*L+-0.075*R R=R` as (destination, [(factor, source)]). The grammar
/// is addition-only; a dB factor is a gain. Unknown sources are skipped.
fn parse_copy<'a>(expression: &'a str, channels: &Channels) -> Vec<(&'a str, Vec<(f64, usize)>)> {
    let expression = expression.trim();
    let mut out = Vec::new();
    let mut at = 0;
    while let Some(head) = regex!(r"(\w+)\s*=\s*").captures(&expression[at..]) {
        let start = at + head.get(0).unwrap().end();
        let Some(first) = expression[start..].chars().next() else { break };
        // The right-hand side runs to the next "name =" or the end.
        let from = start + first.len_utf8();
        let end = regex!(r"\s+\w+\s*=").find(&expression[from..]).map_or(expression.len(), |m| from + m.start());
        let rhs = &expression[start..end];
        let terms = rhs.replace(' ', "").split('+').filter_map(|part| copy_term(part, channels)).collect();
        out.push((head.get(1).unwrap().as_str(), terms));
        at = end;
    }
    out
}

fn copy_term(part: &str, channels: &Channels) -> Option<(f64, usize)> {
    let term = regex!(
        r"(?i)^(?:([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(dB)?\s*\*\s*)?([A-Za-z]\w*|\d+)$"
    )
    .captures(part)?;
    let source = channels.index(&term[3])?;
    let factor = term.get(1).map_or(1.0, |f| f.as_str().parse().unwrap_or(1.0));
    Some((if term.get(2).is_some() { 10f64.powf(factor / 20.0) } else { factor }, source))
}

// ---------------------------------------------------------------------------
// The whole chain
// ---------------------------------------------------------------------------
/// Something the calculation had to leave out or guess.
#[derive(Clone, Debug, PartialEq)]
pub enum Note {
    /// The IR has not been transformed yet; the UI loads it in the background.
    PendingIr(PathBuf),
    MissingFile(String),
    BadFile(String),
    IncludeLoop(String),
    UndeterminedIf(String),
}

pub struct Analysis {
    /// One response per requested channel, in order.
    pub responses: Vec<Vec<Complex>>,
    pub notes: Vec<Note>,
}

struct Context<'a> {
    grid: &'a Grid,
    channels: Channels,
    notes: Vec<Note>,
    /// Transform missing IRs now instead of reporting them as pending.
    load_irs: bool,
    including: Vec<PathBuf>,
}

impl Context<'_> {
    fn note(&mut self, note: Note) {
        if !self.notes.contains(&note) {
            self.notes.push(note);
        }
    }

    fn condition(&mut self, expression: &str) -> bool {
        evaluate_condition(expression, self.grid.fs, self.channels.real).unwrap_or_else(|| {
            self.note(Note::UndeterminedIf(expression.into()));
            true
        })
    }
}

/// One open If block: whether its current arm runs, and whether one did.
struct Branch {
    taking: bool,
    done: bool,
}

fn resolve(path: &str, base: &Path) -> PathBuf {
    // Joining an absolute path yields that path.
    base.join(path.trim().trim_matches('"'))
}

pub fn analyse(lines: &[Line], grid: &Grid, channels: &[&str], base: &Path, load_irs: bool) -> Analysis {
    let mut state = vec![vec![Complex::ONE; grid.freqs.len()]; channels.len()];
    let names = channels.iter().map(|name| name.to_string()).collect();
    let known = Channels { names, real: channels.len() };
    let mut ctx = Context { grid, channels: known, notes: vec![], load_irs, including: vec![] };
    apply_lines(lines, &mut state, (0..channels.len()).collect(), &mut ctx, base);
    state.truncate(channels.len());
    Analysis { responses: state, notes: ctx.notes }
}

/// Run `lines` over `state`, starting with the channels in `active` selected.
fn apply_lines(
    lines: &[Line],
    state: &mut Vec<Vec<Complex>>,
    mut active: Vec<usize>,
    ctx: &mut Context,
    base: &Path,
) {
    let mut branches: Vec<Branch> = Vec::new();
    for line in lines.iter().filter(|l| l.enabled) {
        // Conditionals are followed even inside skipped arms, to keep nesting.
        match &line.kind {
            Kind::ElseIf(expression) => {
                if let Some(top) = branches.last_mut() {
                    top.taking = !top.done && ctx.condition(expression);
                    top.done |= top.taking;
                }
                continue;
            }
            Kind::If(expression) => {
                let outer = branches.iter().all(|b| b.taking);
                let taking = outer && ctx.condition(expression);
                branches.push(Branch { taking, done: taking || !outer });
                continue;
            }
            Kind::Else => {
                if let Some(top) = branches.last_mut() {
                    top.taking = !top.done;
                    top.done = true;
                }
                continue;
            }
            Kind::EndIf => {
                branches.pop();
                continue;
            }
            _ => {}
        }
        if !branches.iter().all(|b| b.taking) {
            continue;
        }
        match &line.kind {
            Kind::Channel(names) => active = parse_channels(names, &ctx.channels),
            Kind::Copy(expression) => apply_copy(expression, state, &mut ctx.channels),
            // A Channel line in there does not reach beyond its own file.
            Kind::Include(path) => apply_include(path, state, active.clone(), ctx, base),
            Kind::Convolution(path) => apply_convolution(path, state, &active, ctx, base),
            _ => {
                if let Some(section) = line_response(line, ctx.grid) {
                    for channel in &active {
                        for (value, h) in state[*channel].iter_mut().zip(&section) {
                            *value = *value * *h;
                        }
                    }
                }
            }
        }
    }
}

fn apply_copy(expression: &str, state: &mut Vec<Vec<Complex>>, channels: &mut Channels) {
    let updates: Vec<(&str, Vec<Complex>)> = parse_copy(expression, channels)
        .into_iter()
        .map(|(dest, terms)| {
            let mut mixed = vec![Complex::ZERO; state[0].len()];
            for (factor, source) in terms {
                for (sum, value) in mixed.iter_mut().zip(&state[source]) {
                    *sum = *sum + *value * factor;
                }
            }
            (dest, mixed)
        })
        .collect();
    // Every right-hand side reads the state from before this line.
    for (dest, mixed) in updates {
        match channels.index(dest) {
            Some(index) => state[index] = mixed,
            // A number past the last real channel names nothing.
            None if dest.starts_with(|c: char| c.is_ascii_digit()) => {}
            None => {
                channels.names.push(dest.into());
                state.push(mixed);
            }
        }
    }
}

/// Parsed Include files by version, so dragging a filter does not re-read them.
type Includes = HashMap<PathBuf, (SystemTime, u64, Rc<Vec<Line>>)>;
thread_local!(static INCLUDES: RefCell<Includes> = RefCell::default());

fn included(path: &Path) -> Option<Rc<Vec<Line>>> {
    let meta = std::fs::metadata(path).ok()?;
    let version = (meta.modified().ok()?, meta.len());
    if let Some(hit) = INCLUDES.with_borrow(|cache| {
        cache.get(path).filter(|(time, size, _)| (*time, *size) == version).map(|(.., lines)| lines.clone())
    }) {
        return Some(hit);
    }
    let lines = Rc::new(parse_config(&read_text(path).ok()?));
    INCLUDES.with_borrow_mut(|cache| cache.insert(path.into(), (version.0, version.1, lines.clone())));
    Some(lines)
}

fn apply_include(path: &str, state: &mut Vec<Vec<Complex>>, active: Vec<usize>, ctx: &mut Context, base: &Path) {
    let full = resolve(path, base);
    let key = PathBuf::from(
        std::path::absolute(&full).unwrap_or_else(|_| full.clone()).to_string_lossy().to_lowercase(),
    );
    if ctx.including.contains(&key) || ctx.including.len() >= MAX_INCLUDE_DEPTH {
        return ctx.note(Note::IncludeLoop(path.into()));
    }
    let Some(lines) = included(&full) else {
        return ctx.note(Note::MissingFile(path.into()));
    };
    ctx.including.push(key);
    let folder = full.parent().unwrap_or(base).to_path_buf();
    apply_lines(&lines, state, active, ctx, &folder);
    ctx.including.pop();
}

fn apply_convolution(path: &str, state: &mut [Vec<Complex>], active: &[usize], ctx: &mut Context, base: &Path) {
    let full = resolve(path, base);
    if !full.is_file() {
        return ctx.note(Note::MissingFile(path.into()));
    }
    let spectra = match ir::cached(&full) {
        Some(spectra) => spectra,
        None if ctx.load_irs => match ir::load(&full) {
            Ok(spectra) => spectra,
            Err(_) => return ctx.note(Note::BadFile(path.into())),
        },
        None => return ctx.note(Note::PendingIr(full)),
    };
    // The first selected channel gets the file's first channel, and so on.
    for (position, channel) in active.iter().enumerate() {
        for (value, freq) in state[*channel].iter_mut().zip(&ctx.grid.freqs) {
            *value = *value * spectra.at(position, *freq);
        }
    }
}

// ---------------------------------------------------------------------------
// Curves
// ---------------------------------------------------------------------------
pub fn magnitude_db(response: &[Complex]) -> Vec<f64> {
    response.iter().map(|h| 20.0 * h.abs().max(1e-12).log10()).collect()
}

/// Highest gain across all channels and frequencies.
pub fn peak_db(responses: &[Vec<Complex>]) -> f64 {
    let top = responses.iter().flatten().map(|h| h.abs()).fold(0.0, f64::max);
    20.0 * top.max(1e-12).log10()
}

/// The Preamp that sets the level of everything: the first one, if nothing
/// before it splits the signal up. A later one belongs to its own channel or
/// device, such as the -15 dB that keeps an echo quiet.
pub fn main_preamp(lines: &[Line]) -> Option<usize> {
    let splits = |kind: &Kind| {
        matches!(
            kind,
            Kind::Channel(_) | Kind::Copy(_) | Kind::Device(_) | Kind::Stage(_) | Kind::If(_) | Kind::Include(_)
        )
    };
    let start = lines.iter().position(|l| l.enabled && splits(&l.kind)).unwrap_or(lines.len());
    lines[..start].iter().position(|l| l.enabled && matches!(l.kind, Kind::Preamp(_)))
}

/// (main preamp that keeps the chain below 0 dB, peak without a main preamp).
/// Every other Preamp stays as it is. Sampled from 10 Hz to 22 kHz to catch
/// narrow peaks.
pub fn auto_preamp(lines: &[Line], fs: f64, channels: &[&str], base: &Path) -> (f64, f64) {
    const HEADROOM: f64 = 0.3;
    let mut rest = lines.to_vec();
    if let Some(row) = main_preamp(lines) {
        rest.remove(row);
    }
    let grid = Grid::log(10.0, 22000.0, 4096, fs);
    let peak = peak_db(&analyse(&rest, &grid, channels, base, true).responses);
    (-(peak.max(0.0) + HEADROOM), peak)
}

fn unwrapped_phase(response: &[Complex]) -> Vec<f64> {
    let mut offset = 0.0;
    let mut previous = None;
    response
        .iter()
        .map(|h| {
            let phase = h.phase();
            let delta = phase - previous.unwrap_or(phase);
            if delta > PI {
                offset -= TAU;
            } else if delta < -PI {
                offset += TAU;
            }
            previous = Some(phase);
            phase + offset
        })
        .collect()
}

pub fn phase_degrees(response: &[Complex]) -> Vec<f64> {
    unwrapped_phase(response).into_iter().map(f64::to_degrees).collect()
}

/// Negative derivative of phase with respect to angular frequency.
pub fn group_delay_ms(response: &[Complex], freqs: &[f64]) -> Vec<f64> {
    let phase = unwrapped_phase(response);
    let last = phase.len() - 1;
    (0..phase.len())
        .map(|i| {
            let (low, high) = (i.saturating_sub(1), (i + 1).min(last));
            let span = TAU * (freqs[high] - freqs[low]);
            if span == 0.0 { 0.0 } else { -(phase[high] - phase[low]) / span * 1000.0 }
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn at(text: &str, freq: f64) -> f64 {
        let grid = Grid::log(freq, freq * 2.0, 2, 48000.0);
        let run = analyse(&parse_config(text), &grid, &["L", "R"], Path::new("."), false);
        magnitude_db(&run.responses[0])[0]
    }

    fn close(a: f64, b: f64, tolerance: f64) {
        assert!((a - b).abs() < tolerance, "{a} is not {b}");
    }

    #[test]
    fn filters_have_their_defining_property() {
        close(at("Filter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1", 1000.0), 6.0, 1e-9);
        close(at("Filter 1: ON LP Fc 1000 Hz", 1000.0), -3.01, 0.01);
        close(at("Filter 1: ON HP Fc 1000 Hz", 1000.0), -3.01, 0.01);
        close(at("Filter 1: ON LSC Fc 100 Hz Gain -4 dB Q 0.7", 1.0), -4.0, 0.01);
        close(at("Filter 1: ON HSC Fc 1000 Hz Gain 5 dB Q 0.7", 23900.0), 5.0, 0.01);
        close(at("Filter 1: ON LS 6dB Fc 1000 Hz Gain 6 dB", 1.0), 6.0, 0.01);
        close(at("Filter 1: ON HS 6dB Fc 1000 Hz Gain 6 dB", 1.0), 0.0, 0.01);
        close(at("Filter 1: OFF PK Fc 1000 Hz Gain 6 dB Q 1", 1000.0), 0.0, 1e-9);
        assert!(at("Filter 1: ON NO Fc 1000 Hz Q 5", 1000.0) < -100.0);
    }

    #[test]
    fn copy_mixes_from_the_state_before_the_line() {
        close(at("Copy: L=-6.0206dB*L+0.5*R", 1000.0), 0.0, 1e-3);
        close(at("Channel: L\nPreamp: 6 dB\nCopy: L=R R=L", 1000.0), 0.0, 1e-9);
        close(at("Channel: R\nPreamp: 6 dB\nCopy: L=R R=L", 1000.0), 6.0, 1e-9);
        assert!(at("Copy: L=1*L+-1*R", 1000.0) < -200.0);
    }

    #[test]
    fn virtual_channels_take_their_own_processing_and_mix_back() {
        // The echo is 20 dB down on its own channel; L itself is untouched.
        let echo = "Copy: L2=R\nChannel: L2\nPreamp: -20 dB\n";
        close(at(echo, 1000.0), 0.0, 1e-9);
        close(at(&format!("{echo}Copy: L=L+L2"), 1000.0), 20.0 * 1.1f64.log10(), 1e-9);
    }

    #[test]
    fn channel_lines_select_what_equalizer_apo_selects() {
        close(at("Channel: nonsense\nPreamp: -6 dB", 1000.0), 0.0, 1e-9);
        close(at("Channel: nonsense L\nPreamp: -6 dB", 1000.0), -6.0, 1e-9);
        // "all" reaches the channel Copy created too.
        let all = "Copy: L2=R\nChannel: all\nPreamp: -6 dB\nCopy: L=L2\n";
        close(at(all, 1000.0), -6.0, 1e-9);
    }

    #[test]
    fn a_selection_ends_with_the_included_file() {
        let folder = std::env::temp_dir().join(format!("apoeditor-include-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        std::fs::write(folder.join("right.txt"), "Channel: R\nPreamp: -3 dB\n").unwrap();
        let grid = Grid::log(1000.0, 2000.0, 2, 48000.0);
        let run = analyse(&parse_config("Include: right.txt\nPreamp: -6 dB"), &grid, &["L", "R"], &folder, false);
        std::fs::remove_dir_all(&folder).unwrap();
        close(magnitude_db(&run.responses[0])[0], -6.0, 1e-9);
        close(magnitude_db(&run.responses[1])[0], -9.0, 1e-9);
    }

    #[test]
    fn only_the_matching_if_arm_runs() {
        let text = "If: sampleRate == 44100\nPreamp: 1 dB\nElseIf: channelCount == 2\nPreamp: 2 dB\nElse:\nPreamp: 4 dB\nEndIf:\n";
        close(at(text, 1000.0), 2.0, 1e-9);
    }

    #[test]
    fn auto_preamp_cancels_the_peak() {
        let lines = parse_config("Preamp: 9 dB\nFilter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1");
        let (preamp, peak) = auto_preamp(&lines, 48000.0, &["L", "R"], Path::new("."));
        close(peak, 6.0, 1e-3);
        close(preamp, -6.3, 1e-3);
    }

    #[test]
    fn auto_preamp_leaves_an_echo_quiet() {
        let text = "Preamp: -3 dB\nCopy: L2=R\nChannel: L2\nPreamp: -20 dB\nCopy: L=L+L2\n";
        let (_, peak) = auto_preamp(&parse_config(text), 48000.0, &["L", "R"], Path::new("."));
        close(peak, 20.0 * 1.1f64.log10(), 1e-6);
        assert_eq!(main_preamp(&parse_config(text)), Some(0));
        assert_eq!(main_preamp(&parse_config("Channel: L2\nPreamp: -20 dB")), None);
    }
}
