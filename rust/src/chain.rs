//! How the processing chain reads as a list: descriptions, badges, nesting.

use crate::config::{Kind, Line, fmt_num};
use std::collections::BTreeMap;

fn signed(value: f64) -> String {
    format!("{value:+.1}")
}

fn round1(value: f64) -> f64 {
    format!("{value:.1}").parse().unwrap_or(value)
}

/// The columns of a filter row: type, frequency, gain, Q. Empty when unused.
pub fn filter_columns(line: &Line) -> Option<[String; 4]> {
    let Kind::Filter(f) = &line.kind else { return None };
    let spec = f.spec();
    if !spec.fc {
        return Some([spec.name.into(), String::new(), String::new(), String::new()]);
    }
    let q = match f.bw_oct {
        _ if !spec.q => String::new(),
        Some(bw) => format!("BW {} oct", fmt_num(bw)),
        None => format!("Q {:.2}", f.q),
    };
    let gain = if spec.gain { format!("{} dB", signed(f.gain)) } else { String::new() };
    Some([f.code.into(), format!("{} Hz", fmt_num(round1(f.fc))), gain, q])
}

/// Compact one-line description, as the search and screen readers see it.
pub fn describe(line: &Line) -> String {
    match &line.kind {
        Kind::Filter(_) => {
            let columns = filter_columns(line).unwrap_or_default();
            if columns[1].is_empty() {
                return columns[0].clone();
            }
            let mut parts = vec![format!("{:<4}", columns[0])];
            parts.extend(columns.into_iter().skip(1).filter(|c| !c.is_empty()));
            parts.join("   ")
        }
        Kind::Preamp(gain) => format!("{} dB", signed(*gain)),
        Kind::GraphicEq(points) => format!("{} points", points.len()),
        Kind::Comment(text) => text.clone(),
        Kind::Unknown(raw) => raw.clone(),
        _ => line.body().split_once(':').map_or(String::new(), |(_, rest)| rest.trim().into()),
    }
}

pub fn badge(line: &Line) -> String {
    let text = match &line.kind {
        Kind::Filter(f) => return format!("F{}", f.index),
        Kind::Preamp(_) => "PRE",
        Kind::GraphicEq(_) => "GEQ",
        Kind::Convolution(_) => "CONV",
        Kind::Copy(_) => "COPY",
        Kind::Delay(..) => "DLY",
        Kind::Device(_) => "DEV",
        Kind::Channel(_) => "CH",
        Kind::Stage(_) => "STG",
        Kind::Include(_) => "INC",
        Kind::If(_) => "IF",
        Kind::ElseIf(_) => "ELIF",
        Kind::Else => "ELSE",
        Kind::EndIf => "END",
        Kind::Eval(_) => "EVAL",
        Kind::Comment(_) => "#",
        Kind::Blank => "",
        Kind::Unknown(_) => "?",
    };
    text.into()
}

/// Rank of a section header: a header closes open ones of its rank or deeper.
fn section_rank(kind: &Kind) -> Option<u8> {
    match kind {
        Kind::Device(_) => Some(0),
        Kind::Stage(_) => Some(1),
        Kind::Channel(_) => Some(2),
        _ => None,
    }
}

pub struct Structure {
    pub depths: Vec<usize>,
    /// Header row -> last row of its block.
    pub ends: BTreeMap<usize, usize>,
}

pub fn structure(lines: &[Line]) -> Structure {
    let mut depths = vec![0; lines.len()];
    let mut ends = BTreeMap::new();
    let mut ifs: Vec<usize> = Vec::new();
    let mut sections: Vec<(usize, u8)> = Vec::new();
    for (row, line) in lines.iter().enumerate() {
        let rank = section_rank(&line.kind);
        if let Some(rank) = rank {
            while let Some((start, _)) = sections.pop_if(|(_, open)| *open >= rank) {
                ends.insert(start, row - 1);
            }
        }
        match line.kind {
            Kind::ElseIf(_) | Kind::Else => {
                depths[row] = sections.len() + ifs.len().saturating_sub(1);
                continue;
            }
            Kind::EndIf => {
                if let Some(start) = ifs.pop() {
                    ends.insert(start, row);
                }
                depths[row] = sections.len() + ifs.len();
                continue;
            }
            _ => depths[row] = sections.len() + ifs.len(),
        }
        if matches!(line.kind, Kind::If(_)) {
            ifs.push(row);
        } else if let Some(rank) = rank {
            sections.push((row, rank));
        }
    }
    let last = lines.len().saturating_sub(1);
    ends.extend(ifs.into_iter().chain(sections.into_iter().map(|s| s.0)).map(|start| (start, last)));
    ends.retain(|start, end| *end > *start);
    Structure { depths, ends }
}

/// Whether a row matches every word of the search text.
pub fn matches(line: &Line, search: &str) -> bool {
    let haystack = format!("{} {} {}", line.kind.display_name(), describe(line), line.to_text()).to_lowercase();
    search.to_lowercase().split_whitespace().all(|word| haystack.contains(word))
}
