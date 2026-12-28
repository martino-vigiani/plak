//! Saturazione calda a 4x: due stadi halfband polifase, ritardo intero compensato dal motore.
use super::Block;
use crate::math::{exp2, flush, kaiser, sinc, soft};
use crate::params::{Params, CTL};

// Halfband da 4K+3 coefficienti: centrale 0.5, 2K+2 dispari non nulli (simmetrici).
const H1: usize = 32; // stadio 48->96: 63 coefficienti, centro 31
const H2: usize = 12; // stadio 96->192: 23 coefficienti, centro 11
/// 31 (stadio 1) + 5,5 (stadio 2) + 0,5 di allineamento.
pub const LATENCY: usize = 37;

fn halfband<const N: usize>(beta: f64) -> [f32; N] {
    let mut h = [0.0f64; N];
    let mut s = 0.0;
    for (i, v) in h.iter_mut().enumerate() {
        let x = 2.0 * i as f64 - (N as f64 - 1.0); // distanza dal centro, dispari
        *v = 0.5 * sinc(x / 2.0) * kaiser(x / N as f64, beta);
        s += *v;
    }
    h.map(|v| (v * 0.5 / s) as f32)
}

/// Un canale di uno stadio: `N` coefficienti dispari, blocco d'ingresso `B`.
struct Up<const N: usize> {
    h: [f32; N],
    z: [f32; N], // ultimi N ingressi, il più recente in fondo
}
impl<const N: usize> Up<N> {
    fn process(&mut self, x: &[f32], out: &mut [f32]) {
        let mut b = [0.0f32; 128];
        let n = x.len();
        b[..N].copy_from_slice(&self.z);
        b[N..N + n].copy_from_slice(x);
        for i in 0..n {
            let w = &b[i + 1..i + 1 + N];
            let mut acc = [0.0f32; 4];
            for (h, w) in self.h.chunks_exact(4).zip(w.chunks_exact(4)) {
                for j in 0..4 {
                    acc[j] += h[j] * w[j];
                }
            }
            // fase con i coefficienti dispari, poi fase del solo coefficiente centrale (guadagno 2)
            out[2 * i] = 2.0 * (acc[0] + acc[1] + acc[2] + acc[3]);
            out[2 * i + 1] = b[i + 1 + N / 2];
        }
        self.z.copy_from_slice(&b[n..n + N]);
    }
}
struct Down<const N: usize> {
    h: [f32; N],
    e: [f32; N], // storia dei campioni pari
    o: [f32; N], // storia dei campioni dispari
}
impl<const N: usize> Down<N> {
    fn process(&mut self, x: &[f32], out: &mut [f32]) {
        let n = out.len();
        let (mut e, mut o) = ([0.0f32; 128], [0.0f32; 128]);
        e[..N].copy_from_slice(&self.e);
        o[..N].copy_from_slice(&self.o);
        for i in 0..n {
            e[N + i] = x[2 * i];
            o[N + i] = x[2 * i + 1];
        }
        for i in 0..n {
            let w = &e[i + 1..i + 1 + N];
            let mut acc = [0.0f32; 4];
            for (h, w) in self.h.chunks_exact(4).zip(w.chunks_exact(4)) {
                for j in 0..4 {
                    acc[j] += h[j] * w[j];
                }
            }
            out[i] = acc[0] + acc[1] + acc[2] + acc[3] + 0.5 * o[i + N / 2];
        }
        self.e.copy_from_slice(&e[n..n + N]);
        self.o.copy_from_slice(&o[n..n + N]);
    }
}

struct Channel {
    up1: Up<H1>,
    up2: Up<H2>,
    down2: Down<H2>,
    down1: Down<H1>,
    half: f32, // un campione a 96k per rendere intero il ritardo
    dc: [f32; 2],
    dry: [f32; LATENCY],
}

pub struct Saturation {
    ch: [Channel; 2],
    g: [f32; 2], // guadagno d'ingresso e d'uscita al passo precedente
    primed: bool,
}

const BIAS: f32 = 0.12;

fn gains(drive: f32) -> [f32; 2] {
    let g = 0.25 * exp2(5.0 * drive);
    // livello conservato attorno a -12 dBFS
    [g, 0.25 / soft(0.25 * g)]
}

impl Saturation {
    pub fn new() -> Self {
        let (h1, h2) = (halfband::<H1>(7.9), halfband::<H2>(7.0));
        let mk = || Channel {
            up1: Up { h: h1, z: [0.0; H1] },
            up2: Up { h: h2, z: [0.0; H2] },
            down2: Down { h: h2, e: [0.0; H2], o: [0.0; H2] },
            down1: Down { h: h1, e: [0.0; H1], o: [0.0; H1] },
            half: 0.0,
            dc: [0.0; 2],
            dry: [0.0; LATENCY],
        };
        Saturation { ch: [mk(), mk()], g: [1.0; 2], primed: false }
    }
    pub fn reset(&mut self) {
        for c in &mut self.ch {
            c.up1.z.fill(0.0);
            c.up2.z.fill(0.0);
            for h in [&mut c.down2.e, &mut c.down2.o] {
                h.fill(0.0);
            }
            for h in [&mut c.down1.e, &mut c.down1.o] {
                h.fill(0.0);
            }
            c.half = 0.0;
            c.dc = [0.0; 2];
            c.dry.fill(0.0);
        }
        self.primed = false;
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params) {
        let to = gains(p.cur[0]);
        let from = if self.primed { self.g } else { to };
        self.g = to;
        self.primed = true;
        let (m0, dm) = (p.prev[1], (p.cur[1] - p.prev[1]) / CTL as f32);
        let bypass = p.cur[1] == 0.0 && p.prev[1] == 0.0;
        for (c, x) in self.ch.iter_mut().zip([l, r]) {
            let mut dry = [0.0f32; CTL];
            dry.copy_from_slice(&c.dry[..CTL]);
            c.dry.copy_within(CTL.., 0);
            c.dry[LATENCY - CTL..].copy_from_slice(x);
            if bypass {
                // il segnale passa solo dal ritardo; i filtri si riempiono comunque per un rientro pulito
                let mut a = [0.0f32; CTL * 2];
                c.up1.process(x, &mut a);
                *x = dry;
                continue;
            }
            let (mut a, mut b) = ([0.0f32; CTL * 2], [0.0f32; CTL * 4]);
            c.up1.process(x, &mut a);
            c.up2.process(&a, &mut b);
            let n = 1.0 / (CTL * 4) as f32;
            for (i, v) in b.iter_mut().enumerate() {
                let t = (i + 1) as f32 * n;
                let g = from[0] + (to[0] - from[0]) * t;
                let o = from[1] + (to[1] - from[1]) * t;
                // leggera asimmetria: armoniche pari, più calore
                *v = (soft(g * (*v + BIAS)) - soft(g * BIAS)) * o;
            }
            c.down2.process(&b, &mut a);
            let last = a[CTL * 2 - 1];
            a.copy_within(0..CTL * 2 - 1, 1);
            a[0] = c.half;
            c.half = last;
            let mut y = [0.0f32; CTL];
            c.down1.process(&a, &mut y);
            let [mut x1, mut y1] = c.dc;
            for i in 0..CTL {
                // via la continua creata dall'asimmetria (~5 Hz)
                let v = y[i] - x1 + 0.999_35 * y1;
                x1 = y[i];
                y1 = v;
                x[i] = dry[i] + (m0 + dm * (i + 1) as f32) * (v - dry[i]);
            }
            c.dc = [flush(x1), flush(y1)];
        }
    }
}
