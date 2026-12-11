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

Nessuna. Chiuse il 14 novembre 2026 e riportate in `docs/PLAN.md`, sezione 2: dataclass semplici per la configurazione, TOML per il catalogo frasi.

## Registro

Aggiornato il 14 novembre 2026, ramo `area/00-fondamenta`.

**Fatto** (tutto provato su macOS, Python 3.12.13):

- Repo git locale, `pyproject.toml` per `uv`, `ruff`, `pytest` con `pytest-asyncio`, `LICENSE`, `THIRD_PARTY_NOTICES.md`, `.gitignore`, cartelle delle aree. `core` non ha dipendenze di esecuzione.
- `core/types.py`: tutti i tipi dei contratti. `core/interfaces.py`: i cinque `Protocol` e `AudioClip`. `core/bus.py`: bus e nomi degli argomenti. `core/config.py`: caricamento e `config.section` per le altre aree. `core/log.py`: log su file con segreti oscurati. `core/catalog.py`: catalogo frasi con controllo delle lingue. `core/testing.py`: stato di esempio ed eventi finti.
- `cli.py` e `app.py`: comando `muretto` con `run`, `doctor` e i segnaposto `sim` e `replay`; agganci `create_module` e `register_cli` per le aree.
- `docs/CONTRACTS.md` allineato al codice (vedi il registro delle modifiche in fondo a quel file).
- Repo privata su GitHub: `https://github.com/marcolinifilippo/muretto`. Il ramo è nella pull request numero 1 verso `main`.
- `.github/workflows/ci.yml`: parte a ogni pull request e a ogni push su `main`. Il primo giro, il 14 novembre 2026, è passato su macOS e su Windows.

Per verificare:

```
uv sync
uv run pytest                 # 64 test
uv run ruff check . && uv run ruff format --check .
uv run muretto doctor         # esito leggibile, codice d'uscita 0
uv run muretto run            # avvisa che le aree mancano ed esce
```

Criteri "Fatto quando": i primi quattro sono soddisfatti (la "macchina pulita" è stata provata con un clone in una cartella temporanea sullo stesso Mac). Anche il quinto: la repo è su GitHub, privata.

**Manutenzione** (15 novembre 2026, ramo `maint/prima-passata`):

- `muretto run` con la porta UDP occupata (o un altro `OSError` all'avvio di un modulo) non mostra più la traccia Python: stampa su stderr un messaggio con la via d'uscita ed esce con codice 1. La riga con il numero della porta la scrive il modulo di telemetria nel log. Test in `tests/test_cli.py`. Provato a mano su macOS occupando la 20777; su Windows lo prova solo la CI.
- `CarState` ha `tyre_damage_pct` e `tyre_sets` (commit `core:`), vedi `CONTRACTS.md`.

**Spegnimento automatico** (11 dicembre 2026, ramo `feat/spegnimento-auto`): `[system] idle_shutdown_min` (60; 0 = mai) spegne `muretto run` dopo tanto tempo senza pacchetti UDP.

- Il conto parte dall'ultimo pacchetto ricevuto (`ReceiverStats.last_packet_awake`, area 1), o dall'avvio se non ne è arrivato nessuno. Ogni pacchetto lo azzera, anche quelli dei menu.
- Orologio: `src/muretto/clock.py` (`awake_clock`) conta anche il sonno. Su macOS è `CLOCK_MONOTONIC` (provato: su questo Mac vale 1,79 milioni di secondi contro i 757 mila di `time.monotonic()`, che nel sonno si ferma). Su Windows è `GetTickCount64`, **non provato su Windows**. Al risveglio, se il tempo è passato, spegne al controllo successivo (ogni 15 s).
- `src/muretto/idle.py`: `IdleWatchdog` (avviso, scadenza, notifica). Avviso 5 minuti prima (con un limite corto, a metà: con `idle_shutdown_min = 2` arriva a 1 minuto), una riga nel log e una notifica di sistema, mai la voce. macOS: `osascript`, provato solo a livello di comando nei test. Windows: toast di PowerShell più il titolo della console, **non provato su Windows**.
- Alla scadenza il watchdog chiede `App.request_stop`: stessa via di Ctrl+C, i moduli si fermano in ordine inverso (registrazione salvata, sessione e report chiusi, Discord, microfono). Nel log: `Nessuna telemetria da 60 minuti: muretto si spegne`. Codice d'uscita 75 (`EXIT_IDLE`).
- Il pannello (`panel/runner.py`, `panel/command.py`): se `run` esce con 75 il pannello si chiude con lui, stampa il motivo ed esce con 75. `Avvia Muretto.cmd` riconosce il 75 e mostra il motivo prima di `pause`.
- **Pacchetti nei menu** (analisi delle registrazioni leggibili in `recordings/`, 11 dicembre 2026): con `session_uid` 0 arrivano solo pacchetti Event (id 3, i tasti) e Session History (id 11), pochi: da 0 a 1584 per registrazione. Non c'è un flusso continuo, quindi un'ora nei menu senza toccare i tasti conta come inattività, come richiesto. La pausa più lunga mai vista tra due pacchetti è 1859 s (31 minuti), sotto i 60.
- Prova a mano: `idle_shutdown_min = 2` in `config.toml`, poi `uv run muretto run` senza gioco: dopo 1 minuto la riga di avviso e la notifica, dopo 2 lo spegnimento (`echo $?` dà 75). Test: `uv run pytest tests/test_idle.py` (orologio finto: azzeramento a ogni pacchetto, avviso a 55 minuti, spegnimento a 60, risveglio dopo il sonno, 0 = mai).

**Da fare**, in ordine:

1. Unire la pull request numero 1 in `main` (lo fa Filippo). Da quel momento può partire l'area 1.

**Dubbi aperti**:

- Finché la repo è privata i minuti gratuiti di GitHub Actions sono 2000 al mese, e macOS ne consuma dieci per ogni minuto reale. La CI gira a ogni pull request e a ogni push su `main`: dovrebbe bastare largamente, ma se si avvicina al limite si può togliere macOS dalla matrice fino alla pubblicazione.
- In `pyproject.toml` e in `LICENSE` l'autore è "Filippo Marcolini", ricavato dal nome di git. Da correggere se va scritto diversamente.
- `RaceState.player` è obbligatorio, come nei contratti. Se l'area 1 scopre che in certi momenti (spettatore, menu) il pilota non c'è, va deciso se renderlo facoltativo.

**Richieste ad altre aree**: nessuna.

**Note per chi riparte**:

- Su questo Mac il Python 3.12.6 di pyenv è difettoso (`unsupported hash type blake2s`). L'ambiente `.venv` è stato creato con quello di Homebrew: `uv venv --python /opt/homebrew/bin/python3.12`. Non riguarda la repo.
- `cli.py`, `app.py` e `src/muretto/catalog/` stanno fuori da `core/` ma sono dell'area 0. Le altre aree aggiungono solo il proprio file di frasi e i propri agganci.
