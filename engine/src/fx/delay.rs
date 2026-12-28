//! Eco stereo, con rimbalzo e filtri dolci nel giro di ritorno.
use super::{Block, Ctx};
use crate::math::{flush, onepole, sin_quarter};
use crate::params::{Params, CTL};

/// Lettura con dissolvenza quando il tempo cambia: niente scivolate di intonazione.
pub struct Tap {
    cur: usize,
    next: usize,
    x: f32,
}
impl Tap {
    pub fn new() -> Self {
        Tap { cur: 0, next: 0, x: 1.0 }
    }
    /// Legge CTL campioni a `want` campioni di distanza (>= CTL) dalla scrittura `w`.
    pub fn read(&mut self, buf: &[f32], w: usize, want: usize, fade: f32, out: &mut Block) {
        let mask = buf.len() - 1;
        let want = want.min(buf.len() - CTL);
        if self.cur == 0 {
            self.cur = want;
        }
        if self.x >= 1.0 && self.cur != want {
            self.next = want;
            self.x = 0.0;
        }
        for (i, o) in out.iter_mut().enumerate() {
            *o = buf[(w + i + buf.len() - self.cur) & mask];
        }
        if self.x < 1.0 {
            let d = CTL as f32 / fade;
            for (i, o) in out.iter_mut().enumerate() {
                let x = (self.x + d * (i + 1) as f32 / CTL as f32).min(1.0);
                let b = buf[(w + i + buf.len() - self.next) & mask];
                *o += x * x * (3.0 - 2.0 * x) * (b - *o);
            }
            self.x += d;
            if self.x >= 1.0 {
                self.cur = self.next;
            }
        }
    }
    pub fn reset(&mut self) {
        *self = Self::new();
    }
}

pub struct Delay {
    buf: [Vec<f32>; 2],
    tap: [Tap; 2],
    w: usize,
    lp: [f32; 2],
    hp: [f32; 2],
}

impl Delay {
    pub fn new(sr: f32) -> Self {
        let n = ((sr * 4.1) as usize).next_power_of_two();
        Delay { buf: [vec![0.0; n], vec![0.0; n]], tap: [Tap::new(), Tap::new()], w: 0, lp: [0.0; 2], hp: [0.0; 2] }
    }
    pub fn reset(&mut self) {
        self.buf.iter_mut().for_each(|b| b.fill(0.0));
        self.tap.iter_mut().for_each(Tap::reset);
        self.lp = [0.0; 2];
        self.hp = [0.0; 2];
    }
    pub fn process(&mut self, l: &mut Block, r: &mut Block, p: &Params, cx: &Ctx) {
        let want = ((p.target(0) * 0.001 * cx.sr) as usize).max(CTL);
        let mut y = [[0.0f32; CTL]; 2];
        for ch in 0..2 {
            self.tap[ch].read(&self.buf[ch], self.w, want, cx.sr * 0.03, &mut y[ch]);
        }
        let klp = onepole(1000.0 / (std::f32::consts::TAU * 7500.0), 1.0, cx.sr);
        let khp = onepole(1000.0 / (std::f32::consts::TAU * 70.0), 1.0, cx.sr);
        let mask = self.buf[0].len() - 1;
        let d = 1.0 / CTL as f32;
        let (dry0, dry1) = (sin_quarter(1.0 - p.prev[2]), sin_quarter(1.0 - p.cur[2]));
        let (wet0, wet1) = (sin_quarter(p.prev[2]), sin_quarter(p.cur[2]));
        for i in 0..CTL {
            let t = (i + 1) as f32 * d;
            let fb = p.prev[1] + (p.cur[1] - p.prev[1]) * t;
            let pp = p.prev[3] + (p.cur[3] - p.prev[3]) * t;
            // ritorno filtrato: ogni eco è un po' più scura e senza rimbombo
            let mut f = [0.0f32; 2];
            for ch in 0..2 {
                self.lp[ch] += klp * (y[ch][i] - self.lp[ch]);
                self.hp[ch] += khp * (self.lp[ch] - self.hp[ch]);
                f[ch] = (self.lp[ch] - self.hp[ch]) * fb;
            }
            let mono = (l[i] + r[i]) * 0.5;
            // pingpong: tutto entra a sinistra, il ritorno incrocia
            let a = l[i] + pp * (mono - l[i]) + f[0] + pp * (f[1] - f[0]);
            let b = r[i] * (1.0 - pp) + f[1] + pp * (f[0] - f[1]);
            let w = (self.w + i) & mask;
            self.buf[0][w] = flush(a);
            self.buf[1][w] = flush(b);
            let (dry, wet) = (dry0 + (dry1 - dry0) * t, wet0 + (wet1 - wet0) * t);
            l[i] = l[i] * dry + y[0][i] * wet;
            r[i] = r[i] * dry + y[1][i] * wet;
        }
        for ch in 0..2 {
            self.lp[ch] = flush(self.lp[ch]);
            self.hp[ch] = flush(self.hp[ch]);
        }
        self.w = (self.w + CTL) & mask;
    }
}
