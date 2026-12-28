"""An answer goes back once when it isn't true for the song any more, and only then."""
import pytest

from plak.agent import review
from plak.agent.translate import Translator
from plak.core import lang
from plak.core.models import Track
from plak.core.store import store
from test_core_support import home  # noqa: F401

FAULT = "Seam. Faults: 1 moderate.\n- [medium] 1:03-1:05 (b29): the bass is missing for 2 s. Fix: extend it.\n- [minor] 1:01 (b28): the volume dips. Fix: none."
LISTEN = {"name": "listen_back"}


@pytest.fixture
def song(home):  # noqa: F811
    store._entries.clear()
    yield store.create("Song", tracks=[Track(name="Bass", kind="audio").model_dump()]).id
    store._entries.clear()


def change(pid, **patch):
    p = store.get(pid)
    store.apply(pid, [{"op": "track.update", "trackId": p.tracks[0].id, "patch": patch}], author="claude")


def effect(pid):
    store.apply(pid, [{"op": "effect.add", "target": store.get(pid).tracks[0].id, "effect": {"type": "reverb", "params": {}}}], author="claude")


def test_a_question_a_name_and_a_fader_are_never_sent_back(song):
    r = review.Review(song)
    r.result({"name": "check_transition"}, FAULT)
    assert r.note("It is at 1:03.") == ""           # nothing was changed: they only asked
    change(song, name="Low end")
    change(song, gainDb=-3)
    assert r.note("Quieter.") == ""


def test_a_change_nobody_listened_to_goes_back_once(song):
    r = review.Review(song)
    r.result(LISTEN, "No problems reported.")
    effect(song)
    r.result({"name": "run_code", "args": {"code": "o.apply([])", "apply": True}}, "Done")
    assert "after you last listened" in r.note("Done.")
    assert r.note("Done again.") == ""


@pytest.mark.parametrize("tool", [LISTEN, {"name": "check_request", "args": {}}, {"name": "run_code", "args": {"code": "o.level('Bass')"}}])
def test_listening_measuring_or_checking_after_the_change_is_enough(song, tool):
    r = review.Review(song)
    effect(song)
    r.result(tool, "fine")
    assert r.note("Done.") == ""


def test_a_fault_left_there_goes_back_and_a_minor_one_does_not(song):
    r = review.Review(song)
    effect(song)
    r.result({"name": "check_transition"}, FAULT)
    note = r.note("Done.")
    assert "the bass is missing" in note and "dips" not in note
    r.sent = False
    assert r.note("For two seconds there is no bass, on purpose.") == ""
    r = review.Review(song)
    effect(song)
    r.result({"name": "check_transition"}, FAULT)
    effect(song)
    r.result({"name": "check_transition"}, "The transition holds up: no faults")
    assert r.note("Done.") == ""


def test_the_first_draft_stays_among_the_steps():
    events = []
    t = Translator(events.append)

    def says(i, text):
        t.feed({"type": "assistant", "message": {"id": i, "content": [{"type": "text", "text": text}]}})
        t.feed({"type": "result", "subtype": "success", "session_id": "s"})

    says("a", "Draft.")
    t.again(lang.t("Looking at it once more"))
    assert not t.finished and events[-2]["kind"] == "tool" and t.answer == "" and t.tools[-1]["at"] == len("Draft.")
    says("b", "Final.")
    t.settle()
    assert t.answer.strip() == "Final." and t.text == "Draft.\n\nFinal."


def test_if_the_second_answer_does_not_come_the_first_one_is_good():
    t = Translator(lambda _: None)
    t.feed({"type": "assistant", "message": {"id": "a", "content": [{"type": "text", "text": "Draft."}]}})
    t.again("x")
    t.feed({"type": "result", "subtype": "error_during_execution", "is_error": True, "errors": ["overloaded"]})
    t.settle()
    assert t.answer == "Draft." and t.error is None and t.finished
