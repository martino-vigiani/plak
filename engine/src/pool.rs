//! Pezzi di PCM residenti: tabella (asset, indice) -> blocco stereo interlacciato.
use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};

pub const CHUNK: usize = 8192; // frame per pezzo (~171 ms)

#[derive(Default)]
struct Mix(u64);
impl Hasher for Mix {
    fn write(&mut self, _: &[u8]) {}
    fn write_u64(&mut self, v: u64) {
        self.0 = (self.0.rotate_left(23) ^ v).wrapping_mul(0x9e37_79b9_7f4a_7c15);
    }
    fn write_u32(&mut self, v: u32) {
        self.write_u64(v as u64);
    }
    fn finish(&self) -> u64 {
        self.0 ^ (self.0 >> 29)
    }
}

struct Slot {
    key: (u64, u32),
    ready: bool,
    used: bool,
    /// ultimo piano in cui serviva, e piano in cui è stato chiesto
    needed: u32,
    asked: u32,
    data: Box<[f32]>,
}

pub struct Pool {
    slots: Vec<Slot>,
    map: HashMap<(u64, u32), u32, BuildHasherDefault<Mix>>,
    pub plan: u32,
    /// lunghezza degli asset, quando si scopre
    lens: HashMap<u64, i64, BuildHasherDefault<Mix>>,
}

/// Piani (uno ogni ~21 ms) prima di richiedere un pezzo mai arrivato.
const RETRY: u32 = 100;

impl Pool {
    pub fn new() -> Pool {
        Pool { slots: Vec::new(), map: HashMap::default(), plan: 1, lens: HashMap::default() }
    }
    /// Fuori dal callback audio, quando cambia il progetto.
    pub fn reserve(&mut self, n: usize) {
        while self.slots.len() < n {
            self.slots.push(Slot { key: (0, 0), ready: false, used: false, needed: 0, asked: 0, data: vec![0.0; CHUNK * 2].into() });
        }
        self.map.reserve(2 * n);
        self.lens.reserve(n);
    }
    #[inline]
    pub fn get(&self, asset: u64, chunk: u32) -> Option<&[f32]> {
        let s = &self.slots[*self.map.get(&(asset, chunk))? as usize];
        s.ready.then_some(&s.data[..])
    }
    pub fn resident(&self, asset: u64, from: i64, to: i64) -> bool {
        if to <= from {
            return true;
        }
        let (a, b) = (from.max(0) as usize / CHUNK, (to.max(1) - 1) as usize / CHUNK);
        (a..=b).all(|c| self.get(asset, c as u32).is_some())
    }
    /// Segna come necessario; vero se va chiesto adesso.
    pub fn need(&mut self, asset: u64, chunk: u32) -> bool {
        let key = (asset, chunk);
        let plan = self.plan;
        if let Some(&i) = self.map.get(&key) {
            let s = &mut self.slots[i as usize];
            s.needed = plan;
            if s.ready || plan.wrapping_sub(s.asked) < RETRY {
                return false;
            }
            s.asked = plan;
            return true;
        }
        // il blocco che non serve da più tempo
        let mut best = None;
        for (i, s) in self.slots.iter().enumerate() {
            if !s.used {
                best = Some((i, u32::MAX));
                break;
            }
            let age = plan.wrapping_sub(s.needed);
            if age > 0 && best.map_or(true, |(_, a)| age > a) {
                best = Some((i, age));
            }
        }
        let i = match best {
            Some((i, _)) => i,
            None => {
                // raro: più clip sovrapposte del previsto
                self.reserve(self.slots.len() + 16);
                self.slots.len() - 16
            }
        };
        if self.slots[i].used {
            let old = self.slots[i].key;
            self.map.remove(&old);
        }
        let s = &mut self.slots[i];
        s.key = key;
        s.used = true;
        s.ready = false;
        s.needed = plan;
        s.asked = plan;
        self.map.insert(key, i as u32);
        true
    }
    /// Dove scrivere un pezzo chiesto; None se nel frattempo non serve più.
    pub fn target(&mut self, asset: u64, chunk: u32) -> Option<&mut [f32]> {
        let i = *self.map.get(&(asset, chunk))?;
        let s = &mut self.slots[i as usize];
        (!s.ready).then_some(&mut s.data[..])
    }
    pub fn len_of(&self, asset: u64) -> Option<i64> {
        self.lens.get(&asset).copied()
    }
    /// Pezzo scritto (`frames` validi, il resto è oltre la fine): da qui in poi si può leggere.
    /// I campioni non finiti diventano silenzio. Torna la lunghezza dell'asset se è appena stata scoperta.
    pub fn commit(&mut self, asset: u64, chunk: u32, frames: usize) -> Option<i64> {
        let mut found = None;
        if frames < CHUNK {
            let len = (chunk as usize * CHUNK + frames) as i64;
            if self.len_of(asset).map_or(true, |l| len < l) {
                self.lens.insert(asset, len);
                found = Some(len);
            }
        }
        if let Some(&i) = self.map.get(&(asset, chunk)) {
            let s = &mut self.slots[i as usize];
            s.data[frames.min(CHUNK) * 2..].fill(0.0);
            for v in s.data.iter_mut() {
                *v = if v.is_finite() { *v } else { 0.0 };
            }
            s.ready = true;
        }
        found
    }
    /// Dimentica le richieste in volo (dopo un salto): quelle ancora utili si rifanno.
    pub fn forget_pending(&mut self) {
        let old = self.plan.wrapping_sub(RETRY);
        self.slots.iter_mut().filter(|s| s.used && !s.ready).for_each(|s| s.asked = old);
    }
    /// Butta i pezzi di un asset: si richiedono da capo (serve dopo un errore di rete).
    pub fn forget(&mut self, asset: u64) {
        self.lens.remove(&asset);
        for s in self.slots.iter_mut().filter(|s| s.used && s.key.0 == asset) {
            s.used = false;
            s.ready = false;
            self.map.remove(&s.key);
        }
    }
    pub fn bytes(&self) -> usize {
        self.slots.len() * CHUNK * 8
    }
}
