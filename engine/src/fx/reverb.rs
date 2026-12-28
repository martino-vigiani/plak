//! Riverbero: riflessioni precoci + rete a 16 linee (matrice di Hadamard) con diffusori dentro il giro,
//! decadimento per bande e lenta modulazione su metà delle linee. Le uscite L e R sono combinazioni
//! ortogonali delle stesse linee: in mono non si cancellano.
use super::delay::Tap;
use super::Block;
use crate::math::{flush, onepole, sin_quarter, sin_turn};
use crate::params::{Params, CTL};
use std::f64::consts::TAU;

const LINES: usize = 16;

struct Space {
    /// lunghezza delle linee e dei diffusori nel giro, ms (min, max)
    line: (f64, f64),
    loop_ap: (f64, f64),
    /// diffusori d'ingresso, ms
    diff: [f64; 4],
    diff_g: f32,
    /// riflessioni precoci: finestra in ms, livello, livello della coda
    early: (f64, f64),
    early_gain: f32,
    late_gain: f32,
    /// quanto durano i bassi rispetto ai medi, e sotto quale frequenza
    bass: (f64, f32),
    /// taglio dei bassi e degli acuti in ingresso, Hz
    cut: (f32, f32),
    /// limite dell'aria: durata massima a 5 kHz, s
    air: f64,
    depth: f32,
}

const SPACES: [Space; 4] = [
    // stanza
    Space {
        line: (12.0, 47.0), loop_ap: (2.3, 7.9), diff: [1.1, 1.9, 3.1, 4.7], diff_g: 0.62,
        early: (2.0, 24.0), early_gain: 0.75, late_gain: 0.85, bass: (1.0, 200.0), cut: (70.0, 14000.0), air: 9.0, depth: 2.5,
    },
    // sala
    Space {
        line: (31.0, 83.0), loop_ap: (4.1, 12.7), diff: [3.6, 4.8, 9.3, 12.8], diff_g: 0.68,
        early: (7.0, 78.0), early_gain: 0.45, late_gain: 1.0, bass: (1.15, 220.0), cut: (35.0, 11500.0), air: 4.0, depth: 6.0,
    },
    // piastra: densa da subito, brillante, senza riflessioni distinte
    Space {
        line: (13.0, 59.0), loop_ap: (4.1, 12.7), diff: [2.3, 3.7, 5.9, 8.3], diff_g: 0.72,
        early: (1.0, 8.0), early_gain: 0.12, late_gain: 1.0, bass: (0.9, 180.0), cut: (90.0, 17000.0), air: 12.0, depth: 7.0,
    },
    // cattedrale: attacco lento, bassi che restano, aria che assorbe gli acuti
    Space {
        line: (61.0, 149.0), loop_ap: (9.1, 27.0), diff: [8.9, 14.3, 23.9, 37.0], diff_g: 0.7,
        early: (19.0, 190.0), early_gain: 0.22, late_gain: 1.05, bass: (1.2, 260.0), cut: (18.0, 9000.0), air: 3.4, depth: 7.0,
    },
];

/// Memoria circolare letta e scritta a blocchi interi.
struct Ring {
    b: Vec<f32>,
}
impl Ring {
    fn new(len: usize) -> Ring {
        Ring { b: vec![0.0; (len + 2 * CTL + 8).next_power_of_two()] }
    }
    #[inline]
    fn read(&self, w: usize, delay: usize, out: &mut Block) {
        let n = self.b.len();
        let at = (w + n - delay) & (n - 1);
        // quasi sempre è tutto di fila: una copia di misura fissa, senza passare da memcpy
        if let Some(x) = self.b[at..].first_chunk() {
            *out = *x;
            return;
        }
        let k = (n - at).min(CTL);
        out[..k].copy_from_slice(&self.b[at..at + k]);
        out[k..].copy_from_slice(&self.b[..CTL - k]);
    }
    #[inline]
    fn write(&mut self, w: usize, x: &Block) {
        // w è multiplo di CTL e la lunghezza anche: mai a cavallo
        let at = w & (self.b.len() - 1);
        *self.b[at..].first_chunk_mut().unwrap() = *x;
    }
    /// Ritardo che scorre linearmente da `a` a `b` nel blocco, interpolazione cubica.
    #[inline]
    fn read_mod(&self, w: usize, a: f32, b: f32, out: &mut Block) {
        // la corsa in un blocco è di centesimi di campione: una sola base intera, tutto vettoriale
        let d = (b - a) / CTL as f32;
        let k = a.min(b) as usize;
        let f0 = a - k as f32;
        let n = self.b.len();
        let at = (w + n - k - 2) & (n - 1);
        let v: [f32; CTL + 3] = match self.b[at..].first_chunk() {
            Some(x) => *x,
            None => std::array::from_fn(|i| self.b[(at + i) & (n - 1)]),
        };
        for i in 0..CTL {
            let f = f0 + d * (i + 1) as f32;
            let (y3, y2, y1, y0) = (v[i], v[i + 1], v[i + 2], v[i + 3]);
            let c1 = 0.5 * (y2 - y0);
            let c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3;
            let c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2);
            out[i] = ((c3 * f + c2) * f + c1) * f + y1;
        }
    }
}

struct Allpass {
    r: Ring,
    d: usize,
}
impl Allpass {
    fn new(d: usize) -> Allpass {
        let d = d.max(CTL);
        Allpass { r: Ring::new(d), d }
    }
    #[inline]
    fn process(&mut self, w: usize, x: &mut Block, g: f32) {
        let mut z = [0.0; CTL];
        self.r.read(w, self.d, &mut z);
        let mut v = [0.0; CTL];
        for i in 0..CTL {
            v[i] = x[i] + g * z[i];
            x[i] = z[i] - g * v[i];
        }
        self.r.write(w, &v);
    }
}

struct Line {
    r: Ring,
    len: usize,
    ap: Allpass,
    // decadimento per bande
    g: f32,
    low: f32,
    kh: f32,
    zl: f32,
    zh: f32,
    // modulazione (solo linee dispari)
    ph: f32,
    rate: f32,
    at: f32,
}

pub struct Reverb {
    space: usize,
    sr: f32,
    w: usize,
    pre: [Ring; 2],
    /// segnale dopo il pre-ritardo, da cui escono le riflessioni precoci
    fed: [Ring; 2],
    tap: [Tap; 2],
    hp: [f32; 2],
    lp: [f32; 2],
    /// coefficienti fissi: tagli in ingresso e bassi della coda
    khp: f32,
    klp: f32,
    kb: f32,
    taps: [[(usize, f32); 12]; 2],
    early_ap: [[Allpass; 2]; 2],
    diff: [[Allpass; 4]; 2],
    lines: Vec<Line>,
    inject: f32,
    primed: bool,
}

fn prime(n: usize) -> usize {
    (n | 1..).step_by(2).find(|&n| (3..).step_by(2).take_while(|d| d * d <= n).all(|d| n % d != 0)).unwrap_or(n)
}

impl Reverb {
    pub fn new(mode: u32, sr: f32) -> Reverb {
        let space = (mode as usize).min(3);
        let s = &SPACES[space];
        let ms = |v: f64| (v * 0.001 * sr as f64) as usize;
        // sequenza a bassa discrepanza: tempi irregolari ma ben distribuiti, sempre gli stessi
        let q = |i: usize, seed: f64| (seed + i as f64 * 0.618_033_988_75).fract();
        let geo = |(a, b): (f64, f64), x: f64| a * (b / a).powf(x);
        let lines = (0..LINES)
            .map(|i| {
                let len = prime(ms(geo(s.line, (i as f64 + 0.6 * q(i, 0.3)) / 15.6))).max(2 * CTL + 16);
                Line {
                    r: Ring::new(len + 32),
                    len,
                    ap: Allpass::new(prime(ms(geo(s.loop_ap, q(i, 0.17))))),
                    g: 0.0,
                    low: 0.0,
                    kh: 1.0,
                    zl: 0.0,
                    zh: 0.0,
                    ph: q(i, 0.5) as f32,
                    rate: 0.27 + 0.55 * q(i, 0.71) as f32,
                    at: len as f32,
                }
            })
            .collect();
        let taps = std::array::from_fn(|ch| {
            std::array::from_fn(|i| {
                let x = (i as f64 + q(i, 0.21 + 0.43 * ch as f64)) / 12.0;
                let t = s.early.0 + (s.early.1 - s.early.0) * x * x.sqrt();
                let sign = if q(i, 0.9 + 0.31 * ch as f64) > 0.5 { 1.0 } else { -1.0 };
                (ms(t).max(CTL), sign * (1.0 - 0.75 * x as f32) * 0.42)
            })
        });
        // i due canali hanno diffusori di lunghezza diversa: immagine larga già dall'attacco
        let k = [1.0, 1.083];
        let pole = |f: f32| onepole(1000.0 / (std::f32::consts::TAU * f), 1.0, sr);
        Reverb {
            space,
            sr,
            w: 0,
            pre: std::array::from_fn(|_| Ring::new((sr * 0.31) as usize)),
            fed: std::array::from_fn(|_| Ring::new(ms(s.early.1) + CTL)),
            tap: [Tap::new(), Tap::new()],
            hp: [0.0; 2],
            lp: [0.0; 2],
            khp: pole(s.cut.0),
            klp: pole(s.cut.1),
            kb: pole(s.bass.1),
            taps,
            early_ap: std::array::from_fn(|ch| std::array::from_fn(|i| Allpass::new(prime(ms([0.9, 2.1][i] * k[ch]))))),
            diff: std::array::from_fn(|ch| std::array::from_fn(|i| Allpass::new(prime(ms(s.diff[i] * k[ch]))))),
            lines,
            inject: 0.0,
            primed: false,
        }
    }

    pub fn reset(&mut self) {
        for r in self.pre.iter_mut().chain(&mut self.fed) {
            r.b.fill(0.0);
        }
        for a in self.early_ap.iter_mut().flatten().chain(self.diff.iter_mut().flatten()) {
            a.r.b.fill(0.0);
        }
        for l in &mut self.lines {
            l.r.b.fill(0.0);
            l.ap.r.b.fill(0.0);
            l.zl = 0.0;
            l.zh = 0.0;
        }
        self.tap.iter_mut().for_each(Tap::reset);
        self.hp = [0.0; 2];
        self.lp = [0.0; 2];
        self.primed = false; // da spento i valori possono essere cambiati
    }

    fn tune(&mut self, decay: f32, damping: f32) {
        let s = &SPACES[self.space];
        let sr = self.sr as f64;
        let rt = decay as f64;
        let rt_high = (rt * 0.92 * 0.13f64.powf(damping as f64)).min(s.air);
        let c = (TAU * 5000.0 / sr).cos();
        let mut mean = 0.0;
        for l in &mut self.lines {
            let t = (l.len + l.ap.d) as f64 / sr;
            let gain = |rt: f64| 10f64.powf(-3.0 * t / rt);
            let g = gain(rt);
            // polo che a 5 kHz porta esattamente alla durata voluta
            let q2 = (gain(rt_high) / g).powi(2).min(1.0);
            let b = if q2 > 0.999_999 {
                0.0
            } else {
                let h = 1.0 - q2 * c;
                (h - (h * h - (1.0 - q2).powi(2)).max(0.0).sqrt()) / (1.0 - q2)
            };
            l.g = g as f32;
            l.kh = (1.0 - b) as f32;
            l.low = (gain(rt * s.bass.0) / g - 1.0) as f32;
            mean += g * g / LINES as f64;
        }
        // il livello della coda non dipende dalla durata scelta
        self.inject = ((1.0 - mean) / 12.0).sqrt() as f32;
    }

    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params) {
        let inject0 = if self.primed { self.inject } else { f32::NAN };
        if p.moved || !self.primed {
            self.tune(p.cur[1], p.cur[3]);
            self.primed = true;
        }
        let s = &SPACES[self.space];
        let w = self.w;
        let (khp, klp, kb) = (self.khp, self.klp, self.kb);
        let pre = ((p.target(2) * 0.001 * self.sr) as usize).max(CTL);

        let mut feed = [[0.0f32; CTL]; 2];
        let mut out = [[0.0f32; CTL]; 2];
        for (ch, x) in [&*l, &*r].into_iter().enumerate() {
            let mut y = [0.0f32; CTL];
            let (mut h, mut z) = (self.hp[ch], self.lp[ch]);
            for i in 0..CTL {
                h += khp * (x[i] - h);
                z += klp * (x[i] - h - z);
                y[i] = z;
            }
            self.hp[ch] = flush(h);
            self.lp[ch] = flush(z);
            self.pre[ch].write(w, &y);
            self.tap[ch].read(&self.pre[ch].b, w, pre, self.sr * 0.03, &mut feed[ch]);
            self.fed[ch].write(w, &feed[ch]);
            // riflessioni precoci
            let mut t = [0.0f32; CTL];
            let mut e = [0.0f32; CTL];
            for &(d, g) in &self.taps[ch] {
                self.fed[ch].read(w, d, &mut t);
                for i in 0..CTL {
                    e[i] += g * t[i];
                }
            }
            for a in &mut self.early_ap[ch] {
                a.process(w, &mut e, 0.5);
            }
            for i in 0..CTL {
                out[ch][i] = e[i] * s.early_gain;
                feed[ch][i] = 0.8 * feed[ch][i] + 0.5 * e[i];
            }
            for a in &mut self.diff[ch] {
                a.process(w, &mut feed[ch], s.diff_g);
            }
        }

        let mut d = [[0.0f32; CTL]; LINES];
        for (i, (ln, d)) in self.lines.iter_mut().zip(&mut d).enumerate() {
            if i & 1 == 1 {
                ln.ph = (ln.ph + ln.rate * CTL as f32 / self.sr).fract();
                let to = ln.len as f32 + s.depth * sin_turn(ln.ph);
                ln.r.read_mod(w, ln.at, to, d);
                ln.at = to;
            } else {
                ln.r.read(w, ln.len, d);
            }
        }
        // decadimento per bande, quattro linee insieme
        for (ln, d) in self.lines.chunks_exact_mut(4).zip(d.chunks_exact_mut(4)) {
            let pick = |f: fn(&Line) -> f32| -> [f32; 4] { std::array::from_fn(|j| f(&ln[j])) };
            let (g, low, kh) = (pick(|l| l.g), pick(|l| l.low), pick(|l| l.kh));
            let (mut zl, mut zh) = (pick(|l| l.zl), pick(|l| l.zh));
            for n in 0..CTL {
                let v = [d[0][n], d[1][n], d[2][n], d[3][n]];
                for j in 0..4 {
                    zl[j] += kb * (v[j] - zl[j]);
                    zh[j] += kh[j] * (v[j] + low[j] * zl[j] - zh[j]);
                }
                for j in 0..4 {
                    d[j][n] = g[j] * zh[j];
                }
            }
            for j in 0..4 {
                ln[j].zl = flush(zl[j]);
                ln[j].zh = flush(zh[j]);
            }
        }
        for (i, d) in d.iter().enumerate() {
            // segni ortogonali tra L e R
            let (sl, sr) = ([1.0, -1.0, 1.0, -1.0][i >> 1 & 3], [1.0, 1.0, -1.0, -1.0][i >> 1 & 3]);
            for k in 0..CTL {
                out[0][k] += sl * s.late_gain * d[k];
                out[1][k] += sr * s.late_gain * d[k];
            }
        }
        // Hadamard 16x16
        let mut step = 1;
        while step < LINES {
            for i in 0..LINES {
                if i & step == 0 {
                    let (a, b) = d.split_at_mut(i + step);
                    for (x, y) in a[i].iter_mut().zip(&mut b[0]) {
                        let (p, q) = (*x + *y, *x - *y);
                        *x = p;
                        *y = q;
                    }
                }
            }
            step <<= 1;
        }
        for (i, (ln, d)) in self.lines.iter_mut().zip(&mut d).enumerate() {
            let sign = if i & 4 == 0 { 1.0 } else { -1.0 };
            let g0 = sign * if inject0.is_nan() { self.inject } else { inject0 };
            let dg = (sign * self.inject - g0) / CTL as f32;
            let f = &feed[i & 1];
            for k in 0..CTL {
                d[k] = d[k] * 0.25 + (g0 + dg * (k + 1) as f32) * f[k];
            }
            ln.ap.process(w, d, 0.62);
            ln.r.write(w, d);
        }
        self.w = w.wrapping_add(CTL);

        let (dry0, dry1) = (sin_quarter(1.0 - p.prev[0]), sin_quarter(1.0 - p.cur[0]));
        let (wet0, wet1) = (sin_quarter(p.prev[0]), sin_quarter(p.cur[0]));
        for (x, o) in [l, r].into_iter().zip(&out) {
            for i in 0..CTL {
                let t = (i + 1) as f32 / CTL as f32;
                x[i] = x[i] * (dry0 + (dry1 - dry0) * t) + o[i] * (wet0 + (wet1 - wet0) * t);
            }
        }
    }
}
