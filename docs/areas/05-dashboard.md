# Area 5 — Dashboard

**Obiettivo**: una pagina web locale che mostra la gara in tempo reale, da tenere sul Mac o sul telefono accanto alla TV.

**Dipende da**: aree 0 e 1. Migliora con 2 e 3 (piano soste e registro radio). Può procedere in parallelo con l'area 6.

## Cosa costruire

- Piccolo server web dentro muretto, attivabile da configurazione, raggiungibile dal browser del computer e dai dispositivi sulla stessa rete.
- Aggiornamenti in tempo reale via WebSocket, almeno due al secondo.
- Una sola schermata, leggibile con un colpo d'occhio:
  - posizione, giro, distacco da chi è davanti e da chi è dietro, con tendenza;
  - gomme: mescola, età, usura delle quattro ruote, temperature;
  - carburante: giri di margine;
  - meteo attuale e previsione;
  - stato di safety car e bandiere;
  - piano soste suggerito;
  - classifica compatta con mescola ed età delle gomme degli altri;
  - registro degli ultimi messaggi dell'ingegnere, in testo;
  - stato dei collegamenti: telemetria, modello, audio.
- Tema scuro, caratteri grandi, adatta allo schermo del telefono.
- Sola lettura: nessun comando che modifica la gara o la configurazione.

## Fuori dallo scopo

Sovrimpressione sopra il gioco. Grafici storici (area 6). Accesso da fuori casa.

## Fatto quando

- Con il simulatore: la pagina si aggiorna per tutta la gara su Mac e su un telefono in Wi-Fi.
- Se muretto si riavvia, la pagina si ricollega da sola.
- Dati mancanti mostrati come trattino, non come zero.
- Nessun passaggio di compilazione obbligatorio per chi installa.

## Decisioni aperte

- Tecnologia della pagina: preferire qualcosa senza passaggio di compilazione.
- Se limitare l'accesso alla sola rete locale con una parola d'ordine semplice.

## Registro

**Fatto** (2026-11-15, ramo `area/05-dashboard`):

- Server web nel modulo `dashboard` (`aiohttp`, extra `dashboard`): pagina su `/`, WebSocket su `/ws`, JSON dell'ultimo stato su `/api/state`. Solo GET: un POST dà 405. Chi si collega riceve subito l'ultimo stato, poi `update_hz` aggiornamenti al secondo (predefinito 4). Un browser lento viene staccato dopo 2 secondi.
- Configurazione `[dashboard]` (`enabled`, `host`, `port`, `update_hz`), documentata in `config.example.toml`. **Spenta per impostazione predefinita**, perché apre una porta sulla rete. Con `host = "0.0.0.0"` il log scrive l'indirizzo da aprire sul telefono.
- `snapshot.py`: trasforma `RaceState` in JSON per la pagina (`None` resta `null`), calcola la tendenza dei distacchi (confronto con 8 secondi prima, soglia 0,15 s), tiene il registro radio (ultimi 20 da `radio.spoken`) e gli eventi `pit.*` (da `engineer.event`, finché valgono `valid_for_s`).
- Pagina `static/index.html`: un solo file, senza compilazione, tema scuro, adatta al telefono. Posizione, giro, distacchi con tendenza, gomme (mescola, età, usura e temperature per ruota), carburante, meteo e previsione, banner di safety car e bandiere, piano soste, registro dell'ingegnere, classifica compatta, stato dei collegamenti. Dati mancanti: trattino. Si ricollega da sola se muretto si riavvia (provato: banner "collegamento perso", poi riprende).
- Provato con `muretto sim` e il browser del Mac, anche a larghezza telefono. Non provato su un telefono vero in Wi-Fi.
- Verifica: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`. Per vederla:

  ```
  # config.toml: [dashboard] enabled = true
  uv run muretto run          # in un terminale
  uv run muretto sim --speed 3   # in un altro
  # poi aprire http://localhost:8765
  ```

**Da fare**:

1. Prova su un telefono vero in Wi-Fi per tutta una gara simulata (criterio "Fatto quando").
2. (Deciso da Filippo il 2026-11-15: niente parola d'ordine nella prima versione.)
3. L'area 2 è in `main` (2026-11-15) con i `type` veri: `pit.plan_none`, `plan_one`, `plan_two` (+ varianti `_vs`), `window_open`, `box_now`, `box_now_rejoin`, `exit_traffic`, `undercut_risk`, `rival_ahead_pitted`. La pagina li mostra ancora col nome grezzo (solo due nomi in `PLAN_TEXT` sono giusti) e li tiene solo per `valid_for_s` (60 s per i piani): scrivere i testi dal campo `data` (`lap`, `compound`, `second_lap`, `second_compound`, `finish_pct`, `driver`, `position`) e tenere l'ultimo piano finché non cambia.
4. Provare la pagina con registro radio e piano soste veri quando le aree 2 e 3 sono in `main` (oggi provati solo con dati finti iniettati nel browser).
5. Una riga nel README su come attivarla (il README è in inglese).

**Dubbi aperti**:

- Parola d'ordine sulla rete locale: decisa, resta fuori dalla prima versione (dashboard in sola lettura e spenta di base).
- `CarState.fuel_remaining_laps`: la pagina lo mostra com'è, come margine in giri (è così nel gioco e nel simulatore, e `monitor.py` lo stampa col segno). Ma `sample_race_state` lo riempie come "giri di benzina" (`total - completed + 0.4`). Va confermato con una registrazione vera, e chiarito in `docs/CONTRACTS.md` (area 0).
- Il prezzo di `aiohttp` è un'altra dipendenza (Apache-2.0) per chi installa l'extra `dashboard`.

**Richieste ad altre aree**:

- Area 2: i `type` degli eventi del piano soste (la pagina cerca quelli che iniziano per `pit.`) e, per un piano vero con giro e mescola, i campi di `data`. Idealmente un argomento o un evento con il piano completo.
- Area 4: un modo per sapere se il modello linguistico risponde (oggi la pagina mostra un trattino). Un evento o un argomento di stato dei collegamenti andrebbe bene.
- Area 3: la pagina usa `radio.spoken` per il registro. Se serve mostrare anche i messaggi in coda, dirlo.
- Area 0: `muretto run` avvia anche telemetry anche per prove solo della dashboard; niente da cambiare, ma una `core:` per i collegamenti (sopra) sarebbe utile.
