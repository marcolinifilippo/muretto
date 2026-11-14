# Area 0 — Fondamenta

**Obiettivo**: una repo pronta in cui le altre aree possono lavorare senza intralciarsi, con i tipi condivisi già nel codice.

**Dipende da**: niente. **Blocca**: tutte le altre. Va tenuta piccola e chiusa in fretta.

## Cosa costruire

- Repo git con struttura `src/muretto/` e una cartella per area: `core`, `telemetry`, `strategy`, `radio`, `conversation`, `dashboard`, `report`, `sim`. Cartelle vuote con un `__init__.py`, così i rami non confliggono.
- `pyproject.toml` per `uv`, Python 3.12, `ruff`, `pytest`. Dipendenze facoltative raggruppate per area, così chi non usa la dashboard non la installa.
- `LICENSE` (MIT), `THIRD_PARTY_NOTICES.md` (vuoto ma con l'intestazione), `.gitignore` che esclude `config.toml`, sessioni registrate, modelli vocali e ambienti virtuali.
- `core`: i tipi di `docs/CONTRACTS.md` come dataclass immutabili, le interfacce come `Protocol`, il bus degli eventi su `asyncio`, il caricamento della configurazione con valori predefiniti e messaggi d'errore chiari, il caricatore del catalogo frasi con controllo delle lingue.
- `config.example.toml` commentato.
- Comando `muretto` con sottocomandi predisposti: `run`, `sim`, `replay`, `doctor`. `doctor` controlla ambiente, configurazione e porta UDP libera.
- Avvio dell'applicazione che collega i moduli presenti e ignora con un avviso quelli non ancora scritti.
- Registrazione su file di log, senza mai scrivere chiavi o token.
- Controlli automatici su GitHub (ruff e pytest su macOS e Windows).
- Oggetti finti per i test delle altre aree: un `RaceState` di esempio e un generatore di eventi.

## Fuori dallo scopo

Il parser dei pacchetti e il simulatore (area 1), qualunque regola, audio o chiamata di rete.

## Fatto quando

- `uv sync` e `uv run pytest` passano su una macchina pulita.
- `uv run muretto doctor` dà un esito leggibile.
- I tipi di `core` corrispondono a `docs/CONTRACTS.md`, aggiornato dove il codice ha richiesto cambiamenti.
- Un modulo di prova pubblica e riceve un evento sul bus in un test.
- La repo è su GitHub, privata finché Filippo non decide di pubblicarla.

## Decisioni aperte

- Dataclass semplici o pydantic per la configurazione.
- Formato del catalogo frasi (TOML o YAML).

## Registro

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
