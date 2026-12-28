"""Le operazioni sul progetto. `apply_ops` è pura: riceve un progetto, ne restituisce uno nuovo.

I progetti sono trattati come immutabili: si copiano solo i pezzi toccati (`_Draft`), così un'operazione
su una clip non costa quanto rileggere tutte le note del brano.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from pydantic import ValidationError

from .cover import allowed, is_web_page
from .delta import sort_notes
from .effects import EFFECTS, check_params, check_value, merge_params
from .errors import NotFound, OpError, explain
from .harmony import transpose_chord, transpose_key, uses_flats
from .models import (
    AutomationPoint, Clip, Effect, Marker, Model, Note, Project, Track, new_id,
)

__all__ = ["OpError", "NotFound", "apply_ops", "OPS", "DRUM_ROLES", "is_drums", "played_length"]

DRUM_ROLES = {"drums", "kick", "snare", "toms", "hihat", "cymbals"}
ROLE_COLORS = {
    "mix": "#6B6B6B", "vocals": "#FF5A5F", "drums": "#0A0A0A", "bass": "#3B5BFF",
    "guitar": "#F59E0B", "piano": "#10B981", "other": "#8B5CF6",
}
EXTRA_COLORS = ("#EC4899", "#06B6D4", "#84CC16", "#F97316", "#0F766E", "#A16207", "#BE185D")

BPM = (20.0, 400.0)
SEMITONES = 36
STRETCH = (0.25, 4.0)
_EPS = 0.02  # tolleranza in secondi sugli arrotondamenti dei tempi

AssetDuration = Callable[[str], float | None]


def is_drums(track: Track) -> bool:
    if track.role in DRUM_ROLES:
        return True
    try:
        from plak.instruments import catalog

        return track.instrument is not None and catalog.strumento(track.instrument).kit
    except Exception:
        return False  # catalogo assente o strumento ignoto: fa fede il ruolo


def played_length(clip: Clip, asset_duration: float) -> float:
    return asset_duration * clip.stretch


# --- bozza copy-on-write ---------------------------------------------------

class _Draft:
    def __init__(self, project: Project, asset_duration: AssetDuration):
        self.p = project.model_copy()
        self.asset_duration = asset_duration
        self._own: set[int] = set()

    def track(self, track_id: Any, *, write: bool = True) -> Track:
        for i, t in enumerate(self.p.tracks):
            if t.id == track_id:
                if write and id(t) not in self._own:
                    t = t.model_copy(update={
                        "clips": list(t.clips), "effects": list(t.effects), "automation": dict(t.automation),
                    })
                    self.p.tracks = [*self.p.tracks[:i], t, *self.p.tracks[i + 1:]]
                    self._own.add(id(t))
                    self._keep(t)
                return t
        raise NotFound(f"La traccia «{track_id}» non esiste. {_listing('Tracce', self.p.tracks)}")

    def clip(self, track_id: Any, clip_id: Any) -> tuple[Track, int, Clip]:
        """La clip in copia modificabile, già al suo posto nella traccia."""
        track = self.track(track_id)
        for i, c in enumerate(track.clips):
            if c.id == clip_id:
                if id(c) not in self._own:
                    c = c.model_copy()
                    track.clips[i] = c
                    self._own.add(id(c))
                    self._keep(c)
                return track, i, c
        for other in self.p.tracks:
            if any(c.id == clip_id for c in other.clips):
                raise NotFound(f"La clip «{clip_id}» sta nella traccia «{other.id}» ({other.name}), non in «{track_id}»")
        raise NotFound(f"La clip «{clip_id}» non esiste nella traccia «{track.name}». {_listing('Clip', track.clips)}")

    def _keep(self, obj: Any) -> None:
        # finché la bozza vive, gli id() degli oggetti copiati non si possono riusare
        self.__dict__.setdefault("_alive", []).append(obj)

    def ids(self) -> set[str]:
        out = {e.id for e in self.p.master.effects} | {m.id for m in self.p.markers}
        for t in self.p.tracks:
            out.add(t.id)
            out.update(c.id for c in t.clips)
            out.update(e.id for e in t.effects)
        return out


def _listing(title: str, items: Iterable[Any], limit: int = 40) -> str:
    items = list(items)
    if not items:
        return f"{title}: nessuna."
    shown = ", ".join(f"{i.id} ({getattr(i, 'name', '') or getattr(i, 'type', '') or 'senza nome'})" for i in items[:limit])
    return f"{title}: {shown}" + (f" e altre {len(items) - limit}." if len(items) > limit else ".")


# --- lettura dei parametri ---------------------------------------------------

_NOTHING = object()


def _get(op: dict[str, Any], name: str, default: Any = _NOTHING) -> Any:
    if op.get(name) is None:
        if default is _NOTHING:
            raise OpError(f"manca «{name}»")
        return default
    return op[name]


def _number(op: dict[str, Any], name: str, low: float, high: float, default: Any = _NOTHING) -> float:
    value = _get(op, name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise OpError(f"«{name}» deve essere un numero, non {value!r}")
    if not low <= value <= high:
        raise OpError(f"«{name}» deve stare tra {low:g} e {high:g}, non {value:g}")
    return float(value)


def _integer(op: dict[str, Any], name: str, low: int, high: int, default: Any = _NOTHING) -> int:
    value = _number(op, name, low, high, default)
    if value != int(value):
        raise OpError(f"«{name}» deve essere un numero intero, non {value:g}")
    return int(value)


def _object(op: dict[str, Any], name: str) -> dict[str, Any]:
    value = _get(op, name)
    if isinstance(value, Model):
        return value.json_dict()
    if not isinstance(value, dict):
        raise OpError(f"«{name}» deve essere un oggetto")
    return dict(value)


def _list(op: dict[str, Any], name: str, default: Any = _NOTHING) -> list:
    value = _get(op, name, default)
    if not isinstance(value, (list, tuple)):
        raise OpError(f"«{name}» deve essere una lista")
    return list(value)


def _build[M: Model](cls: type[M], data: dict[str, Any], where: str) -> M:
    try:
        return cls.model_validate(data)
    except ValidationError as exc:
        message = explain(exc, where)
        if any(e["type"] == "extra_forbidden" for e in exc.errors(include_url=False)):
            message += f". Campi ammessi: {', '.join(f.alias or n for n, f in cls.model_fields.items())}"
        raise OpError(message) from None


def _assign(obj: Model, patch: dict[str, Any], allowed: dict[str, str], where: str, hints: dict[str, str] | None = None) -> None:
    """Applica solo i campi ammessi, validandoli uno a uno."""
    by_name = {**{alias: field for alias, field in allowed.items()}, **{f: f for f in allowed.values()}}
    if not patch:
        raise OpError(f"{where}: «patch» è vuoto. Campi: {', '.join(allowed)}")
    for key, value in patch.items():
        field = by_name.get(key)
        if not field:
            hint = (hints or {}).get(key)
            raise OpError(f"{where}: «{key}» non si può cambiare qui. " + (hint or f"Campi: {', '.join(allowed)}"))
        try:
            type(obj).__pydantic_validator__.validate_assignment(obj, field, value)
        except ValidationError as exc:
            raise OpError(explain(exc, where)) from None


def _allowed(cls: type[Model], *names: str) -> dict[str, str]:
    return {(cls.model_fields[n].alias or n): n for n in names}


_PROJECT_PATCH = _allowed(Project, "name", "bpm", "time_signature", "key", "beats", "downbeats", "chords", "sections", "source")
_TRACK_PATCH = _allowed(Track, "name", "role", "color", "gain_db", "pan", "mute", "solo", "instrument", "instrument_params", "origin")
_CLIP_PATCH = _allowed(Clip, "name", "start", "offset", "duration", "gain_db", "fade_in", "fade_out", "muted", "transpose", "stretch", "asset_id")
_EFFECT_PATCH = _allowed(Effect, "enabled", "params")
_MARKER_PATCH = _allowed(Marker, "start", "end", "text")
MARKERS = 300


# --- controlli condivisi -----------------------------------------------------

def _check_gain(value: float, where: str) -> None:
    if not -100 <= value <= 24:
        raise OpError(f"{where}: «gainDb» deve stare tra -100 e 24 dB, non {value:g}")


def _fix_clip(d: _Draft, track: Track, clip: Clip) -> None:
    """Coerenza della clip con la traccia e con l'audio a cui punta."""
    where = f"Clip «{clip.name or clip.id}»"
    if clip.duration <= 0:
        raise OpError(f"{where}: «duration» deve essere maggiore di zero")
    if clip.start < 0:
        raise OpError(f"{where}: «start» non può essere negativo ({clip.start:g})")
    if clip.offset < 0:
        raise OpError(f"{where}: «offset» non può essere negativo ({clip.offset:g})")
    if clip.fade_in < 0 or clip.fade_out < 0:
        raise OpError(f"{where}: le dissolvenze non possono essere negative")
    _check_gain(clip.gain_db, where)
    if abs(clip.transpose) > SEMITONES:
        raise OpError(f"{where}: «transpose» deve stare tra -{SEMITONES} e {SEMITONES} semitoni")
    if track.kind == "midi":
        if clip.asset_id is not None:
            raise OpError(f"{where}: in una traccia midi si mettono «notes», non «assetId»")
        if clip.stretch != 1:
            raise OpError(f"{where}: «stretch» vale solo per l'audio. Per le note si usa notes.set o project.setTempo")
        if clip.transpose != int(clip.transpose):
            raise OpError(f"{where}: nelle clip midi «transpose» è in semitoni interi")
        clip.notes = clip.notes if clip.notes is not None else []
    else:
        if clip.notes is not None:
            raise OpError(f"{where}: le note vanno in una traccia con kind=\"midi\"")
        if clip.asset_id is None:
            raise OpError(f"{where}: manca «assetId»")
        if not STRETCH[0] - 1e-9 <= clip.stretch <= STRETCH[1] + 1e-9:
            raise OpError(f"{where}: «stretch» deve stare tra {STRETCH[0]:g} e {STRETCH[1]:g}, non {clip.stretch:g}")
        length = _asset_length(d, clip, where)
        if clip.offset + clip.duration > length + _EPS:
            raise OpError(
                f"{where}: «offset» + «duration» ({clip.offset + clip.duration:.3f} s) supera l'audio disponibile ({length:.3f} s)"
            )
        if clip.offset + clip.duration > length:
            clip.duration = max(length - clip.offset, 1e-3)
    clip.fade_in = min(clip.fade_in, clip.duration)
    clip.fade_out = min(clip.fade_out, clip.duration)


def _asset_length(d: _Draft, clip: Clip, where: str) -> float:
    seconds = d.asset_duration(clip.asset_id or "")
    if seconds is None:
        raise NotFound(f"{where}: l'audio «{clip.asset_id}» non esiste in questo progetto")
    return played_length(clip, seconds)


def _notes_end(notes: Iterable[Note]) -> float:
    return max((n.start + n.duration for n in notes), default=0.0)


def _new_clip(d: _Draft, track: Track, data: Any, taken: set[str]) -> Clip:
    if isinstance(data, Model):
        data = data.json_dict()
    if not isinstance(data, dict):
        raise OpError("«clip» deve essere un oggetto")
    data = dict(data)
    if data.get("duration") is None:
        if track.kind == "midi":
            probe = [_build(Note, n if isinstance(n, dict) else {}, f"nota {i + 1}") for i, n in enumerate(data.get("notes") or [])]
            data["duration"] = _notes_end(probe) or 1.0
        else:
            asset_id = data.get("assetId") or data.get("asset_id")
            seconds = d.asset_duration(asset_id) if isinstance(asset_id, str) else None
            if seconds is not None:
                offset, stretch = data.get("offset") or 0.0, data.get("stretch") or 1.0
                if isinstance(offset, (int, float)) and isinstance(stretch, (int, float)):
                    data["duration"] = seconds * stretch - offset
    clip = _build(Clip, data, "Clip")
    _claim(clip.id, taken, "clip")
    if clip.notes is not None:
        clip.notes = _check_notes(clip.notes)
    # lo stato della resa lo decide lo store
    clip.render_status = "ready"
    if clip.render_asset_id and d.asset_duration(clip.render_asset_id) is None:
        clip.render_asset_id = None
    _fix_clip(d, track, clip)
    return clip


def _claim(new: str, taken: set[str], what: str) -> None:
    if not new or not all(ch.isalnum() or ch in "_-" for ch in new) or len(new) > 64:
        raise OpError(f"L'id di {what} «{new}» non è valido: solo lettere, cifre, _ e - (o niente, e lo sceglie Plak)")
    if new in taken:
        raise OpError(f"L'id «{new}» è già usato: se ne scelga un altro o si lasci vuoto")
    taken.add(new)


def _check_notes(notes: list[Note]) -> list[Note]:
    seen: set[str] = set()
    for n in notes:
        if n.start < 0:
            raise OpError(f"La nota «{n.id}» comincia prima della clip (start {n.start:g})")
        if n.id in seen:
            raise OpError(f"Due note hanno lo stesso id «{n.id}»")
        seen.add(n.id)
    return sort_notes(notes)


def _check_effect(d: _Draft, effect: Effect, owner: str) -> None:
    effect.params = check_params(effect.type, effect.params, fill=True)
    if effect.type == "duck":
        source = effect.params["source"]
        if source and (source == owner or all(t.id != source for t in d.p.tracks)):
            others = [t for t in d.p.tracks if t.id != owner]
            raise OpError(f"duck.source «{source}» non è un'altra traccia. {_listing('Tracce', others)}")


def _check_automation(track: Track, param: str) -> None:
    if param in ("gainDb", "pan"):
        return
    effect_id, _, name = param.partition(".")
    effect = next((e for e in track.effects if e.id == effect_id), None)
    if effect is None:
        raise OpError(f"Automazione «{param}»: usare gainDb, pan o <effectId>.<parametro>. {_listing('Effetti', track.effects)}")
    spec = EFFECTS[effect.type]
    numeric = [k for k, v in spec.items() if len(v) == 3]
    if name not in numeric:
        raise OpError(f"L'effetto {effect.type} non ha «{name}» da automatizzare. Parametri: {', '.join(numeric)}")


def _points(track: Track, param: str, raw: list[Any]) -> list[AutomationPoint]:
    _check_automation(track, param)
    points = {}
    for i, item in enumerate(raw):
        if isinstance(item, Model):
            item = item.json_dict()
        point = _build(AutomationPoint, item, f"Punto {i + 1}")
        if point.time < 0:
            raise OpError(f"Punto {i + 1}: «time» non può essere negativo")
        if param == "gainDb":
            # sotto -100 è silenzio: ci si arriva abbassando il cursore di una traccia che sfuma
            _check_gain(point.value if point.value < -400 else max(-100.0, point.value), f"Punto {i + 1}")
        elif param == "pan":
            if not -1 <= point.value <= 1:
                raise OpError(f"Punto {i + 1}: «pan» deve stare tra -1 e 1, non {point.value:g}")
        else:
            effect_id, _, name = param.partition(".")
            kind = next(e.type for e in track.effects if e.id == effect_id)
            check_value(kind, name, point.value)
        points[point.time] = point
    return [points[t] for t in sorted(points)]


def _check_track(track: Track) -> None:
    where = f"Traccia «{track.name}»"
    if not track.name.strip():
        raise OpError("La traccia ha bisogno di un nome")
    _check_gain(track.gain_db, where)
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", track.color):
        raise OpError(f"{where}: «color» deve essere come #3B5BFF, non {track.color!r}")
    if track.kind == "midi":
        if not track.instrument:
            raise OpError(f"{where}: una traccia midi ha bisogno di «instrument» (un id del catalogo strumenti)")
        _check_instrument(track.instrument, where)
    elif track.instrument:
        raise OpError(f"{where}: «instrument» vale solo per le tracce midi")


def _check_instrument(instrument: str, where: str) -> None:
    try:
        from plak.instruments import catalog
    except ImportError:
        return  # catalogo non ancora disponibile: non si può controllare
    try:
        found = catalog.get(instrument)
    except Exception:
        found = None
    if found is not None:
        return
    try:
        near = [i.id for i in catalog.search(instrument.replace(".", " "))][:6]
    except Exception:
        near = []
    hint = f" Simili: {', '.join(near)}." if near else " L'elenco è in GET /api/instruments."
    raise OpError(f"{where}: lo strumento «{instrument}» non esiste.{hint}")


def _pick_color(p: Project, role: str) -> str:
    used = Counter(t.color.upper() for t in p.tracks)
    wanted = ROLE_COLORS.get(role)
    if wanted and not used[wanted]:
        return wanted
    # a parità d'uso vale l'ordine di DESIGN.md
    return min(EXTRA_COLORS, key=lambda c: used[c])


def _index(op: dict[str, Any], length: int, default: Any = _NOTHING) -> int:
    value = _integer(op, "index", -1_000_000, 1_000_000, default)
    return max(0, min(value if value >= 0 else length + 1 + value, length))


# --- operazioni ---------------------------------------------------------------

OPS: dict[str, Callable[[_Draft, dict[str, Any]], None]] = {}
_KEYS: dict[str, set[str]] = {}


def _op(name: str, *keys: str):
    def register(fn: Callable[[_Draft, dict[str, Any]], None]):
        OPS[name], _KEYS[name] = fn, set(keys)
        return fn
    return register


def _check_source(source: dict[str, Any]) -> None:
    url, cover = source.get("url"), source.get("thumbnail")
    if url is not None and not (isinstance(url, str) and is_web_page(url)):
        raise OpError("«source.url» deve essere un indirizzo http o https")
    if cover is not None and not (isinstance(cover, str) and allowed(cover)):
        raise OpError("«source.thumbnail» deve essere una miniatura di YouTube (https://i.ytimg.com/…) "
                      "o un'immagine dentro la cartella del progetto, con percorso relativo")


@_op("project.update", "patch")
def _project_update(d: _Draft, op: dict[str, Any]) -> None:
    patch = _object(op, "patch")
    if isinstance(patch.get("source"), dict):
        _check_source(patch["source"])
        patch["source"] = {**d.p.source.json_dict(), **patch["source"]}
    _assign(d.p, patch, _PROJECT_PATCH, "Progetto", {
        "master": "Per il master si usa master.update o effect.* con target \"master\".",
        "tracks": "Per le tracce si usano track.* e clip.*.",
        "duration": "La durata si calcola da sola dalle clip.",
        "markers": "Per i segnaposti si usa marker.*.",
    })
    if not d.p.name.strip():
        raise OpError("Il progetto ha bisogno di un nome")
    if not BPM[0] <= d.p.bpm <= BPM[1]:
        raise OpError(f"«bpm» deve stare tra {BPM[0]:g} e {BPM[1]:g}, non {d.p.bpm:g}")
    num, den = d.p.time_signature
    if not 1 <= num <= 32 or den not in (1, 2, 4, 8, 16, 32):
        raise OpError(f"Tempo {num}/{den} non valido: es. [4, 4], [3, 4], [6, 8]")
    for name in ("beats", "downbeats"):
        values = getattr(d.p, name)
        if any(b < a for a, b in zip(values, values[1:])):
            raise OpError(f"«{name}» deve essere in ordine crescente")
    for name in ("chords", "sections"):
        for item in getattr(d.p, name):
            if item.end <= item.start:
                raise OpError(f"«{name}»: ogni voce deve finire dopo l'inizio (start {item.start:g}, end {item.end:g})")


@_op("project.setTempo", "bpm")
def _set_tempo(d: _Draft, op: dict[str, Any]) -> None:
    bpm = _number(op, "bpm", *BPM)
    r = d.p.bpm / bpm
    d.p.bpm = bpm
    if r == 1:
        return
    d.p.beats = [b * r for b in d.p.beats]
    d.p.downbeats = [b * r for b in d.p.downbeats]
    d.p.chords = [c.model_copy(update={"start": c.start * r, "end": c.end * r}) for c in d.p.chords]
    d.p.sections = [s.model_copy(update={"start": s.start * r, "end": s.end * r}) for s in d.p.sections]
    d.p.markers = [m.model_copy(update={"start": m.start * r, "end": None if m.end is None else m.end * r}) for m in d.p.markers]
    for t in [t.id for t in d.p.tracks]:
        track = d.track(t)
        track.automation = {
            k: [pt.model_copy(update={"time": pt.time * r}) for pt in v] for k, v in track.automation.items()
        }
        for c in [c.id for c in track.clips]:
            _, _, clip = d.clip(t, c)
            for name in ("start", "offset", "duration", "fade_in", "fade_out"):
                setattr(clip, name, getattr(clip, name) * r)
            if track.kind == "midi":
                clip.notes = [
                    n.model_copy(update={"start": n.start * r, "duration": n.duration * r}) for n in clip.notes or []
                ]
            else:
                clip.stretch = _snap(clip.stretch * r)
                if not STRETCH[0] <= clip.stretch <= STRETCH[1]:
                    slow = STRETCH[1] / clip.stretch
                    raise OpError(
                        f"{bpm:g} bpm è troppo lontano: «{clip.name or track.name}» andrebbe stirata {clip.stretch:.2f} volte "
                        f"(limiti {STRETCH[0]:g}–{STRETCH[1]:g})"
                        + (f". Il minimo qui è circa {math.ceil(bpm / slow)} bpm" if clip.stretch > STRETCH[1] else "")
                    )


def _snap(value: float) -> float:
    """Andata e ritorno di tempo devono ridare lo stesso stretch, non 1.0000000002."""
    value = round(value, 9)
    return 1.0 if abs(value - 1) < 1e-7 else value


@_op("project.transpose", "semitones")
def _transpose(d: _Draft, op: dict[str, Any]) -> None:
    semitones = _integer(op, "semitones", -24, 24)
    if semitones == 0:
        return
    d.p.key = transpose_key(d.p.key, semitones)
    flats = uses_flats(d.p.key)
    d.p.chords = [c.model_copy(update={"name": transpose_chord(c.name, semitones, flats)}) for c in d.p.chords]
    for t in list(d.p.tracks):
        if is_drums(t) or not t.clips:
            continue
        for c in t.clips:
            _, _, clip = d.clip(t.id, c.id)
            if t.kind == "audio":
                clip.transpose = round(clip.transpose + semitones, 6)
                if abs(clip.transpose) > SEMITONES:
                    raise OpError(f"La clip «{clip.name or t.name}» arriverebbe a {clip.transpose:+g} semitoni: il limite è ±{SEMITONES}")
                continue
            for n in clip.notes or []:
                if not 0 <= n.pitch + semitones <= 127:
                    raise OpError(f"In «{t.name}» la nota {n.pitch} uscirebbe dall'estensione (0–127)")
            clip.notes = [n.model_copy(update={"pitch": n.pitch + semitones}) for n in clip.notes or []]


def _place(d: _Draft, marker: Marker) -> None:
    """Il segnaposto al suo posto, in ordine di tempo; prende quello di chi ha lo stesso id."""
    marker.text = " ".join(marker.text.split())
    if marker.end is not None and marker.end <= marker.start:
        raise OpError(f"Il segnaposto finisce prima di cominciare (start {marker.start:g}, end {marker.end:g}): per un punto solo si lascia «end» vuoto")
    d.p.markers = sorted([*(m for m in d.p.markers if m.id != marker.id), marker], key=lambda m: m.start)


def _marker(d: _Draft, op: dict[str, Any]) -> Marker:
    wanted = _get(op, "markerId")
    if found := next((m for m in d.p.markers if m.id == wanted), None):
        return found
    listed = ", ".join(f"{m.id} ({m.text[:30] or 'senza testo'})" for m in d.p.markers[:40]) or "nessuno"
    raise NotFound(f"Il segnaposto «{wanted}» non esiste. Segnaposti: {listed}.")


@_op("marker.add", "marker")
def _marker_add(d: _Draft, op: dict[str, Any]) -> None:
    marker = _build(Marker, _object(op, "marker"), "Segnaposto")
    _claim(marker.id, d.ids(), "segnaposto")
    if len(d.p.markers) >= MARKERS:
        raise OpError(f"Ci sono già {MARKERS} segnaposti: prima se ne toglie qualcuno")
    _place(d, marker)


@_op("marker.update", "markerId", "patch")
def _marker_update(d: _Draft, op: dict[str, Any]) -> None:
    marker = _marker(d, op).model_copy()
    _assign(marker, _object(op, "patch"), _MARKER_PATCH, "Segnaposto")
    _place(d, marker)


@_op("marker.remove", "markerId")
def _marker_remove(d: _Draft, op: dict[str, Any]) -> None:
    gone = _marker(d, op)
    d.p.markers = [m for m in d.p.markers if m is not gone]


@_op("track.add", "track", "index")
def _track_add(d: _Draft, op: dict[str, Any]) -> None:
    data = _object(op, "track")
    raw_clips = data.pop("clips", None) or []
    raw_automation = data.pop("automation", None) or {}
    if not isinstance(raw_clips, (list, tuple)) or not isinstance(raw_automation, dict):
        raise OpError("Traccia: «clips» deve essere una lista e «automation» un oggetto")
    track = _build(Track, data, "Traccia")
    if "color" not in track.model_fields_set or track.color in ("", Track.model_fields["color"].default):
        track.color = _pick_color(d.p, track.role)
    _check_track(track)
    taken = d.ids()
    _claim(track.id, taken, "traccia")
    for effect in track.effects:
        _claim(effect.id, taken, "effetto")
        _check_effect(d, effect, track.id)
    track.clips = [_new_clip(d, track, c, taken) for c in raw_clips]
    for param, raw in raw_automation.items():
        if points := _points(track, param, list(raw)):
            track.automation[param] = points
    last = len(d.p.tracks)  # senza indice si va in fondo, ma sopra al «Brano originale»
    while track.role != "mix" and last and d.p.tracks[last - 1].role == "mix":
        last -= 1
    index = _index(op, len(d.p.tracks), last)
    d.p.tracks = [*d.p.tracks[:index], track, *d.p.tracks[index:]]


@_op("track.update", "trackId", "patch")
def _track_update(d: _Draft, op: dict[str, Any]) -> None:
    track = d.track(_get(op, "trackId"))
    before = track.gain_db
    _assign(track, _object(op, "patch"), _TRACK_PATCH, f"Traccia «{track.name}»", {
        "clips": "Per le clip si usano clip.* e notes.*.",
        "effects": "Per gli effetti si usa effect.*.",
        "automation": "Per l'automazione si usa automation.set.",
        "kind": "Il tipo non cambia: si crea una traccia nuova.",
    })
    _check_track(track)
    # il volume automatizzato segue quello della traccia, altrimenti il cursore non farebbe niente; senza limiti qui
    # (li mette il motore), o giù e su col cursore rovinerebbe le sfumature
    if (points := track.automation.get("gainDb")) and track.gain_db != before:
        moved = [p.model_copy(update={"value": round(p.value + track.gain_db - before, 3)}) for p in points]
        track.automation = {**track.automation, "gainDb": moved}


@_op("track.remove", "trackId")
def _track_remove(d: _Draft, op: dict[str, Any]) -> None:
    gone = d.track(_get(op, "trackId"), write=False)
    d.p.tracks = [t for t in d.p.tracks if t is not gone]
    for t in list(d.p.tracks):
        if any(e.type == "duck" and e.params.get("source") == gone.id for e in t.effects):
            track = d.track(t.id)
            track.effects = [_without_source(e, gone.id) for e in track.effects]
    if any(e.type == "duck" and e.params.get("source") == gone.id for e in d.p.master.effects):
        d.p.master = d.p.master.model_copy(update={"effects": [_without_source(e, gone.id) for e in d.p.master.effects]})


def _without_source(effect: Effect, track_id: str) -> Effect:
    if effect.type == "duck" and effect.params.get("source") == track_id:
        return effect.model_copy(update={"params": {**effect.params, "source": ""}})
    return effect


@_op("track.move", "trackId", "index")
def _track_move(d: _Draft, op: dict[str, Any]) -> None:
    track = d.track(_get(op, "trackId"), write=False)
    rest = [t for t in d.p.tracks if t is not track]
    index = _index(op, len(rest))
    d.p.tracks = [*rest[:index], track, *rest[index:]]


@_op("track.duplicate", "trackId")
def _track_duplicate(d: _Draft, op: dict[str, Any]) -> None:
    src = d.track(_get(op, "trackId"), write=False)
    ids = {e.id: new_id("fx") for e in src.effects}
    automation = {}
    for param, points in src.automation.items():
        head, dot, tail = param.partition(".")
        automation[ids.get(head, head) + dot + tail] = points
    copy = src.model_copy(update={
        "id": new_id("trk"), "name": f"{src.name} (copia)", "color": _pick_color(d.p, src.role), "solo": False,
        "clips": [c.model_copy(update={"id": new_id("clip")}) for c in src.clips],
        "effects": [e.model_copy(update={"id": ids[e.id]}) for e in src.effects],
        "automation": automation,
    })
    at = d.p.tracks.index(src) + 1
    d.p.tracks = [*d.p.tracks[:at], copy, *d.p.tracks[at:]]


@_op("clip.add", "trackId", "clip")
def _clip_add(d: _Draft, op: dict[str, Any]) -> None:
    track = d.track(_get(op, "trackId"))
    track.clips.append(_new_clip(d, track, _get(op, "clip"), d.ids()))


@_op("clip.update", "trackId", "clipId", "patch")
def _clip_update(d: _Draft, op: dict[str, Any]) -> None:
    track, _, clip = d.clip(_get(op, "trackId"), _get(op, "clipId"))
    patch = _object(op, "patch")
    before = clip.stretch
    notes = patch.pop("notes", None)
    if patch or notes is None:
        _assign(clip, patch, _CLIP_PATCH, f"Clip «{clip.name or clip.id}»", {
            "renderAssetId": "La resa la gestisce Plak.", "renderStatus": "La resa la gestisce Plak.",
        })
    if notes is not None:
        if track.kind != "midi":
            raise OpError("Le note si scrivono solo in una traccia midi")
        clip.notes = _check_notes([_note(n, i) for i, n in enumerate(_list({"notes": notes}, "notes"))])
    if clip.stretch != before and before > 0 and clip.stretch > 0:
        # la stessa porzione di musica, più lunga o più corta
        clip.stretch = _snap(clip.stretch)
        for name in ("offset", "duration"):
            if name not in patch:
                setattr(clip, name, getattr(clip, name) * clip.stretch / before)
    _fix_clip(d, track, clip)


@_op("clip.remove", "trackId", "clipId")
def _clip_remove(d: _Draft, op: dict[str, Any]) -> None:
    track, index, _ = d.clip(_get(op, "trackId"), _get(op, "clipId"))
    del track.clips[index]


@_op("clip.split", "trackId", "clipId", "time")
def _clip_split(d: _Draft, op: dict[str, Any]) -> None:
    track, index, clip = d.clip(_get(op, "trackId"), _get(op, "clipId"))
    time = _number(op, "time", 0, 1e6)
    at = time - clip.start
    if not 0.005 <= at <= clip.duration - 0.005:
        raise OpError(
            f"Il taglio a {time:g} s cade fuori dalla clip, che va da {clip.start:.3f} a {clip.start + clip.duration:.3f} s (tempi della timeline)"
        )
    right = clip.model_copy(update={
        "id": new_id("clip"), "start": time, "offset": clip.offset + at, "duration": clip.duration - at, "fade_in": 0.0,
    })
    if clip.notes is not None:
        cut = clip.offset + at
        right.offset = 0.0
        right.notes = [n.model_copy(update={"start": n.start - cut}) for n in clip.notes if n.start >= cut - 1e-6]
        for n in right.notes:
            n.start = max(0.0, n.start)
        clip.notes = [
            n if n.start + n.duration <= cut else n.model_copy(update={"duration": cut - n.start})
            for n in clip.notes if n.start < cut - 1e-6
        ]
    clip.duration, clip.fade_out = at, 0.0
    clip.fade_in = min(clip.fade_in, clip.duration)
    right.fade_out = min(right.fade_out, right.duration)
    track.clips.insert(index + 1, right)


@_op("clip.duplicate", "trackId", "clipId", "times", "gap")
def _clip_duplicate(d: _Draft, op: dict[str, Any]) -> None:
    track, index, clip = d.clip(_get(op, "trackId"), _get(op, "clipId"))
    times = _integer(op, "times", 1, 500, 1)
    step = clip.duration + _number(op, "gap", -clip.duration * 0.999, 1e5, 0.0)
    track.clips[index + 1:index + 1] = [
        clip.model_copy(update={"id": new_id("clip"), "start": clip.start + step * k}) for k in range(1, times + 1)
    ]


def _note(data: Any, i: int) -> Note:
    if isinstance(data, Note):
        return data.model_copy()
    if not isinstance(data, dict):
        raise OpError(f"Nota {i + 1}: deve essere un oggetto con pitch, start, duration")
    return _build(Note, {k: v for k, v in data.items() if not (k == "id" and not v)}, f"Nota {i + 1}")


def _midi_clip(d: _Draft, op: dict[str, Any]) -> Clip:
    track, _, clip = d.clip(_get(op, "trackId"), _get(op, "clipId"))
    if track.kind != "midi":
        raise OpError(f"«{track.name}» è una traccia audio: non ha note. Per averle: job transcribe o convert")
    return clip


def _make_room(clip: Clip, touched: Iterable[Note]) -> None:
    """Le note scritte devono sentirsi: se finiscono oltre il bordo, la clip si allunga."""
    clip.duration = max(clip.duration, _notes_end(touched) - clip.offset)


@_op("notes.set", "trackId", "clipId", "notes")
def _notes_set(d: _Draft, op: dict[str, Any]) -> None:
    clip = _midi_clip(d, op)
    clip.notes = _check_notes([_note(n, i) for i, n in enumerate(_list(op, "notes"))])
    _make_room(clip, clip.notes)


@_op("notes.edit", "trackId", "clipId", "add", "update", "remove")
def _notes_edit(d: _Draft, op: dict[str, Any]) -> None:
    clip = _midi_clip(d, op)
    notes = {n.id: n for n in clip.notes or []}
    touched: list[Note] = []
    known = lambda: f"Note della clip: {', '.join(list(notes)[:30])}{'…' if len(notes) > 30 else ''}" if notes else "La clip è vuota"
    if not any(op.get(k) for k in ("add", "update", "remove")):
        raise OpError("serve almeno uno tra «add», «update» e «remove»")
    for note_id in _list(op, "remove", ()):
        if notes.pop(note_id if isinstance(note_id, str) else "", None) is None:
            raise NotFound(f"La nota «{note_id}» non esiste. {known()}")
    for item in _list(op, "update", ()):
        if isinstance(item, Model):
            item = item.json_dict()
        note_id = item.get("id") if isinstance(item, dict) else None
        if note_id not in notes:
            raise NotFound(f"La nota «{note_id}» non esiste. {known()}")
        notes[note_id] = _build(Note, {**notes[note_id].json_dict(), **item}, f"Nota «{note_id}»")
        touched.append(notes[note_id])
    for i, item in enumerate(_list(op, "add", ())):
        note = _note(item, i)
        if note.id in notes:
            raise OpError(f"La nota «{note.id}» esiste già: si usi «update»")
        notes[note.id] = note
        touched.append(note)
    clip.notes = _check_notes(list(notes.values()))
    _make_room(clip, touched)


class _Rack:
    """La catena di effetti di una traccia o del master, già in copia modificabile."""

    def __init__(self, d: _Draft, target: Any):
        self.track = None
        if target == "master":
            d.p.master = d.p.master.model_copy(update={"effects": list(d.p.master.effects)})
            self.effects, self.owner, self.name = d.p.master.effects, "master", "master"
        else:
            self.track = d.track(target)
            self.effects, self.owner, self.name = self.track.effects, self.track.id, self.track.name

    def find(self, effect_id: Any) -> int:
        for i, e in enumerate(self.effects):
            if e.id == effect_id:
                return i
        raise NotFound(f"L'effetto «{effect_id}» non esiste su «{self.name}». {_listing('Effetti', self.effects)}")


@_op("effect.add", "target", "effect", "index")
def _effect_add(d: _Draft, op: dict[str, Any]) -> None:
    rack = _Rack(d, _get(op, "target"))
    data = _object(op, "effect")
    if isinstance(data.get("params"), dict):
        # controllati qui, con messaggi che elencano i parametri veri
        kind = data.get("type")
        data["params"] = check_params(kind, data["params"], fill=True) if kind in EFFECTS else {}
    effect = _build(Effect, data, "Effetto")
    _claim(effect.id, d.ids(), "effetto")
    _check_effect(d, effect, rack.owner)
    rack.effects.insert(_index(op, len(rack.effects), len(rack.effects)), effect)


@_op("effect.update", "target", "effectId", "patch")
def _effect_update(d: _Draft, op: dict[str, Any]) -> None:
    rack = _Rack(d, _get(op, "target"))
    index = rack.find(_get(op, "effectId"))
    effect = rack.effects[index].model_copy()
    patch = _object(op, "patch")
    if "params" in patch:
        patch["params"] = merge_params(effect.type, effect.params, _object(patch, "params"))
    _assign(effect, patch, _EFFECT_PATCH, f"Effetto {effect.type}", {"type": "Il tipo non cambia: si aggiunge un effetto nuovo."})
    _check_effect(d, effect, rack.owner)
    rack.effects[index] = effect


@_op("effect.remove", "target", "effectId")
def _effect_remove(d: _Draft, op: dict[str, Any]) -> None:
    rack = _Rack(d, _get(op, "target"))
    gone = rack.effects.pop(rack.find(_get(op, "effectId")))
    if rack.track:
        rack.track.automation = {k: v for k, v in rack.track.automation.items() if k.partition(".")[0] != gone.id}


@_op("effect.move", "target", "effectId", "index")
def _effect_move(d: _Draft, op: dict[str, Any]) -> None:
    rack = _Rack(d, _get(op, "target"))
    effect = rack.effects.pop(rack.find(_get(op, "effectId")))
    rack.effects.insert(_index(op, len(rack.effects)), effect)


@_op("automation.set", "trackId", "param", "points")
def _automation_set(d: _Draft, op: dict[str, Any]) -> None:
    track = d.track(_get(op, "trackId"))
    param = _get(op, "param")
    if not isinstance(param, str):
        raise OpError("«param» deve essere un testo")
    raw = _list(op, "points")
    if not raw:
        track.automation.pop(param, None)
        return
    track.automation[param] = _points(track, param, raw)


@_op("master.update", "patch")
def _master_update(d: _Draft, op: dict[str, Any]) -> None:
    master = d.p.master.model_copy()
    _assign(master, _object(op, "patch"), _allowed(type(master), "gain_db", "limiter", "ceiling_db"), "Master",
            {"effects": "Per gli effetti si usa effect.* con target \"master\"."})
    _check_gain(master.gain_db, "Master")
    if not -24 <= master.ceiling_db <= 0:
        raise OpError(f"Master: «ceilingDb» deve stare tra -24 e 0, non {master.ceiling_db:g}")
    d.p.master = master


# --- ingresso -------------------------------------------------------------------

def apply_ops(project: Project, ops: list[dict[str, Any]], asset_duration: AssetDuration) -> Project:
    """Applica tutte le op a una copia. Se una non va, solleva OpError e l'originale resta com'era."""
    if not isinstance(ops, list) or not ops:
        raise OpError("«ops» deve essere una lista con almeno un'operazione")
    draft = _Draft(project, asset_duration)
    for i, op in enumerate(ops):
        name = op.get("op") if isinstance(op, dict) else None
        prefix = f"Operazione {i + 1} ({name}): " if len(ops) > 1 else f"{name}: "
        if name not in OPS:
            raise OpError(f"Operazione sconosciuta {name!r}. Disponibili: {', '.join(OPS)}")
        if unknown := set(op) - _KEYS[name] - {"op"}:
            raise OpError(f"{prefix}parametri sconosciuti: {', '.join(sorted(unknown))}. Ammessi: {', '.join(sorted(_KEYS[name]))}")
        try:
            OPS[name](draft, op)
        except OpError as exc:
            raise type(exc)(prefix + str(exc)) from None
        except ValidationError as exc:
            raise OpError(prefix + explain(exc)) from None
    end = max((c.start + c.duration for t in draft.p.tracks for c in t.clips), default=0.0)
    draft.p.duration = round(end, 6)
    return draft.p
