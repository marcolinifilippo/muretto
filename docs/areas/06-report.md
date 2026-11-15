# Area 6 — Report di fine sessione

**Obiettivo**: a fine sessione, un file che racconta com'è andata e dove si è perso tempo.

**Dipende da**: aree 0 e 1. Migliora con 2 e 3. Può procedere in parallelo con l'area 5.

## Cosa costruire

- **Registratore di sessione**: salva in una cartella locale i dati per giro di tutte le auto, gli eventi di gioco, gli eventi dell'ingegnere e i messaggi pronunciati. Formato semplice e documentato.
- **Report** generato alla fine della sessione, o a comando (`muretto report <sessione>`), come singolo file HTML che si apre senza internet:
  - risultato e riepilogo in poche righe;
  - tempi sul giro con soste e safety car evidenziate;
  - posizione giro per giro;
  - tratti: mescola, durata, degrado misurato;
  - settori: dove si è perso rispetto al proprio riferimento;
  - strategia: quella fatta contro quella suggerita;
  - cronologia dei messaggi dell'ingegnere.
- **Elenco delle sessioni** registrate (`muretto sessions`).
- **Esporta e importa** una sessione come file unico, in vista del confronto tra i due piloti.
- Pulizia: limite configurabile allo spazio occupato dalle registrazioni.

## Fuori dallo scopo

Confronto tra due piloti (idea per dopo: qui si prepara solo il formato). Analisi curva per curva. Commento scritto dal modello linguistico: eventualmente facoltativo e solo alla fine.

## Fatto quando

- Dopo una gara simulata esiste un report che si apre con un doppio clic e mostra tutte le sezioni.
- Una sessione interrotta a metà produce comunque un report parziale.
- Una sessione esportata si reimporta su un altro computer.
- I grafici si leggono anche su telefono.

## Decisioni prese

- **Formato di salvataggio** (15 novembre 2026): una cartella per sessione dentro `[report] directory`, con `meta.json` (versione del formato, sessione, circuito, orari, stato `complete` o `partial`) e file `.jsonl`, una riga per record: `laps.jsonl` (giri di tutte le auto), `game_events.jsonl`, `engineer_events.jsonl`, `radio.jsonl`. Si scrive in aggiunta riga per riga, così una sessione interrotta resta leggibile; un'ultima riga tagliata si ignora. Niente SQLite: JSONL si legge e si ripara a mano e si esporta senza strumenti. Il formato è documentato nel codice di `report/`.
- **Grafici** (15 novembre 2026): SVG scritto da Python dentro l'HTML, senza librerie né JavaScript esterno. Il file resta autonomo, leggero e leggibile su telefono (`viewBox` adattabile).
- **Esporta/importa**: un solo file zip con la cartella della sessione e il numero di versione del formato.

## Decisioni aperte

- Quando `muretto run` finisce la gara: il report parte da `session.ended` o dallo stop del modulo? Intanto previsti entrambi.
- Registrare anche qualifiche e prove libere? Intanto sì, con le sole sezioni che hanno senso.

## Registro

**Fatto**: passo 1 del piano: formato di salvataggio e libreria dei grafici decisi (vedi "Decisioni prese"). Nessun codice ancora.

**Da fare**, in ordine:
2. `ReportConfig` e chiavi `[report]` in `config.example.toml`.
3. Registratore (`create_module`) che scrive su bus.
4. Lettura di una sessione e analisi in funzioni pure (tempi, posizioni, tratti, settori, soste e safety car).
5. Strategia fatta contro suggerita (eventi `pit.*`; finché l'area 2 non è in main, eventi finti).
6. Generatore HTML autonomo con tutte le sezioni.
7. Comandi `muretto report` e `muretto sessions`, generazione a fine sessione.
8. Esporta/importa e pulizia dello spazio.
9. Prova end-to-end con gara simulata e sessione interrotta; `ruff` e `pytest`.

**Dubbi aperti**: i due indicati in "Decisioni aperte".

**Richieste ad altre aree**: nessuna.
