//! Banco di prova: fa da host al motore, con asset in memoria.
#![allow(dead_code)]
use plak_engine::engine::Engine;
use plak_engine::math::id53;
use plak_engine::pool::CHUNK;
use plak_engine::spec::compile;
use std::collections::HashMap;

pub const SR: f64 = 48_000.0;
pub type Pcm = Vec<[f32; 2]>;

pub struct Bench {
    pub e: Engine,
    pub assets: HashMap<u64, Pcm>,
    /// se falso i pezzi non arrivano (buco di rete)
    pub online: bool,
}

impl Bench {
    pub fn new(assets: Vec<(&str, Pcm)>) -> Bench {
        Bench { e: Engine::new(SR as f32), assets: assets.into_iter().map(|(k, v)| (id53(k.as_bytes()), v)).collect(), online: true }
    }
    pub fn load(&mut self, json: &str) {
        let w = compile(json.as_bytes(), SR).expect("progetto");
        assert!(self.e.apply(&w));
        self.pump();
    }
    pub fn pump(&mut self) {
        if !self.online {
            self.e.plan(65_536);
            return;
        }
        let n = self.e.plan(65_536);
        for i in 0..n {
            let (a, c) = (self.e.requests[2 * i] as u64, self.e.requests[2 * i + 1] as u32);
            let src = &self.assets[&a];
            if let Some(d) = self.e.pool.target(a, c) {
                let src = src.get(c as usize * CHUNK..).unwrap_or(&[]);
                let n = src.len().min(CHUNK);
                d.chunks_exact_mut(2).zip(src).for_each(|(d, f)| d.copy_from_slice(f));
                self.e.chunk_ready(a, c, n);
            }
        }
    }
    pub fn run(&mut self, frames: usize) -> Pcm {
        let mut out = Vec::with_capacity(frames + 128);
        while out.len() < frames {
            self.pump();
            self.e.process();
            out.extend((0..128).map(|i| [self.e.out[0][i], self.e.out[1][i]]));
        }
        out
    }
    /// Come il mixdown: da `start`, ritardo già tolto.
    pub fn exact(&mut self, start: i64, frames: usize) -> Pcm {
        let pre = self.e.preroll();
        let lat = self.e.latency() + pre;
        self.e.start_exact(start - pre as i64, i64::MAX);
        let mut o = self.run(frames + lat);
        o.drain(..lat);
        o.truncate(frames);
        o
    }
}

pub fn sine(f: f64, amp: f32, secs: f64) -> Pcm {
    (0..(secs * SR) as usize).map(|i| [amp * (std::f64::consts::TAU * f * i as f64 / SR).sin() as f32; 2]).collect()
}
pub fn noise(seed: u32, amp: f32, secs: f64) -> Pcm {
    let mut s = seed.wrapping_mul(2654435761) | 1;
    let mut n = || {
        s ^= s << 13;
        s ^= s >> 17;
        s ^= s << 5;
        amp * (s as f32 / u32::MAX as f32 * 2.0 - 1.0)
    };
    (0..(secs * SR) as usize).map(|_| [n(), n()]).collect()
}
pub fn impulse(secs: f64) -> Pcm {
    let mut v = vec![[0.0; 2]; (secs * SR) as usize];
    v[0] = [1.0; 2];
    v
}
pub fn clip(id: &str, asset: &str, start: f64, off: f64, dur: f64, extra: &str) -> String {
    format!(r#"{{"id":"{id}","assetId":"{asset}","start":{start},"offset":{off},"duration":{dur}{extra}}}"#)
}
pub fn track(id: &str, clips: &str, extra: &str) -> String {
    format!(r#"{{"id":"{id}","clips":[{clips}]{extra}}}"#)
}
/// Master neutro, senza limiter.
pub fn project(tracks: &[String]) -> String {
    project_m(tracks, r#""limiter":false"#)
}
pub fn project_m(tracks: &[String], master: &str) -> String {
    format!(r#"{{"id":"p","name":"è \"prova\" 🎹","duration":30,"master":{{{master}}},"tracks":[{}]}}"#, tracks.join(","))
}
pub fn fx(id: &str, kind: &str, params: &str) -> String {
    format!(r#"{{"id":"{id}","type":"{kind}","enabled":true,"params":{{{params}}}}}"#)
}

pub fn db(x: f64) -> f64 {
    20.0 * x.max(1e-30).log10()
}
pub fn rms(x: &[[f32; 2]], ch: usize) -> f64 {
    (x.iter().map(|f| (f[ch] as f64).powi(2)).sum::<f64>() / x.len() as f64).sqrt()
}
pub fn peak(x: &[[f32; 2]]) -> f64 {
    x.iter().flatten().fold(0.0, |m, v| m.max(v.abs() as f64))
}
/// Ampiezza della componente a `f` (Goertzel con finestra di Hann).
pub fn tone(x: &[[f32; 2]], ch: usize, f: f64) -> f64 {
    let n = x.len() as f64;
    let (mut re, mut im, mut ws) = (0.0, 0.0, 0.0);
    for (i, v) in x.iter().enumerate() {
        let w = 0.5 - 0.5 * (std::f64::consts::TAU * i as f64 / n).cos();
        let a = std::f64::consts::TAU * f * i as f64 / SR;
        re += w * v[ch] as f64 * a.cos();
        im += w * v[ch] as f64 * a.sin();
        ws += w;
    }
    2.0 * (re * re + im * im).sqrt() / ws
}
/// Risposta all'impulso a frequenza f.
pub fn response(ir: &[[f32; 2]], f: f64) -> f64 {
    let (mut re, mut im) = (0.0, 0.0);
    for (i, v) in ir.iter().enumerate() {
        let a = std::f64::consts::TAU * f * i as f64 / SR;
        re += v[0] as f64 * a.cos();
        im -= v[0] as f64 * a.sin();
    }
    (re * re + im * im).sqrt()
}
/// Clic: energia di picco sopra ~6 kHz (due passa-alto del quarto ordine), in dBFS.
pub fn click(x: &[[f32; 2]]) -> f64 {
    let w = std::f64::consts::TAU * 6000.0 / SR;
    // la registrazione può cominciare a metà di un seno: si entra piano, per misurare solo il motore
    let ramp = |i: usize| if x[0][0] == 0.0 { 1.0 } else { 0.5 - 0.5 * (std::f64::consts::PI * (i as f64 / 2000.0).min(1.0)).cos() };
    let mut y: Vec<f64> = x.iter().enumerate().map(|(i, f)| f[0] as f64 * ramp(i)).collect();
    for q in [0.541_196_1, 1.306_563, 0.541_196_1, 1.306_563] {
        let (a, c) = (w.sin() / (2.0 * q), w.cos());
        let (b0, b1, a0, a1, a2) = ((1.0 + c) / 2.0, -(1.0 + c), 1.0 + a, -2.0 * c, 1.0 - a);
        let (mut x1, mut x2, mut y1, mut y2) = (0.0, 0.0, 0.0, 0.0);
        for v in &mut y {
            let o = (b0 * *v + b1 * x1 + b0 * x2 - a1 * y1 - a2 * y2) / a0;
            (x2, x1, y2, y1) = (x1, *v, y1, o);
            *v = o;
        }
    }
    db(y.iter().fold(0.0, |m, v| m.max(v.abs())))
}
