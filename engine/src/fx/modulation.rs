//! Chorus e tremolo.
use super::{Block, Ctx};
use crate::math::{flush, onepole, sin_turn};
use crate::params::{Params, CTL};

const N: usize = 4096;
/// (fase, velocità relativa, base in ms): tre voci, L e R sfasati di un quarto.
const VOICES: [(f32, f32, f32); 3] = [(0.0, 1.0, 9.0), (0.37, 0.83, 13.5), (0.71, 1.19, 18.0)];

pub struct Chorus {
    buf: [Vec<f32>; 2],
    w: usize,
    ph: [f32; 3],
    dl: [[f32; 3]; 2], // ritardo corrente per canale e voce
    primed: bool,
}

impl Chorus {
    pub fn new(_sr: f32) -> Self {
        Chorus { buf: [vec![0.0; N], vec![0.0; N]], w: 0, ph: VOICES.map(|v| v.0), dl: [[0.0; 3]; 2], primed: false }
    }
    pub fn reset(&mut self) {
        self.buf.iter_mut().for_each(|b| b.fill(0.0));
        self.ph = VOICES.map(|v| v.0);
        self.primed = false;
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        let [rate, depth, mix, ..] = p.cur;
        let ms = cx.sr * 0.001;
        // ampiezza legata alla velocità: la deviazione di intonazione resta musicale (~18 cent al massimo)
        let amp = (depth * 1.7 / rate.max(0.35)).min(7.0) * ms;
        for v in 0..3 {
            self.ph[v] = (self.ph[v] + rate * VOICES[v].1 * CTL as f32 / cx.sr).fract();
        }
        let (m0, dm) = (p.prev[2], (mix - p.prev[2]) / CTL as f32);
        for (ch, x) in [l, r].into_iter().enumerate() {
            let buf = &mut self.buf[ch][..N];
            for i in 0..CTL {
                buf[(self.w + i) & (N - 1)] = x[i];
            }
            let mut wet = [0.0f32; CTL];
            for v in 0..3 {
                let ph = (self.ph[v] + 0.25 * ch as f32).fract();
                let to = VOICES[v].2 * ms + amp * sin_turn(ph) + 8.0;
                let from = if self.primed { self.dl[ch][v] } else { to };
                self.dl[ch][v] = to;
                let d = (to - from) / CTL as f32;
                for (i, o) in wet.iter_mut().enumerate() {
                    let t = from + d * (i + 1) as f32;
                    let k = t as usize;
                    *o += hermite(buf, self.w + i + N - k, t - k as f32, N - 1);
                }
            }
            for i in 0..CTL {
                let m = m0 + dm * (i + 1) as f32;
                // a metà mix: diretto pieno e tre voci scorrelate a -3 dB complessivi
                x[i] = x[i] * (1.0 - 0.5 * m) + wet[i] * 0.45 * m;
            }
        }
        self.primed = true;
        self.w = (self.w + CTL) & (N - 1);
    }
}

/// Lettura cubica: `at` indice intero del ritardo k, `f` parte frazionaria verso il passato.
#[inline(always)]
pub fn hermite(b: &[f32], at: usize, f: f32, mask: usize) -> f32 {
    let (y0, y1, y2, y3) = (b[(at + 1) & mask], b[at & mask], b[(at - 1) & mask], b[(at - 2) & mask]);
    let c1 = 0.5 * (y2 - y0);
    let c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3;
    let c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2);
    ((c3 * f + c2) * f + c1) * f + y1
}

pub struct Tremolo {
    ph: f64,
    g: f32,
}
impl Tremolo {
    pub fn new() -> Self {
        Tremolo { ph: 0.0, g: 1.0 }
    }
    pub fn reset(&mut self) {
        *self = Self::new();
    }
    pub fn locate(&mut self, s: f64, p: &Params) {
        self.ph = (s * p.cur[0] as f64).rem_euclid(1.0);
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        let step = p.cur[0] as f64 / cx.sr as f64;
        let k = onepole(2.0, 1.0, cx.sr);
        for i in 0..CTL {
            // il filtro sul gain rende innocuo il salto di fase dopo un seek
            let want = 1.0 - p.cur[1] * 0.5 * (1.0 - sin_turn(((self.ph + 0.25).fract()) as f32));
            self.g = flush(self.g + k * (want - self.g));
            l[i] *= self.g;
            r[i] *= self.g;
            self.ph += step;
            if self.ph >= 1.0 {
                self.ph -= 1.0;
            }
        }
    }
}
