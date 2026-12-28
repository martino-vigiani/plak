//! ABI C del motore di Plak (vedi README.md). La stessa per wasm e dylib.
pub mod chain;
pub mod engine;
pub mod fx;
pub mod json;
pub mod limiter;
pub mod math;
#[cfg(not(target_arch = "wasm32"))]
pub mod musica;
pub mod params;
pub mod pool;
pub mod spec;
pub mod spectrum;
pub mod track;

use engine::Engine;
use std::slice::from_raw_parts as slice;
use track::BLOCK;

pub const VERSION: u32 = 1;

/// Risultato di `oe_compile`: parole pronte oppure messaggio d'errore.
pub struct Compiled {
    words: Vec<f64>,
    error: String,
}

#[no_mangle]
pub extern "C" fn oe_version() -> u32 {
    VERSION
}
#[no_mangle]
pub extern "C" fn oe_alloc(bytes: usize) -> *mut u8 {
    Box::into_raw(vec![0u64; bytes.div_ceil(8).max(1)].into_boxed_slice()) as *mut u8
}
/// # Safety
/// `p` viene da `oe_alloc` con gli stessi byte.
#[no_mangle]
pub unsafe extern "C" fn oe_dealloc(p: *mut u8, bytes: usize) {
    drop(Box::from_raw(std::ptr::slice_from_raw_parts_mut(p as *mut u64, bytes.div_ceil(8).max(1))));
}
/// # Safety
/// `p` punta a `n` byte leggibili.
#[no_mangle]
pub unsafe extern "C" fn oe_id(p: *const u8, n: usize) -> f64 {
    math::id53(slice(p, n)) as f64
}

/// # Safety
/// `p` punta a `n` byte di JSON.
#[no_mangle]
pub unsafe extern "C" fn oe_compile(p: *const u8, n: usize, sr: f64) -> *mut Compiled {
    let (words, error) = match spec::compile(slice(p, n), sr) {
        Ok(w) => (w, String::new()),
        Err(e) => (Vec::new(), e),
    };
    Box::into_raw(Box::new(Compiled { words, error }))
}
#[no_mangle]
pub extern "C" fn oe_compiled_ptr(c: &Compiled) -> *const f64 {
    c.words.as_ptr()
}
/// Numero di parole; 0 = errore, da leggere con `oe_error_*`.
#[no_mangle]
pub extern "C" fn oe_compiled_len(c: &Compiled) -> usize {
    c.words.len()
}
#[no_mangle]
pub extern "C" fn oe_error_ptr(c: &Compiled) -> *const u8 {
    c.error.as_ptr()
}
#[no_mangle]
pub extern "C" fn oe_error_len(c: &Compiled) -> usize {
    c.error.len()
}
/// # Safety
/// `c` viene da `oe_compile`.
#[no_mangle]
pub unsafe extern "C" fn oe_compiled_free(c: *mut Compiled) {
    drop(Box::from_raw(c));
}

#[no_mangle]
pub extern "C" fn oe_new(sr: f64) -> *mut Engine {
    Box::into_raw(Box::new(Engine::new(sr as f32)))
}
/// # Safety
/// `e` viene da `oe_new`.
#[no_mangle]
pub unsafe extern "C" fn oe_free(e: *mut Engine) {
    drop(Box::from_raw(e));
}
/// # Safety
/// `p` punta a `n` f64 prodotti da `oe_compile`.
#[no_mangle]
pub unsafe extern "C" fn oe_apply(e: &mut Engine, p: *const f64, n: usize) -> i32 {
    e.apply(slice(p, n)) as i32
}

/// Frame; NaN = da dove si trova.
#[no_mangle]
pub extern "C" fn oe_play(e: &mut Engine, from: f64) {
    e.play(from.is_finite().then_some(from as i64));
}
#[no_mangle]
pub extern "C" fn oe_pause(e: &mut Engine) {
    e.pause();
}
#[no_mangle]
pub extern "C" fn oe_seek(e: &mut Engine, to: f64) {
    e.seek(to as i64);
}
/// `end <= start` toglie il loop.
#[no_mangle]
pub extern "C" fn oe_loop(e: &mut Engine, start: f64, end: f64) {
    e.set_loop((end > start).then_some((start as i64, end as i64)));
}
#[no_mangle]
pub extern "C" fn oe_start_exact(e: &mut Engine, pos: f64, end: f64) {
    e.start_exact(pos as i64, end as i64);
}
#[no_mangle]
pub extern "C" fn oe_preroll(e: &Engine) -> usize {
    e.preroll()
}
/// Etichetta riportata negli eventi successivi.
#[no_mangle]
pub extern "C" fn oe_tag(e: &mut Engine, tag: f64) {
    e.tag = tag;
}

/// `track` 0 = master, `fx` 0 = la traccia stessa ("gainDb", "pan"). 1 se il parametro esiste.
/// # Safety
/// `name` punta a `n` byte.
#[no_mangle]
pub unsafe extern "C" fn oe_set_param(e: &mut Engine, track: f64, fx: f64, name: *const u8, n: usize, v: f64) -> i32 {
    std::str::from_utf8(slice(name, n)).is_ok_and(|s| e.set_param(track as u64, fx as u64, s, v as f32)) as i32
}

/// Pezzi da procurare, in ordine d'urgenza; `lookahead` in frame, 0 = predefinito.
#[no_mangle]
pub extern "C" fn oe_plan(e: &mut Engine, lookahead: f64) -> usize {
    e.plan(if lookahead > 0.0 { lookahead as i64 } else { engine::LOOKAHEAD })
}
#[no_mangle]
pub extern "C" fn oe_requests(e: &Engine) -> *const f64 {
    e.requests.as_ptr()
}
#[no_mangle]
pub extern "C" fn oe_chunk_frames() -> usize {
    pool::CHUNK
}
/// Dove scrivere il pezzo (stereo interlacciato); nullo se non serve più.
#[no_mangle]
pub extern "C" fn oe_chunk_ptr(e: &mut Engine, asset: f64, chunk: u32) -> *mut f32 {
    e.pool.target(asset as u64, chunk).map_or(std::ptr::null_mut(), |s| s.as_mut_ptr())
}
#[no_mangle]
pub extern "C" fn oe_chunk_ready(e: &mut Engine, asset: f64, chunk: u32, frames: usize) {
    e.chunk_ready(asset as u64, chunk, frames);
}

#[no_mangle]
pub extern "C" fn oe_forget(e: &mut Engine, asset: f64) {
    e.pool.forget(asset as u64);
}

/// Un blocco da 128 frame, da leggere in `oe_out` (128 L, poi 128 R).
#[no_mangle]
pub extern "C" fn oe_process(e: &mut Engine) {
    e.process();
}
#[no_mangle]
pub extern "C" fn oe_out(e: &Engine) -> *const f32 {
    e.out.as_ptr() as *const f32
}
/// `blocks` blocchi interlacciati in `out`.
/// # Safety
/// `out` ha spazio per blocks * 256 f32.
#[no_mangle]
pub unsafe extern "C" fn oe_render(e: &mut Engine, out: *mut f32, blocks: usize) {
    let out = std::slice::from_raw_parts_mut(out, blocks * BLOCK * 2);
    for b in out.chunks_exact_mut(BLOCK * 2) {
        e.process();
        for (o, (l, r)) in b.chunks_exact_mut(2).zip(e.out[0].iter().zip(&e.out[1])) {
            o[0] = *l;
            o[1] = *r;
        }
    }
}

/// Ritardo totale in frame tra testina e uscita.
#[no_mangle]
pub extern "C" fn oe_latency(e: &Engine) -> usize {
    e.latency()
}
/// Stato in `out` (almeno 72 f64): frame, posizione, in riproduzione, in attesa, fermate a fine brano,
/// ritardo, a riposo, n eventi, poi per evento: frame, posizione, corre, etichetta. Svuota gli eventi.
/// # Safety
/// `out` ha spazio per 72 f64.
#[no_mangle]
pub unsafe extern "C" fn oe_state(e: &mut Engine, out: *mut f64) {
    let o = std::slice::from_raw_parts_mut(out, 72);
    o[..8].copy_from_slice(&[
        e.frame as f64,
        e.pos as f64,
        e.playing as u8 as f64,
        e.waiting as u8 as f64,
        e.ended as f64,
        e.latency() as f64,
        e.idle as u8 as f64,
        e.n_events as f64,
    ]);
    for (o, ev) in o[8..].chunks_exact_mut(4).zip(&e.events[..e.n_events]) {
        o.copy_from_slice(&[ev.frame, ev.pos, ev.rolling, ev.tag]);
    }
    e.n_events = 0;
}
/// Meter: master (picco L, R, rms, riduzione dB), poi 3 f32 per traccia nell'ordine del progetto. Torna quante tracce.
/// # Safety
/// `out` ha spazio per `cap` f32.
#[no_mangle]
pub unsafe extern "C" fn oe_meters(e: &Engine, out: *mut f32, cap: usize) -> usize {
    let o = std::slice::from_raw_parts_mut(out, cap);
    let n = e.shown.min(cap.saturating_sub(4) / 3);
    if cap >= 4 {
        o[..4].copy_from_slice(&[e.peak[0], e.peak[1], e.ms.sqrt(), e.reduction]);
    }
    for (o, t) in o[4.min(cap)..].chunks_exact_mut(3).zip(e.tracks[..n].iter().flatten()) {
        o.copy_from_slice(&[t.peak[0], t.peak[1], t.ms.sqrt()]);
    }
    n
}
/// 64 bande logaritmiche 30 Hz - 18 kHz, 0..1.
/// # Safety
/// `out` ha spazio per 64 f32.
#[no_mangle]
pub unsafe extern "C" fn oe_spectrum(e: &mut Engine, out: *mut f32) {
    e.spectrum.read(std::slice::from_raw_parts_mut(out, spectrum::BANDS));
}
/// Byte di PCM residenti.
#[no_mangle]
pub extern "C" fn oe_pool_bytes(e: &Engine) -> usize {
    e.pool.bytes()
}
