//! The open document: lines, selection, undo, saving and bypass.
//!
//! Knows nothing about the window, so every rule here can be tested.

use crate::config::{Filter, Kind, Line, parse_config, read_text, renumber_filters, serialize};
use crate::dsp::main_preamp;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_UNDO: usize = 200;
const BYPASS_NOTE: &str = "Bypassed by the configuration editor: turn Bypass off, or restore a backup.";

/// Lines that route or structure rather than process; bypass leaves them on.
fn is_structural(kind: &Kind) -> bool {
    matches!(
        kind,
        Kind::Device(_)
            | Kind::Channel(_)
            | Kind::Stage(_)
            | Kind::If(_)
            | Kind::ElseIf(_)
            | Kind::Else
            | Kind::EndIf
            | Kind::Eval(_)
            | Kind::Comment(_)
            | Kind::Blank
    )
}

struct Bypass {
    /// What the file held before, put back byte for byte in meaning.
    original: String,
    edited: bool,
}

pub struct Editor {
    pub lines: Vec<Line>,
    pub path: Option<PathBuf>,
    /// Where relative Include and Convolution paths start.
    pub base: PathBuf,
    pub selected: Option<usize>,
    pub dirty: bool,
    undo: Vec<Vec<Line>>,
    redo: Vec<Vec<Line>>,
    /// The lines at the last undo step.
    snapshot: Vec<Line>,
    /// The file's text as this editor last read or wrote it.
    on_disk: String,
    bypass: Option<Bypass>,
    backups: PathBuf,
    /// Whether the current file has been backed up since it was opened.
    backed_up: bool,
    /// Whether opening the current file had to turn off a Bypass left on.
    pub recovered: bool,
}

/// What a look at the file on disk found.
#[derive(Debug, PartialEq)]
pub enum DiskChange {
    None,
    Reloaded,
    /// Changed by another program while there are unsaved edits here.
    Conflict,
}

impl Editor {
    pub fn new(backups: PathBuf) -> Editor {
        Editor {
            lines: vec![],
            path: None,
            base: PathBuf::new(),
            selected: None,
            dirty: false,
            undo: vec![],
            redo: vec![],
            snapshot: vec![],
            on_disk: String::new(),
            bypass: None,
            backups,
            backed_up: false,
            recovered: false,
        }
    }

    // -- files ------------------------------------------------------------
    /// Open a file. `base` overrides the folder relative paths start from.
    pub fn open(&mut self, path: &Path, base: Option<&Path>) -> io::Result<()> {
        self.end_bypass()?;
        let mut text = read_text(path)?;
        self.recovered = false;
        if let Some(original) = self.left_bypassed(path, &text) {
            fs::write(path, original.replace('\n', "\r\n"))?;
            self.forget_bypass();
            self.recovered = true;
            text = original;
        }
        self.lines = parse_config(&text);
        self.snapshot = self.lines.clone();
        self.on_disk = text;
        self.base = base.or(path.parent()).unwrap_or(Path::new("")).to_path_buf();
        self.path = Some(path.to_path_buf());
        self.undo.clear();
        self.redo.clear();
        self.dirty = false;
        self.backed_up = false;
        self.selected = self.lines.iter().position(|l| matches!(l.kind, Kind::Filter(_)));
        Ok(())
    }

    /// Start an empty configuration that has no file yet.
    pub fn clear(&mut self) -> io::Result<()> {
        self.end_bypass()?;
        *self = Editor { base: std::mem::take(&mut self.base), ..Editor::new(std::mem::take(&mut self.backups)) };
        Ok(())
    }

    fn write(&mut self, text: String) -> io::Result<()> {
        let path = self.path.clone().ok_or_else(|| io::Error::other("this configuration has no file yet"))?;
        if !self.backed_up {
            back_up(&path, &self.backups)?;
            self.backed_up = true;
        }
        fs::write(&path, text.replace('\n', "\r\n"))?;
        self.on_disk = text;
        Ok(())
    }

    /// Save for good: renumbers the filters and ends a bypass.
    pub fn save(&mut self) -> io::Result<()> {
        // The baseline moves below; what changed since must stay undoable.
        self.commit();
        renumber_filters(&mut self.lines);
        self.write(serialize(&self.lines))?;
        self.forget_bypass();
        // Renumbering is not an edit the user made, so it is not undoable.
        self.snapshot = self.lines.clone();
        self.dirty = false;
        Ok(())
    }

    pub fn save_as(&mut self, path: &Path) -> io::Result<()> {
        let old_base = std::mem::replace(&mut self.base, path.parent().unwrap_or(Path::new("")).to_path_buf());
        let old_path = self.path.replace(path.to_path_buf());
        let old_backed_up = std::mem::replace(&mut self.backed_up, false);
        self.save().inspect_err(|_| {
            self.path = old_path;
            self.base = old_base;
            self.backed_up = old_backed_up;
        })
    }

    /// Write mid-gesture, so a drag is audible while it lasts. The undo step
    /// comes when the gesture ends. Does nothing while bypassed.
    pub fn write_live(&mut self) -> io::Result<()> {
        if self.bypass.is_some() || self.path.is_none() {
            return Ok(());
        }
        self.write(serialize(&self.lines))
    }

    /// Pick up changes another program made to the open file.
    pub fn check_disk(&mut self) -> DiskChange {
        let Some(text) = self.path.as_deref().and_then(|p| read_text(p).ok()) else { return DiskChange::None };
        if same_text(&text, &self.on_disk) {
            return DiskChange::None;
        }
        // Remember it either way, so one change is reported once.
        self.on_disk = text;
        if self.dirty || self.bypass.is_some() {
            return DiskChange::Conflict;
        }
        self.lines = parse_config(&self.on_disk);
        self.commit();
        self.dirty = false;
        self.clamp_selection();
        DiskChange::Reloaded
    }

    // -- bypass -----------------------------------------------------------
    pub fn bypassed(&self) -> bool {
        self.bypass.is_some()
    }

    /// The chain with every processing line switched off.
    fn bypass_text(&self) -> String {
        let mut lines = vec![Line::new(Kind::Comment(BYPASS_NOTE.into()))];
        lines.extend(self.lines.iter().cloned().map(|mut line| {
            line.enabled &= is_structural(&line.kind);
            line
        }));
        serialize(&lines)
    }

    pub fn start_bypass(&mut self) -> io::Result<()> {
        if self.bypass.is_none() {
            // Kept in a file as well: after a crash or a forced shutdown the
            // configuration would otherwise stay switched off.
            if let Some(path) = &self.path {
                fs::create_dir_all(&self.backups)?;
                fs::write(self.bypass_file(), format!("{}\n{}", path.display(), self.on_disk.replace("\r\n", "\n")))?;
            }
            let original = std::mem::take(&mut self.on_disk);
            if let Err(error) = self.write(self.bypass_text()) {
                self.on_disk = original;
                return Err(error);
            }
            self.bypass = Some(Bypass { original, edited: false });
        }
        Ok(())
    }

    /// Put the original file back. Returns whether edits were made meanwhile,
    /// which the caller may want to save.
    pub fn end_bypass(&mut self) -> io::Result<bool> {
        let Some(bypass) = &self.bypass else { return Ok(false) };
        let (original, edited) = (bypass.original.replace("\r\n", "\n"), bypass.edited);
        self.write(original)?;
        self.forget_bypass();
        Ok(edited)
    }

    fn bypass_file(&self) -> PathBuf {
        self.backups.join("before-bypass.txt")
    }

    fn forget_bypass(&mut self) {
        self.bypass = None;
        let _ = fs::remove_file(self.bypass_file());
    }

    /// What `path` held before a Bypass that was never turned off, if `text`
    /// is still the bypassed version of it.
    fn left_bypassed(&self, path: &Path, text: &str) -> Option<String> {
        if !text.lines().take(3).any(|line| line.contains(BYPASS_NOTE)) {
            return None;
        }
        let saved = read_text(&self.bypass_file()).ok()?;
        let (file, original) = saved.split_once('\n')?;
        (Path::new(file) == path).then(|| original.to_string())
    }

    // -- undo -------------------------------------------------------------
    /// Close an undo step. Returns whether anything changed since the last.
    pub fn commit(&mut self) -> bool {
        if serialize(&self.lines) == serialize(&self.snapshot) {
            return false;
        }
        self.undo.push(std::mem::replace(&mut self.snapshot, self.lines.clone()));
        if self.undo.len() > MAX_UNDO {
            self.undo.remove(0);
        }
        self.redo.clear();
        self.touched();
        true
    }

    fn touched(&mut self) {
        self.dirty = true;
        if let Some(bypass) = &mut self.bypass {
            bypass.edited = true;
        }
    }

    pub fn can_undo(&self) -> bool {
        !self.undo.is_empty()
    }

    pub fn can_redo(&self) -> bool {
        !self.redo.is_empty()
    }

    pub fn undo(&mut self) -> bool {
        self.commit();
        let Some(lines) = self.undo.pop() else { return false };
        self.redo.push(std::mem::replace(&mut self.snapshot, lines));
        self.restore_snapshot();
        true
    }

    pub fn redo(&mut self) -> bool {
        let Some(lines) = self.redo.pop() else { return false };
        self.undo.push(std::mem::replace(&mut self.snapshot, lines));
        self.restore_snapshot();
        true
    }

    fn restore_snapshot(&mut self) {
        self.lines = self.snapshot.clone();
        self.touched();
        self.clamp_selection();
    }

    fn clamp_selection(&mut self) {
        self.selected = self.selected.filter(|_| !self.lines.is_empty()).map(|row| row.min(self.lines.len() - 1));
    }

    // -- edits; the caller commits ------------------------------------------
    pub fn current(&mut self) -> Option<&mut Line> {
        self.lines.get_mut(self.selected?)
    }

    pub fn filter_mut(&mut self, row: usize) -> Option<&mut Filter> {
        match &mut self.lines.get_mut(row)?.kind {
            Kind::Filter(f) => Some(f),
            _ => None,
        }
    }

    /// Insert after the selected line and select the result.
    pub fn insert(&mut self, new: Vec<Line>) {
        if new.is_empty() {
            return;
        }
        let at = self.selected.map_or(self.lines.len(), |row| (row + 1).min(self.lines.len()));
        self.lines.splice(at..at, new);
        self.selected = Some(at);
        renumber_filters(&mut self.lines);
    }

    pub fn remove(&mut self, row: usize) {
        if row < self.lines.len() {
            self.lines.remove(row);
            self.selected = Some(row);
            self.clamp_selection();
        }
    }

    pub fn toggle(&mut self, row: usize) {
        if let Some(line) = self.lines.get_mut(row)
            && !matches!(line.kind, Kind::Blank | Kind::Comment(_))
        {
            line.enabled = !line.enabled;
        }
    }

    /// Move a line so that it ends up at `to`.
    pub fn move_line(&mut self, from: usize, to: usize) {
        if from < self.lines.len() && to < self.lines.len() {
            let line = self.lines.remove(from);
            self.lines.insert(to, line);
            self.selected = Some(to);
        }
    }

    /// Swap a whole line's type, keeping only whether it is on.
    pub fn change_kind(&mut self, row: usize, key: &str) {
        if let Some(line) = self.lines.get_mut(row)
            && line.kind.key() != key
        {
            line.kind = Kind::new(key);
        }
    }

    /// Set the level of the whole chain, with a new line at the top if there
    /// is no main Preamp yet.
    pub fn set_preamp(&mut self, gain: f64) {
        match main_preamp(&self.lines) {
            Some(row) => self.lines[row].kind = Kind::Preamp(gain),
            None => {
                self.lines.insert(0, Line::new(Kind::Preamp(gain)));
                self.selected = self.selected.map(|row| row + 1);
            }
        }
    }
}

fn same_text(a: &str, b: &str) -> bool {
    a == b || a.replace("\r\n", "\n") == b.replace("\r\n", "\n")
}

/// Copy a file aside before this program changes it for the first time.
fn back_up(path: &Path, folder: &Path) -> io::Result<()> {
    if !path.is_file() {
        return Ok(());
    }
    fs::create_dir_all(folder)?;
    let stem = path.file_stem().unwrap_or_default().to_string_lossy();
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0, |d| d.as_millis());
    fs::copy(path, folder.join(format!("{stem}-{stamp}.txt")))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// An editor on a throwaway file holding `text`.
    fn editor(name: &str, text: &str) -> (Editor, PathBuf) {
        let folder = std::env::temp_dir().join(format!("apoeditor-test-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&folder);
        fs::create_dir_all(&folder).unwrap();
        let path = folder.join("config.txt");
        fs::write(&path, text).unwrap();
        let mut editor = Editor::new(folder.join("backups"));
        editor.open(&path, None).unwrap();
        (editor, path)
    }

    const CHAIN: &str = "Preamp: -3 dB\r\nFilter 1: ON PK Fc 100 Hz Gain 2 dB Q 1\r\nCopy: L=R R=L\r\n";

    #[test]
    fn a_whole_drag_is_one_undo_step() {
        let (mut e, _) = editor("drag", CHAIN);
        for gain in [3.0, 4.0, 5.0] {
            e.filter_mut(1).unwrap().gain = gain;
            e.write_live().unwrap();
        }
        assert!(e.commit());
        assert!(!e.commit(), "nothing left to commit");
        assert!(e.undo());
        assert_eq!(e.filter_mut(1).unwrap().gain, 2.0);
        assert!(!e.can_undo());
        assert!(e.redo());
        assert_eq!(e.filter_mut(1).unwrap().gain, 5.0);
    }

    #[test]
    fn a_save_in_the_middle_of_a_gesture_keeps_it_undoable() {
        let (mut e, _) = editor("mid-gesture", CHAIN);
        e.filter_mut(1).unwrap().q = 2.0;
        e.save().unwrap();
        assert!(e.undo());
        assert_eq!(e.filter_mut(1).unwrap().q, 1.0);
    }

    #[test]
    fn saving_backs_the_original_up_once() {
        let (mut e, path) = editor("backup", CHAIN);
        e.toggle(0);
        e.save().unwrap();
        e.toggle(0);
        e.save().unwrap();
        let backups: Vec<_> = fs::read_dir(path.with_file_name("backups")).unwrap().collect();
        assert_eq!(backups.len(), 1);
        assert_eq!(fs::read_to_string(backups[0].as_ref().unwrap().path()).unwrap(), CHAIN);
        assert_eq!(fs::read_to_string(&path).unwrap(), CHAIN);
    }

    #[test]
    fn bypass_silences_processing_and_restores_the_file() {
        let (mut e, path) = editor("bypass", CHAIN);
        e.start_bypass().unwrap();
        let text = fs::read_to_string(&path).unwrap();
        assert!(text.contains("# Preamp: -3 dB") && text.contains("Filter 1: OFF") && text.contains("# Copy:"));
        assert_eq!(e.check_disk(), DiskChange::None, "our own write is not an outside change");
        e.write_live().unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(), text, "no live writes while bypassed");
        assert!(!e.end_bypass().unwrap());
        assert_eq!(fs::read_to_string(&path).unwrap(), CHAIN);
    }

    #[test]
    fn a_bypass_left_on_is_undone_when_the_file_is_opened_again() {
        let (mut e, path) = editor("bypass-crash", CHAIN);
        let backups = path.with_file_name("backups");
        e.start_bypass().unwrap();
        drop(e); // As after a crash: nothing turned it off.
        let other = path.with_file_name("other.txt");
        fs::copy(&path, &other).unwrap();
        let mut e = Editor::new(backups.clone());
        e.open(&other, None).unwrap();
        assert!(!e.recovered, "another file's bypass is not this one's");
        e.open(&path, None).unwrap();
        assert!(e.recovered);
        assert_eq!(fs::read_to_string(&path).unwrap(), CHAIN);
        assert_eq!(e.lines[0].kind, Kind::Preamp(-3.0));
        assert!(!backups.join("before-bypass.txt").exists());
        e.open(&path, None).unwrap();
        assert!(!e.recovered);
    }

    #[test]
    fn opening_another_file_ends_the_bypass_first() {
        let (mut e, path) = editor("bypass-open", CHAIN);
        let other = path.with_file_name("other.txt");
        fs::write(&other, "Preamp: 0 dB\r\n").unwrap();
        e.start_bypass().unwrap();
        e.open(&other, None).unwrap();
        assert_eq!(fs::read_to_string(&path).unwrap(), CHAIN);
        assert_eq!(fs::read_to_string(&other).unwrap(), "Preamp: 0 dB\r\n");
    }

    #[test]
    fn outside_changes_load_unless_there_are_edits() {
        let (mut e, path) = editor("disk", CHAIN);
        fs::write(&path, "Preamp: -9 dB\r\n").unwrap();
        assert_eq!(e.check_disk(), DiskChange::Reloaded);
        assert_eq!(e.lines[0].kind, Kind::Preamp(-9.0));
        assert!(!e.dirty);
        e.toggle(0);
        e.commit();
        fs::write(&path, "Preamp: -1 dB\r\n").unwrap();
        assert_eq!(e.check_disk(), DiskChange::Conflict);
        assert_eq!(e.check_disk(), DiskChange::None);
        assert!(!e.lines[0].enabled, "the unsaved edit survives");
    }

    #[test]
    fn auto_preamp_changes_only_the_main_preamp() {
        let (mut e, _) = editor("preamp", "# Preamp: 5 dB\nPreamp: -3 dB\nChannel: L2\nPreamp: -15 dB\n");
        e.set_preamp(-6.3);
        assert_eq!(serialize(&e.lines), "# Preamp: 5 dB\nPreamp: -6.3 dB\nChannel: L2\nPreamp: -15 dB\n");
        let (mut e, _) = editor("no-preamp", "Copy: L=L\n");
        e.set_preamp(-1.0);
        assert_eq!(serialize(&e.lines), "Preamp: -1 dB\nCopy: L=L\n");
    }

    #[test]
    fn edits_keep_a_valid_selection() {
        let (mut e, _) = editor("rows", CHAIN);
        e.selected = Some(2);
        e.insert(vec![Line::new(Kind::new("filter"))]);
        assert_eq!(e.selected, Some(3));
        e.move_line(3, 0);
        assert!(matches!(e.lines[0].kind, Kind::Filter(_)));
        for _ in 0..6 {
            e.remove(0);
        }
        assert_eq!((e.lines.len(), e.selected), (0, None));
        e.undo();
        assert_eq!(e.lines.len(), 3);
    }
}
