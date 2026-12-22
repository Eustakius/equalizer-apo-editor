//! What the inspector shows for a line, and how its edits are applied.

use crate::config::{FILTER_TYPES, Kind, Line, fmt_num, parse_line, parse_number};

pub const STAGES: [&str; 4] = ["post-mix", "pre-mix", "capture", "pre-mix post-mix"];
pub const DELAY_UNITS: [&str; 2] = ["ms", "samples"];

/// How a number is limited, rounded and put on a slider.
#[derive(Debug)]
pub struct Range {
    pub min: f64,
    pub max: f64,
    step: f64,
    decimals: usize,
    /// (left, right, logarithmic). Narrower than the limits: the useful part.
    slider: Option<(f64, f64, bool)>,
}

static FREQUENCY: Range =
    Range { min: 0.1, max: 96000.0, step: 10.0, decimals: 1, slider: Some((20.0, 20000.0, true)) };
static GAIN: Range = Range { min: -100.0, max: 100.0, step: 0.5, decimals: 1, slider: Some((-15.0, 15.0, false)) };
static PREAMP: Range = Range { min: -100.0, max: 100.0, step: 0.5, decimals: 1, slider: Some((-30.0, 10.0, false)) };
static Q: Range = Range { min: 0.01, max: 100.0, step: 0.1, decimals: 2, slider: Some((0.1, 10.0, true)) };
static BANDWIDTH: Range = Range { min: 0.01, max: 20.0, step: 0.1, decimals: 2, slider: Some((0.05, 5.0, true)) };
static DELAY: Range = Range { min: 0.0, max: 100000.0, step: 1.0, decimals: 2, slider: None };

impl Range {
    pub fn round(&self, value: f64) -> f64 {
        let scale = 10f64.powi(self.decimals as i32);
        (value.clamp(self.min, self.max) * scale).round() / scale
    }

    /// Where a value sits on the slider, 0 to 1.
    fn position(&self, value: f64) -> Option<f64> {
        let (left, right, log) = self.slider?;
        let position = if log {
            (value.max(1e-9) / left).ln() / (right / left).ln()
        } else {
            (value - left) / (right - left)
        };
        Some(position.clamp(0.0, 1.0))
    }

    fn value_at(&self, position: f64) -> Option<f64> {
        let (left, right, log) = self.slider?;
        Some(if log { left * (right / left).powf(position) } else { left + (right - left) * position })
    }
}

#[derive(Debug, PartialEq)]
pub enum Input {
    /// `slider` is its (position, origin), when it has one.
    Number { unit: &'static str, slider: Option<(f64, f64)> },
    Text,
    Path,
    Choice { index: Option<usize> },
}

#[derive(Debug, PartialEq)]
pub struct Field {
    pub id: &'static str,
    pub label: &'static str,
    pub text: String,
    pub input: Input,
    pub hint: &'static str,
}

/// The number behind a field, with its limits and unit.
fn number<'a>(line: &'a mut Line, id: &str) -> Option<(&'a mut f64, &'static Range, &'static str)> {
    Some(match (&mut line.kind, id) {
        (Kind::Filter(f), "fc") => (&mut f.fc, &FREQUENCY, "Hz"),
        (Kind::Filter(f), "gain") => (&mut f.gain, &GAIN, "dB"),
        (Kind::Filter(f), "q") => (&mut f.q, &Q, ""),
        (Kind::Filter(f), "bandwidth") => (f.bw_oct.as_mut()?, &BANDWIDTH, "oct"),
        (Kind::Preamp(gain), "preamp") => (gain, &PREAMP, "dB"),
        (Kind::Delay(value, unit), "delay") => (value, &DELAY, if unit == "ms" { "ms" } else { "smp" }),
        _ => return None,
    })
}

/// The text behind a field that is stored as it is typed.
fn plain_text<'a>(line: &'a mut Line, id: &str) -> Option<&'a mut String> {
    match (&mut line.kind, id) {
        (Kind::Convolution(text) | Kind::Include(text), "path")
        | (Kind::Copy(text) | Kind::If(text) | Kind::ElseIf(text) | Kind::Eval(text), "expression")
        | (Kind::Channel(text), "channels")
        | (Kind::Device(text), "devices")
        | (Kind::Comment(text) | Kind::Unknown(text), "text") => Some(text),
        _ => None,
    }
}

fn number_field(line: &Line, id: &'static str, label: &'static str) -> Option<Field> {
    let mut line = line.clone();
    let (value, range, unit) = number(&mut line, id)?;
    let value = *value;
    let origin = range.position(if range.min < 0.0 { 0.0 } else { range.min }).unwrap_or(0.0);
    // A frequency reads better without a pointless ".0".
    let text = if id == "fc" { fmt_num(range.round(value)) } else { format!("{value:.0$}", range.decimals) };
    let slider = range.position(value).map(|position| (position, origin));
    Some(Field { id, label, text, input: Input::Number { unit, slider }, hint: "" })
}

pub fn fields(line: &Line) -> Vec<Field> {
    let mut out = Vec::new();
    let text = |id, label, text: &str, hint| Field { id, label, text: text.into(), input: Input::Text, hint };
    let choice = |id, label, index| Field { id, label, text: String::new(), input: Input::Choice { index }, hint: "" };

    match &line.kind {
        Kind::Filter(f) => {
            let spec = f.spec();
            out.push(choice("type", "Type", FILTER_TYPES.iter().position(|t| t.code == f.code)));
            if spec.fc {
                out.extend(number_field(line, "fc", "Frequency"));
            }
            if spec.gain {
                out.extend(number_field(line, "gain", "Gain"));
            }
            if spec.q {
                // A file that gives octaves has no Q to edit.
                let bandwidth = number_field(line, "bandwidth", "Bandwidth");
                out.extend(bandwidth.or_else(|| number_field(line, "q", "Q")));
            }
            if f.code == "IIR" {
                let order = Input::Number { unit: "", slider: None };
                out.push(Field { id: "order", label: "Order", text: f.order.to_string(), input: order, hint: "" });
                let coefficients: Vec<String> = f.coeffs.iter().map(|c| fmt_num(*c)).collect();
                out.push(text("coefficients", "Coefficients", &coefficients.join(" "), "b0 b1 ... a0 a1 ..."));
            }
        }
        Kind::Preamp(_) => out.extend(number_field(line, "preamp", "Gain")),
        Kind::Delay(_, unit) => {
            out.extend(number_field(line, "delay", "Delay"));
            out.push(choice("unit", "Unit", DELAY_UNITS.iter().position(|u| u == unit)));
        }
        Kind::GraphicEq(_) => {
            let body = line.body();
            let points = body.split_once(':').map_or("", |(_, points)| points.trim());
            out.push(text("points", "Points", points, "Frequency and gain pairs: 20 -5; 1000 0; 16000 2"));
        }
        Kind::Convolution(path) => out.push(Field {
            id: "path",
            label: "Impulse",
            text: path.clone(),
            input: Input::Path,
            hint: "A WAV impulse response with the same sample rate as the device",
        }),
        Kind::Include(path) => {
            out.push(Field { id: "path", label: "File", text: path.clone(), input: Input::Path, hint: "" });
        }
        Kind::Copy(e) => out.push(text("expression", "Channels", e, "Adds only. To subtract, write L=1*L+-1*R")),
        Kind::Channel(c) => out.push(text("channels", "Channels", c, "all, or names such as L R C LFE RL RR SL SR")),
        Kind::Device(d) => out.push(text("devices", "Devices", d, "Device names, or all")),
        Kind::Stage(stage) => {
            out.push(choice("stage", "Stage", STAGES.iter().position(|s| s.eq_ignore_ascii_case(stage.trim()))));
        }
        Kind::If(e) | Kind::ElseIf(e) => {
            out.push(text("expression", "Condition", e, "For example: sampleRate == 48000"));
        }
        Kind::Eval(e) => out.push(text("expression", "Expression", e, "")),
        Kind::Comment(t) => out.push(text("text", "Text", t, "")),
        Kind::Unknown(t) => out.push(text("text", "Text", t, "Not recognised. It is kept exactly as written.")),
        Kind::Else | Kind::EndIf | Kind::Blank => {}
    }
    out
}

/// Apply typed text. Text that is not a number leaves a number as it was.
pub fn set_text(line: &mut Line, id: &str, text: &str) {
    let text = text.trim();
    if let Some((value, range, _)) = number(line, id) {
        if let Ok(typed) = text.replace(',', ".").parse::<f64>()
            && typed.is_finite()
        {
            *value = range.round(typed);
        }
        return;
    }
    if let Some(current) = plain_text(line, id) {
        *current = text.into();
        return;
    }
    match (&mut line.kind, id) {
        (Kind::Filter(f), "order") => f.order = text.parse().unwrap_or(f.order).clamp(1, 20),
        (Kind::Filter(f), "coefficients") => f.coeffs = text.split_whitespace().map(parse_number).collect(),
        (Kind::GraphicEq(points), "points") => {
            if let Kind::GraphicEq(typed) = parse_line(&format!("GraphicEQ: {text}")).kind {
                *points = typed;
            }
        }
        _ => {}
    }
}

/// Step a number up or down, as its arrows do.
pub fn nudge(line: &mut Line, id: &str, steps: i32) {
    if let Some((value, range, _)) = number(line, id) {
        *value = range.round(*value + range.step * f64::from(steps));
    } else if let (Kind::Filter(f), "order") = (&mut line.kind, id) {
        f.order = f.order.saturating_add_signed(steps).clamp(1, 20);
    }
}

/// Follow a slider.
pub fn slide(line: &mut Line, id: &str, position: f64) {
    if let Some((value, range, _)) = number(line, id)
        && let Some(target) = range.value_at(position)
    {
        *value = if id == "fc" { round_frequency(target) } else { range.round(target) };
    }
}

pub fn choose(line: &mut Line, id: &str, index: usize) {
    match (&mut line.kind, id) {
        (Kind::Filter(f), "type") => f.code = FILTER_TYPES.get(index).map_or(f.code, |t| t.code),
        (Kind::Delay(_, unit), "unit") => *unit = DELAY_UNITS[index.min(1)].into(),
        (Kind::Stage(stage), "stage") => *stage = STAGES[index.min(3)].into(),
        _ => {}
    }
}

/// Dragging gives whole hertz above 1 kHz and tenths below.
pub fn round_frequency(freq: f64) -> f64 {
    if freq < 1000.0 { (freq * 10.0).round() / 10.0 } else { freq.round() }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn text_of(line: &Line, id: &str) -> String {
        fields(line).into_iter().find(|f| f.id == id).map(|f| f.text).unwrap_or_default()
    }

    #[test]
    fn typed_numbers_are_limited_and_nonsense_is_ignored() {
        let mut line = parse_line("Filter 1: ON PK Fc 5731 Hz Gain 5.7 dB Q 0.98");
        assert_eq!((text_of(&line, "fc"), text_of(&line, "gain"), text_of(&line, "q")), ("5731".into(), "5.7".into(), "0.98".into()));
        set_text(&mut line, "gain", "-3,46");
        set_text(&mut line, "q", "500");
        set_text(&mut line, "fc", "loud");
        assert_eq!(line.to_text(), "Filter 1: ON PK Fc 5731 Hz Gain -3.5 dB Q 100");
        nudge(&mut line, "gain", 1);
        assert_eq!(text_of(&line, "gain"), "-3.0");
    }

    #[test]
    fn sliders_reach_both_ends_and_come_back() {
        let mut line = parse_line("Filter 1: ON PK Fc 1000 Hz Gain 0 dB Q 1");
        for (id, position, text) in [("fc", 0.0, "20"), ("fc", 1.0, "20000"), ("gain", 0.0, "-15.0"), ("q", 0.5, "1.00")] {
            slide(&mut line, id, position);
            assert_eq!(text_of(&line, id), text, "{id}");
            let field = fields(&line).into_iter().find(|f| f.id == id).unwrap();
            let Input::Number { slider: Some((at, _)), .. } = field.input else { panic!("{id} has no slider") };
            assert!((at - position).abs() < 1e-6);
        }
    }

    #[test]
    fn a_bandwidth_filter_edits_its_bandwidth() {
        let mut line = parse_line("Filter 1: ON PK Fc 1000 Hz Gain 0 dB BW Oct 1.5");
        assert_eq!(text_of(&line, "q"), "");
        set_text(&mut line, "bandwidth", "0.5");
        assert!(line.to_text().ends_with("BW Oct 0.5"));
    }

    #[test]
    fn every_text_field_writes_back_what_it_shows() {
        for text in ["GraphicEQ: 20 1; 100 -2", "Copy: L=R R=L", "Include: a b.txt", "Convolution: x.wav", "Channel: L R",
            "Device: Speakers", "If: 1", "ElseIf: 0", "Eval: a = 1", "# words", "Strange: thing",
            "Filter 1: ON IIR Order 2 Coefficients 1 0 0 1 0 0"] {
            let mut line = parse_line(text);
            for field in fields(&line) {
                if let Input::Text | Input::Path = field.input {
                    set_text(&mut line, field.id, &field.text);
                }
            }
            assert_eq!(line.to_text(), text);
        }
    }
}
