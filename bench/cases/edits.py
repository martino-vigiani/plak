"""Small, exact changes: the bread and butter. Right thing, right place, nothing else."""
from ..kit import Run, case, near


@case("vocals-up", "la voce si sente poco alzala un pò", song="pop", rubric="Says the vocals are louder, in one or two plain sentences.")  # it
def _(r: Run):
    up = r.level_change("Voce")  # it
    yield r.did("vocals louder by a step you can hear", near(up, 1.2, 4.5, 1.2), f"{up:+.1f} dB")
    yield from r.kept(but=["Voce"])  # it
    yield from r.healthy()
