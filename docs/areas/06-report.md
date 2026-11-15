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

- **Formato di salvataggio** (15 novembre 2026): una cartella per sessione dentro `[report] directory`, con `meta.json` (versione del formato, sessione, circuito, orari, classifica, stato `complete` o `partial`) e file `.jsonl`, una riga per record: `laps.jsonl` (giri di tutte le auto), `game_events.jsonl`, `engineer_events.jsonl`, `radio.jsonl`. Si scrive in aggiunta riga per riga, così una sessione interrotta resta leggibile; un'ultima riga tagliata si ignora. Niente SQLite: JSONL si legge e si ripara a mano e si esporta senza strumenti. Il formato è descritto in testa a `src/muretto/report/store.py`.
- **Grafici**: SVG scritto da Python dentro l'HTML, senza librerie né JavaScript esterno. Il file resta autonomo, leggero e leggibile su telefono (`viewBox` adattabile).
- **Esporta/importa**: un solo file zip (`<nome>.muretto.zip`) con una cartella e i file della sessione, senza il report (si rigenera nella lingua di chi legge). L'import non si fida del file: percorsi fuori cartella, più sessioni, formato più nuovo o dimensioni assurde vengono rifiutati.
- **Pulizia**: `max_size_mb` (predefinito 500, 0 = nessun limite). Si toglie dalla più vecchia; mai la sessione più recente né quella in registrazione. Parte all'avvio e a ogni sessione conclusa; `muretto prune --dry-run` mostra cosa toglierebbe.
- **Cosa si registra**: tutte le sessioni (anche prove libere e qualifica). Non si registrano i tasti premuti (`udp_action`). Un giro si salva solo quando il contatore sale di uno, o quando l'auto risulta `finished` con un nuovo tempo (l'ultimo giro: dopo la bandiera a scacchi il contatore può non salire). Dopo un buco nei dati non si inventano giri.
- **Giri "puliti"** (per ritmo, degrado e settori): non il primo giro, non giri con sosta o safety car, non giri oltre l'8% sopra la mediana.
- **Lingua del report**: quella di `[driver] language` se esiste (`it`, `en`), altrimenti italiano; `--lang` la cambia per un singolo report.

- **Apertura nel browser** (15 novembre 2026, deciso da Filippo): `open_report` è acceso di default; `muretto report --no-open` lo salta per una volta. Anche il report parziale, quando muretto si ferma, si apre.
- **Report a fine gara e pulizia** (15 novembre 2026, deciso da Filippo): il report parte sia alla chiusura della sessione sia allo stop del programma; il limite di 500 MB con pulizia all'avvio resta.

## Decisioni aperte

Nessuna.

## Registro

**Fatto** (area 6 completa nei suoi passi 1-9, ramo `area/06-report`):

- Registratore di sessione: `src/muretto/report/{store,recorder,module}.py`, si aggancia al bus (`state.updated`, `game.event`, `engineer.event`, `radio.spoken`, `session.started/ended`) con `create_module`.
- Lettura e analisi: `session.py`, `analysis.py` (giri puliti, tratti con usura e tendenza, settori, classifica, riepilogo), `pitcompare.py` (soste fatte contro finestre `pit.*` suggerite).
- Report: `render.py`, `charts.py`, `texts.py`. Un solo file HTML con tema chiaro e scuro, quattro grafici SVG, italiano e inglese.
- Comandi: `muretto sessions`, `report`, `export`, `import`, `prune`; report automatico a fine sessione e quando il programma si ferma.
- Configurazione `[report]` (`directory`, `auto_report`, `open_report` acceso di default, `max_size_mb`) in `config.example.toml`.

Come verificarlo (dalla cartella del ramo):

```
uv run ruff check . && uv run ruff format --check .
uv run pytest -q                      # 350 test, circa 25 secondi
uv run pytest tests/report/test_end_to_end.py -q   # gara simulata vera -> report, sessione interrotta, export/import
uv run muretto sim                    # in un terminale, con `muretto run` in un altro: poi `muretto sessions` e `muretto report`
```

Provato: gara simulata dell'area 1 attraverso telemetria e report (completa e interrotta a metà); report aperto nel browser integrato a 375 px senza scorrimento orizzontale della pagina; export e import tra due cartelle.

**Non provato**: gara vera dalla Xbox; doppio clic sul file su Windows; lettura su un telefono vero (le scritte dei grafici sono circa 10 px a 375 px); export su un computer e import su un altro; `--open` con un browser vero; `muretto run` con il simulatore in esecuzione (la catena completa a processi separati).

**Manutenzione** (15 novembre 2026, ramo `maint/prima-passata`): su Windows `zipfile` trasforma subito una barra rovesciata in una barra normale in `ZipInfo.filename`, quindi `archive.import_session` non rifiutava un membro chiamato `run\\meta.json` (lo mostrava la CI di Windows con `test_paths_that_escape_are_refused`). Ora il controllo guarda `orig_filename`, il nome scritto nel file, uguale su ogni sistema. Una riga di codice, fuori dalla mia area: da rivedere.

**Da fare**:

1. Prova con una gara vera dalla Xbox e con `muretto run` + `muretto sim` insieme; guardare il report e correggere ciò che non torna.
2. Con le aree 2 e 3 in `main`: rifare la prova con eventi dell'ingegnere e messaggi radio veri, controllare i nomi dei dati degli eventi `pit.*` (vedi richieste) e che il giudizio "dentro/fuori finestra" sia sensato.
3. Se le scritte dei grafici sono troppo piccole su un telefono vero, ingrandire i caratteri nel `viewBox`.
4. Idea per dopo (fuori scopo): confronto tra due sessioni; il formato è già pronto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**:

- Area 2 (strategia): fissare e documentare in `docs/CONTRACTS.md` i nomi dei dati degli eventi `pit.*`. Il report legge `from_lap`, `to_lap` (finestra di sosta, numeri interi) e `compound` (stringa); degli altri campi mostra solo `type` e `lap` dell'evento. Se i nomi veri sono diversi, o se serve un evento di tipo "box ora" con un giro, serve saperlo per leggerlo.
- Area 3 (radio): nessuna. Il report registra `radio.spoken` come `RadioMessage` e usa il proprio orologio per l'ora in cui è stato pronunciato, perché il messaggio non ha un `timestamp`.
