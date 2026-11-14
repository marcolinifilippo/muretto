# Area 1 — Telemetria e simulatore

**Obiettivo**: trasformare i pacchetti UDP di F1 25 in un `RaceState` affidabile, e poter provare tutto senza accendere la console.

**Dipende da**: area 0.

## Cosa costruire

- **Ricevitore UDP** su porta configurabile (predefinita 20777), in ascolto su tutte le interfacce. Deve reggere sia la Xbox che manda dalla rete locale, sia il gioco su PC che manda a `127.0.0.1`.
- **Parser** dei pacchetti nel formato 2025. Struttura pronta ad accogliere il formato 2026 del Season Pack. Pacchetti sconosciuti o malformati vengono scartati con un contatore, senza fermare nulla.
- **Costruttore dello stato**: unisce i pacchetti in `RaceState` e lo pubblica su `state.updated` poche volte al secondo. Calcola quello che il gioco non dà direttamente: età delle gomme, storia dei tratti e delle soste per ogni auto, storia dei giri del pilota, auto davanti e dietro.
- **Eventi di gioco** dal pacchetto eventi, pubblicati su `game.event`. Il tasto UDP Action diventa `udp_action` e, per l'azione configurata come "parla", `ptt.pressed` e `ptt.released`.
- **Cambio di sessione**: riconoscere inizio, fine, riavvio e flashback, e ripulire lo stato di conseguenza.
- **Registratore** dei pacchetti grezzi su file e **riproduzione** a velocità variabile (`muretto replay`).
- **Simulatore** (`muretto sim`): genera una gara finta mandando veri pacchetti UDP, con almeno uno scenario che include safety car, pioggia, soste e pressioni del tasto.
- Pagina di aiuto nel README su come impostare la telemetria nel gioco.

## Fuori dallo scopo

Qualunque giudizio sulla gara (area 2). Lo stato descrive, non consiglia.

## Da riusare

- Classi dei pacchetti di Pits n' Giggles (MIT).
- Simulatore di engenheiro (MIT) come base, tradotto e adattato.
- Specifica UDP ufficiale di EA come riferimento.

Vedi `docs/SOURCES.md` per le regole.

## Fatto quando

- `muretto sim` più `muretto run` mostrano a schermo uno stato corretto per tutta la gara simulata.
- Test su pacchetti registrati per ogni tipo di pacchetto usato.
- Il tasto simulato produce `ptt.pressed` e `ptt.released`.
- Prova vera: una gara breve sulla Xbox di Filippo, registrata su file, con posizione, distacchi, gomme e meteo che corrispondono a ciò che si vede in gioco. Quel file entra tra i dati di prova.
- Nessun errore se arrivano pacchetti di un'altra sessione o se la rete perde pacchetti.

## Impostazioni del gioco da documentare

UDP Telemetry: On. Broadcast Mode: Off. IP Address: quello del computer con muretto (`127.0.0.1` se è lo stesso PC). Port: 20777. Send Rate: 20 o 30 Hz. Format: 2025. Your Telemetry: Public, se si vuole che l'altro veda i propri dati.

## Decisioni aperte

Chiuse il 14 novembre 2026 con Filippo:

- `state.updated` si pubblica 5 volte al secondo (`telemetry.publish_hz`). Eventi di gioco e tasto partono subito.
- Il formato 2026 si predispone soltanto: lo smistamento è per `packet_format`.
- Il parser lo scriviamo noi con `struct` della libreria standard seguendo la specifica EA; Pits n' Giggles serve solo da confronto. Il simulatore si riscrive prendendo le idee da engenheiro, senza tradurlo. Quindi niente codice copiato e niente voci in `THIRD_PARTY_NOTICES.md`, salvo ripensamenti.
- Le chiavi nuove di `[telemetry]` (`publish_hz`, `ptt_action`, `recordings_directory`) stanno in `core`, con commit `core:`.

## Piano a passi

Approvato da Filippo il 14 novembre 2026.

1. Ricevitore UDP e registratore, comando `muretto record`. **Fatto.**
2. Prima registrazione vera dalla Xbox (la fa Filippo). Anticipata rispetto alla scheda perché il parser nasca su dati veri.
3. Parser del formato 2025: intestazione, Session, LapData, Event, Participants, CarTelemetry, CarStatus, CarDamage, SessionHistory, FinalClassification. Gli altri pacchetti riconosciuti e ignorati.
4. Costruttore dello stato: `RaceState` su `state.updated`, tratti e soste per ogni auto, storia dei giri del pilota, età delle gomme quando il gioco non la manda.
5. Eventi di gioco e tasto: `GameEvent`, `udp_action`, `ptt.pressed` e `ptt.released`.
6. Cambio di sessione: inizio, fine, riavvio, flashback, pacchetti di un'altra sessione, buchi di rete.
7. `muretto replay <file> --speed N`.
8. `muretto sim` con veri pacchetti UDP e uno scenario con safety car, pioggia, soste e tasto.
9. Chiusura: `create_module`, vista a schermo durante `muretto run`, pagina del README, prova con una gara vera, file di prova in `tests/data/`.

## Registro

Aggiornato il 14 novembre 2026, ramo `area/01-telemetria` (non ancora pubblicato su GitHub).

**Fatto** (provato su macOS, Python 3.12.13; non ancora provato con la Xbox né su Windows):

- `core`: tre chiavi nuove in `[telemetry]`, con `CONTRACTS.md` e `config.example.toml` aggiornati.
- `telemetry/receiver.py`: `UdpReceiver`, passa ogni pacchetto a una funzione con il tempo di arrivo, tiene i contatori, non si ferma se la funzione fallisce.
- `telemetry/recording.py`: file di registrazione (`.murec`, oppure `.murec.gz` compresso). `RecordingWriter` scrive, `read_recording` rilegge. Un file troncato si legge fino all'ultimo pacchetto completo.
- `telemetry/record.py`: comando `muretto record [-o FILE] [--duration SECONDI]`. Scrive in `recordings/<data>-<ora>.murec.gz`, mostra l'avanzamento e alla fine i pacchetti contati per tipo. Senza pacchetti esce con errore, spiega le impostazioni del gioco e non lascia file.
- README: sezione "Recording a session" con le impostazioni del gioco.

Per verificare:

```
uv run pytest                 # 86 test
uv run ruff check . && uv run ruff format --check .
uv run muretto record         # poi Ctrl+C
```

**Da fare**, in ordine: i passi da 2 a 9 del piano qui sopra. Il prossimo è la registrazione vera di Filippo; subito dopo il parser (passo 3), da verificare su quel file.

**Dubbi aperti**:

- `RaceState.player` è obbligatorio. Per ora l'idea è non pubblicare lo stato finché il pilota non c'è (menu, spettatore). Da confermare guardando la registrazione vera.
- `SessionInfo.flag`: il gioco non dà una bandiera unica di pista. L'idea è usare la bandiera mostrata al pilota più l'evento di bandiera rossa.
- La gara vera che entra nei dati di prova va tagliata e compressa per restare sotto qualche MB (`recordings/` è escluso da git, il file andrà in `tests/data/`).

**Richieste ad altre aree**: nessuna.

**Note per chi riparte**:

- `record.py` legge dall'intestazione solo formato (byte 0-1) e tipo di pacchetto (byte 6), per il riepilogo. Il parser vero arriva al passo 3 e la disposizione dei campi va controllata sulla specifica EA, non a memoria.
- Per provare `muretto record` da uno script, il Ctrl+C va mandato con `signal.SIGINT` da Python: un processo lanciato in background dalla shell lo ignora.
