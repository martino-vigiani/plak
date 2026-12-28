"""Modello dati di Plak. Fonte unica: web/src/types.ts ne è lo specchio.

Tempi SEMPRE in secondi sulla timeline. Audio SEMPRE float32, 48 kHz, stereo, forma (frames, 2).
I nomi JSON sono camelCase (alias), quelli Python snake_case.
"""
from __future__ import annotations

import secrets
import time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

SAMPLE_RATE = 48_000


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


class Model(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid", allow_inf_nan=False)

    def json_dict(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True, mode="json")


Role = Literal[
    "mix", "vocals", "drums", "bass", "guitar", "piano", "other",
    "kick", "snare", "toms", "hihat", "cymbals",
    "keys", "strings", "brass", "winds", "synth", "pad", "lead", "fx",
]

EffectType = Literal[
    "eq", "filter", "compressor", "saturation", "reverb", "delay",
    "chorus", "tremolo", "crush", "width", "duck",
]


class Note(Model):
    id: str = Field(default_factory=lambda: new_id("n"))
    pitch: int = Field(ge=0, le=127)
    start: float  # secondi dall'inizio della clip
    duration: float = Field(gt=0)
    velocity: float = Field(default=0.8, ge=0, le=1)


class Effect(Model):
    id: str = Field(default_factory=lambda: new_id("fx"))
    type: EffectType
    enabled: bool = True
    params: dict[str, float | str] = Field(default_factory=dict)


class AutomationPoint(Model):
    time: float
    value: float


class Clip(Model):
    id: str = Field(default_factory=lambda: new_id("clip"))
    name: str = ""
    start: float = 0.0          # posizione sulla timeline
    offset: float = 0.0         # punto di partenza dentro l'asset suonato
    duration: float             # durata sulla timeline
    gain_db: float = 0.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    muted: bool = False
    asset_id: str | None = None         # audio originale (tracce audio)
    transpose: float = 0.0              # semitoni (audio: Rubber Band; midi: sulle note)
    stretch: float = 1.0                # durata nuova / durata originale
    notes: list[Note] | None = None     # tracce midi
    render_asset_id: str | None = None  # derivato: midi suonato o audio trasposto/stirato
    render_status: Literal["ready", "pending", "error"] = "ready"
    # Il player suona render_asset_id se c'è, altrimenti asset_id.


class Track(Model):
    id: str = Field(default_factory=lambda: new_id("trk"))
    name: str
    kind: Literal["audio", "midi"]
    role: Role = "other"
    color: str = "#111111"
    gain_db: float = 0.0
    pan: float = Field(default=0.0, ge=-1, le=1)
    mute: bool = False
    solo: bool = False
    instrument: str | None = None                       # id del catalogo (tracce midi)
    instrument_params: dict[str, float | str] = Field(default_factory=dict)
    clips: list[Clip] = Field(default_factory=list)
    effects: list[Effect] = Field(default_factory=list)
    automation: dict[str, list[AutomationPoint]] = Field(default_factory=dict)
    # chiavi: "gainDb", "pan", "<effectId>.<param>"
    origin: str = ""  # es. "separazione", "claude", "conversione da Basso"


class Chord(Model):
    start: float
    end: float
    name: str  # "Am", "F#maj7", "N" se nessuno


class Section(Model):
    start: float
    end: float
    label: str


class Marker(Model):
    """Un segnaposto lasciato ascoltando: un punto, o un tratto se c'è `end`."""
    id: str = Field(default_factory=lambda: new_id("mrk"))
    start: float = Field(ge=0)
    end: float | None = None
    text: str = Field(default="", max_length=200)
    by: Literal["utente", "claude"] = "utente"


class Source(Model):
    url: str | None = None
    title: str = ""
    artist: str = ""
    thumbnail: str | None = None


class Master(Model):
    gain_db: float = 0.0
    effects: list[Effect] = Field(default_factory=list)
    limiter: bool = True
    ceiling_db: float = -1.0  # true peak: margine per l'AAC delle AirPods


class Parent(Model):
    """Da dove parte una variante. Il progetto madre può non esserci più: la variante sta in piedi da sola."""
    id: str
    revision: int = 0   # l'ultima modifica della madre che la variante contiene, 0 = nessuna
    label: str = ""     # il nome di quella modifica
    song: str = ""      # il nome del brano da cui discende tutta la famiglia
    time: float = Field(default_factory=time.time)


class Project(Model):
    id: str = Field(default_factory=lambda: new_id("prj"))
    name: str
    parent: Parent | None = None
    created: float = Field(default_factory=time.time)
    updated: float = Field(default_factory=time.time)
    revision: int = 0
    bpm: float = 120.0
    time_signature: tuple[int, int] = (4, 4)
    key: str = ""  # "A minor", "" se ignota
    duration: float = 0.0
    beats: list[float] = Field(default_factory=list)      # vuoto = griglia regolare da bpm, primo beat a 0
    downbeats: list[float] = Field(default_factory=list)
    chords: list[Chord] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)
    markers: list[Marker] = Field(default_factory=list)   # in ordine di tempo
    source: Source = Field(default_factory=Source)
    master: Master = Field(default_factory=Master)
    tracks: list[Track] = Field(default_factory=list)


class Asset(Model):
    id: str
    frames: int
    channels: int = 2
    sample_rate: int = SAMPLE_RATE
    duration: float
    lufs: float | None = None
    peak_db: float | None = None


class Job(Model):
    id: str = Field(default_factory=lambda: new_id("job"))
    type: str
    project_id: str | None = None
    chat: str | None = None     # il progetto della conversazione in cui Claude l'ha fatto partire
    status: Literal["queued", "running", "done", "error", "cancelled"] = "queued"
    progress: float = 0.0
    message: str = ""     # italiano, breve, per l'utente
    params: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None
    error: str | None = None    # frase per l'utente
    detail: str | None = None   # dettaglio tecnico, da non mostrare in primo piano
    created: float = Field(default_factory=time.time)


class InstrumentInfo(Model):
    id: str                 # stabile, es. "organ.church.plenum"
    name: str               # italiano, es. "Organo a canne, pieno"
    family: str             # "Tastiere", "Organi", "Archi", "Fiati", "Ottoni", "Chitarre", "Bassi", "Percussioni", "Batterie", "Voci", "Synth", "Dal mondo"
    tags: list[str] = Field(default_factory=list)
    low: int = 21
    high: int = 108
    polyphonic: bool = True
    quality: int = 2        # 1 base, 2 buona, 3 campionato di pregio
    params: dict[str, Any] = Field(default_factory=dict)  # parametri regolabili con min/max/default
