# Muretto — istruzioni per Claude Code

Muretto è un ingegnere di pista virtuale per il gioco F1 25: legge la telemetria UDP, applica regole di strategia e parla al pilota. Progetto amatoriale di Filippo, licenza MIT.

## Prima di tutto

1. Leggi `docs/PLAN.md` (decisioni e ordine di lavoro) e `docs/CONTRACTS.md` (tipi condivisi).
2. Leggi la scheda della tua area in `docs/areas/`, compreso il **Registro** in fondo: dice a che punto è il lavoro.
3. Proponi un piano a passi e aspetta il via di Filippo prima di scrivere codice.

## Confini

- Lavori su **una sola area**. Il tuo codice sta in `src/muretto/<area>/` e nei test corrispondenti.
- Non modificare le cartelle delle altre aree. Se ti serve qualcosa da un'altra area, scrivilo nel Registro sotto "Richieste ad altre aree".
- `src/muretto/core/` è condiviso. Lo cambi solo se sei l'area 0, oppure con un commit separato che inizia con `core:` e aggiorna `docs/CONTRACTS.md`. Non cambiare mai il significato di un campo esistente senza dirlo a Filippo.
- Una decisione che tocca più aree non la prendi da solo: la proponi, e se approvata va in `docs/PLAN.md`.

## Regole del progetto

- **Lingua**: codice, commenti, commit e README in inglese. Con Filippo parli in italiano. Documenti di piano e guide in italiano.
- **Costo zero**: niente servizi a pagamento, niente dipendenze che richiedono un abbonamento.
- **Licenze**: prima di copiare codice controlla `docs/SOURCES.md`. Niente codice AGPL, GPL o senza licenza. Ogni file preso da fuori va annotato in `THIRD_PARTY_NOTICES.md`.
- **Segreti**: chiavi API e token stanno solo in `config.toml`, che è escluso da git. Mai nel codice, nei test o nei log.
- **Due sistemi**: tutto deve girare su macOS e su Windows. Niente percorsi o comandi validi su un solo sistema senza un'alternativa.
- **Le regole calcolano, il modello parla**: nessun calcolo di gara affidato al modello linguistico.
- **Dati mancanti**: un valore assente è `None`. Non inventare numeri.

## Come lavorare

- Python 3.12 con `uv`. Formattazione e controlli con `ruff`, test con `pytest`.
- Ogni funzione di logica ha test che girano senza Xbox, senza microfono e senza internet. Usa il simulatore e i pacchetti registrati.
- Commit piccoli, messaggio in inglese all'imperativo. Ramo `area/NN-nome`.
- Prima di dichiarare finito qualcosa: esegui i test e i controlli, e dillo chiaramente se qualcosa non passa o non è stato provato su hardware vero.
- Una pull request è pronta solo quando `gh pr checks` è verde (macOS e Windows), non quando i test passano in locale. Finché la CI non è verde la PR resta in bozza; se un controllo fallisce, leggi il log con `gh run view --log-failed` e dillo a Filippo.
- Se una libreria o un servizio non si comporta come previsto, fermati e segnalalo invece di aggirarlo con una soluzione fragile.

## A fine sessione

Aggiorna il Registro della tua scheda:

- **Fatto**: cosa funziona, con i comandi per verificarlo.
- **Da fare**: i prossimi passi, in ordine.
- **Dubbi aperti**: decisioni che servono da Filippo.
- **Richieste ad altre aree**: cosa ti manca.

Scrivi il Registro in modo che una chat nuova possa ripartire leggendo solo quello.

## Procedura di release

Dalla 1.1.0 in poi i tag sono nella forma `vX.Y.Z` (l'ultima uscita come `v1.1` resta com'è, non va rinominata).

1. Parti da `main` aggiornato, con la CI verde, su un ramo `release/X.Y.Z`.
2. Alza `version` in `pyproject.toml` a `X.Y.Z` e aggiorna i Registri e `docs/PLAN.md` se serve. Apri la PR, aspetta `gh pr checks` verde (macOS e Windows) e fai il merge.
3. Il tag è `vX.Y.Z` e deve essere **identico** alla `version` di `pyproject.toml` (tag `v1.2.0` ↔ `version = "1.2.0"`). Controlla prima di crearlo, sul commit di merge in `main`.
4. Crea la release su GitHub con `gh release create vX.Y.Z --verify-tag --title "Muretto X.Y.Z" --notes-file <file>`. Deve essere una release normale: **mai** `--prerelease` e mai in bozza permanente.
5. Le note sono in italiano e per l'amico che installa Muretto: cosa cambia in parole semplici, come aggiornare, cosa provare. Niente nomi di file o di aree.
6. Dopo la release cancella il ramo `release/X.Y.Z` in locale e su GitHub.
