"""Gli attrezzi: piccoli programmi su un progetto. Di serie in `serie/`, personali in PLAK_HOME/attrezzi.

Un attrezzo è un file Python solo:

    \"\"\"One line that says what it does.\"\"\"
    PARAMETERS = {"track": ("vocals", "the track to look at"), "threshold": (0.5, "0 to 1")}   # nome: (valore iniziale, spiegazione)
    def run(o, track, threshold): ...   # `o` è il Banco; restituisce il testo da dire
    def test(o): ...                    # si prova da solo: `o` è un Banco con un progetto finto; assert

Quelli scritti con `PARAMETRI`, `esegui` e `prova` valgono uguale.
Può usare numpy, scipy e la libreria standard. Non vede rete, file o altri programmi: tutto passa dal `Banco`."""
