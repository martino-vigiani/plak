"""An answer goes back once when it isn't true for the song any more, and only then."""
import pytest

from plak.agent import review
from plak.agent.translate import Translator
from plak.core import lang
from plak.core.models import Clip, Track
from plak.core.store import store
from plak.mcp import fmt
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


def effect(pid, author="claude"):
    store.apply(pid, [{"op": "effect.add", "target": store.get(pid).tracks[0].id, "effect": {"type": "reverb", "params": {}}}], author=author)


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
    note = r.note("The bass is louder now.")        # a word in common doesn't mean the fault was said
    assert "the bass is missing" in note and "dips" not in note
    r = review.Review(song)
    effect(song)
    r.result({"name": "check_transition"}, FAULT)
    effect(song)
    r.result({"name": "check_transition"}, "The transition holds up: no faults")
    assert r.note("Done.") == ""


def test_a_severe_fault_of_a_listen_counts_as_it_is_really_written(song):
    lines = [f"- {fmt.finding({'severity': how, 'message': text, 'remedy': 'x'})}" for how, text in (("alto", "The sound crackles"), ("medio", "It lacks brilliance"))]
    r = review.Review(song)
    effect(song)
    r.result(LISTEN, "Listening (bars 1-9).\nThings to know:\n" + "\n".join(lines))
    note = r.note("Done.")
    assert "The sound crackles" in note and "brilliance" not in note


def test_only_what_claude_did_counts(song):
    r = review.Review(song)
    effect(song, "utente")
    r.result({"name": "check_transition"}, FAULT)
    assert r.note("It is at 1:03.") == ""       # it only answered: the edit and the fault are not its own
    effect(song)
    r.result(LISTEN, "fine")
    effect(song, "utente")
    assert r.note("Done.") == ""
    effect(song)
    store.undo(song)
    assert r.note("Done.") == ""
    r.result({"name": "add_accompaniment"}, "Done")
    effect(song, "sistema")
    assert "after you last listened" in r.note("Done.")


def test_another_project_is_another_matter(song):
    other = store.create("Song two", tracks=[Track(name="Bass", kind="audio").model_dump()]).id
    pending = 'Still running (10%, x). Call `wait_for_job` with job="job_1" to follow it: it goes on by itself too.'
    for ref in (other, "song two", "two"):
        r = review.Review(song)
        effect(song)
        r.result({**LISTEN, "args": {"project": ref}}, "No problems reported.")
        assert "after you last listened" in r.note("Done.")
        r = review.Review(song)
        effect(song)
        r.result({**LISTEN, "args": {"project": "Song"}}, "No problems reported.")
        r.result({"name": "check_transition", "args": {"project": ref}}, FAULT)
        r.result({"name": "check_transition", "args": {"project": ref}}, pending)
        r.result({"name": "wait_for_job", "args": {"job": "job_1"}}, FAULT)
        assert r.note("Done.") == ""
    r.result({"name": "check_transition"}, pending)
    r.result({"name": "wait_for_job"}, pending)
    r.result({"name": "wait_for_job"}, FAULT)
    assert "the bass is missing" in r.note("Done.")


def test_an_import_still_bringing_its_tracks_is_not_a_change(song):
    r = review.Review(None)
    r.move(song, False)
    store.apply(song, [{"op": "track.add", "track": Track(name="Drums", kind="audio").model_dump(mode="json", by_alias=True)}], author="sistema", record=False)
    r.result({"name": "wait_for_job"}, "Job finished (import)")
    assert r.note("It is ready.") == ""
    r = review.Review(None)
    r.move(song, True)      # a remix just written, instead, is all Claude's
    assert "after you last listened" in r.note("Done.")


def test_a_remix_that_took_longer_than_the_tool_waits_is_reviewed_too(song):
    text = "Job finished (remix). Created “x”.\nJoints listened to, words included: 7.\n- [severe] 0:46.45 (b13): 4 doubled hits out of 6. Fix: keep one set."
    r = review.Review(None)
    r.result({"name": "remix_songs"}, 'Still running (10%, x). Call `wait_for_job` with job="job_1" to follow it: it goes on by itself too.')
    r.move(song, review.WOVEN.match(text) is not None)
    r.result({"name": "wait_for_job", "args": {"job": "job_1"}}, text)
    assert "doubled hits" in r.note("Here is your remix.")


def test_the_gain_of_a_clip_and_a_moving_pan_are_heard(home):  # noqa: F811
    store._entries.clear()
    pid = store.create("Song", tracks=[Track(name="Lead", kind="midi", clips=[Clip(duration=4, notes=[])]).model_dump()]).id
    track = store.get(pid).tracks[0]
    for op in ({"op": "clip.update", "trackId": track.id, "clipId": track.clips[0].id, "patch": {"gainDb": -40}},
               {"op": "automation.set", "trackId": track.id, "param": "pan", "points": [{"time": 0, "value": -1}, {"time": 1, "value": 1}]}):
        r = review.Review(pid)
        store.apply(pid, [op], author="claude")
        assert "after you last listened" in r.note("Done.")
    store._entries.clear()


def test_a_review_that_breaks_does_not_lose_the_answer(song, monkeypatch):
    r = review.Review(song)
    effect(song)
    monkeypatch.setattr(store, "steps", lambda *_: 1 / 0)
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


def test_stopped_during_the_second_look_the_first_answer_stands():
    t = Translator(lambda _: None)

    def says(i, *blocks):
        t.feed({"type": "assistant", "message": {"id": i, "content": list(blocks)}})

    says("a", {"type": "text", "text": "Before."}, {"type": "tool_use", "id": "t", "name": "mcp__plak__listen_back", "input": {}})
    says("b", {"type": "text", "text": "Full good answer."})
    t.feed({"type": "result", "subtype": "success", "session_id": "s"})
    t.again("x")
    says("c", {"type": "text", "text": "Now lis"}, {"type": "tool_use", "id": "u", "name": "mcp__plak__listen_back", "input": {}})
    says("d", {"type": "text", "text": "and th"})
    t.settle()
    assert t.answer.strip() == "Full good answer." and t.text == "Before.\n\nFull good answer." and t.restored
    assert [i["at"] for i in t.tools] == [7, 7, 7]       # read again from the history, it comes after every step
    t.cut()
    t.finished = False
    says("e", {"type": "text", "text": "About the new mess"})
    t.settle()
    assert t.answer.strip() == "About the new mess"     # the draft answered another message


def test_an_answer_that_is_only_announced_is_asked_for(song):
    r = review.Review(song)
    empty = "Ho finito la nuova base e controllato la voce; ora ti scrivo il riepilogo."  # it
    assert "only announces the answer" in r.note(empty)
    assert r.note(empty) == ""      # once: then it stays as it is
    for whole in ("Ora la voce sta sopra la base nel [ritornello](plak:0:20-0:35).", empty + "\n\nOra la voce è più avanti.",  # it
                  "Vuoi che ti riassumo il testo della seconda strofa?", "The song is about leaving home.", ""):  # it
        assert review.Review(song).note(whole) == ""
    assert review.promised("Checks done. Now I’ll write the summary.") and not review.promised("The voice is louder now.")


def test_both_notes_go_together(song):
    r = review.Review(song)
    effect(song)
    note = r.note("Fatto, ora ti riassumo.")  # it
    assert "after you last listened" in note and "only announces" in note
