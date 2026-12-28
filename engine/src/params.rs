//! Tabelle dei parametri degli effetti e loro lisciatura.
use crate::math::{exp2, log2, onepole};

pub const CTL: usize = 32; // passo di controllo in campioni
pub const MAXP: usize = 8;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum Kind { Eq, Filter, Compressor, Saturation, Reverb, Delay, Chorus, Tremolo, Crush, Width, Duck }

pub const KINDS: [(&str, Kind); 11] = [
    ("eq", Kind::Eq),
    ("filter", Kind::Filter),
    ("compressor", Kind::Compressor),
    ("saturation", Kind::Saturation),
    ("reverb", Kind::Reverb),
    ("delay", Kind::Delay),
    ("chorus", Kind::Chorus),
    ("tremolo", Kind::Tremolo),
    ("crush", Kind::Crush),
    ("width", Kind::Width),
    ("duck", Kind::Duck),
];

pub struct Def {
    pub name: &'static str,
    pub min: f32,
    pub max: f32,
    pub def: f32,
    /// lisciato in scala logaritmica
    pub log: bool,
}
const fn lin(name: &'static str, min: f32, max: f32, def: f32) -> Def { Def { name, min, max, def, log: false } }
const fn log(name: &'static str, min: f32, max: f32, def: f32) -> Def { Def { name, min, max, def, log: true } }

static EQ: [Def; 7] = [
    lin("lowGain", -48.0, 24.0, 0.0),
    log("lowFreq", 20.0, 20000.0, 100.0),
    lin("midGain", -48.0, 24.0, 0.0),
    log("midFreq", 20.0, 20000.0, 1000.0),
    log("midQ", 0.1, 20.0, 0.8),
    lin("highGain", -48.0, 24.0, 0.0),
    log("highFreq", 20.0, 20000.0, 8000.0),
];
static FILTER: [Def; 2] = [log("freq", 16.0, 21000.0, 1000.0), log("q", 0.3, 20.0, std::f32::consts::FRAC_1_SQRT_2)];
static COMP: [Def; 6] = [
    lin("threshold", -80.0, 0.0, -18.0),
    log("ratio", 1.0, 100.0, 3.0),
    log("attackMs", 0.05, 500.0, 10.0),
    log("releaseMs", 1.0, 5000.0, 120.0),
    lin("kneeDb", 0.0, 40.0, 6.0),
    lin("makeupDb", -24.0, 36.0, 0.0),
];
static SAT: [Def; 2] = [lin("drive", 0.0, 1.0, 0.3), lin("mix", 0.0, 1.0, 1.0)];
static REVERB: [Def; 4] = [
    lin("mix", 0.0, 1.0, 0.25),
    log("decay", 0.1, 30.0, 2.2),
    lin("predelayMs", 0.0, 300.0, 15.0),
    lin("damping", 0.0, 1.0, 0.4),
];
static DELAY: [Def; 4] = [
    lin("timeMs", 1.0, 4000.0, 375.0),
    lin("feedback", 0.0, 0.95, 0.35),
    lin("mix", 0.0, 1.0, 0.25),
    lin("pingpong", 0.0, 1.0, 0.0),
];
static CHORUS: [Def; 3] = [log("rate", 0.01, 10.0, 0.8), lin("depth", 0.0, 1.0, 0.5), lin("mix", 0.0, 1.0, 0.5)];
static TREMOLO: [Def; 2] = [log("rate", 0.01, 40.0, 5.0), lin("depth", 0.0, 1.0, 0.5)];
static CRUSH: [Def; 3] = [lin("bits", 1.0, 24.0, 8.0), log("rateHz", 100.0, 48000.0, 12000.0), lin("mix", 0.0, 1.0, 1.0)];
static WIDTH: [Def; 1] = [lin("width", 0.0, 2.0, 1.0)];
static DUCK: [Def; 3] = [lin("amountDb", 0.0, 60.0, 8.0), log("attackMs", 0.1, 500.0, 5.0), log("releaseMs", 1.0, 5000.0, 180.0)];

pub fn defs(k: Kind) -> &'static [Def] {
    match k {
        Kind::Eq => &EQ,
        Kind::Filter => &FILTER,
        Kind::Compressor => &COMP,
        Kind::Saturation => &SAT,
        Kind::Reverb => &REVERB,
        Kind::Delay => &DELAY,
        Kind::Chorus => &CHORUS,
        Kind::Tremolo => &TREMOLO,
        Kind::Crush => &CRUSH,
        Kind::Width => &WIDTH,
        Kind::Duck => &DUCK,
    }
}

pub fn index_of(k: Kind, name: &str) -> Option<usize> {
    defs(k).iter().position(|d| d.name == name)
}

/// Due poli in cascata: curva a S senza spigoli, a regime in ~25 ms.
pub const SMOOTH_MS: f32 = 3.5;

/// Valore singolo lisciato a passi di CTL.
#[derive(Clone, Copy)]
pub struct Smooth {
    pub t: f32,
    a: f32,
    pub v: f32,
}
impl Smooth {
    pub fn new(v: f32) -> Self {
        Smooth { t: v, a: v, v }
    }
    pub fn snap(&mut self) {
        self.a = self.t;
        self.v = self.t;
    }
    /// Avanza di un passo; vero se si è mosso.
    #[inline]
    pub fn step(&mut self, k: f32, eps: f32) -> bool {
        if self.v == self.t && self.a == self.t {
            return false;
        }
        self.a += k * (self.t - self.a);
        self.v += k * (self.a - self.v);
        if (self.v - self.t).abs() < eps && (self.a - self.t).abs() < eps {
            self.snap();
        }
        true
    }
}

/// Parametri di un effetto: bersagli, valore al passo corrente e al precedente (per interpolare).
#[derive(Clone)]
pub struct Params {
    pub kind: Kind,
    s: [Smooth; MAXP],
    pub cur: [f32; MAXP],
    pub prev: [f32; MAXP],
    pub moved: bool,
    /// saltati a valori nuovi da fermi: il primo passo lo deve ancora dire agli effetti
    fresh: bool,
    k: f32,
}

impl Params {
    pub fn new(kind: Kind, sr: f32) -> Self {
        let mut p = Params {
            kind,
            s: [Smooth::new(0.0); MAXP],
            cur: [0.0; MAXP],
            prev: [0.0; MAXP],
            moved: true,
            fresh: true,
            k: onepole(SMOOTH_MS, CTL as f32, sr),
        };
        for i in 0..defs(kind).len() {
            p.set(i, defs(kind)[i].def);
        }
        p.snap();
        p
    }
    pub fn set(&mut self, i: usize, v: f32) {
        let d = &defs(self.kind)[i];
        let v = if v.is_finite() { v.clamp(d.min, d.max) } else { d.def };
        self.s[i].t = if d.log { log2(v) } else { v };
    }
    pub fn target(&self, i: usize) -> f32 {
        if defs(self.kind)[i].log { exp2(self.s[i].t) } else { self.s[i].t }
    }
    pub fn snap(&mut self) {
        for i in 0..defs(self.kind).len() {
            self.s[i].snap();
            self.cur[i] = self.target(i);
        }
        self.prev = self.cur;
        self.fresh = true;
    }
    /// Copia ferma sui valori attuali.
    pub fn frozen(&self) -> Params {
        Params { prev: self.cur, moved: false, ..self.clone() }
    }
    #[inline]
    pub fn step(&mut self) {
        self.prev = self.cur;
        self.moved = std::mem::take(&mut self.fresh);
        for (i, d) in defs(self.kind).iter().enumerate() {
            let range = if d.log { 10.0 } else { d.max - d.min };
            if self.s[i].step(self.k, range * 1e-6) {
                self.cur[i] = if d.log { exp2(self.s[i].v) } else { self.s[i].v };
                self.moved = true;
            }
        }
    }
}
