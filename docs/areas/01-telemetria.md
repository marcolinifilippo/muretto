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

- Frequenza di pubblicazione di `state.updated`.
- Se supportare subito il formato 2026 o solo predisporlo. Dipende da quale versione del gioco usano Filippo e l'amico.

## Registro

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
