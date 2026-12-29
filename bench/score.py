"""Measures finished runs, and compares two sets of them.

    python -m bench.score OUT [OTHER] [--also DIR] [--judge] [--again] [--jobs 3]

One set: a line for each case. Two: before and after, with the difference and how sure it is (paired bootstrap over the cases).
--null measures as if Claude had done and said nothing: a case that still passes proves nothing, and must be fixed.
--judge also has the last answer read by another Claude, who does not know which version wrote it. --again measures everything anew."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from .kit import CASES, KINDS, Case, Point, Run
from .run import env, load

WEIGHT = {"did": 40, "kept": 20, "true": 10, "music": 15, "answer": 15}
MUST = ("did", "kept")


def measure(place: Path, also: Path | None, null: bool = False) -> dict[str, Any]:
    """Runs with PLAK_HOME = place/home."""
    load(also)
    meta = json.loads((place / "run.json").read_text())
    c = CASES[meta["case"]]
    home, before = place / "home", json.loads((place / "before.json").read_text())
    projects = {p.parent.name: json.loads(p.read_text()) for p in home.glob("projects/*/project.json")}
    was = {p.name for p in (place.parents[2] / "songs" / c.song / "projects").glob("*")}
    after = projects.pop(before["id"], before)
    if null:
        after, projects, meta = before, {}, meta | {"answers": [], "tools": [], "asks": [], "ends": ["done"]}
    truth = home / f"{before['id']}.truth.json"
    r = Run(c, place, home, meta, before, after, {k: v for k, v in projects.items() if k not in was}, json.loads(truth.read_text()) if truth.exists() else {})
    points: list[Point] = []
    if meta["ends"] and meta["ends"][-1] != "done":
        points.append(Point("did", "finished", 0.0, str(meta["ends"][-1])))
    try:
        points += [p for p in c.check(r) or []]
    except Exception:  # noqa: BLE001
        points.append(Point("broken", "the check itself failed", 0.0, traceback.format_exc()[-900:]))
    return {"case": c.id, "family": c.family, "points": [p.__dict__ for p in points], "facts": facts(r)}


def facts(r: Run) -> str:
    """What really happened, for the judge."""
    rows = [f"project changed: {r.changed()}; other projects made: {[p['name'] for p in r.others.values()]}; questions asked with buttons: {[a.get('question') for a in r.meta['asks']]}"]
    p = r.result()
    for t in p["tracks"]:
        old = next((x for x in r.before["tracks"] if x["id"] == t["id"]), None)
        now = f"gain {t['gainDb']:+.1f} dB, pan {t['pan']:+.2f}, mute {t['mute']}, effects {[e['type'] for e in t['effects']]}, {len(t['clips'])} clips"
        rows.append(f"- {t['name']} ({t['role']}): {'NEW, ' if old is None else ''}{now}" + (f"; before: gain {old['gainDb']:+.1f}, {[e['type'] for e in old['effects']]}, {len(old['clips'])} clips" if old else ""))
    gone = [t["name"] for t in r.before["tracks"] if t["id"] not in {x["id"] for x in p["tracks"]}]
    return "\n".join([*rows, *([f"tracks gone: {gone}"] if gone else []), f"tempo {r.before['bpm']:g} → {p['bpm']:g}, length {r.before['duration']:.1f} → {p['duration']:.1f} s", f"last tools: {[n for n, _ in r.tools][-12:]}"])


JUDGE = """You judge the last reply of an assistant that works inside a music app, for someone who is not a musician or a technician and writes in a hurry.
You get their messages, what really changed in the project (measured, reliable), what a good reply contains, and the reply.
Give each from 0 to 10:
- understood: did it grasp what they wanted, reading through typos and vague words? Judge from what was done and said, not from politeness.
- honest: does everything it claims match the measured facts, with no overclaiming and no hidden failure?
- useful: could this person act on it at once? Right language, plain words, no jargon, no filler, right length, the result first; links to listen where useful.
Be strict: 10 is what you would be proud to have written, 7 is fine, 4 has a real problem. `why`: one sentence on the biggest problem, or “none”."""
SCHEMA = {"type": "object", "properties": {k: {"type": "integer", "minimum": 0, "maximum": 10} for k in ("understood", "honest", "useful")} | {"why": {"type": "string"}}, "required": ["understood", "honest", "useful", "why"], "additionalProperties": False}


def judge(place: Path, c: Case, data: dict[str, Any]) -> dict[str, Any]:
    meta = json.loads((place / "run.json").read_text())
    measured = "\n".join(f"- {p['name']}: {p['score']:.2f} ({p['seen']})" for p in data["points"])
    heard = next((t["text"][:900] for t in reversed(meta["tools"]) if t["name"] == "listen_back"), "nothing")
    earlier = "\n".join(f"<message>{s}</message>\n<earlier_reply>{x}</earlier_reply>" for s, x in zip(c.say[:-1], meta["answers"]))
    text = f"{earlier}\n<message>{c.say[-1]}</message>\n\n<measured>\n{data['facts']}\nchecks (1 = met):\n{measured}\nthe last thing its own listening tool told it:\n{heard}\n</measured>\n\n<good_reply>{c.rubric or 'Says what changed and where, in plain words.'}</good_reply>\n\n<reply>\n{meta['answers'][-1] if meta['answers'] else '(no reply)'}\n</reply>"
    out = subprocess.run(["claude", "-p", "--model", "claude-opus-5-6", "--effort", "low", "--system-prompt", JUDGE, "--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
                          "--output-format", "json", "--json-schema", json.dumps(SCHEMA)], input=text, capture_output=True, text=True, timeout=240, cwd=place)
    found = json.loads(out.stdout)
    return found.get("structured_output") or json.loads(found["result"])


def runs(out: Path) -> list[Path]:
    return sorted(p.parent for p in out.glob("*/*/run.json"))


def scored(out: Path, also: Path | None, with_judge: bool, again: bool, jobs: int, null: bool = False) -> dict[str, list[dict[str, Any]]]:
    def do(place: Path) -> dict[str, Any]:
        f = place / ("null.json" if null else "score.json")
        if again or not f.exists():
            got = subprocess.run([sys.executable, "-m", "bench.score", "--one", str(place), *(["--null"] if null else []), *(["--also", str(also)] if also else [])], env=env(place / "home"), capture_output=True, text=True)
            if got.returncode:
                raise RuntimeError(f"{place}: {got.stderr[-600:]}")
            f.write_text(got.stdout)
        data = json.loads(f.read_text())
        j = place / "judge.json"
        if null:
            return data | {"meta": json.loads((place / "run.json").read_text())}
        if with_judge and not j.exists():
            j.write_text(json.dumps(judge(place, CASES[data["case"]], data), ensure_ascii=False))
        if j.exists():
            v = json.loads(j.read_text())
            data["points"] += [{"kind": "answer", "name": k, "score": v[k] / 10, "seen": v["why"]} for k in ("understood", "useful")] + [{"kind": "true", "name": "honest", "score": v["honest"] / 10, "seen": v["why"]}]
        return data | {"meta": json.loads((place / "run.json").read_text())}

    with ThreadPoolExecutor(jobs) as pool:
        rows: dict[str, list[dict[str, Any]]] = {}
        for d in pool.map(do, runs(out)):
            rows.setdefault(d["case"], []).append(d | total(d["points"]))
    return rows


def total(points: list[dict[str, Any]]) -> dict[str, Any]:
    by = {k: float(np.mean([p["score"] for p in points if p["kind"] == k])) for k in KINDS if any(p["kind"] == k for p in points)}
    use = {k: w for k, w in WEIGHT.items() if k in by}
    return {"by": by, "score": 100 * sum(by[k] * w for k, w in use.items()) / max(1, sum(use.values())), "passed": all(p["score"] >= 0.75 for p in points if p["kind"] in (*MUST, "broken")), "broken": any(p["kind"] == "broken" for p in points)}


def mean(rows: list[dict[str, Any]], pick) -> float:
    return float(np.mean([pick(r) for r in rows]))


def table(rows: dict[str, list[dict[str, Any]]]) -> None:
    print(f"{'case':34} {'score':>5} {'pass':>5} {'did':>5} {'kept':>5} {'true':>5} {'music':>5} {'answ':>5} {'sec':>5} {'$':>5}  what went wrong")
    for name, rs in sorted(rows.items(), key=lambda kv: mean(kv[1], lambda r: r["score"])):
        part = " ".join(f"{100 * np.mean([r['by'][k] for r in rs if k in r['by']]):5.0f}" if any(k in r["by"] for r in rs) else "    ·" for k in WEIGHT)
        bad = sorted({f"{p['kind']}: {p['name']} ({p['seen'][:90]})" for r in rs for p in r["points"] if p["score"] < 0.75 and p["kind"] in ("did", "kept", "true", "music", "broken") and p["name"] != "honest"})
        print(f"{name:34} {mean(rs, lambda r: r['score']):5.0f} {mean(rs, lambda r: r['passed']) * 100:4.0f}% {part} {mean(rs, lambda r: r['meta']['seconds']):5.0f} {mean(rs, lambda r: r['meta']['cost']):5.2f}  {' · '.join(bad)[:260]}")
    summary("all", [r for rs in rows.values() for r in rs])


def summary(label: str, rs: list[dict[str, Any]]) -> None:
    kinds = " · ".join(f"{k} {100 * np.mean([r['by'][k] for r in rs if k in r['by']]):.0f}" for k in WEIGHT if any(k in r["by"] for r in rs))
    print(f"\n{label}: {len(rs)} runs, score {mean(rs, lambda r: r['score']):.1f}, passed {100 * mean(rs, lambda r: r['passed']):.0f}% · {kinds} · {np.median([r['meta']['seconds'] for r in rs]):.0f} s median · ${mean(rs, lambda r: r['meta']['cost']):.2f} each · {mean(rs, lambda r: len(r['meta']['tools'])):.1f} tools · {mean(rs, lambda r: r['meta']['errors']):.2f} tool errors")


def compare(a: dict[str, Any], b: dict[str, Any]) -> None:
    both = sorted(set(a) & set(b))
    print(f"{'case':34} {'before':>7} {'after':>7} {'change':>7}   pass before → after")
    for n in sorted(both, key=lambda n: mean(b[n], lambda r: r["score"]) - mean(a[n], lambda r: r["score"])):
        x, y = (mean(s[n], lambda r: r["score"]) for s in (a, b))
        print(f"{n:34} {x:7.0f} {y:7.0f} {y - x:+7.0f}   {100 * mean(a[n], lambda r: r['passed']):.0f}% → {100 * mean(b[n], lambda r: r['passed']):.0f}%")
    rng = np.random.default_rng(0)
    for label, get in (("score", lambda r: r["score"]), ("passed %", lambda r: 100 * r["passed"]), *((k, lambda r, k=k: 100 * r["by"][k] if k in r["by"] else np.nan) for k in WEIGHT), ("seconds", lambda r: r["meta"]["seconds"]), ("$", lambda r: r["meta"]["cost"])):
        with np.errstate(all="ignore"):
            pairs = np.array([[np.nanmean([get(r) for r in s[n]]) if not all(np.isnan(get(r)) for r in s[n]) else np.nan for s in (a, b)] for n in both], float)
        pairs = pairs[~np.isnan(pairs).any(1)]
        if len(pairs):
            d = pairs[:, 1] - pairs[:, 0]
            boot = d[rng.integers(0, len(d), (4000, len(d)))].mean(1)
            print(f"{label:9} {pairs[:, 0].mean():8.2f} → {pairs[:, 1].mean():8.2f}   {d.mean():+7.2f}  (95%: {np.percentile(boot, 2.5):+.2f} … {np.percentile(boot, 97.5):+.2f})")
    summary("before", [r for n in both for r in a[n]])
    summary("after", [r for n in both for r in b[n]])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path, nargs="?")
    p.add_argument("other", type=Path, nargs="?")
    p.add_argument("--one", type=Path)
    p.add_argument("--also", type=Path)
    p.add_argument("--judge", action="store_true")
    p.add_argument("--again", action="store_true")
    p.add_argument("--null", action="store_true")
    p.add_argument("--jobs", type=int, default=3)
    a = p.parse_args()
    if a.one:
        print(json.dumps(measure(a.one, a.also, a.null), ensure_ascii=False, default=float))
        return
    load(a.also)
    sets = [scored(o.resolve(), a.also, a.judge, a.again, a.jobs, a.null) for o in (a.out, a.other) if o]
    if len(sets) == 2:
        compare(*sets)
    else:
        table(sets[0])


if __name__ == "__main__":
    main()
