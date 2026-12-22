//! Frequency response of convolution impulse responses.
//!
//! An IR is read once, transformed with a radix-2 FFT and cached by file
//! version. `load` blocks, so the UI calls it from a worker thread and uses
//! `cached` while drawing.

use crate::dsp::Complex;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::SystemTime;

/// Longest IR that is analysed; anything after ~5 s at 48 kHz is dropped.
const MAX_SAMPLES: usize = 1 << 18;
const MAX_FFT: usize = 1 << 19;

/// One-sided spectra of every channel of an impulse response.
pub struct Spectra {
    rate: u32,
    size: usize,
    bins: Vec<Vec<Complex>>,
}

impl Spectra {
    /// The channel's spectrum at one physical frequency. Mapped with the IR's
    /// own rate, so it holds when the device runs at another one.
    pub fn at(&self, channel: usize, freq: f64) -> Complex {
        let spectrum = &self.bins[channel % self.bins.len()];
        let position = freq * self.size as f64 / self.rate as f64;
        let index = position as usize;
        if index + 1 >= spectrum.len() {
            return spectrum[spectrum.len() - 1];
        }
        let fraction = position - index as f64;
        spectrum[index] * (1.0 - fraction) + spectrum[index + 1] * fraction
    }

    pub fn from_samples(rate: u32, channels: &[Vec<f64>]) -> Spectra {
        let longest = channels.iter().map(Vec::len).max().unwrap_or(1);
        // Zero-pad to at least rate/4 so bins are ~4 Hz apart at the low end.
        let size = next_power(longest).max(next_power(rate as usize / 4)).min(MAX_FFT);
        let bins = channels
            .iter()
            .map(|samples| {
                let mut buffer: Vec<Complex> = samples.iter().take(size).map(|s| Complex::new(*s, 0.0)).collect();
                buffer.resize(size, Complex::ZERO);
                fft(&mut buffer);
                buffer.truncate(size / 2 + 1);
                buffer
            })
            .collect();
        Spectra { rate, size, bins }
    }
}

fn next_power(value: usize) -> usize {
    value.max(2).next_power_of_two()
}

/// In-place radix-2 FFT; the length must be a power of two.
fn fft(values: &mut [Complex]) {
    let n = values.len();
    let shift = usize::BITS - n.trailing_zeros();
    for i in 0..n {
        let j = i.reverse_bits() >> shift;
        if i < j {
            values.swap(i, j);
        }
    }
    let twiddles: Vec<Complex> =
        (0..n / 2).map(|k| Complex::unit(-std::f64::consts::TAU * k as f64 / n as f64)).collect();
    let mut length = 2;
    while length <= n {
        let half = length / 2;
        let stride = n / length;
        for block in values.chunks_exact_mut(length) {
            let (low, high) = block.split_at_mut(half);
            for k in 0..half {
                let t = high[k] * twiddles[k * stride];
                high[k] = low[k] - t;
                low[k] = low[k] + t;
            }
        }
        length *= 2;
    }
}

/// Sample rate and per-channel samples of a PCM or float WAV.
fn read_wav(path: &Path) -> Result<(u32, Vec<Vec<f64>>), String> {
    let data = std::fs::read(path).map_err(|e| e.to_string())?;
    if data.len() < 12 || &data[..4] != b"RIFF" || &data[8..12] != b"WAVE" {
        return Err("not a RIFF/WAVE file".into());
    }
    let u16_at = |b: &[u8], at: usize| u16::from_le_bytes([b[at], b[at + 1]]);
    let u32_at = |b: &[u8], at: usize| u32::from_le_bytes([b[at], b[at + 1], b[at + 2], b[at + 3]]);
    let (mut fmt, mut payload) = (None, None);
    let mut offset = 12usize;
    while offset + 8 <= data.len() {
        let size = u32_at(&data, offset + 4) as usize;
        let body = &data[offset + 8..(offset + 8 + size).min(data.len())];
        match &data[offset..offset + 4] {
            b"fmt " => fmt = Some(body),
            b"data" => payload = Some(body),
            _ => {}
        }
        offset += 8 + size + (size & 1);
    }
    let (Some(fmt), Some(payload)) = (fmt.filter(|f| f.len() >= 16), payload) else {
        return Err("missing fmt or data chunk".into());
    };
    let mut format = u16_at(fmt, 0);
    let channels = u16_at(fmt, 2) as usize;
    let rate = u32_at(fmt, 4);
    let align = u16_at(fmt, 12) as usize;
    let bits = u16_at(fmt, 14);
    if format == 0xFFFE && fmt.len() >= 26 {
        // The real format is the first two bytes of the sub-format GUID.
        format = u16_at(fmt, 24);
    }
    if channels < 1 || align < 1 || rate < 1 {
        return Err("invalid channel layout".into());
    }
    let frames = (payload.len() / align).min(MAX_SAMPLES);
    let samples = decode(&payload[..frames * align], format, bits)?;
    let split = (0..channels).map(|c| samples.iter().skip(c).step_by(channels).copied().collect()).collect();
    Ok((rate, split))
}

fn decode(payload: &[u8], format: u16, bits: u16) -> Result<Vec<f64>, String> {
    const FULL: f64 = 2147483648.0;
    Ok(match (format, bits) {
        (3, 32) => payload.chunks_exact(4).map(|b| f32::from_le_bytes(b.try_into().unwrap()) as f64).collect(),
        (3, 64) => payload.chunks_exact(8).map(|b| f64::from_le_bytes(b.try_into().unwrap())).collect(),
        (1, 8) => payload.iter().map(|b| (*b as f64 - 128.0) / 128.0).collect(),
        (1, 16) => payload.chunks_exact(2).map(|b| i16::from_le_bytes([b[0], b[1]]) as f64 / 32768.0).collect(),
        (1, 24) => payload.chunks_exact(3).map(|b| i32::from_le_bytes([0, b[0], b[1], b[2]]) as f64 / FULL).collect(),
        (1, 32) => payload.chunks_exact(4).map(|b| i32::from_le_bytes(b.try_into().unwrap()) as f64 / FULL).collect(),
        _ => return Err(format!("unsupported WAV format {format} / {bits}-bit")),
    })
}

// ---------------------------------------------------------------------------
// Cache
// ---------------------------------------------------------------------------
type Key = (PathBuf, SystemTime, u64);

fn cache() -> &'static Mutex<HashMap<Key, Arc<Spectra>>> {
    static CACHE: OnceLock<Mutex<HashMap<Key, Arc<Spectra>>>> = OnceLock::new();
    CACHE.get_or_init(Default::default)
}

fn key(path: &Path) -> Option<Key> {
    let meta = std::fs::metadata(path).ok()?;
    Some((std::path::absolute(path).ok()?, meta.modified().ok()?, meta.len()))
}

/// The spectra, if `load` has already processed this exact file version.
pub fn cached(path: &Path) -> Option<Arc<Spectra>> {
    cache().lock().unwrap().get(&key(path)?).cloned()
}

/// Read and transform an IR (blocking).
pub fn load(path: &Path) -> Result<Arc<Spectra>, String> {
    let key = key(path).ok_or("cannot read the file")?;
    if let Some(hit) = cache().lock().unwrap().get(&key) {
        return Ok(hit.clone());
    }
    let (rate, channels) = read_wav(path)?;
    let spectra = Arc::new(Spectra::from_samples(rate, &channels));
    cache().lock().unwrap().insert(key, spectra.clone());
    Ok(spectra)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_impulse_is_flat_and_a_delay_only_turns_the_phase() {
        let mut late = vec![0.0; 1000];
        late[48] = 1.0;
        let spectra = Spectra::from_samples(48000, &[vec![1.0], late]);
        for freq in [20.0, 1000.0, 20000.0] {
            assert!((spectra.at(0, freq).abs() - 1.0).abs() < 1e-9);
        }
        // 48 samples is 1 ms: a full turn at 1 kHz, half a turn at 500 Hz.
        assert!((spectra.at(1, 1000.0).re - 1.0).abs() < 0.02);
        assert!((spectra.at(1, 500.0).re + 1.0).abs() < 0.02);
    }
}
