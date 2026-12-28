//! Motore: testina, ordine delle tracce, master. Un blocco = 128 frame.
use crate::chain::Chain;
use crate::fx::Block;
use crate::limiter::{self, Limiter};
use crate::math::{fader, onepole, smoothstep};
use crate::params::{Smooth, CTL, SMOOTH_MS};
use crate::pool::{Pool, CHUNK};
use crate::spec::{Reader, MAGIC};
use crate::spectrum::Spectrum;
use crate::track::{meter, Buf, Fade, Seg, Track, BLOCK, FADE_IN, FADE_OUT};

/// Anticipo di lettura: ~1,4 s residenti nel motore.
pub const LOOKAHEAD: i64 = 65_536;
const LOOP_AHEAD: i64 = 32_768;
const START_READY: i64 = 4_096; // dati minimi per partire
const RESTART_READY: i64 = 16_384; // dopo un buco, un po' di più
const MIN_LOOP: i64 = 2_048;
const EVENTS: usize = 16;

#[derive(Clone, Copy)]
struct Tail {
    pos: i64,
    k: usize,
}

/// Discontinuità della testina: al frame `frame` del motore la posizione è `pos`.
#[derive(Clone, Copy, Default)]
pub struct Event {
    pub frame: f64,
    pub pos: f64,
    pub rolling: f64,
    pub tag: f64,
}

pub struct Engine {
    sr: f32,
    pub tracks: Vec<Option<Box<Track>>>,
    pub shown: usize, // tracce del progetto, senza quelle in uscita
    order: Vec<usize>,
    master: Chain,
    m_gain: Smooth,
    limiter: Limiter,
    lim_on: bool,
    ceiling: f32,
    pub pool: Pool,
    pub duration: i64,
    pub playing: bool,
    pub waiting: bool,
    starved: bool,
    pub pos: i64,
    fade_in: usize,
    tails: [Tail; 4],
    n_tails: usize,
    looped: Option<(i64, i64)>,
    /// finito il brano: posizione da cui continuano le code, e dove è finito
    coda: Option<(i64, i64)>,
    exact: bool,
    exact_end: i64,
    gate: f32,
    ring: bool,
    ring_quiet: usize,
    pub idle: bool,
    pub frame: u64,
    block: u32,
    pub tag: f64,
    pub events: [Event; EVENTS],
    pub n_events: usize,
    pub ended: u32,
    pub out: [Buf; 2],
    pub peak: [f32; 2],
    pub ms: f32,
    pub reduction: f32,
    pub spectrum: Spectrum,
    needs: Vec<(i64, u64, u32)>,
    pub requests: Vec<f64>,
}

impl Engine {
    pub fn new(sr: f32) -> Engine {
        Engine {
            sr,
            tracks: Vec::new(),
            shown: 0,
            order: Vec::new(),
            master: Chain::default(),
            m_gain: Smooth::new(1.0),
            limiter: Limiter::new(sr),
            lim_on: true,
            ceiling: -1.0,
            pool: Pool::new(),
            duration: 0,
            playing: false,
            waiting: false,
            starved: false,
            pos: 0,
            fade_in: FADE_IN,
            tails: [Tail { pos: 0, k: 0 }; 4],
            n_tails: 0,
            looped: None,
            coda: None,
            exact: false,
            exact_end: 0,
            gate: 0.0,
            ring: false,
            ring_quiet: 0,
            idle: true,
            frame: 0,
            block: 1,
            tag: 0.0,
            events: Default::default(),
            n_events: 0,
            ended: 0,
            out: [[0.0; BLOCK]; 2],
            peak: [0.0; 2],
            ms: 0.0,
            reduction: 0.0,
            spectrum: Spectrum::new(sr),
            needs: Vec::new(),
            requests: Vec::new(),
        }
    }

    /// Ritardo tra testina e uscita: tracce allineate tra loro, poi effetti del master e limiter.
    pub fn latency(&self) -> usize {
        self.master.latency() + limiter::LATENCY
    }

    // ---- progetto ----

    pub fn apply(&mut self, words: &[f64]) -> bool {
        let mut rd = Reader { w: words, i: 0 };
        if rd.next() != MAGIC {
            return false;
        }
        let live = !self.idle;
        self.duration = rd.next() as i64;
        self.lim_on = rd.next() != 0.0;
        self.ceiling = rd.next() as f32;
        self.m_gain.t = fader(rd.next() as f32);
        self.master.apply(&mut rd, self.sr, live);
        let n = rd.next() as usize;
        let mut old = std::mem::take(&mut self.tracks);
        let mut tracks: Vec<Option<Box<Track>>> = Vec::with_capacity(n + 4);
        for i in 0..n {
            let at = rd.i;
            let len = rd.next() as usize;
            let id = rd.next() as u64;
            rd.i = at;
            let w = rd.take(len);
            // di solito è allo stesso posto
            let k = if old.get(i).is_some_and(|t| t.as_ref().is_some_and(|t| t.id == id)) {
                Some(i)
            } else {
                old.iter().position(|t| t.as_ref().is_some_and(|t| t.id == id))
            };
            let known = k.and_then(|k| old[k].take());
            let mut t = known.unwrap_or_else(|| Box::new(Track::new(id)));
            t.apply(w, self.sr, live, self.pos, &self.pool);
            tracks.push(Some(t));
        }
        self.shown = n;
        for mut t in old.into_iter().flatten() {
            if live && !t.idle {
                t.leaving = true;
                t.dirty = true;
                tracks.push(Some(t));
            }
        }
        self.tracks = tracks;
        self.wire();
        let rows = self.tracks.len();
        self.pool.reserve(rows * 16 + 48);
        self.needs.reserve(rows * 48 + 256);
        self.requests.reserve(2 * (rows * 48 + 256));
        true
    }

    /// Sorgenti dei duck e ordine di calcolo: prima chi comanda. In un ciclo vale il blocco precedente.
    fn wire(&mut self) {
        let ids: Vec<u64> = self.tracks.iter().flatten().map(|t| t.id).collect();
        let find = |id: u64| ids.iter().position(|&x| x == id && id != 0);
        let n = self.tracks.len();
        let mut deps: Vec<Vec<usize>> = vec![Vec::new(); n + 1];
        for (i, t) in self.tracks.iter_mut().flatten().enumerate() {
            t.is_key = false;
            for s in t.chain.slots.iter_mut().flatten() {
                s.source = find(s.source_id);
                deps[i].extend(s.source);
            }
        }
        for s in self.master.slots.iter_mut().flatten() {
            s.source = find(s.source_id);
            deps[n].extend(s.source);
        }
        for &k in deps.iter().flatten() {
            self.tracks[k].as_mut().unwrap().is_key = true;
        }
        fn visit(i: usize, deps: &[Vec<usize>], seen: &mut [bool], out: &mut Vec<usize>) {
            if !std::mem::replace(&mut seen[i], true) {
                deps[i].iter().for_each(|&d| visit(d, deps, seen, out));
                out.push(i);
            }
        }
        let mut seen = vec![false; n];
        let mut order = Vec::with_capacity(n);
        (0..n).for_each(|i| visit(i, &deps, &mut seen, &mut order));
        self.order = order;
    }

    pub fn set_param(&mut self, track: u64, fx: u64, name: &str, v: f32) -> bool {
        use crate::params::index_of;
        if !v.is_finite() {
            return false;
        }
        let chain_set = |c: &mut Chain| match c.find(fx).map(|s| s.kind) {
            Some(kind) => index_of(kind, name).is_some_and(|i| c.set_param(fx, i, v)),
            None => false,
        };
        let ok = if track == 0 {
            if fx == 0 {
                if name == "gainDb" {
                    self.m_gain.t = fader(v);
                }
                name == "gainDb"
            } else {
                chain_set(&mut self.master)
            }
        } else {
            let Some(t) = self.tracks.iter_mut().flatten().find(|t| t.id == track && !t.leaving) else { return false };
            match (fx, name) {
                (0, "gainDb") => t.set_gain(v),
                (0, "pan") => t.set_pan(v),
                (0, _) => return false,
                _ => {
                    t.dirty = true;
                    return chain_set(&mut t.chain);
                }
            }
            true
        };
        ok
    }

    pub fn chunk_ready(&mut self, asset: u64, chunk: u32, frames: usize) {
        if let Some(len) = self.pool.commit(asset, chunk, frames) {
            for t in self.tracks.iter_mut().flatten() {
                t.clips.iter_mut().chain(&mut t.ghosts).filter(|c| c.asset == asset).for_each(|c| c.trim(len));
            }
        }
    }

    // ---- trasporto ----

    fn event(&mut self, at: usize, rolling: bool) {
        if self.n_events == EVENTS {
            self.events.copy_within(1.., 0);
            self.n_events -= 1;
        }
        self.events[self.n_events] =
            Event { frame: self.frame as f64 + at as f64, pos: self.pos as f64, rolling: rolling as u8 as f64, tag: self.tag };
        self.n_events += 1;
    }
    fn push_tail(&mut self, pos: i64, k: usize) {
        if k >= FADE_OUT {
            return;
        }
        if self.n_tails == self.tails.len() {
            self.tails.copy_within(1.., 0);
            self.n_tails -= 1;
        }
        self.tails[self.n_tails] = Tail { pos, k };
        self.n_tails += 1;
    }
    /// Tutto a regime e in silenzio: da qui si parte puliti.
    fn settle(&mut self) {
        for t in self.tracks.iter_mut().flatten() {
            t.settle(self.pos);
        }
        self.master.settle();
        self.m_gain.snap();
    }
    fn wake(&mut self) {
        if self.idle {
            self.settle();
            self.limiter.reset();
            self.gate = 1.0;
            self.idle = false;
        }
        self.ring = false;
        self.ring_quiet = 0;
        if let Some((p, _)) = self.coda.take() {
            self.push_tail(p, 0);
        }
    }

    pub fn play(&mut self, from: Option<i64>) {
        if let Some(p) = from {
            self.seek(p);
        }
        if !self.playing {
            self.wake();
            self.playing = true;
            self.waiting = true;
            self.starved = false;
        }
    }
    pub fn pause(&mut self) {
        if self.playing && !self.waiting {
            self.push_tail(self.pos, 0);
        }
        self.playing = false;
        self.waiting = false;
        self.ring = false;
        self.event(0, false);
    }
    pub fn seek(&mut self, to: i64) {
        if self.playing && !self.waiting {
            self.push_tail(self.pos, 0);
        }
        self.pos = to.max(0);
        self.waiting = self.playing;
        self.starved = false;
        self.pool.forget_pending();
        for t in self.tracks.iter_mut().flatten() {
            t.land();
        }
        self.event(0, false);
    }
    pub fn set_loop(&mut self, r: Option<(i64, i64)>) {
        self.looped = r.filter(|(a, b)| *a >= 0 && b - a >= MIN_LOOP);
    }
    /// Quanto partire prima perché anche le tracce con effetti in ritardo abbiano l'inizio intero.
    pub fn preroll(&self) -> usize {
        self.tracks.iter().flatten().map(|t| t.chain.latency()).max().unwrap_or(0)
    }
    /// Per il mixdown: da `pos` (anche negativa) a `end` senza dissolvenze; poi restano le code.
    pub fn start_exact(&mut self, pos: i64, end: i64) {
        self.exact_end = end;
        self.pos = pos;
        self.exact = true;
        self.idle = true;
        self.wake();
        self.playing = true;
        self.waiting = false;
        self.fade_in = FADE_IN;
        for t in self.tracks.iter_mut().flatten() {
            t.chain.locate(pos as f64 / self.sr as f64);
        }
        self.master.locate(pos as f64 / self.sr as f64);
    }

    fn active_loop(&self) -> Option<(i64, i64)> {
        self.looped.filter(|l| self.pos < l.1)
    }
    fn tracks_ready(&self, a: i64, b: i64) -> bool {
        self.tracks.iter().flatten().filter(|t| !t.leaving && (t.audible || (t.is_key && !t.mute))).all(|t| t.ready(&self.pool, a, b))
    }
    fn ahead_ready(&self, n: i64) -> bool {
        match self.active_loop() {
            Some((ls, le)) if self.pos + n > le => {
                self.tracks_ready(self.pos, le + FADE_OUT as i64 + 64) && self.tracks_ready(ls, ls + self.pos + n - le)
            }
            _ => self.tracks_ready(self.pos, self.pos + n),
        }
    }

    /// Tratti da suonare in questo blocco.
    fn segments(&mut self, segs: &mut [Seg; 8]) -> usize {
        let mut n = 0;
        let mut kept = 0;
        for i in 0..self.n_tails {
            let t = self.tails[i];
            let len = BLOCK.min(FADE_OUT - t.k);
            segs[n] = Seg { off: 0, len, pos: t.pos, fade: Fade::Out(t.k), cross: None, coda: None };
            n += 1;
            if t.k + len < FADE_OUT {
                self.tails[kept] = Tail { pos: t.pos + len as i64, k: t.k + len };
                kept += 1;
            }
        }
        self.n_tails = kept;
        if let Some((p, from)) = self.coda {
            segs[n] = Seg { off: 0, len: BLOCK, pos: p, fade: Fade::None, cross: None, coda: Some(from) };
            n += 1;
            self.coda = Some((p + BLOCK as i64, from));
        }
        if !self.playing {
            return n;
        }
        if self.waiting {
            if !self.ahead_ready(if self.starved { RESTART_READY } else { START_READY }) {
                return n;
            }
            self.waiting = false;
            self.starved = false;
            self.fade_in = 0;
            self.locate();
            self.event(0, true);
        } else if !self.exact && !self.ahead_ready((BLOCK + FADE_OUT + 64) as i64) {
            // finiscono i dati: si sfuma con quelli che ci sono e si aspetta, tutte le tracce insieme
            segs[n] = Seg { off: 0, len: BLOCK, pos: self.pos, fade: Fade::Out(0), cross: None, coda: None };
            n += 1;
            self.push_tail(self.pos + BLOCK as i64, BLOCK);
            self.waiting = true;
            self.starved = true;
            self.event(0, false);
            return n;
        }
        // brano accorciato mentre suonava: si sfuma
        if !self.exact && self.active_loop().is_none() && self.pos > self.duration {
            segs[n] = Seg { off: 0, len: BLOCK, pos: self.pos, fade: Fade::Out(0), cross: None, coda: None };
            n += 1;
            self.push_tail(self.pos + BLOCK as i64, BLOCK);
            self.pos = self.duration;
            self.playing = false;
            self.ring = true;
            self.ended = self.ended.wrapping_add(1);
            self.event(0, false);
            return n;
        }
        let mut off = 0;
        while off < BLOCK && n < segs.len() {
            let lp = self.active_loop();
            let edge = if self.exact { self.exact_end } else { lp.map_or(self.duration, |l| l.1) };
            let len = (edge.saturating_sub(self.pos).max(0) as usize).min(BLOCK - off);
            if len > 0 {
                let fade = if self.fade_in < FADE_IN { Fade::In(self.fade_in) } else { Fade::None };
                segs[n] = Seg { off, len, pos: self.pos, fade, cross: None, coda: None };
                n += 1;
                self.fade_in = (self.fade_in + len).min(FADE_IN);
                self.pos += len as i64;
                off += len;
            }
            if self.pos >= edge {
                match lp {
                    Some((ls, le)) => {
                        // giro: dissolvenza incrociata tra quello che viene dopo il loop e il suo inizio
                        if off < BLOCK && n < segs.len() {
                            segs[n] = Seg { off, len: BLOCK - off, pos: le, fade: Fade::Out(0), cross: None, coda: None };
                            n += 1;
                        }
                        self.push_tail(le + (BLOCK - off) as i64, BLOCK - off);
                        self.pos = ls;
                        self.fade_in = 0;
                        self.locate();
                        self.event(off, true);
                    }
                    None => {
                        let rest = BLOCK - off;
                        if rest > 0 && n < segs.len() {
                            segs[n] = Seg { off, len: rest, pos: self.pos, fade: Fade::None, cross: None, coda: Some(self.pos) };
                            n += 1;
                        }
                        self.coda = Some((self.pos + rest as i64, self.pos));
                        self.playing = false;
                        self.ring = true;
                        if !self.exact {
                            self.ended = self.ended.wrapping_add(1);
                            self.event(off, false);
                        }
                        break;
                    }
                }
            }
        }
        n
    }
    fn locate(&mut self) {
        let s = self.pos as f64 / self.sr as f64;
        for t in self.tracks.iter_mut().flatten() {
            t.chain.locate(s);
        }
        self.master.locate(s);
    }

    // ---- audio ----

    /// Un blocco in `out`.
    pub fn process(&mut self) {
        self.block = self.block.wrapping_add(1);
        if self.idle {
            self.out = [[0.0; BLOCK]; 2];
            self.reduction = 0.0;
            meter(&mut self.peak, &mut self.ms, None);
            for t in self.tracks.iter_mut().flatten() {
                meter(&mut t.peak, &mut t.ms, None);
            }
            self.frame += BLOCK as u64;
            return;
        }
        let pos0 = self.pos;
        let mut segs = [Seg { off: 0, len: 0, pos: 0, fade: Fade::None, cross: None, coda: None }; 8];
        let n = self.segments(&mut segs);
        let mut bus = [[0.0f32; BLOCK]; 2];
        for k in 0..self.order.len() {
            let i = self.order[k];
            let Some(mut t) = self.tracks[i].take() else { continue };
            let tracks = &self.tracks;
            let keys = |s: usize, at: usize| -> Option<Block> { tracks[s].as_ref().map(|t| t.key[at..at + CTL].try_into().unwrap()) };
            if t.process(&segs[..n], self.block, &self.pool, pos0, self.sr, &keys) {
                for (b, x) in bus.iter_mut().zip(&t.buf) {
                    for (b, x) in b.iter_mut().zip(x) {
                        *b += *x;
                    }
                }
            }
            self.tracks[i] = Some(t);
        }

        let k = onepole(SMOOTH_MS, CTL as f32, self.sr);
        let open = self.playing || self.ring;
        let dg = if open { 1.0 / 256.0 } else { -1.0 / (0.25 * self.sr) };
        let mut peak = 0.0f32;
        for c in 0..BLOCK / CTL {
            let at = c * CTL;
            let [l, r] = &mut bus;
            let l: &mut Block = (&mut l[at..at + CTL]).try_into().unwrap();
            let r: &mut Block = (&mut r[at..at + CTL]).try_into().unwrap();
            let tracks = &self.tracks;
            self.master.process(l, r, self.sr, &|s| tracks[s].as_ref().map(|t| t.key[at..at + CTL].try_into().unwrap()));
            let g0 = self.m_gain.v;
            self.m_gain.step(k, 1e-6);
            let d = (self.m_gain.v - g0) / CTL as f32;
            for i in 0..CTL {
                let g = g0 + d * (i + 1) as f32;
                l[i] *= g;
                r[i] *= g;
                peak = peak.max(l[i].abs()).max(r[i].abs());
            }
            if self.gate < 1.0 || !open {
                for i in 0..CTL {
                    let g = smoothstep(self.gate + dg * (i + 1) as f32);
                    l[i] *= g;
                    r[i] *= g;
                }
                self.gate = (self.gate + dg * CTL as f32).clamp(0.0, 1.0);
            }
        }
        if bus.iter().flatten().any(|v| !v.is_finite()) {
            self.master.reset();
            bus = [[0.0; BLOCK]; 2];
        }
        self.limiter.min_gain = 1.0;
        let [l, r] = &mut bus;
        self.limiter.process(l, r, self.ceiling, self.lim_on);
        self.reduction = -crate::math::lin_to_db(self.limiter.min_gain);
        if !self.exact {
            meter(&mut self.peak, &mut self.ms, Some(&bus));
            self.spectrum.push(&bus[0], &bus[1]);
        }
        self.out = bus;
        self.frame += BLOCK as u64;

        // ritorno al riposo
        if !self.playing && self.n_tails == 0 && !self.exact {
            self.ring_quiet = if peak < 3e-5 { self.ring_quiet + BLOCK } else { 0 };
            if self.gate == 0.0 || (self.ring && self.ring_quiet as f32 > 0.6 * self.sr) {
                self.idle = true;
                self.coda = None;
                self.settle();
            }
        }
    }

    // ---- dati ----

    /// Pezzi che servono e non ci sono, dal più urgente. Riempie `requests` con coppie (asset, indice).
    pub fn plan(&mut self, lookahead: i64) -> usize {
        self.pool.plan = self.pool.plan.wrapping_add(1).max(1);
        self.needs.clear();
        self.requests.clear();
        let extra = FADE_OUT as i64 + 256;
        let mut spans = [(0i64, 0i64, 0i64); 3];
        let mut n = 0;
        match self.active_loop() {
            Some((ls, le)) => {
                let left = le - self.pos;
                spans[0] = (self.pos, (self.pos + lookahead).min(le + extra), 0);
                spans[1] = (ls, (ls + (lookahead - left).max(LOOP_AHEAD.min(lookahead))).min(le + extra), left);
                n += 2;
            }
            None => {
                spans[0] = (self.pos, self.pos + lookahead, 0);
                n += 1;
            }
        }
        if let Some((p, _)) = self.coda {
            spans[0] = (p, p + lookahead, 0);
        }
        if self.n_tails > 0 {
            let p = self.tails[self.n_tails - 1].pos;
            spans[n] = (p, p + extra, 0);
            n += 1;
        }
        let needs = &mut self.needs;
        for t in self.tracks.iter().flatten().filter(|t| !t.leaving) {
            let heard = t.audible || (t.is_key && !t.mute);
            if !heard && self.exact {
                continue;
            }
            let late = if heard { 0 } else { lookahead };
            for &(a, b, base) in &spans[..n] {
                for c in t.hits(a, b).map(|i| &t.clips[i]).chain(t.ghosts.iter()) {
                    let Some((x, y)) = c.span(a, b) else { continue };
                    let wait = (c.start - a).max(0);
                    for k in x / CHUNK as i64..=(y - 1) / CHUNK as i64 {
                        if needs.len() < needs.capacity() {
                            needs.push((base + late + wait + (k * CHUNK as i64 - x).max(0), c.asset, k as u32));
                        }
                    }
                }
            }
        }
        needs.sort_unstable();
        for &(_, asset, chunk) in needs.iter() {
            if self.pool.need(asset, chunk) && self.requests.len() + 2 <= self.requests.capacity() {
                self.requests.extend([asset as f64, chunk as f64]);
            }
        }
        self.requests.len() / 2
    }
}
