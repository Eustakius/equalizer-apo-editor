//! Where Equalizer APO's configuration and this editor's own files are.

use std::ffi::{OsString, c_void};
use std::os::windows::ffi::OsStringExt;
use std::path::PathBuf;

/// The `config.txt` Equalizer APO reads, if it is installed.
pub fn live_config() -> Option<PathBuf> {
    let folders = [
        registry_value("ConfigPath"),
        registry_value("InstallPath").map(|folder| folder.join("config")),
        Some(PathBuf::from(r"C:\Program Files\EqualizerAPO\config")),
    ];
    folders.into_iter().flatten().map(|folder| folder.join("config.txt")).find(|file| file.is_file())
}

/// The folder the full version also uses. `APOEDITOR_DATA_DIR` overrides it.
pub fn data_dir() -> PathBuf {
    let own = std::env::var_os("LOCALAPPDATA").map(|folder| PathBuf::from(folder).join("ApoEditor"));
    std::env::var_os("APOEDITOR_DATA_DIR").map(PathBuf::from).or(own).unwrap_or_else(|| std::env::temp_dir().join("ApoEditor"))
}

/// A text value Equalizer APO's installer recorded.
fn registry_value(name: &str) -> Option<PathBuf> {
    #[link(name = "advapi32")]
    unsafe extern "system" {
        fn RegGetValueW(
            key: *mut c_void,
            sub_key: *const u16,
            value: *const u16,
            flags: u32,
            kind: *mut u32,
            data: *mut u16,
            size: *mut u32,
        ) -> i32;
    }
    /// Sign-extended, as the Windows headers define it.
    const HKEY_LOCAL_MACHINE: usize = 0x8000_0002_u32 as i32 as isize as usize;
    const TEXT_ONLY: u32 = 0x2;
    const VIEW_64_BIT: u32 = 0x0001_0000;
    let wide = |text: &str| text.encode_utf16().chain([0]).collect::<Vec<u16>>();
    let (key, value) = (wide(r"SOFTWARE\EqualizerAPO"), wide(name));
    let mut data = [0u16; 1024];
    let mut size = size_of_val(&data) as u32;
    // SAFETY: both names end in a zero, and `size` is the buffer's size in
    // bytes. On success it is what was written, including a final zero.
    let status = unsafe {
        RegGetValueW(
            std::ptr::without_provenance_mut(HKEY_LOCAL_MACHINE),
            key.as_ptr(),
            value.as_ptr(),
            TEXT_ONLY | VIEW_64_BIT,
            std::ptr::null_mut(),
            data.as_mut_ptr(),
            &mut size,
        )
    };
    let length = (size as usize / 2).saturating_sub(1);
    (status == 0 && length > 0).then(|| OsString::from_wide(&data[..length]).into())
}
