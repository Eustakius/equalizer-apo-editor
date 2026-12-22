//! Equalizer APO configuration lines: model, parser and serializer.
//!
//! A port of `apoeditor/config/` that keeps its behaviour line for line:
//! anything the parser does not recognise is kept as text, so opening and
//! saving a file never destroys content.

use regex_lite::Regex;
use std::sync::atomic::{AtomicU64, Ordering};

const NUMBER: &str = r"[-+]?[0-9]*[.,]?[0-9]+(?:[eE][-+]?[0-9]+)?";

macro_rules! regex {
    ($pattern:expr) => {{
        static CELL: std::sync::OnceLock<regex_lite::Regex> = std::sync::OnceLock::new();
        CELL.get_or_init(|| regex_lite::Regex::new(&$pattern).expect("valid pattern"))
    }};
}
pub(crate) use regex;

/// Format a number the way Equalizer APO writes them: no trailing zeros.
pub fn fmt_num(value: f64) -> String {
    if value.is_finite() && value.fract() == 0.0 {
        // Adding zero turns -0 into 0.
        return format!("{:.0}", value + 0.0);
    }
    let text = format!("{value:.6}");
    text.trim_end_matches('0').trim_end_matches('.').to_string()
}

/// Accept both `1.5` and the comma decimal separator some tools emit.
pub fn parse_number(text: &str) -> f64 {
    text.trim().replace(',', ".").parse().unwrap_or(0.0)
}

pub struct FilterType {
    pub code: &'static str,
    pub name: &'static str,
    pub fc: bool,
    pub gain: bool,
    pub q: bool,
}

const fn ft(code: &'static str, name: &'static str, fc: bool, gain: bool, q: bool) -> FilterType {
    FilterType { code, name, fc, gain, q }
}

pub const FILTER_TYPES: [FilterType; 19] = [
    ft("PK", "Peaking", true, true, true),
    ft("Modal", "Modal", true, true, true),
    ft("LP", "Low-pass", true, false, false),
    ft("LPQ", "Low-pass with Q", true, false, true),
    ft("HP", "High-pass", true, false, false),
    ft("HPQ", "High-pass with Q", true, false, true),
    ft("BP", "Band-pass", true, false, true),
    ft("LS", "Low-shelf", true, true, false),
    ft("LSC", "Low-shelf with Q", true, true, true),
    ft("LS 6dB", "Low-shelf 6 dB/oct", true, true, false),
    ft("LS 12dB", "Low-shelf 12 dB/oct", true, true, false),
    ft("HS", "High-shelf", true, true, false),
    ft("HSC", "High-shelf with Q", true, true, true),
    ft("HS 6dB", "High-shelf 6 dB/oct", true, true, false),
    ft("HS 12dB", "High-shelf 12 dB/oct", true, true, false),
    ft("NO", "Notch", true, false, true),
    ft("AP", "All-pass", true, false, true),
    ft("IIR", "Custom IIR coefficients", false, false, false),
    ft("None", "None", false, false, false),
];

pub fn filter_type(code: &str) -> &'static FilterType {
    FILTER_TYPES.iter().find(|t| t.code == code).unwrap_or(&FILTER_TYPES[0])
}

#[derive(Clone, Debug, PartialEq)]
pub struct Filter {
    pub index: u32,
    /// One of the `FILTER_TYPES` codes.
    pub code: &'static str,
    pub fc: f64,
    pub gain: f64,
    pub q: f64,
    /// When set, bandwidth in octaves is written instead of Q.
    pub bw_oct: Option<f64>,
    pub order: u32,
    pub coeffs: Vec<f64>,
}

impl Default for Filter {
    fn default() -> Self {
        Filter { index: 1, code: "PK", fc: 1000.0, gain: 0.0, q: 1.0, bw_oct: None, order: 2, coeffs: vec![] }
    }
}

impl Filter {
    pub fn spec(&self) -> &'static FilterType {
        filter_type(self.code)
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum Kind {
    Blank,
    Comment(String),
    /// A line the parser did not recognise, kept so nothing is lost.
    Unknown(String),
    Preamp(f64),
    Filter(Filter),
    GraphicEq(Vec<(f64, f64)>),
    Convolution(String),
    Copy(String),
    Delay(f64, String),
    Device(String),
    Channel(String),
    Stage(String),
    Include(String),
    If(String),
    ElseIf(String),
    Else,
    EndIf,
    Eval(String),
}

/// (key, name shown to the user), in the order of the "add line" menu.
pub const LINE_TYPES: [(&str, &str); 17] = [
    ("preamp", "Preamplification"),
    ("filter", "Filter"),
    ("graphiceq", "Graphic EQ"),
    ("convolution", "Convolution"),
    ("copy", "Copy"),
    ("delay", "Delay"),
    ("device", "Device"),
    ("channel", "Channel"),
    ("stage", "Stage"),
    ("include", "Include"),
    ("if", "If"),
    ("elseif", "ElseIf"),
    ("else", "Else"),
    ("endif", "EndIf"),
    ("eval", "Eval"),
    ("comment", "Comment"),
    ("blank", "(blank line)"),
];

impl Kind {
    pub fn key(&self) -> &'static str {
        match self {
            Kind::Blank => "blank",
            Kind::Comment(_) => "comment",
            Kind::Unknown(_) => "unknown",
            Kind::Preamp(_) => "preamp",
            Kind::Filter(_) => "filter",
            Kind::GraphicEq(_) => "graphiceq",
            Kind::Convolution(_) => "convolution",
            Kind::Copy(_) => "copy",
            Kind::Delay(..) => "delay",
            Kind::Device(_) => "device",
            Kind::Channel(_) => "channel",
            Kind::Stage(_) => "stage",
            Kind::Include(_) => "include",
            Kind::If(_) => "if",
            Kind::ElseIf(_) => "elseif",
            Kind::Else => "else",
            Kind::EndIf => "endif",
            Kind::Eval(_) => "eval",
        }
    }

    pub fn display_name(&self) -> &'static str {
        let key = self.key();
        LINE_TYPES.iter().find(|(k, _)| *k == key).map_or("Unrecognised", |(_, name)| name)
    }

    /// A fresh line of the given type. Defaults are audibly inert: a new
    /// Copy is `L=L R=R`, because `L=R R=L` silently swaps the channels.
    pub fn new(key: &str) -> Kind {
        match key {
            "preamp" => Kind::Preamp(0.0),
            "filter" => Kind::Filter(Filter::default()),
            "graphiceq" => Kind::GraphicEq(vec![(20.0, 0.0), (20000.0, 0.0)]),
            "convolution" => Kind::Convolution(String::new()),
            "copy" => Kind::Copy("L=L R=R".into()),
            "delay" => Kind::Delay(0.0, "ms".into()),
            "device" => Kind::Device(String::new()),
            "channel" => Kind::Channel("all".into()),
            "stage" => Kind::Stage("post-mix".into()),
            "include" => Kind::Include(String::new()),
            "if" => Kind::If(String::new()),
            "elseif" => Kind::ElseIf(String::new()),
            "else" => Kind::Else,
            "endif" => Kind::EndIf,
            "eval" => Kind::Eval(String::new()),
            "comment" => Kind::Comment(String::new()),
            _ => Kind::Blank,
        }
    }
}

#[derive(Clone, Debug)]
pub struct Line {
    /// Identity that survives edits, so collapsed blocks stay collapsed.
    pub id: u64,
    pub enabled: bool,
    pub kind: Kind,
}

impl Line {
    pub fn new(kind: Kind) -> Line {
        static NEXT: AtomicU64 = AtomicU64::new(1);
        Line { id: NEXT.fetch_add(1, Ordering::Relaxed), enabled: true, kind }
    }

    /// A copy that counts as a different line.
    pub fn duplicate(&self) -> Line {
        Line { enabled: self.enabled, ..Line::new(self.kind.clone()) }
    }

    /// The line as config syntax. Only filters show the enabled flag here.
    pub fn body(&self) -> String {
        match &self.kind {
            Kind::Blank => String::new(),
            Kind::Comment(text) if text.is_empty() => "#".into(),
            Kind::Comment(text) => format!("# {text}"),
            Kind::Unknown(raw) => raw.clone(),
            Kind::Preamp(gain) => format!("Preamp: {} dB", fmt_num(*gain)),
            Kind::Filter(f) => filter_body(f, self.enabled),
            Kind::GraphicEq(points) => {
                let body: Vec<String> =
                    points.iter().map(|(f, g)| format!("{} {}", fmt_num(*f), fmt_num(*g))).collect();
                format!("GraphicEQ: {}", body.join("; "))
            }
            Kind::Convolution(path) => format!("Convolution: {path}"),
            Kind::Copy(expression) => format!("Copy: {expression}"),
            Kind::Delay(value, unit) => format!("Delay: {} {unit}", fmt_num(*value)),
            Kind::Device(patterns) => format!("Device: {patterns}"),
            Kind::Channel(channels) => format!("Channel: {channels}"),
            Kind::Stage(stages) => format!("Stage: {stages}"),
            Kind::Include(path) => format!("Include: {path}"),
            Kind::If(expression) => format!("If: {expression}"),
            Kind::ElseIf(expression) => format!("ElseIf: {expression}"),
            Kind::Else => "Else:".into(),
            Kind::EndIf => "EndIf:".into(),
            Kind::Eval(expression) => format!("Eval: {expression}"),
        }
    }

    pub fn to_text(&self) -> String {
        let by_comment = !matches!(self.kind, Kind::Blank | Kind::Comment(_) | Kind::Filter(_));
        if !self.enabled && by_comment { format!("# {}", self.body()) } else { self.body() }
    }
}

fn filter_body(f: &Filter, enabled: bool) -> String {
    let mut text = format!("Filter {}: {} {}", f.index, if enabled { "ON" } else { "OFF" }, f.code);
    if f.code == "IIR" {
        let coeffs: Vec<String> = f.coeffs.iter().map(|c| fmt_num(*c)).collect();
        text += &format!(" Order {} Coefficients {}", f.order, coeffs.join(" "));
        return text;
    }
    let spec = f.spec();
    if spec.fc {
        text += &format!(" Fc {} Hz", fmt_num(f.fc));
    }
    if spec.gain {
        text += &format!(" Gain {} dB", fmt_num(f.gain));
    }
    if spec.q {
        text += &match f.bw_oct {
            Some(bw) => format!(" BW Oct {}", fmt_num(bw)),
            None => format!(" Q {}", fmt_num(f.q)),
        };
    }
    text
}

// ---------------------------------------------------------------------------
// Parsing
// ---------------------------------------------------------------------------
fn find_number(pattern: &Regex, text: &str) -> Option<f64> {
    pattern.captures(text).map(|c| parse_number(&c[1]))
}

fn parse_filter(number: &str, rest: &str) -> Line {
    let Some(head) = regex!(r"(?i)^\s*(ON|OFF)\b\s*(.*)$").captures(rest) else {
        let raw = format!("Filter {number}: {rest}").replace("  ", " ");
        return Line::new(Kind::Unknown(raw.trim().into()));
    };
    let state = head[1].to_uppercase();
    let body = head[2].trim();
    let mut filter = Filter { index: number.parse().unwrap_or(1), ..Filter::default() };
    let finish = |filter| Line { enabled: state == "ON", ..Line::new(Kind::Filter(filter)) };

    if let Some(iir) = regex!(r"(?i)^IIR\s+Order\s+(\d+)\s+Coefficients\s+(.*)$").captures(body) {
        filter.code = "IIR";
        filter.order = iir[1].parse().unwrap_or(2);
        filter.coeffs = iir[2].split_whitespace().map(parse_number).collect();
        return finish(filter);
    }

    // Longest match first, so "LS 6dB" wins over "LS".
    let code = FILTER_TYPES
        .iter()
        .map(|t| t.code)
        .filter(|code| {
            body.get(..code.len()).is_some_and(|start| start.eq_ignore_ascii_case(code))
                && !body[code.len()..].starts_with(|c: char| c.is_ascii_alphanumeric())
        })
        .max_by_key(|code| code.len());
    let Some(code) = code else {
        return Line::new(Kind::Unknown(format!("Filter {number}: {state} {body}").trim().into()));
    };
    filter.code = code;
    let tail = &body[code.len()..];

    if let Some(fc) = find_number(regex!(format!(r"(?i)Fc\s+({NUMBER})")), tail) {
        filter.fc = fc;
    }
    if let Some(gain) = find_number(regex!(format!(r"(?i)Gain\s+({NUMBER})")), tail) {
        filter.gain = gain;
    }
    filter.bw_oct = find_number(regex!(format!(r"(?i)BW\s+Oct\s+({NUMBER})")), tail);
    if filter.bw_oct.is_none()
        && let Some(q) = find_number(regex!(format!(r"(?i)\bQ\s+({NUMBER})")), tail)
    {
        filter.q = q;
    }
    finish(filter)
}

/// None when the text is not a directive at all.
fn parse_directive(text: &str) -> Option<Line> {
    if let Some(m) = regex!(r"(?i)^Filter\s*(\d*)\s*:\s*(.*)$").captures(text) {
        return Some(parse_filter(&m[1], &m[2]));
    }
    let m = regex!(r"^([A-Za-z]+)\s*:\s*(.*)$").captures(text)?;
    let rest = m[2].trim();
    let owned = || rest.to_string();
    let kind = match m[1].to_lowercase().as_str() {
        "preamp" => Kind::Preamp(find_number(regex!(format!("({NUMBER})")), rest).unwrap_or(0.0)),
        "graphiceq" => {
            let points: Vec<(f64, f64)> = rest
                .split(';')
                .filter_map(|chunk| {
                    let mut tokens = chunk.split_whitespace();
                    Some((parse_number(tokens.next()?), parse_number(tokens.next()?)))
                })
                .collect();
            if points.is_empty() { Kind::Unknown(format!("GraphicEQ: {rest}")) } else { Kind::GraphicEq(points) }
        }
        "convolution" => Kind::Convolution(owned()),
        "copy" => Kind::Copy(owned()),
        "delay" => match regex!(format!(r"(?i)^\s*({NUMBER})\s*(ms|samples)?\s*$")).captures(rest) {
            Some(d) => {
                let unit = d.get(2).map_or("ms".into(), |u| u.as_str().to_lowercase());
                Kind::Delay(parse_number(&d[1]), unit)
            }
            None => Kind::Unknown(format!("Delay: {rest}")),
        },
        "device" => Kind::Device(owned()),
        "channel" => Kind::Channel(owned()),
        "include" => Kind::Include(owned()),
        "stage" => Kind::Stage(owned()),
        "if" => Kind::If(owned()),
        "elseif" => Kind::ElseIf(owned()),
        "else" => Kind::Else,
        "endif" => Kind::EndIf,
        "eval" => Kind::Eval(owned()),
        _ => return None,
    };
    Some(Line::new(kind))
}

/// Turn one physical line of config text into a `Line`.
pub fn parse_line(text: &str) -> Line {
    let stripped = text.trim();
    if stripped.is_empty() {
        return Line::new(Kind::Blank);
    }
    if stripped.starts_with('#') {
        let inner = stripped.trim_start_matches('#').trim();
        // Directives are switched off by commenting them out, so a comment
        // that parses as one comes back as a disabled line.
        if let Some(mut line) = parse_directive(inner)
            && !matches!(line.kind, Kind::Unknown(_))
        {
            line.enabled = false;
            return line;
        }
        return Line::new(Kind::Comment(inner.into()));
    }
    parse_directive(stripped).unwrap_or_else(|| Line::new(Kind::Unknown(stripped.into())))
}

/// Line breaks as Python's `str.splitlines` sees them.
fn split_lines(text: &str) -> Vec<&str> {
    let is_break = |c: char| matches!(c, '\n' | '\r' | '\x0b' | '\x0c' | '\x1c'..='\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}');
    let mut out = Vec::new();
    let mut rest = text;
    while let Some(at) = rest.find(is_break) {
        out.push(&rest[..at]);
        let width = if rest[at..].starts_with("\r\n") { 2 } else { rest[at..].chars().next().map_or(1, char::len_utf8) };
        rest = &rest[at + width..];
    }
    if !rest.is_empty() {
        out.push(rest);
    }
    out
}

pub fn parse_config(text: &str) -> Vec<Line> {
    let mut lines: Vec<Line> = split_lines(text).into_iter().map(parse_line).collect();
    // A trailing blank line is an artefact of the file ending in a newline.
    while lines.last().is_some_and(|l| l.kind == Kind::Blank) {
        lines.pop();
    }
    lines
}

pub fn serialize(lines: &[Line]) -> String {
    let texts: Vec<String> = lines.iter().map(Line::to_text).collect();
    texts.join("\n") + "\n"
}

/// Give filters consecutive numbers, as the stock editor does on save.
pub fn renumber_filters(lines: &mut [Line]) {
    let mut index = 1;
    for line in lines {
        if let Kind::Filter(f) = &mut line.kind {
            f.index = index;
            index += 1;
        }
    }
}

/// Read a config file as text: UTF-8 with or without a byte order mark.
pub fn read_text(path: &std::path::Path) -> std::io::Result<String> {
    let bytes = std::fs::read(path)?;
    let text = String::from_utf8_lossy(&bytes);
    Ok(text.strip_prefix('\u{feff}').unwrap_or(&text).to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn round_trip(text: &str) -> String {
        serialize(&parse_config(text))
    }

    #[test]
    fn numbers_keep_their_shortest_form() {
        assert_eq!(fmt_num(-2.70), "-2.7");
        assert_eq!(fmt_num(105.0), "105");
        assert_eq!(fmt_num(-0.0), "0");
        assert_eq!(fmt_num(0.0000001), "0");
        assert_eq!(parse_number("1,5"), 1.5);
    }

    #[test]
    fn every_directive_survives_a_round_trip() {
        let text = "# a comment\nPreamp: -8.5 dB\nFilter 1: ON LSC Fc 105 Hz Gain -2.7 dB Q 0.7\n\
            Filter 2: OFF LS 6dB Fc 80 Hz Gain 3 dB\nFilter 3: ON PK Fc 900 Hz Gain 1 dB BW Oct 0.5\n\
            Filter 4: ON IIR Order 2 Coefficients 1 0 0 1 0 0\nGraphicEQ: 20 -5.4; 25 -5.1\n\
            Convolution: irs\\room.wav\nCopy: L=1.075*L+-0.075*R R=R\nDelay: 13 ms\nDelay: 20 samples\n\
            Device: \"Speakers\" {guid}\nChannel: L R\nStage: post-mix\nInclude: Presets\\bass.txt\n\
            If: sampleRate == 48000\nElseIf: 1\nElse:\nEndIf:\nEval: x = 1\n\nSomethingNew: kept as is\n";
        assert_eq!(round_trip(text), text);
    }

    #[test]
    fn disabled_directives_are_comments_and_come_back() {
        let lines = parse_config("# Copy: L=R R=L\n# just words\n");
        assert!(!lines[0].enabled && matches!(lines[0].kind, Kind::Copy(_)));
        assert!(matches!(lines[1].kind, Kind::Comment(_)));
        assert_eq!(serialize(&lines), "# Copy: L=R R=L\n# just words\n");
    }

    #[test]
    fn a_new_copy_line_does_nothing() {
        assert_eq!(Line::new(Kind::new("copy")).to_text(), "Copy: L=L R=R");
    }

    #[test]
    fn odd_input_does_not_panic() {
        for text in ["Filter 1: ON é", "Filter: ON", "Filter 1: ON PKé Fc 1 Hz", "#", "####", ":", "Filter 99999999999: ON PK", "\u{feff}", "GraphicEQ:"] {
            let once = round_trip(text);
            assert_eq!(round_trip(&once), once, "{text:?}");
        }
    }
}
