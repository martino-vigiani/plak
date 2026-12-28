//! Limiter con anticipo sul picco reale (4x). Sotto la soglia è trasparente al bit.
use crate::math::{db_to_lin, kaiser, sinc};

pub const BLOCK: usize = 128;
const TAPS: usize = 48;
const LOOK: usize = 96; // 2 ms
const HALF: usize = LOOK / 2;
pub const LATENCY: usize = LOOK + TAPS / 2;
/// margine per i picchi tra un punto e l'altro della griglia 4x
const MARGIN: f32 = 0.982;
const RING: usize = 256;

pub struct Limiter {
    fir: [[f32; TAPS]; 3],
    hist: [[f32; TAPS]; 2],
    delay: [[f32; RING]; 2],
    w: usize,
    prev_tp: f32,
    // minimo mobile: coda monotona (indice, valore)
    q: [(u32, f32); RING],
    qa: usize,
    qb: usize,
    n: u32,
    env: f32,
    box1: [f32; HALF],
    box2: [f32; HALF],
    bi: usize,
    s1: f64,
    s2: f64,
    /// campioni consecutivi in cui tutto vale 1
    clean: usize,
    krel: f32,
    pub min_gain: f32,
}

impl Limiter {
    pub fn new(sr: f32) -> Limiter {
        let mut fir = [[0.0; TAPS]; 3];
        for (j, h) in fir.iter_mut().enumerate() {
            let frac = (j + 1) as f64 / 4.0;
            let v: Vec<f64> = (0..TAPS)
                .map(|t| {
                    // h[t] pesa x[n - t]; il punto cercato sta a n - TAPS/2 + frac
                    let x = (TAPS / 2) as f64 - frac - t as f64;
                    sinc(x) * kaiser(x / (TAPS as f64 / 2.0), 3.0)
                })
                .collect();
            let s: f64 = v.iter().sum();
            for (h, v) in h.iter_mut().zip(&v) {
                *h = (v / s) as f32;
            }
        }
        let mut l = Limiter {
            fir,
            hist: [[0.0; TAPS]; 2],
            delay: [[0.0; RING]; 2],
            w: 0,
            prev_tp: 0.0,
            q: [(0, 1.0); RING],
            qa: 0,
            qb: 0,
            n: 0,
            env: 1.0,
            box1: [1.0; HALF],
            box2: [1.0; HALF],
            bi: 0,
            s1: 0.0,
            s2: 0.0,
            clean: 0,
            krel: crate::math::onepole(90.0, 1.0, sr),
            min_gain: 1.0,
        };
        l.reset();
        l
    }

    pub fn reset(&mut self) {
        self.hist = [[0.0; TAPS]; 2];
        self.delay = [[0.0; RING]; 2];
        self.prev_tp = 0.0;
        self.calm();
    }
    fn calm(&mut self) {
        self.env = 1.0;
        self.box1 = [1.0; HALF];
        self.box2 = [1.0; HALF];
        self.s1 = HALF as f64;
        self.s2 = HALF as f64;
        self.qa = 0;
        self.qb = 0;
        self.clean = LOOK * 2;
    }

    pub fn process(&mut self, l: &mut [f32; BLOCK], r: &mut [f32; BLOCK], ceiling_db: f32, on: bool) {
        let ceil = db_to_lin(ceiling_db) * MARGIN;
        let mut tp = [0.0f32; BLOCK];
        for (ch, x) in [&*l, &*r].into_iter().enumerate() {
            let mut b = [0.0f32; BLOCK + TAPS];
            b[..TAPS].copy_from_slice(&self.hist[ch]);
            b[TAPS..].copy_from_slice(x);
            self.hist[ch].copy_from_slice(&b[BLOCK..]);
            let m = b.iter().fold(0.0f32, |m, v| m.max(v.abs()));
            if !on || m * 3.3 < ceil {
                continue; // l'interpolazione non può superare la soglia
            }
            // campione al centro: x[n - TAPS/2]
            for i in 0..BLOCK {
                tp[i] = tp[i].max(b[TAPS + i - TAPS / 2].abs());
            }
            for h in &self.fir {
                let mut y = [0.0f32; BLOCK];
                for (t, h) in h.iter().enumerate() {
                    let src = &b[TAPS - t..TAPS - t + BLOCK];
                    for i in 0..BLOCK {
                        y[i] += h * src[i];
                    }
                }
                for i in 0..BLOCK {
                    tp[i] = tp[i].max(y[i].abs());
                }
            }
        }
        let hot = tp.iter().any(|v| *v > ceil) || self.prev_tp > ceil;
        let quiet = !hot && self.clean >= LOOK * 2;
        for i in 0..BLOCK {
            let mut g = 1.0;
            if !quiet {
                // il picco tra m e m+1 vincola entrambi
                let need = tp[i].max(self.prev_tp);
                self.prev_tp = tp[i];
                let want = if need > ceil { ceil / need } else { 1.0 };
                let n = self.n;
                self.n = n.wrapping_add(1);
                while self.qb != self.qa && self.q[(self.qb + RING - 1) % RING].1 >= want {
                    self.qb = (self.qb + RING - 1) % RING;
                }
                self.q[self.qb] = (n, want);
                self.qb = (self.qb + 1) % RING;
                while n.wrapping_sub(self.q[self.qa].0) > LOOK as u32 {
                    self.qa = (self.qa + 1) % RING;
                }
                let floor = self.q[self.qa].1;
                self.env = if floor < self.env { floor } else { self.env + self.krel * (floor - self.env) };
                if floor == 1.0 && self.env > 0.999_999 {
                    self.env = 1.0;
                }
                self.s1 += (self.env - self.box1[self.bi]) as f64;
                self.box1[self.bi] = self.env;
                let a = (self.s1 / HALF as f64) as f32;
                self.s2 += (a - self.box2[self.bi]) as f64;
                self.box2[self.bi] = a;
                self.bi = (self.bi + 1) % HALF;
                g = ((self.s2 / HALF as f64) as f32).min(1.0);
                self.clean = if self.env == 1.0 && want == 1.0 { self.clean + 1 } else { 0 };
                if self.clean == LOOK * 2 {
                    self.calm();
                    g = 1.0;
                }
            }
            self.min_gain = self.min_gain.min(g);
            let rd = (self.w + RING - LATENCY) % RING;
            for (d, x) in self.delay.iter_mut().zip([&mut l[i], &mut r[i]]) {
                d[self.w] = *x;
                *x = d[rd] * g;
            }
            self.w = (self.w + 1) % RING;
        }
        if quiet {
            self.prev_tp = tp[BLOCK - 1];
        }
    }
}
