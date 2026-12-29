import copy

import pytest

from plak.core.errors import NotFound, OpError
from plak.core.ops import OPS
from test_core_support import *  # noqa: F403
from test_core_support import NOTES, clip, core, song, track


def do(store, p, *ops, **kw):
    return store.apply(p.id, list(ops), **kw)


def test_track_add_gives_colors_and_duration(store):
    p = song(store)
    assert [t.color for t in p.tracks] == ["#FF5A5F", "#0A0A0A", "#10B981"]
    assert p.duration == 4.0  # la clip midi finisce a 1+3
    p = do(store, p, {"op": "track.add", "index": 0, "track": {"name": "Voce 2", "kind": "audio", "role": "vocals", "color": "#111111"}},
           {"op": "track.add", "track": {"name": "Archi", "kind": "midi", "role": "strings", "instrument": "x"}})
    assert p.tracks[0].name == "Voce 2"
    assert p.tracks[0].color == "#EC4899" and p.tracks[-1].color == "#06B6D4"


def test_track_update_move_duplicate_remove(store):
    p = song(store)
    p = do(store, p, {"op": "track.update", "trackId": "voce", "patch": {"gainDb": -3, "pan": 0.5, "mute": True, "name": "Solista"}})
    t = track(p, "voce")
    assert (t.gain_db, t.pan, t.mute, t.name) == (-3, 0.5, True, "Solista")
    p = do(store, p, {"op": "track.move", "trackId": "piano", "index": 0})
    assert [t.id for t in p.tracks] == ["piano", "voce", "batt"]
    p = do(store, p, {"op": "effect.add", "target": "voce", "effect": {"id": "fx1", "type": "eq"}},
           {"op": "automation.set", "trackId": "voce", "param": "fx1.lowGain", "points": [{"time": 1, "value": 2}]},
           {"op": "track.duplicate", "trackId": "voce"})
    dup = p.tracks[2]
    assert dup.name == "Solista (copia)" and dup.id != "voce" and dup.clips[0].id != "cv"
    assert list(dup.automation) == [f"{dup.effects[0].id}.lowGain"] and dup.effects[0].id != "fx1"
    p = do(store, p, {"op": "track.remove", "trackId": "voce"})
    assert "voce" not in [t.id for t in p.tracks]


def test_clip_update_stretch_keeps_the_same_music(store):
    p = song(store)
    p = do(store, p, {"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"offset": 1, "duration": 2}})
    p = do(store, p, {"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"stretch": 1.5, "transpose": -2.5, "gainDb": -6}})
    c = clip(p, "voce")
    assert (c.offset, c.duration, c.stretch, c.transpose, c.gain_db) == (1.5, 3.0, 1.5, -2.5, -6)


def test_clip_add_duplicate_remove(store):
    p = song(store)
    asset = clip(p, "voce").asset_id
    p = do(store, p, {"op": "clip.add", "trackId": "voce", "clip": {"assetId": asset, "start": 10, "offset": 1}})
    assert clip(p, "voce", 1).duration == 3.0 and p.duration == 13.0
    p = do(store, p, {"op": "clip.duplicate", "trackId": "voce", "clipId": "cv", "times": 2, "gap": 0.5})
    assert [c.start for c in track(p, "voce").clips] == [0, 4.5, 9.0, 10]
    p = do(store, p, {"op": "clip.remove", "trackId": "voce", "clipId": "cv"})
    assert len(track(p, "voce").clips) == 3


def test_split_audio_and_midi(store):
    p = song(store)
    p = do(store, p, {"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"fadeIn": 0.1, "fadeOut": 0.2}},
           {"op": "clip.split", "trackId": "voce", "clipId": "cv", "time": 1.5})
    a, b = track(p, "voce").clips
    assert (a.duration, a.fade_in, a.fade_out) == (1.5, 0.1, 0)
    assert (b.start, b.offset, b.duration, b.fade_in, b.fade_out) == (1.5, 1.5, 2.5, 0, 0.2)
    p = do(store, p, {"op": "clip.split", "trackId": "piano", "clipId": "cp", "time": 2.0})  # a 1 s dentro la clip
    a, b = track(p, "piano").clips
    assert [(n.pitch, n.start, n.duration) for n in a.notes] == [(60, 0, 0.5), (64, 0.5, 0.5)]
    assert [(n.pitch, n.start, n.duration) for n in b.notes] == [(67, 1.0, 1.0)]
    assert b.offset == 0 and b.start == 2.0 and b.duration == 2.0


def test_notes_set_and_edit(store):
    p = song(store)
    p = do(store, p, {"op": "notes.edit", "trackId": "piano", "clipId": "cp", "remove": ["n_a"],
                      "update": [{"id": "n_b", "pitch": 65}], "add": [{"pitch": 72, "start": 3, "duration": 2}]})
    c = clip(p, "piano")
    assert [n.pitch for n in c.notes] == [65, 67, 72]
    assert c.duration == 5  # la nota nuova deve sentirsi
    p = do(store, p, {"op": "notes.set", "trackId": "piano", "clipId": "cp", "notes": [{"pitch": 40, "start": 1, "duration": 1}, {"pitch": 41, "start": 0, "duration": 1}]})
    assert [n.pitch for n in clip(p, "piano").notes] == [41, 40]


def test_effects_on_track_and_master(store):
    p = song(store)
    p = do(store, p, {"op": "effect.add", "target": "master", "effect": {"id": "comp", "type": "compressor", "params": {"ratio": 4}}},
           {"op": "effect.add", "target": "master", "effect": {"id": "eq", "type": "eq"}, "index": 0},
           {"op": "effect.add", "target": "voce", "effect": {"id": "rev", "type": "reverb", "params": {"space": "hall"}}},
           {"op": "effect.add", "target": "piano", "effect": {"id": "dk", "type": "duck", "params": {"source": "batt"}}})
    assert [e.id for e in p.master.effects] == ["eq", "comp"]
    assert p.master.effects[1].params["ratio"] == 4 and p.master.effects[1].params["attackMs"] == 10
    p = do(store, p, {"op": "effect.move", "target": "master", "effectId": "eq", "index": 1},
           {"op": "effect.update", "target": "master", "effectId": "comp", "patch": {"enabled": False, "params": {"ratio": 2}}},
           {"op": "automation.set", "trackId": "voce", "param": "rev.mix", "points": [{"time": 2, "value": 1}, {"time": 0, "value": 0}]},
           {"op": "master.update", "patch": {"gainDb": -1, "ceilingDb": -1.5}})
    assert [e.id for e in p.master.effects] == ["comp", "eq"]
    assert p.master.effects[0].params["ratio"] == 2 and p.master.effects[0].params["threshold"] == -18
    assert not p.master.effects[0].enabled and p.master.ceiling_db == -1.5
    assert [pt.time for pt in track(p, "voce").automation["rev.mix"]] == [0, 2]
    p = do(store, p, {"op": "effect.remove", "target": "voce", "effectId": "rev"}, {"op": "track.remove", "trackId": "batt"})
    assert track(p, "voce").automation == {}
    assert track(p, "piano").effects[0].params["source"] == ""


def test_reverb_space_brings_its_own_tail(store):
    p = song(store)
    p = do(store, p, {"op": "effect.add", "target": "voce", "effect": {"id": "r", "type": "reverb", "params": {"space": "room"}}})
    assert track(p, "voce").effects[0].params["decay"] == 0.6
    p = do(store, p, {"op": "effect.update", "target": "voce", "effectId": "r", "patch": {"params": {"predelayMs": 50}}},
           {"op": "effect.update", "target": "voce", "effectId": "r", "patch": {"params": {"space": "cathedral"}}})
    params = track(p, "voce").effects[0].params
    assert params["decay"] == 6.5 and params["predelayMs"] == 50  # quello scelto a mano resta


def test_effect_limits_match_the_engine():
    """core/effects.py e engine/src/params.rs devono dire le stesse cose."""
    import re
    from pathlib import Path
    from plak.core.effects import EFFECTS
    source = (Path(__file__).resolve().parents[2] / "engine/src/params.rs").read_text()
    number = {"std::f32::consts::FRAC_1_SQRT_2": 0.7071}
    names = {"COMP": "compressor", "SAT": "saturation"}
    seen = 0
    for table, body in re.findall(r"static (\w+): \[Def; \d+\] = \[(.*?)\];", source, re.S):
        kind = names.get(table, table.lower())
        numeric = {k: v for k, v in EFFECTS[kind].items() if len(v) == 3}
        found = {}
        for name, low, high, default in re.findall(r'\w+\("(\w+)", ([^,]+), ([^,]+), ([^)]+)\)', body):
            found[name] = tuple(number.get(x) or float(x) for x in (default, low, high))
        if kind == "reverb":  # predelay e decay dipendono dallo spazio
            found["predelayMs"] = (18, *found["predelayMs"][1:])
        assert found == {k: tuple(map(pytest.approx, v)) for k, v in numeric.items()}, kind
        seen += 1
    assert seen == len(EFFECTS)


def test_set_tempo_moves_everything_and_comes_back(store):
    p = song(store)
    p = do(store, p, {"op": "project.update", "patch": {
        "beats": [0, 0.5, 1], "downbeats": [0], "chords": [{"start": 0, "end": 2, "name": "Am"}],
        "sections": [{"start": 0, "end": 4, "label": "Strofa"}]}},
        {"op": "automation.set", "trackId": "voce", "param": "gainDb", "points": [{"time": 2, "value": -6}]})
    before = core(p)
    p = do(store, p, {"op": "project.setTempo", "bpm": 90})
    r = 120 / 90
    assert p.bpm == 90 and p.duration == pytest.approx(4 * r)
    assert p.beats == pytest.approx([0, 0.5 * r, r]) and p.chords[0].end == pytest.approx(2 * r)
    assert p.sections[0].end == pytest.approx(4 * r)
    assert track(p, "voce").automation["gainDb"][0].time == pytest.approx(2 * r)
    assert clip(p, "voce").stretch == pytest.approx(r) and clip(p, "batt").stretch == pytest.approx(r)
    c = clip(p, "piano")
    assert c.stretch == 1 and c.start == pytest.approx(r)
    assert [n.start for n in c.notes] == pytest.approx([0, 0.5 * r, 2 * r])
    p = do(store, p, {"op": "project.setTempo", "bpm": 120})
    assert clip(p, "voce").stretch == 1.0  # esatto: niente resa inutile
    assert clip(p, "piano").notes[2].start == pytest.approx(2)
    store.undo(p.id)
    assert core(store.undo(p.id)) == before


def test_transpose_skips_drums_and_renames_harmony(store):
    p = song(store)
    p = do(store, p, {"op": "project.update", "patch": {"chords": [
        {"start": 0, "end": 1, "name": "Am"}, {"start": 1, "end": 2, "name": "F#dim/C"}, {"start": 2, "end": 3, "name": "N"}]}})
    p = do(store, p, {"op": "project.transpose", "semitones": 1})
    assert p.key == "Bb minor"
    assert [c.name for c in p.chords] == ["Bbm", "Gdim/Db", "N"]
    assert clip(p, "voce").transpose == 1 and clip(p, "batt").transpose == 0
    assert [n.pitch for n in clip(p, "piano").notes] == [61, 65, 68] and clip(p, "piano").transpose == 0
    p = do(store, p, {"op": "project.transpose", "semitones": -1})
    assert p.key == "A minor" and p.chords[1].name == "F#dim/C" and clip(p, "voce").transpose == 0


@pytest.mark.parametrize("key,by,want", [
    ("C major", 1, "Db major"), ("G major", 2, "A major"), ("E minor", 3, "G minor"), ("Bb major", -1, "A major"),
    ("F# minor", 2, "G# minor"), ("", 3, ""), ("Db major", -13, "C major"),
])
def test_key_names(key, by, want):
    from plak.core.harmony import transpose_key
    assert transpose_key(key, by) == want


BAD = [
    ({"op": "track.boh"}, "Disponibili: project.update"),
    ({"op": "track.update", "trackId": "nope", "patch": {"mute": True}}, "voce (Voce)"),
    ({"op": "track.update", "trackId": "voce", "patch": {"volume": 1}}, "gainDb"),
    ({"op": "track.update", "trackId": "voce", "patch": {"pan": 3}}, "al massimo 1"),
    ({"op": "track.update", "trackId": "voce", "patch": {"color": "rosso"}}, "#3B5BFF"),
    ({"op": "track.update", "trackId": "voce", "patch": {"clips": []}}, "clip.*"),
    ({"op": "track.update", "trackId": "voce", "patch": {"gainDb": float("nan")}}, "finito"),
    ({"op": "track.update", "trackId": "voce", "mute": True}, "Ammessi: patch, trackId"),
    ({"op": "track.add", "track": {"name": "X", "kind": "midi"}}, "instrument"),
    ({"op": "track.add", "track": {"id": "voce", "name": "X", "kind": "audio"}}, "già usato"),
    ({"op": "track.add", "track": {"name": "X", "kind": "audio", "role": "voce"}}, "'vocals'"),
    ({"op": "clip.update", "trackId": "piano", "clipId": "cv", "patch": {"muted": True}}, "sta nella traccia «voce»"),
    ({"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"duration": 99}}, "supera l'audio disponibile (4.000 s)"),
    ({"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"renderAssetId": "x"}}, "La resa la gestisce Plak"),
    ({"op": "clip.update", "trackId": "voce", "clipId": "cv", "patch": {"stretch": 9}}, "0.25"),
    ({"op": "clip.update", "trackId": "piano", "clipId": "cp", "patch": {"stretch": 2}}, "project.setTempo"),
    ({"op": "clip.add", "trackId": "voce", "clip": {"assetId": "ast_no"}}, "«duration» manca"),
    ({"op": "clip.add", "trackId": "voce", "clip": {"assetId": "ast_no", "duration": 1}}, "non esiste in questo progetto"),
    ({"op": "clip.add", "trackId": "voce", "clip": {"notes": [], "duration": 1}}, "traccia con kind"),
    ({"op": "clip.split", "trackId": "voce", "clipId": "cv", "time": 9}, "da 0.000 a 4.000"),
    ({"op": "notes.set", "trackId": "voce", "clipId": "cv", "notes": []}, "transcribe"),
    ({"op": "notes.set", "trackId": "piano", "clipId": "cp", "notes": [{"pitch": 200, "start": 0, "duration": 1}]}, "Nota 1: «pitch» deve essere al massimo 127"),
    ({"op": "notes.edit", "trackId": "piano", "clipId": "cp", "remove": ["zz"]}, "n_a, n_b, n_c"),
    ({"op": "notes.edit", "trackId": "piano", "clipId": "cp"}, "almeno uno"),
    ({"op": "effect.add", "target": "voce", "effect": {"type": "eq", "params": {"bass": 3}}}, "lowGain"),
    ({"op": "effect.add", "target": "voce", "effect": {"type": "echo"}}, "'delay'"),
    ({"op": "effect.add", "target": "voce", "effect": {"type": "reverb", "params": {"space": "chiesa"}}}, "cathedral"),
    ({"op": "effect.add", "target": "voce", "effect": {"type": "duck", "params": {"source": "voce"}}}, "batt (Batteria)"),
    ({"op": "effect.remove", "target": "master", "effectId": "x"}, "Effetti: nessuna"),
    ({"op": "automation.set", "trackId": "voce", "param": "volume", "points": [{"time": 0, "value": 0}]}, "gainDb, pan"),
    ({"op": "project.setTempo", "bpm": 0}, "tra 20 e 400"),
    ({"op": "project.setTempo", "bpm": 21}, "troppo lontano"),
    ({"op": "project.transpose", "semitones": 1.5}, "intero"),
    ({"op": "project.update", "patch": {"tracks": []}}, "track.*"),
    ({"op": "project.update", "patch": {"timeSignature": [4, 3]}}, "[6, 8]"),
    ({"op": "master.update", "patch": {"ceilingDb": 3}}, "ceilingDb"),
]


@pytest.mark.parametrize("bad,hint", BAD, ids=[f"{b['op']}-{i}" for i, (b, _) in enumerate(BAD)])
def test_errors_help_and_nothing_changes(store, bad, hint):
    p = song(store)
    before = store.get_json(p.id)
    with pytest.raises(OpError) as e:
        do(store, p, {"op": "track.update", "trackId": "voce", "patch": {"mute": True}}, copy.deepcopy(bad))
    assert hint in str(e.value)
    assert store.get_json(p.id) == before and len(store.history(p.id)) == 1


def test_missing_ids_are_404(store):
    p = song(store)
    with pytest.raises(NotFound):
        do(store, p, {"op": "track.remove", "trackId": "x"})
    for bad in ("../../etc", "", "a/b", "nope"):
        with pytest.raises(NotFound):
            store.get(bad)


# un esempio valido di ogni operazione: undo e redo devono tornare identici
EACH = {
    "project.update": {"patch": {"name": "Nuovo", "bpm": 99, "timeSignature": [3, 4], "source": {"title": "T"}}},
    "project.setTempo": {"bpm": 100},
    "project.transpose": {"semitones": 3},
    "track.add": {"track": {"name": "B", "kind": "midi", "instrument": "i", "clips": [{"notes": NOTES}]}, "index": 1},
    "track.update": {"trackId": "voce", "patch": {"gainDb": -4}},
    "track.remove": {"trackId": "batt"},
    "track.move": {"trackId": "voce", "index": 2},
    "track.duplicate": {"trackId": "piano"},
    "clip.add": {"trackId": "piano", "clip": {"notes": NOTES, "start": 8}},
    "clip.update": {"trackId": "voce", "clipId": "cv", "patch": {"transpose": 2}},
    "clip.remove": {"trackId": "voce", "clipId": "cv"},
    "clip.split": {"trackId": "piano", "clipId": "cp", "time": 2},
    "clip.duplicate": {"trackId": "voce", "clipId": "cv", "times": 3},
    "notes.set": {"trackId": "piano", "clipId": "cp", "notes": [{"pitch": 50, "start": 0, "duration": 1}]},
    "notes.edit": {"trackId": "piano", "clipId": "cp", "remove": ["n_b"], "update": [{"id": "n_c", "start": 0.1}], "add": [{"pitch": 1, "start": 0, "duration": 1}]},
    "effect.add": {"target": "voce", "effect": {"type": "delay"}, "index": 0},
    "effect.update": {"target": "voce", "effectId": "fxa", "patch": {"params": {"mix": 0.9}}},
    "effect.remove": {"target": "voce", "effectId": "fxa"},
    "effect.move": {"target": "voce", "effectId": "fxa", "index": 1},
    "automation.set": {"trackId": "voce", "param": "fxa.mix", "points": []},
    "master.update": {"patch": {"limiter": False}},
    "marker.add": {"marker": {"id": "mk2", "start": 3, "end": 4, "text": "rima"}},
    "marker.update": {"markerId": "mk1", "patch": {"text": "qui"}},
    "marker.remove": {"markerId": "mk1"},
}


def test_every_op_is_covered():
    assert set(EACH) == set(OPS)


@pytest.mark.parametrize("name", EACH)
def test_undo_redo_of_every_op(store, name):
    from plak.core.store import Store

    p = song(store)
    p = do(store, p, {"op": "effect.add", "target": "voce", "effect": {"id": "fxa", "type": "reverb"}},
           {"op": "effect.add", "target": "voce", "effect": {"id": "fxb", "type": "eq"}},
           {"op": "automation.set", "trackId": "voce", "param": "fxa.mix", "points": [{"time": 1, "value": 0.5}]},
           {"op": "marker.add", "marker": {"id": "mk1", "start": 2}})
    before = core(p)
    after = core(do(store, p, {"op": name, **EACH[name]}))
    assert after != before
    assert core(store.undo(p.id)) == before
    assert core(store.redo(p.id)) == after
    # e anche dopo un riavvio, leggendo la cronologia dal disco
    again = Store()
    assert core(again.get(p.id)) == after
    assert core(again.undo(p.id)) == before
    assert core(Store().redo(p.id)) == after


def test_new_track_goes_above_the_original_song(store):
    p = store.create("Prova")

    def add(name, role, **more):
        return do(store, p, {"op": "track.add", "track": {"name": name, "kind": "audio", "role": role}, **more})

    add("Brano originale", "mix")
    add("Voce", "vocals")
    assert [t.name for t in add("Organo", "keys").tracks] == ["Voce", "Organo", "Brano originale"]
    assert add("In fondo", "other", index=3).tracks[-1].name == "In fondo"


def test_volume_giu_e_su_non_rovina_la_sfumatura(store):
    p = do(store, song(store), {"op": "automation.set", "trackId": "voce", "param": "gainDb", "points": [{"time": 0, "value": 0}, {"time": 4, "value": -60}]})
    home = track(p, "voce").gain_db
    do(store, p, {"op": "track.update", "trackId": "voce", "patch": {"gainDb": -100}})
    p = do(store, p, {"op": "track.update", "trackId": "voce", "patch": {"gainDb": home}})
    assert [pt.value for pt in track(p, "voce").automation["gainDb"]] == pytest.approx([0, -60])


def test_a_piece_named_by_the_cut_can_be_changed_in_the_same_list(store):
    p = do(store, song(store), {"op": "clip.split", "trackId": "voce", "clipId": "cv", "time": 1.5, "newId": "clip_right"},
           {"op": "clip.update", "trackId": "voce", "clipId": "clip_right", "patch": {"transpose": -1}})
    assert [(c.id, c.transpose) for c in track(p, "voce").clips] == [("cv", 0), ("clip_right", -1)]
    with pytest.raises(OpError):
        do(store, p, {"op": "clip.split", "trackId": "voce", "clipId": "cv", "time": 0.5, "newId": "clip_right"})
