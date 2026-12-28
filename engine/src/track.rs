//! Traccia: clip -> effetti -> volume e pan.
use crate::chain::Chain;
use crate::fx::Block;
use crate::math::{fader, sin_quarter, smoothstep};
use crate::params::{Smooth, CTL};
use crate::pool::{Pool, CHUNK};
use crate::spec::{Reader, CLIP_WORDS};

pub const BLOCK: usize = 128;
const MICRO: f32 = 96.0; // bordi delle clip tagliate, 2 ms
const JOIN: f32 = 240.0; // passaggio di volume tra clip attaccate, 5 ms
const SWAP: f32 = 768.0; // scambio di asset, 16 ms
pub const FADE_IN: usize = 128;
pub const FADE_OUT: usize = 256;

pub type Buf = [f32; BLOCK];

#[derive(Clone, Copy, PartialEq)]
pub enum Fade {
    None,
    In(usize),
    Out(usize),
}

/// Tratto di blocco letto da una testina: `off..off+len` nel blocco, da `pos` nella timeline.
#[derive(Clone, Copy)]
pub struct Seg {
    pub off: usize,
    pub len: usize,
    pub pos: i64,
    pub fade: Fade,
    /// passaggio tra due ritardi della traccia: (entra, avanzamento)
    pub cross: Option<(bool, usize)>,
    /// finito il brano, da qui suonano solo le code delle clip già concluse
    pub coda: Option<i64>,
}

#[derive(Clone, Copy)]
pub struct Clip {
    id: u64,
    pub asset: u64,
    pub start: i64,
    /// durata che suona, coda compresa
    pub len: i64,
    body: i64,
    tail: i64,
    pub off: i64,
    gain: f32,
    fade_in: f32,
    fade_out: f32,
    edge_in: u8,
    edge_out: u8,
    join_gain: f32,
    // stato
    g: f32,
    g0: f32, // a inizio blocco
    env: f32,
    env0: f32,
    goal: f32,
    /// aspetta i dati senza fermare il resto
    pub waiting: bool,
    stamp: u32,
}

impl Clip {
    fn read(w: &[f64]) -> Clip {
        let gain = fader(w[5] as f32);
        Clip {
            id: w[0] as u64,
            asset: w[1] as u64,
            start: w[2] as i64,
            len: (w[3] + w[11]) as i64,
            body: w[3] as i64,
            tail: w[11] as i64,
            off: w[4] as i64,
            gain,
            fade_in: w[6] as f32,
            fade_out: w[7] as f32,
            edge_in: w[8] as u8,
            edge_out: w[9] as u8,
            join_gain: fader(w[10] as f32),
            g: gain,
            g0: gain,
            env: 1.0,
            env0: 1.0,
            goal: 1.0,
            waiting: false,
            stamp: 0,
        }
    }
    pub fn end(&self) -> i64 {
        self.start + self.len
    }
    fn same_sound(&self, o: &Clip) -> bool {
        (self.asset, self.start, self.body, self.tail, self.off, self.edge_in, self.edge_out)
            == (o.asset, o.start, o.body, o.tail, o.off, o.edge_in, o.edge_out)
            && self.fade_in == o.fade_in
            && self.fade_out == o.fade_out
            && (self.edge_in != 2 || self.join_gain == o.join_gain)
    }
    /// Nota la lunghezza dell'asset, la coda finisce lì.
    pub fn trim(&mut self, asset_len: i64) {
        if self.tail > 0 {
            self.len = (asset_len - self.off).clamp(self.body, self.body + self.tail);
        }
    }
    fn overlaps(&self, a: i64, b: i64) -> bool {
        self.start < b && self.end() > a
    }
    /// Pezzi richiesti per suonare [a, b) della timeline.
    pub fn span(&self, a: i64, b: i64) -> Option<(i64, i64)> {
        let (a, b) = (a.max(self.start), b.min(self.end()));
        (a < b).then(|| (a - self.start + self.off, b - self.start + self.off))
    }
    pub fn ready(&self, pool: &Pool, a: i64, b: i64) -> bool {
        self.span(a, b).map_or(true, |(x, y)| pool.resident(self.asset, x, y))
    }

    /// Somma il tratto nel blocco. Le parti senza dati restano silenzio.
    fn render(&mut self, seg: &Seg, block: u32, pool: &Pool, out: &mut [Buf; 2]) {
        let (a, b) = (seg.pos.max(self.start), (seg.pos + seg.len as i64).min(self.end()));
        if a >= b {
            return;
        }
        // volume e inviluppo avanzano una volta per blocco
        if self.stamp != block {
            if self.stamp != block.wrapping_sub(1) {
                self.g = self.gain;
                self.env = self.goal;
                self.g0 = self.g;
                self.env0 = self.env;
            } else {
                self.g0 = self.g;
                self.env0 = self.env;
                let d = self.gain - self.g;
                self.g = if d.abs() < 1e-6 { self.gain } else { self.g + 0.35 * d };
                let step = BLOCK as f32 / SWAP;
                self.env += (self.goal - self.env).clamp(-step, step);
                if (self.env - self.goal).abs() < 1e-4 {
                    self.env = self.goal;
                }
            }
            self.stamp = block;
        }
        let i0 = seg.off + (a - seg.pos) as usize;
        let n = (b - a) as usize;
        let rel = a - self.start;
        let mut gain = [0.0f32; BLOCK];
        let gain = &mut gain[..n];
        self.gains(gain, i0, rel, seg, (a - seg.pos) as usize);
        let (mut src, mut k) = ((self.off + rel) as usize, 0);
        while k < n {
            let (c, at) = (src / CHUNK, src % CHUNK);
            let m = (CHUNK - at).min(n - k);
            if let Some(pcm) = pool.get(self.asset, c as u32) {
                let pcm = &pcm[at * 2..(at + m) * 2];
                let (l, r) = out.split_at_mut(1);
                let (l, r) = (&mut l[0][i0 + k..i0 + k + m], &mut r[0][i0 + k..i0 + k + m]);
                for (((x, g), l), r) in pcm.chunks_exact(2).zip(&gain[k..k + m]).zip(l).zip(r) {
                    *l += x[0] * g;
                    *r += x[1] * g;
                }
            }
            src += m;
            k += m;
        }
    }

    fn gains(&self, g: &mut [f32], i0: usize, rel: i64, seg: &Seg, seg_at: usize) {
        // rampe interne al blocco, dallo stato precedente a quello nuovo
        let at = |k: usize| (i0 + k + 1) as f32 / BLOCK as f32;
        g.fill(self.g);
        if self.g0 != self.g {
            for (k, g) in g.iter_mut().enumerate() {
                *g = self.g0 + (self.g - self.g0) * at(k);
            }
        }
        if self.env0 != 1.0 || self.env != 1.0 {
            for (k, g) in g.iter_mut().enumerate() {
                *g *= smoothstep(self.env0 + (self.env - self.env0) * at(k));
            }
        }
        let n = g.len() as i64;
        let head = if self.edge_in == 1 { MICRO } else if self.edge_in == 2 { JOIN } else { self.fade_in };
        if head > 0.0 && (rel as f32) < head {
            for (k, g) in g.iter_mut().enumerate() {
                let x = (((rel + k as i64) as f32 + 0.5) / head).min(1.0);
                *g *= match self.edge_in {
                    1 => smoothstep(x),
                    2 => (self.join_gain + (self.gain - self.join_gain) * smoothstep(x)) / self.gain.max(1e-9),
                    _ => sin_quarter(x),
                };
            }
        }
        let tail = if self.edge_out == 1 { MICRO.min(self.len as f32 * 0.5) } else { self.fade_out };
        if tail > 0.0 && ((self.len - rel - n) as f32) < tail {
            for (k, g) in g.iter_mut().enumerate() {
                let x = (((self.len - rel - k as i64) as f32 - 0.5) / tail).clamp(0.0, 1.0);
                *g *= if self.edge_out == 1 { smoothstep(x) } else { sin_quarter(x) };
            }
        }
        if let Some((enters, k0)) = seg.cross {
            for (k, g) in g.iter_mut().enumerate() {
                let x = smoothstep((k0 + i0 + k) as f32 / FADE_OUT as f32);
                *g *= if enters { x } else { 1.0 - x };
            }
        }
        match seg.fade {
            Fade::None => {}
            Fade::In(k0) => {
                for (k, g) in g.iter_mut().enumerate() {
                    *g *= smoothstep((k0 + seg_at + k) as f32 / FADE_IN as f32);
                }
            }
            Fade::Out(k0) => {
                for (k, g) in g.iter_mut().enumerate() {
                    *g *= 1.0 - smoothstep((k0 + seg_at + k) as f32 / FADE_OUT as f32);
                }
            }
        }
    }
}

struct Lane {
    fx: u64,
    param: usize,
    pts: Vec<(f64, f32)>,
    at: usize,
}
impl Lane {
    fn value(&mut self, pos: f64) -> f32 {
        let p = &self.pts;
        if self.at >= p.len() || p[self.at].0 > pos || p.get(self.at + 1).is_some_and(|n| n.0 <= pos) {
            self.at = p.partition_point(|x| x.0 <= pos).saturating_sub(1);
        }
        let (a, b) = (p[self.at], p.get(self.at + 1));
        match b {
            Some(b) if pos > a.0 && b.0 > a.0 => a.1 + (b.1 - a.1) * ((pos - a.0) / (b.0 - a.0)) as f32,
            _ => a.1,
        }
    }
}

/// Matrice di pan come StereoPannerNode: [LL, RL, LR, RR].
fn pan_matrix(p: f32) -> [f32; 4] {
    if p == 0.0 {
        [1.0, 0.0, 0.0, 1.0]
    } else if p < 0.0 {
        let x = p + 1.0;
        [1.0, sin_quarter(1.0 - x), 0.0, sin_quarter(x)]
    } else {
        [sin_quarter(1.0 - p), 0.0, sin_quarter(p), 1.0]
    }
}

pub struct Track {
    pub id: u64,
    pub leaving: bool,
    pub mute: bool,
    pub audible: bool,
    gain_db: f32,
    base_db: f32, // volume del progetto: il cursore in movimento sposta anche il volume automatizzato
    pan: f32,
    s_gain: Smooth,
    s_pan: Smooth,
    m: [f32; 4], // matrice completa (volume e pan) al passo precedente
    pub clips: Vec<Clip>,
    reach: Vec<i64>, // massimo della fine tra le clip 0..=i
    pub ghosts: Vec<Clip>,
    pub chain: Chain,
    /// ritardo degli effetti compensato leggendo in anticipo; se cambia, si passa dall'uno all'altro
    lat: i64,
    lat_from: i64,
    lat_k: usize,
    lanes: Vec<Lane>,
    pub words: Vec<f64>,
    pub dirty: bool,
    /// ascoltata da un duck
    pub is_key: bool,
    pub buf: [Buf; 2],
    pub key: Buf,
    pub peak: [f32; 2],
    pub ms: f32,
    pub idle: bool,
}

impl Track {
    pub fn new(id: u64) -> Track {
        Track {
            id,
            leaving: false,
            mute: false,
            audible: true,
            gain_db: 0.0,
            base_db: 0.0,
            pan: 0.0,
            s_gain: Smooth::new(0.0),
            s_pan: Smooth::new(0.0),
            m: [0.0; 4],
            clips: Vec::new(),
            reach: Vec::new(),
            ghosts: Vec::new(),
            chain: Chain::default(),
            lat: 0,
            lat_from: 0,
            lat_k: FADE_OUT,
            lanes: Vec::new(),
            words: Vec::new(),
            dirty: false,
            is_key: false,
            buf: [[0.0; BLOCK]; 2],
            key: [0.0; BLOCK],
            peak: [0.0; 2],
            ms: 0.0,
            idle: true,
        }
    }

    /// `live`: la testina corre; `pos`: dove si trova.
    pub fn apply(&mut self, words: &[f64], sr: f32, live: bool, pos: i64, pool: &Pool) {
        if !self.dirty && self.words == words {
            return;
        }
        let mut rd = Reader { w: words, i: 2 };
        self.gain_db = rd.next() as f32;
        self.base_db = self.gain_db;
        self.pan = rd.next() as f32;
        self.mute = rd.next() != 0.0;
        self.audible = rd.next() != 0.0;
        self.leaving = false;
        let n = rd.next() as usize;
        let mut clips: Vec<Clip> = rd.take(n * CLIP_WORDS).chunks_exact(CLIP_WORDS).map(Clip::read).collect();
        for c in clips.iter_mut().filter(|c| c.tail > 0) {
            if let Some(l) = pool.len_of(c.asset) {
                c.trim(l);
            }
        }
        let mut index: Vec<(u64, usize)> = self.clips.iter().enumerate().map(|(i, c)| (c.id, i)).collect();
        index.sort_unstable();
        let near = |c: &Clip| live && c.overlaps(pos - 256, pos + 256);
        let mut kept = vec![false; self.clips.len()];
        for c in &mut clips {
            let old = index.binary_search_by_key(&c.id, |x| x.0).ok().map(|k| index[k].1);
            if let Some(o) = old.map(|k| &self.clips[k]) {
                if o.same_sound(c) {
                    (c.g, c.env, c.goal, c.waiting, c.stamp) = (o.g, o.env, o.goal, o.waiting, o.stamp);
                    kept[old.unwrap()] = true;
                    continue;
                }
            }
            if near(c) {
                c.env = 0.0;
                c.stamp = u32::MAX; // riconosciuto al primo blocco
            }
            c.waiting = live && !c.ready(pool, pos, pos + 4096);
        }
        // quello che suona adesso e cambia resta in scena finché il nuovo non è pronto
        for (o, _) in self.clips.iter().zip(&kept).filter(|(o, k)| !**k && near(o) && !o.waiting) {
            self.ghosts.push(*o);
        }
        self.reach = clips.iter().scan(i64::MIN, |m, c| { *m = (*m).max(c.end()); Some(*m) }).collect();
        self.clips = clips;
        self.chain.apply(&mut rd, sr, live);
        let lanes = rd.next() as usize;
        self.lanes = (0..lanes)
            .map(|_| {
                let (fx, param, n) = (rd.next() as u64, rd.next() as usize, rd.next() as usize);
                Lane { fx, param, pts: rd.take(n * 2).chunks_exact(2).map(|p| (p[0], p[1] as f32)).collect(), at: 0 }
            })
            .collect();
        self.words.clear();
        self.words.extend_from_slice(words);
        self.dirty = false;
    }

    pub fn set_gain(&mut self, db: f32) {
        self.gain_db = db;
        self.dirty = true;
    }
    pub fn set_pan(&mut self, p: f32) {
        self.pan = p.clamp(-1.0, 1.0);
        self.dirty = true;
    }

    /// Bersagli di volume, pan e parametri automatizzati alla posizione data.
    fn aim(&mut self, pos: i64) {
        let (mut db, mut pan) = (self.gain_db, self.pan);
        for l in &mut self.lanes {
            let v = l.value(pos as f64);
            match (l.fx, l.param) {
                (0, 0) => db = (v + self.gain_db - self.base_db).min(24.0),
                (0, _) => pan = v.clamp(-1.0, 1.0),
                (fx, i) => self.chain.automate(fx, i, v),
            }
        }
        self.s_gain.t = if self.audible && !self.leaving { fader(db) } else { 0.0 };
        self.s_pan.t = pan;
    }

    /// Da fermi: valori a regime, stato degli effetti azzerato, niente clip in transito.
    pub fn settle(&mut self, pos: i64) {
        self.land();
        self.aim(pos);
        self.chain.settle();
        self.s_gain.snap();
        self.s_pan.snap();
        self.m = self.matrix();
        self.lat = self.chain.latency() as i64;
        self.lat_k = FADE_OUT;
        self.idle = true;
    }
    /// Salto della testina: le clip nuove tornano normali.
    pub fn land(&mut self) {
        self.ghosts.clear();
        for c in &mut self.clips {
            c.waiting = false;
            c.env = 1.0;
            c.goal = 1.0;
            c.g = c.gain;
        }
    }

    fn matrix(&self) -> [f32; 4] {
        pan_matrix(self.s_pan.v).map(|x| x * self.s_gain.v)
    }

    /// Clip che toccano [a, b), in ordine qualsiasi.
    pub fn hits(&self, a: i64, b: i64) -> impl Iterator<Item = usize> + '_ {
        let hi = self.clips.partition_point(|c| c.start < b);
        (0..hi).rev().take_while(move |&i| self.reach[i] > a).filter(move |&i| self.clips[i].end() > a)
    }

    pub fn ready(&self, pool: &Pool, a: i64, b: i64) -> bool {
        self.hits(a, b).all(|i| self.clips[i].waiting || self.clips[i].ready(pool, a, b))
    }

    /// Suona un blocco in `buf` (dopo volume e pan). Falso se è silenzio.
    pub fn process(&mut self, segs: &[Seg], block: u32, pool: &Pool, pos: i64, sr: f32, keys: &dyn Fn(usize, usize) -> Option<Block>) -> bool {
        let muted = !self.audible || self.leaving;
        if muted && self.s_gain.v == 0.0 && !(self.is_key && !self.mute && !self.leaving) {
            // muta e già sfumata: non costa nulla, e quando rientra gli effetti partono puliti
            if !self.idle {
                self.settle(pos);
                self.key = [0.0; BLOCK];
            }
            self.decay_meters(None);
            return false;
        }
        self.idle = false;
        self.buf = [[0.0; BLOCK]; 2];
        let lat = self.chain.latency() as i64;
        if lat != self.lat && self.lat_k >= FADE_OUT {
            (self.lat_from, self.lat, self.lat_k) = (self.lat, lat, 0);
        }
        let crossing = self.lat_k < FADE_OUT;
        let mut silent = true;
        for (s, old) in segs.iter().flat_map(|s| [(s, false), (s, true)]).filter(|x| crossing || !x.1) {
            let seg = Seg {
                pos: s.pos + if old { self.lat_from } else { self.lat },
                cross: crossing.then_some((!old, self.lat_k)),
                ..*s
            };
            let (a, b) = (seg.pos, seg.pos + seg.len as i64);
            let hi = self.clips.partition_point(|c| c.start < b);
            for i in (0..hi).rev() {
                if self.reach[i] <= a {
                    break;
                }
                let c = &mut self.clips[i];
                if c.end() <= a || s.coda.is_some_and(|o| c.tail == 0 || c.start + c.body > o + 256) {
                    continue;
                }
                if c.stamp == u32::MAX {
                    c.stamp = block.wrapping_sub(1); // parte da env 0 e sale
                }
                if c.waiting {
                    if !c.ready(pool, a, a + 4096) {
                        continue;
                    }
                    c.waiting = false;
                    if a > c.start {
                        c.env = 0.0;
                        c.stamp = block.wrapping_sub(1);
                    }
                }
                c.render(&seg, block, pool, &mut self.buf);
                silent = false;
            }
            for gi in (0..self.ghosts.len()).rev() {
                let g = &mut self.ghosts[gi];
                if g.goal > 0.0 {
                    let held = self.clips.iter().any(|c| c.id == g.id && c.waiting && c.overlaps(a, b));
                    if !held {
                        g.goal = 0.0;
                        g.stamp = block.wrapping_sub(1);
                    }
                }
                if g.end() <= a || (g.goal == 0.0 && g.env == 0.0) {
                    self.ghosts.swap_remove(gi);
                    continue;
                }
                g.render(&seg, block, pool, &mut self.buf);
                silent = false;
            }
        }

        self.lat_k = (self.lat_k + BLOCK).min(FADE_OUT);

        let k = crate::math::onepole(crate::params::SMOOTH_MS, CTL as f32, sr);
        let sleeping = silent && self.chain.asleep;
        let (mut peak, mut check) = (0.0f32, 0.0f32);
        for c in 0..BLOCK / CTL {
            let at = c * CTL;
            self.aim(pos + at as i64);
            let moved = self.s_gain.step(k, 1e-6) | self.s_pan.step(k, 1e-6);
            let to = if moved { self.matrix() } else { self.m };
            let from = std::mem::replace(&mut self.m, to);
            if sleeping {
                continue;
            }
            let [bl, br] = &mut self.buf;
            let l: &mut Block = (&mut bl[at..at + CTL]).try_into().unwrap();
            let r: &mut Block = (&mut br[at..at + CTL]).try_into().unwrap();
            self.chain.process(l, r, sr, &|i| keys(i, at));
            if self.is_key {
                for i in 0..CTL {
                    self.key[at + i] = if self.mute { 0.0 } else { l[i].abs().max(r[i].abs()) };
                }
            }
            for i in 0..CTL {
                peak = peak.max(l[i].abs()).max(r[i].abs());
                check += (l[i] + r[i]) * 0.0; // NaN o infinito restano NaN
            }
            if from == [1.0, 0.0, 0.0, 1.0] && to == from {
                continue;
            }
            let d: [f32; 4] = std::array::from_fn(|j| (to[j] - from[j]) / CTL as f32);
            for i in 0..CTL {
                let t = (i + 1) as f32;
                let (x, y) = (l[i], r[i]);
                l[i] = x * (from[0] + d[0] * t) + y * (from[1] + d[1] * t);
                r[i] = x * (from[2] + d[2] * t) + y * (from[3] + d[3] * t);
            }
        }
        if check != 0.0 || check.is_nan() {
            // un effetto è uscito dai binari: si azzera invece di far uscire rumore
            self.chain.reset();
            self.buf = [[0.0; BLOCK]; 2];
            self.key = [0.0; BLOCK];
            peak = 0.0;
        }
        self.chain.watch(silent, peak, BLOCK, sr);
        if sleeping {
            if self.is_key {
                self.key = [0.0; BLOCK];
            }
            self.decay_meters(None);
            return false;
        }
        let buf = self.buf;
        self.decay_meters(Some(&buf));
        true
    }

    fn decay_meters(&mut self, b: Option<&[Buf; 2]>) {
        meter(&mut self.peak, &mut self.ms, b);
    }
}

/// Picco con caduta di ~20 dB in 300 ms, media quadratica su ~80 ms.
pub fn meter(peak: &mut [f32; 2], ms: &mut f32, b: Option<&[Buf; 2]>) {
    let mut now = [0.0f32; 2];
    let mut sum = 0.0;
    if let Some(b) = b {
        for (ch, x) in b.iter().enumerate() {
            let (mut p, mut s) = ([0.0f32; 4], [0.0f32; 4]);
            for v in x.chunks_exact(4) {
                for j in 0..4 {
                    p[j] = p[j].max(v[j].abs());
                    s[j] += v[j] * v[j];
                }
            }
            now[ch] = p.iter().fold(0.0, |a, v| a.max(*v));
            sum += s.iter().sum::<f32>();
        }
    }
    for ch in 0..2 {
        peak[ch] = now[ch].max(peak[ch] * 0.979_7);
        if peak[ch] < 1e-6 {
            peak[ch] = 0.0;
        }
    }
    *ms += 0.033 * (sum / (2 * BLOCK) as f32 - *ms);
    if *ms < 1e-12 {
        *ms = 0.0;
    }
}
