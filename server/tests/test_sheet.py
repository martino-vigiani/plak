"""Spartito: battute che tornano, mani divise, gruppi irregolari, nomi delle note, rotte."""
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import pytest

from plak.core.models import Clip, Note, Project, Track
from plak.music import sheet


def project(notes, *, role="piano", bpm=120.0, key="C major", beats=(), downbeats=(), **clip):
    end = max(s + d for _, s, d in notes)
    c = Clip(**{"start": 0.0, "duration": end + 0.1, "notes": [Note(pitch=p, start=s, duration=d) for p, s, d in notes], **clip})
    t = Track(name="Prova", kind="midi", role=role, instrument="piano.grand", clips=[c])
    return Project(name="P", bpm=bpm, key=key, beats=list(beats), downbeats=list(downbeats), tracks=[t]), t


def read(score):
    """Per rigo: (altezza MIDI, inizio in movimenti, durata) di ogni segno; controlla che ogni battuta torni."""
    root, out, div, size, at = ET.fromstring(score.xml), {1: [], 2: []}, 0, 0, 0
    steps = dict(zip("CDEFGAB", (0, 2, 4, 5, 7, 9, 11)))
    for m in root.iter("measure"):
        div = int(m.findtext("attributes/divisions") or div)
        size = int(m.findtext("attributes/time/beats") or size)
        pos = start = 0
        for e in m:
            if e.tag == "backup":
                assert pos == size * div
                pos = 0
            if e.tag != "note":
                continue
            long = int(e.findtext("duration"))
            if e.find("chord") is None:
                start, pos = pos, pos + long
            if (p := e.find("pitch")) is not None:
                midi = steps[p.findtext("step")] + int(p.findtext("alter") or 0) + 12 * (int(p.findtext("octave")) + 1)
                out[int(e.findtext("staff") or 1)].append((midi, at + start / div, long / div))
        assert pos == size * div, m.get("number")
        at += size
    return out


def test_due_mani_e_battute_che_tornano():
    left = [(p, i * 0.25, 0.24) for i, p in enumerate([43, 50, 55, 59] * 4)]
    right = [(79, 0.0, 1.0), (76, 1.0, 0.98), (74, 2.0, 2.0)]
    p, t = project(left + right)
    score = sheet.build(p, t)
    got = read(score)
    assert score.hands and [n[0] for n in got[2]] == [43, 50, 55, 59] * 4
    assert got[1] == [(79, 0, 2), (76, 2, 2), (74, 4, 4)]
    assert [b[0] for b in score.bars] == [1, 2] and score.bars[1][1] == pytest.approx(2.0)
    only = read(sheet.build(p, t, "right"))
    assert [n[0] for n in only[1]] == [79, 76, 74] and not only[2]


def test_volatina_terzine_e_legature():
    run = [(84 - k, 1.0 + k / 11, 1 / 11) for k in range(11)]
    triple = [(72 + k, 2 + k / 6, 1 / 6) for k in range(3)]
    p, t = project([(48, 0.0, 1.0), (52, 1.0, 1.0), (72, 0.0, 1.0), *run, *triple, (76, 2.5, 3.0)])
    score = sheet.build(p, t)
    assert "<actual-notes>11</actual-notes><normal-notes>8</normal-notes>" in score.xml and "<actual-notes>3</actual-notes>" in score.xml
    got = read(score)
    assert sum(1 for n in got[1] if 2 <= n[1] < 4) == 11
    assert score.xml.count('<tie type="start"/>') == score.xml.count('<tie type="stop"/>') == 1      # il mi tenuto oltre la battuta
    assert len(sheet.pages(score)) == 1
    with ThreadPoolExecutor(3) as pool:         # il server risponde da più thread
        assert [len(x) for x in pool.map(sheet.pages, [score] * 6)] == [1] * 6


def test_note_corte_senza_pausette():
    p, t = project([(60 + k, k * 0.5, 0.1) for k in range(8)], role="lead")
    score = sheet.build(p, t)
    assert [n[2] for n in read(score)[1]] == [1] * 8 and score.xml.count("<staccato/>") == 8 and "<rest/>" not in score.xml


def test_il_metronomo_a_meta_si_raddrizza():
    beats = [0, 1, 2, 3, 4, *[4.5 + k * 0.5 for k in range(8)]]
    p, t = project([(60, k * 0.5, 0.5) for k in range(16)], beats=beats, downbeats=[0, 4, 6])
    score = sheet.build(p, t)
    assert {n[2] for v in read(score).values() for n in v} == {1}
    assert [round(b[1], 2) for b in score.bars] == [0, 2, 4, 6]


@pytest.mark.parametrize("pitch,fifths,name", [(61, 0, ("C", 1, 4)), (70, 0, ("B", -1, 4)), (63, 6, ("D", 1, 4)), (59, -6, ("C", -1, 4)), (60, 7, ("B", 1, 3)), (62, 6, ("C", 2, 4))])
def test_nomi_delle_note(pitch, fifths, name):
    assert sheet.spell(pitch, fifths) == name


def test_clip_tagliate_trasposte_e_mute():
    p, t = project([(60, 0.0, 0.5), (62, 0.5, 0.5), (64, 1.0, 2.0)], start=4.0, offset=0.5, duration=1.0, transpose=12)
    assert [(x.pitch, x.start, x.end) for x in sheet.collect(t)] == [(74, 4.0, 4.5), (76, 4.5, 5.0)]
    t.clips[0].muted = True
    with pytest.raises(sheet.SheetError):
        sheet.build(p, t)


def test_rifiuti_e_testo_innocuo():
    p, t = project([(36, 0, 0.5)], role="drums")
    with pytest.raises(sheet.SheetError, match="batteria"):
        sheet.build(p, t)
    p, t = project([(40, 0, 0.5), (43, 0.5, 0.5)], role="bass")
    t.name = "<script>alert(1)</script> & «x»"
    score = sheet.build(p, t)
    assert not score.hands and "<sign>F</sign>" in score.xml and "<script" not in "".join(sheet.pages(score))
    with pytest.raises(sheet.SheetError):
        sheet.build(p, t, "terza")


def test_titolo_lungo_resta_nella_pagina():
    p, t = project([(60, 0, 1)])

    def head(title, **k):
        svg = sheet.pages(sheet.build(p, t, title=title), **k)[0]
        return re.search(r'font-size="(\d+)px">([^<\s][^<]*)', svg[svg.index("pgHead"):]).groups()
    (size, short), (less, long), (_, cut) = head("Corto & <b>"), head("a" * 100), head("W&" * 90, small=True)
    assert short == "Corto &amp; &lt;b&gt;" and int(less) < int(size) and long == "a" * 100
    assert cut.endswith("…") and len(cut) < 200 and "&" not in cut.replace("&amp;", "")


def test_sei_ottavi():
    # a 180 ottavi al minuto: una battuta di sei ottavi, poi due semiminime col punto
    beat = 1 / 3
    p, t = project([(72, k * beat, beat) for k in range(6)] + [(72, 6 * beat, 3 * beat), (76, 9 * beat, 3 * beat)], bpm=180, role="lead")
    p.time_signature = (6, 8)
    score = sheet.build(p, t)
    root = ET.fromstring(score.xml)
    div = int(root.findtext(".//divisions"))
    first, second = root.findall(".//measure")[:2]
    assert root.findtext(".//time/beat-type") == "8"
    for m in (first, second):       # sei ottavi = tre semiminime
        assert sum(int(n.findtext("duration")) for n in m.iter("note")) == 3 * div
    assert [n.findtext("type") for n in first.iter("note")] == ["eighth"] * 6
    assert [n.findtext("beam") for n in first.iter("note")] == ["begin", "continue", "end"] * 2
    assert [(n.findtext("type"), n.find("dot") is not None) for n in second.iter("note")] == [("quarter", True)] * 2
    assert root.findtext(".//per-minute") == "60" and sheet.pages(score)
