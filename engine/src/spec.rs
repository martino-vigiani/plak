//! Progetto JSON -> lista piatta di numeri. Si prepara fuori dal thread audio; il motore la legge in un passaggio.
//!
//! Oltre ai campi del contratto accetta `only: [trackId]` (solo queste, ignorando muto e solo) e `applyMaster: false`.
use crate::fx::mode_of;
use crate::json::Json;
use crate::math::id53;
use crate::params::{defs, index_of, Kind, KINDS};

pub const MAGIC: f64 = 20_261.0;
pub const CLIP_WORDS: usize = 12;
/// Limite di sicurezza per la coda di uno strumento finché non si conosce la lunghezza del suo asset, s.
const TAIL_MAX: f64 = 30.0;

pub struct Reader<'a> {
    pub w: &'a [f64],
    pub i: usize,
}
impl<'a> Reader<'a> {
    pub fn next(&mut self) -> f64 {
        let v = self.w.get(self.i).copied().unwrap_or(0.0);
        self.i += 1;
        v
    }
    pub fn take(&mut self, n: usize) -> &'a [f64] {
        let a = self.i.min(self.w.len());
        let b = (a + n).min(self.w.len());
        self.i = b;
        &self.w[a..b]
    }
}

fn id(j: &Json) -> f64 {
    j.str().map_or(0.0, |s| id53(s.as_bytes()) as f64)
}

/// Un effetto: id, tipo, attivo, modo, sorgente, n, valori.
fn effect(out: &mut Vec<f64>, e: &Json) -> bool {
    let Some(&(_, kind)) = KINDS.iter().find(|k| Some(k.0) == e.get("type").str()) else { return false };
    let p = e.get("params");
    let choice = match kind {
        Kind::Filter => p.get("mode").str().unwrap_or("lp"),
        Kind::Reverb => p.get("space").str().unwrap_or("hall"),
        _ => "",
    };
    let mode = mode_of(kind, choice);
    out.extend([id(e.get("id")), kind as u8 as f64, e.get("enabled").bool_or(true) as u8 as f64, mode as f64, id(p.get("source"))]);
    out.push(defs(kind).len() as f64);
    for d in defs(kind) {
        let def = match (kind, d.name) {
            (Kind::Reverb, "decay") => [0.6, 2.2, 1.7, 6.5][mode as usize],
            (Kind::Reverb, "predelayMs") => [3.0, 18.0, 5.0, 32.0][mode as usize],
            _ => d.def as f64,
        };
        out.push(p.get(d.name).num_or(def));
    }
    true
}

fn effects(out: &mut Vec<f64>, list: &Json) {
    let at = out.len();
    out.push(0.0);
    for e in list.arr() {
        out[at] += effect(out, e) as u8 as f64;
    }
}

struct Clip {
    w: [f64; CLIP_WORDS],
}

fn clips(t: &Json, sr: f64) -> Vec<Clip> {
    let mut v: Vec<Clip> = Vec::new();
    for c in t.get("clips").arr() {
        let asset = if c.get("renderAssetId").str().is_some() { c.get("renderAssetId") } else { c.get("assetId") };
        let (start, dur) = (c.get("start").num_or(0.0), c.get("duration").num_or(0.0));
        let (a, b) = ((start * sr).round(), ((start + dur) * sr).round());
        if c.get("muted").bool_or(false) || asset.str().is_none() || b <= a {
            continue;
        }
        let off = (c.get("offset").num_or(0.0) * sr).round();
        let len = b - a;
        let fade = |k: &str| (c.get(k).num_or(0.0) * sr).round().clamp(0.0, len);
        let (fi, fo) = (fade("fadeIn"), fade("fadeOut"));
        // bordi tagliati a metà del suono: micro-dissolvenza
        let edge_in = (fi == 0.0 && off > 0.0) as u8 as f64;
        // clip suonate da uno strumento: rilascio e riverbero continuano oltre la durata delle note
        let sings = matches!(c.get("notes"), Json::Arr(_)) && c.get("renderAssetId").str().is_some() && fo == 0.0;
        let edge_out = (fo == 0.0 && !sings) as u8 as f64;
        let mut w = [id(c.get("id")), id(asset), a, len, off, c.get("gainDb").num_or(0.0), fi, fo, edge_in, edge_out, 0.0, if sings { TAIL_MAX * sr } else { 0.0 }];
        if off < 0.0 {
            // un offset negativo è silenzio prima dell'inizio dell'asset
            w[2] -= off;
            w[3] += off;
            w[4] = 0.0;
            if w[3] <= 0.0 {
                continue;
            }
        }
        v.push(Clip { w });
    }
    v.sort_by(|x, y| x.w[2].total_cmp(&y.w[2]));
    for i in 1..v.len() {
        let (h, t) = v.split_at_mut(i);
        let (a, b) = (&mut h[i - 1].w, &mut t[0].w);
        // clip divise e ancora attaccate: nessun bordo, il suono è continuo
        let glued = a[1] == b[1] && a[2] + a[3] == b[2] && (a[4] + a[3] - b[4]).abs() <= 1.0 && a[7] == 0.0 && b[6] == 0.0;
        if glued {
            b[4] = a[4] + a[3];
            a[9] = 0.0;
            a[11] = 0.0; // la coda è già nella clip che segue
            b[8] = if a[5] == b[5] { 0.0 } else { 2.0 };
            b[10] = a[5];
        }
    }
    v
}

fn automation(out: &mut Vec<f64>, t: &Json, sr: f64) {
    let at = out.len();
    out.push(0.0);
    for (key, pts) in t.get("automation").obj() {
        let target = match key.as_str() {
            "gainDb" => Some((0.0, 0)),
            "pan" => Some((0.0, 1)),
            k => k.rsplit_once('.').and_then(|(fx, param)| {
                let e = t.get("effects").arr().iter().find(|e| e.get("id").str() == Some(fx))?;
                let kind = KINDS.iter().find(|k| Some(k.0) == e.get("type").str())?.1;
                Some((id(e.get("id")), index_of(kind, param)?))
            }),
        };
        let mut p: Vec<(f64, f64)> = pts.arr().iter().filter_map(|p| Some((p.get("time").num()? * sr, p.get("value").num()?))).collect();
        let (Some((fx, param)), false) = (target, p.is_empty()) else { continue };
        p.sort_by(|a, b| a.0.total_cmp(&b.0));
        out.extend([fx, param as f64, p.len() as f64]);
        p.iter().for_each(|p| out.extend([p.0, p.1]));
        out[at] += 1.0;
    }
}

pub fn compile(src: &[u8], sr: f64) -> Result<Vec<f64>, String> {
    let j = Json::parse(src)?;
    let tracks = j.get("tracks").arr();
    let m = j.get("master");
    let full = j.get("applyMaster").bool_or(true);
    let mut out = vec![MAGIC, 0.0];
    out.push((full && m.get("limiter").bool_or(true)) as u8 as f64);
    out.push(m.get("ceilingDb").num_or(-1.0).clamp(-24.0, 0.0));
    out.push(if full { m.get("gainDb").num_or(0.0) } else { 0.0 });
    effects(&mut out, if full { m.get("effects") } else { &Json::Null });
    let only = j.get("only");
    let only = if let Json::Arr(a) = only { Some(a) } else { None };
    let any_solo = tracks.iter().any(|t| t.get("solo").bool_or(false));
    let mut end = j.get("duration").num_or(0.0) * sr;
    out.push(tracks.len() as f64);
    for t in tracks {
        let at = out.len();
        let mute = t.get("mute").bool_or(false);
        let audible = match only {
            Some(o) => o.iter().any(|o| o.str() == t.get("id").str()),
            None => !mute && (!any_solo || t.get("solo").bool_or(false)),
        };
        out.extend([0.0, id(t.get("id")), t.get("gainDb").num_or(0.0), t.get("pan").num_or(0.0).clamp(-1.0, 1.0)]);
        out.extend([mute as u8 as f64, audible as u8 as f64]);
        let cs = clips(t, sr);
        out.push(cs.len() as f64);
        cs.iter().for_each(|c| out.extend(c.w));
        for c in t.get("clips").arr() {
            end = end.max((c.get("start").num_or(0.0) + c.get("duration").num_or(0.0)) * sr);
        }
        effects(&mut out, t.get("effects"));
        automation(&mut out, t, sr);
        out[at] = (out.len() - at) as f64;
    }
    out[1] = end.round();
    Ok(out)
}
