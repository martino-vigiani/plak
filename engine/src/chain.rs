//! Catena di effetti: aggiunte, rimozioni, scambi e riordini senza clic e senza perdere lo stato degli altri.
use crate::fx::{latency, Block, Ctx, Fx};
use crate::params::{defs, Kind, Params, CTL};
use crate::spec::Reader;

const ON_FADE: f32 = 480.0; // 10 ms
const SWAP_FADE: f32 = 2400.0; // 50 ms, per il cambio di spazio del riverbero
const DIP: f32 = 192.0; // 4 ms, per il riordino

pub struct Slot {
    pub id: u64,
    pub kind: Kind,
    mode: u32,
    pub source_id: u64,
    pub source: Option<usize>,
    fx: Box<Fx>,
    /// l'effetto che esce, con i suoi parametri congelati
    old: Option<(Box<Fx>, Params)>,
    xf: f32,
    pub params: Params,
    enabled: bool,
    leaving: bool,
    on: f32,
    /// un effetto appena nato riceve il segnale in dissolvenza, prima di farsi sentire
    warm: f32,
    /// dal progetto: valori senza automazione
    base: [f32; crate::params::MAXP],
}

impl Slot {
    /// La saturazione ha un ritardo proprio: da spenta resta in catena con mix a zero.
    fn always(&self) -> bool {
        self.kind == Kind::Saturation && !self.leaving
    }
    fn wanted(&self) -> f32 {
        ((self.enabled || self.always()) && !self.leaving) as u8 as f32
    }
    fn put(&mut self, i: usize, v: f32) {
        let off = self.kind == Kind::Saturation && !self.enabled && i == 1;
        self.params.set(i, if off { 0.0 } else { v });
    }
}

#[derive(Default)]
pub struct Chain {
    pub slots: Vec<Option<Slot>>,
    order: Vec<usize>,
    pending: Vec<usize>,
    reorder: bool,
    /// stato degli effetti già azzerato
    clean: bool,
    dip: f32, // 0 = pieno, 1 = muto
    quiet: u32,
    pub asleep: bool,
    /// effetti usciti di scena: si liberano al prossimo aggiornamento, non nel callback
    grave: Vec<Slot>,
    grave_fx: Vec<Box<Fx>>,
}

impl Chain {
    pub fn latency(&self) -> usize {
        self.slots.iter().flatten().filter(|s| !s.leaving).map(|s| latency(s.kind)).sum()
    }

    /// `live`: si sta suonando, i cambi vanno sfumati.
    pub fn apply(&mut self, rd: &mut Reader, sr: f32, live: bool) {
        self.grave.clear();
        self.grave_fx.clear();
        let n = rd.next() as usize;
        let mut order = Vec::with_capacity(n + 4);
        for _ in 0..n {
            let id = rd.next() as u64;
            let kind = crate::params::KINDS[(rd.next() as usize).min(10)].1;
            let enabled = rd.next() != 0.0;
            let mode = rd.next() as u32;
            let source_id = rd.next() as u64;
            let np = rd.next() as usize;
            let vals = rd.take(np);
            let found = self.slots.iter().position(|s| s.as_ref().is_some_and(|s| s.id == id && s.kind == kind && !s.leaving));
            let i = found.unwrap_or_else(|| {
                let slot = Slot {
                    id,
                    kind,
                    mode,
                    source_id,
                    source: None,
                    fx: Box::new(Fx::new(kind, mode, sr)),
                    old: None,
                    xf: 1.0,
                    params: Params::new(kind, sr),
                    enabled,
                    leaving: false,
                    on: if live { 0.0 } else { 1.0 },
                    warm: if live { 0.0 } else { 1.0 },
                    base: [0.0; crate::params::MAXP],
                };
                match self.slots.iter().position(Option::is_none) {
                    Some(i) => {
                        self.slots[i] = Some(slot);
                        i
                    }
                    None => {
                        self.slots.push(Some(slot));
                        self.slots.len() - 1
                    }
                }
            });
            let s = self.slots[i].as_mut().unwrap();
            if enabled && !s.enabled && s.on == 0.0 {
                s.fx.reset();
                s.warm = 0.0;
            }
            s.enabled = enabled;
            s.source_id = source_id;
            let mut swapped = false;
            let before = s.params.frozen();
            for (k, v) in vals.iter().enumerate().take(defs(kind).len()) {
                s.base[k] = *v as f32;
                s.put(k, *v as f32);
            }
            if s.mode != mode {
                s.mode = mode;
                match &mut *s.fx {
                    Fx::Filter(f) => f.set_mode(mode),
                    _ => {
                        let new = Box::new(Fx::new(kind, mode, sr));
                        let old = std::mem::replace(&mut s.fx, new);
                        if live {
                            s.old = Some((old, before));
                            swapped = true;
                            s.xf = 0.0;
                            s.warm = 0.0;
                        }
                    }
                }
            }
            if found.is_none() || !live || swapped {
                s.params.snap();
            }
            order.push(i);
        }
        // chi non c'è più esce in dissolvenza, restando al suo posto
        let previous = if self.reorder { &self.pending } else { &self.order };
        let survivors: Vec<usize> = previous.iter().copied().filter(|i| order.contains(i)).collect();
        let same = survivors.iter().eq(order.iter().filter(|i| survivors.contains(i)));
        for (at, &i) in previous.iter().enumerate() {
            if !order.contains(&i) {
                if live && self.slots[i].as_ref().is_some_and(|s| s.on > 0.0) {
                    self.slots[i].as_mut().unwrap().leaving = true;
                    order.insert(at.min(order.len()), i);
                } else {
                    self.slots[i] = None;
                }
            }
        }
        if same || !live {
            self.order = order;
            self.reorder = false;
        } else {
            // finché dura il riordino il vecchio ordine può citare solo effetti ancora vivi
            let alive = &self.slots;
            self.order.retain(|&i| alive[i].is_some());
            self.pending = order;
            self.reorder = true;
        }
        self.grave.reserve(self.slots.len());
        self.grave_fx.reserve(self.slots.len());
        if !live {
            self.settle();
        }
        self.asleep = false;
        self.quiet = 0;
    }

    /// Da fermi: tutto al suo valore, stato azzerato.
    pub fn settle(&mut self) {
        if self.reorder {
            std::mem::swap(&mut self.order, &mut self.pending);
            self.reorder = false;
        }
        self.dip = 0.0;
        for k in 0..self.slots.len() {
            let Some(s) = &mut self.slots[k] else { continue };
            if s.leaving {
                self.order.retain(|&i| i != k);
                self.grave.extend(self.slots[k].take());
                continue;
            }
            s.on = s.wanted();
            s.old = None;
            s.xf = 1.0;
            s.warm = 1.0;
            if !self.clean {
                s.fx.reset();
            }
            s.params.snap();
        }
        self.clean = true;
        self.quiet = 0;
        self.asleep = false;
    }

    pub fn reset(&mut self) {
        for s in self.slots.iter_mut().flatten() {
            s.fx.reset();
        }
        self.clean = true;
    }

    pub fn locate(&mut self, seconds: f64) {
        for s in self.slots.iter_mut().flatten() {
            s.fx.locate(seconds, &s.params);
        }
    }

    pub fn find(&mut self, id: u64) -> Option<&mut Slot> {
        self.slots.iter_mut().flatten().find(|s| s.id == id && !s.leaving)
    }
    pub fn set_param(&mut self, id: u64, i: usize, v: f32) -> bool {
        match self.find(id) {
            Some(s) if i < defs(s.kind).len() => {
                s.base[i] = v;
                s.put(i, v);
                true
            }
            _ => false,
        }
    }
    /// Valore momentaneo dell'automazione.
    pub fn automate(&mut self, id: u64, i: usize, v: f32) {
        if let Some(s) = self.find(id) {
            s.put(i, v);
        }
    }

    /// Un passo di CTL campioni. `silent`: ingresso a zero.
    pub fn process(&mut self, l: &mut Block, r: &mut Block, sr: f32, keys: &dyn Fn(usize) -> Option<Block>) {
        if self.order.is_empty() && !self.reorder {
            return;
        }
        self.clean = false;
        for at in 0..self.order.len() {
            let i = self.order[at];
            let Some(s) = &mut self.slots[i] else { continue };
            s.params.step();
            let goal = s.wanted();
            if s.on == 0.0 && goal == 0.0 {
                continue;
            }
            let key = if s.kind == Kind::Duck { s.source.and_then(keys).unwrap_or([0.0; CTL]) } else { [0.0; CTL] };
            let cx = Ctx { sr, key: &key };
            if s.on == 1.0 && goal == 1.0 && s.old.is_none() {
                s.fx.process(l, r, &s.params, &cx);
                continue;
            }
            let (dl, dr) = (*l, *r);
            let warming = s.warm < 1.0;
            if warming {
                for k in 0..CTL {
                    let x = crate::math::smoothstep(s.warm + (k + 1) as f32 / ON_FADE);
                    l[k] *= x;
                    r[k] *= x;
                }
                s.warm = (s.warm + CTL as f32 / ON_FADE).min(1.0);
            }
            s.fx.process(l, r, &s.params, &cx);
            if let Some((old, op)) = &mut s.old {
                let (mut ol, mut or) = (dl, dr);
                old.process(&mut ol, &mut or, op, &cx);
                let d = if warming { 0.0 } else { 1.0 / SWAP_FADE };
                for k in 0..CTL {
                    let x = (s.xf + d * (k + 1) as f32).min(1.0);
                    l[k] = ol[k] + x * (l[k] - ol[k]);
                    r[k] = or[k] + x * (r[k] - or[k]);
                }
                s.xf += d * CTL as f32;
                if s.xf >= 1.0 {
                    if self.grave_fx.len() < self.grave_fx.capacity() {
                        self.grave_fx.extend(s.old.take().map(|o| o.0));
                    }
                }
            }
            let d = if goal > s.on && !warming { 1.0 } else if goal < s.on { -1.0 } else { 0.0 } / ON_FADE;
            for k in 0..CTL {
                let x = crate::math::smoothstep(s.on + d * (k + 1) as f32);
                l[k] = dl[k] + x * (l[k] - dl[k]);
                r[k] = dr[k] + x * (r[k] - dr[k]);
            }
            s.on = (s.on + d * CTL as f32).clamp(0.0, 1.0);
        }
        // uscite di scena completate
        for at in (0..self.order.len()).rev() {
            let i = self.order[at];
            if self.slots[i].as_ref().is_some_and(|s| s.leaving && s.on == 0.0) && self.grave.len() < self.grave.capacity() {
                self.grave.extend(self.slots[i].take());
                self.order.remove(at);
                self.pending.retain(|&k| k != i);
            }
        }
        if self.reorder || self.dip > 0.0 {
            let d = if self.reorder { 1.0 } else { -1.0 } / DIP;
            for k in 0..CTL {
                let g = 1.0 - crate::math::smoothstep(self.dip + d * (k + 1) as f32);
                l[k] *= g;
                r[k] *= g;
            }
            self.dip = (self.dip + d * CTL as f32).clamp(0.0, 1.0);
            if self.reorder && self.dip == 1.0 {
                std::mem::swap(&mut self.order, &mut self.pending);
                self.reorder = false;
            }
        }
    }

    /// Da chiamare a fine blocco: addormenta la catena quando la coda è finita.
    pub fn watch(&mut self, input_silent: bool, out_peak: f32, frames: usize, sr: f32) {
        if !input_silent || out_peak > 1e-7 {
            self.quiet = 0;
            self.asleep = false;
            return;
        }
        if self.asleep {
            return;
        }
        self.quiet = self.quiet.saturating_add(frames as u32);
        let hold = self.slots.iter().flatten().map(|s| s.fx.hold(&s.params, sr)).max().unwrap_or(0);
        if self.quiet > hold {
            self.reset();
            self.asleep = true;
        }
    }
}
