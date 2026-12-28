//! Spettro del master: FFT reale da 4096 punti su 64 bande logaritmiche, 0..1.
use crate::math::log2;
use std::f64::consts::TAU;

const N: usize = 4096;
const H: usize = N / 2;
pub const BANDS: usize = 64;

pub struct Spectrum {
    ring: [f32; N],
    w: usize,
    win: Vec<f32>,
    tw: Vec<[f32; 2]>, // e^{-2πik/N}
    re: Vec<f32>,
    im: Vec<f32>,
    edges: [f32; BANDS + 1], // in bin
}

impl Spectrum {
    pub fn new(sr: f32) -> Self {
        Spectrum {
            ring: [0.0; N],
            w: 0,
            win: (0..N).map(|i| (0.5 - 0.5 * (TAU * i as f64 / N as f64).cos()) as f32).collect(),
            tw: (0..H).map(|k| { let a = -TAU * k as f64 / N as f64; [a.cos() as f32, a.sin() as f32] }).collect(),
            re: vec![0.0; H],
            im: vec![0.0; H],
            edges: std::array::from_fn(|i| (30.0 * 600f64.powf(i as f64 / BANDS as f64) * N as f64 / sr as f64) as f32),
        }
    }
    pub fn push(&mut self, l: &[f32], r: &[f32]) {
        for (a, b) in l.iter().zip(r) {
            self.ring[self.w] = 0.5 * (a + b);
            self.w = (self.w + 1) % N;
        }
    }
    pub fn read(&mut self, out: &mut [f32]) {
        let bits = H.trailing_zeros();
        for i in 0..H {
            let j = (i as u32).reverse_bits() as usize >> (32 - bits);
            let at = |k: usize| self.ring[(self.w + k) % N] * self.win[k];
            self.re[j] = at(2 * i);
            self.im[j] = at(2 * i + 1);
        }
        let mut len = 1;
        while len < H {
            let stride = H / len; // passo nella tabella da N
            for s in (0..H).step_by(2 * len) {
                for k in 0..len {
                    let [c, d] = self.tw[k * stride];
                    let (a, b) = (s + k, s + k + len);
                    let (x, y) = (self.re[b] * c - self.im[b] * d, self.re[b] * d + self.im[b] * c);
                    self.re[b] = self.re[a] - x;
                    self.im[b] = self.im[a] - y;
                    self.re[a] += x;
                    self.im[a] += y;
                }
            }
            len *= 2;
        }
        // potenza del bin k, scala: seno a fondo scala = 1
        let power = |k: usize| {
            let (m, [c, d]) = ((H - k) % H, self.tw[k]);
            let (er, ei) = (0.5 * (self.re[k] + self.re[m]), 0.5 * (self.im[k] - self.im[m]));
            let (or, oi) = (0.5 * (self.im[k] + self.im[m]), -0.5 * (self.re[k] - self.re[m]));
            let (x, y) = (er + or * c - oi * d, ei + or * d + oi * c);
            (x * x + y * y) * (16.0 / (N * N) as f32)
        };
        for (i, o) in out.iter_mut().enumerate().take(BANDS) {
            let (a, b) = (self.edges[i], self.edges[i + 1]);
            let p = if b - a < 1.5 {
                let (k, f) = (a as usize, a.fract());
                power(k) * (1.0 - f) + power(k + 1) * f
            } else {
                (a as usize..=(b as usize).min(H - 1)).map(power).fold(0.0, f32::max)
            };
            // 3 dB per ottava di compensazione: la musica riempie il grafico in modo uniforme
            let hz = (a + b) * 0.5 * 48000.0 / N as f32;
            *o = ((3.0103 * log2(p + 1e-12) + 3.0 * log2(hz / 1000.0) + 78.0) / 72.0).clamp(0.0, 1.0);
        }
    }
}
