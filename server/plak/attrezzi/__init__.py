"""Gli attrezzi: piccoli programmi su un progetto. Di serie in `serie/`, personali in PLAK_HOME/attrezzi.

Un attrezzo è un file Python solo:

    \"\"\"One line that says what it does.\"\"\"
    PARAMETERS = {"track": ("vocals", "the track to look at"), "threshold": (0.5, "0 to 1")}   # nome: (valore iniziale, spiegazione)
    def run(o, track, threshold): ...   # `o` è il Banco; restituisce il testo da dire
    def test(o): ...                    # si prova da solo: `o` è un Banco con un progetto finto; assert

Un terzo elemento dice cosa vale un parametro: `(3.0, "dB", [0, 12])` da-a, `("1/8", "step", ["1/8", "1/16"])` scelte, `("vocals", "…", "track")`
una traccia (o "moment", "stretch": un punto o un tratto del brano). `SECONDS = 300` chiede più tempo.
Quelli scritti con `PARAMETRI`, `esegui` e `prova` valgono uguale.
Può usare numpy, scipy e la libreria standard. Non vede rete, file o altri programmi: tutto passa dal `Banco`."""
