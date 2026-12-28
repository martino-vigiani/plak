"""Condotta delle voci: sceglie i rivolti di una successione intera, non accordo per accordo."""
from __future__ import annotations

from functools import lru_cache
from itertools import combinations

import numpy as np

from .theory import Harmony


@lru_cache(maxsize=2048)
def _candidates(pcs: tuple[int, ...], need: tuple[int, ...], voices: int, low: int, high: int) -> np.ndarray:
    pool = [p for p in range(low, high + 1) if p % 12 in pcs]
    out = []
    must = set(need[:voices])
    for size in (voices, voices - 1):
        for combo in combinations(pool, size):
            gaps = [b - a for a, b in zip(combo, combo[1:])]
            if any(g > 12 for g in gaps) or (gaps and max(gaps[1:] or [0]) > 9):
                continue
            if any(g < 3 and a < 55 for g, a in zip(gaps, combo)) or any(g == 1 for g in gaps[-1:]):
                continue  # niente grappoli gravi né semitono in cima
            if must <= {p % 12 for p in combo}:
                out.append(combo)
            if len(out) > 1500:
                break
        if out:
            break
        must = set(need[:1])
    if not out:  # tessitura strettissima: si prende quello che c'è
        out = [tuple((pool or [low])[:voices])]
    return np.array(out, int)


def _own_cost(c: np.ndarray, h: Harmony, center: float) -> np.ndarray:
    cost = 0.35 * np.abs(c.mean(1) - center)
    cost = cost + 0.15 * (c.max(1) - c.min(1) - 12).clip(0)
    pcs = c % 12
    wanted = [p for p in h.pcs]
    cost = cost + sum(1.2 * ~(pcs == p).any(1) for p in wanted)
    if h.third is not None:
        cost = cost + 2.0 * ((pcs == h.third).sum(1) > 1)  # terza raddoppiata: suona vuoto altrove
    return cost


def _move_cost(a: np.ndarray, b: np.ndarray, bass_a: int, bass_b: int) -> np.ndarray:
    """Costo di passare da ogni disposizione di `a` a ognuna di `b`: matrice (len a, len b)."""
    n = min(a.shape[1], b.shape[1])
    x, y = a[:, None, -n:], b[None, :, -n:]  # si allineano le voci dall'alto
    step = y - x
    cost = np.abs(step).sum(2) * 0.5 + 0.35 * np.abs(step[..., -1]) + (np.abs(step) > 5).sum(2) * 1.5
    full_x = np.concatenate([np.broadcast_to(np.array([bass_a]), (*x.shape[:2], 1)), x], 2)
    full_y = np.concatenate([np.broadcast_to(np.array([bass_b]), (*y.shape[:2], 1)), y], 2)
    for i in range(n + 1):
        for j in range(i + 1, n + 1):
            before = (full_x[..., j] - full_x[..., i]) % 12
            after = (full_y[..., j] - full_y[..., i]) % 12
            moved = (full_x[..., i] != full_y[..., i]) & (full_x[..., j] != full_y[..., j])
            same_way = np.sign(full_y[..., i] - full_x[..., i]) == np.sign(full_y[..., j] - full_x[..., j])
            parallel = moved & same_way & (before == after) & ((after == 7) | (after == 0))
            cost = cost + parallel * (6.0 if (i == 0 or j == n) else 4.0)
    return cost


def lead(chords: list[Harmony], voices: int = 4, low: int = 52, high: int = 76, center: float | None = None,
         basses: list[int] | None = None, rootless: bool = False) -> list[list[int]]:
    """Disposizioni (dal grave all'acuto) con il minimo movimento e senza quinte/ottave parallele evitabili.
    `basses`: altezze del basso suonato altrove, contate nel controllo delle parallele."""
    if not chords:
        return []
    center = (low + high) / 2 if center is None else center
    options, costs = [], []
    for h in chords:
        pcs = h.pcs
        if rootless and len(pcs) > 3:
            pcs = tuple(p for p in pcs if p != h.root)
        need = tuple(dict.fromkeys((*h.essential, h.root))) if not rootless else h.essential
        need = tuple(p for p in need if p in pcs)
        found = _candidates(pcs, need, voices, low, high)
        own = _own_cost(found, h, center)
        if len(found) > 160:
            keep = np.argsort(own, kind="stable")[:160]
            found, own = found[keep], own[keep]
        options.append(found)
        costs.append(own)
    basses = basses or [36 + (h.bass % 12) for h in chords]
    total, back = costs[0], []
    seen: dict[tuple, np.ndarray] = {}
    for i in range(1, len(chords)):
        key = (chords[i - 1].pcs, chords[i].pcs, basses[i - 1], basses[i], options[i - 1].shape, options[i].shape,
               chords[i - 1].essential, chords[i].essential)
        if key not in seen:
            seen[key] = _move_cost(options[i - 1], options[i], basses[i - 1], basses[i])
        table = total[:, None] + seen[key]
        back.append(table.argmin(0))
        total = table.min(0) + costs[i]
    path = [int(total.argmin())]
    for step in reversed(back):
        path.append(int(step[path[-1]]))
    return [options[i][k].tolist() for i, k in enumerate(reversed(path))]


def parallels(a: list[int], b: list[int]) -> int:
    """Quinte e ottave parallele tra due disposizioni con lo stesso numero di voci (per i controlli)."""
    count = 0
    for i in range(len(a)):
        for j in range(i + 1, len(a)):
            if a[i] == b[i] or a[j] == b[j] or (b[i] - a[i]) * (b[j] - a[j]) <= 0:
                continue
            before, after = (a[j] - a[i]) % 12, (b[j] - b[i]) % 12
            count += before == after and after in (0, 7)
    return count
