# Area 9 — Coach di guida

**Obiettivo**: dire al pilota, con dati misurati curva per curva, dove perde tempo, dove consuma le gomme, dove usa male l'energia e quali regolazioni dal volante conviene provare.

È uno degli obiettivi principali del progetto (decisione di Filippo del 16 novembre 2026). Sostituisce la voce "coaching curva per curva" che in `docs/PLAN.md` era tra le idee per dopo.

**Dipende da**: aree 0 e 1 (con aggiunte alla telemetria, vedi sotto), 3 e 4 per voce e domande, 6 per il report.

## Principio

Lo stesso del resto del progetto: **i calcoli li fa il codice, il modello linguistico riceve solo le conclusioni**. Un giro sono migliaia di campioni: al modello non arriva mai una traccia grezza, ma un "riassunto del coach" di poche righe con le scoperte più pesanti. Così tutto continua a girare sui piani gratuiti. Gran parte del coach deve funzionare anche senza modello: le scoperte si calcolano e si dicono con frasi del catalogo.

## Riferimenti: con chi ci si confronta

Tre riferimenti, in ordine di preferenza configurabile:

1. **Riferimento esterno**: il giro di qualcun altro più veloce. Si ottiene in due modi:
   - catturato in sessione: il gioco manda posizione, velocità, gas, freno, sterzo e marcia di tutte le auto, quindi il giro di un'IA forte, dell'amico o di un avversario online (se ha la telemetria pubblica) si può salvare come riferimento;
   - importato da file: un giro esportato da un altro utente di muretto.
2. **Giro ideale proprio**: il miglior passaggio in ogni curva tra tutti i propri giri, messi in fila. Mostra quanto tempo c'è già nelle proprie mani.
3. **Proprio giro migliore**.

Un riferimento esterno si confronta solo dove ha senso. Vanno registrati con ogni giro, e controllati prima del confronto: pista, asciutto o bagnato, mescola, auto, aiuti attivi, assetto. Se differiscono va detto. Filippo guida col controller: con chi usa il volante si confrontano i risultati (punti di frenata, velocità minime, traiettoria), non i comandi.

Da verificare con una registrazione: se nelle prove a tempo il gioco manda anche i dati dell'auto fantasma.

## Cosa costruire

Sei fasi, ognuna consegnabile e utile da sola.

### Fase A — Le tracce dei giri

- Parser dei pacchetti che oggi sono ignorati e servono qui: Motion (posizione di tutte le auto), MotionEx (slittamento delle ruote del pilota), CarSetups (regolazioni), ed eventualmente TimeTrial. Disposizione dei campi da controllare sulla specifica EA e sulle registrazioni vere.
- `LapTrace`: un giro di un'auto come serie di campioni su una griglia fissa di distanza. Per ogni punto: tempo trascorso, velocità, gas, freno, sterzo, marcia, posizione in pista. Per il pilota anche slittamento e temperatura delle quattro ruote, energia in batteria e modalità, DRS.
- Dati di contorno del giro: pista, tipo di sessione, mescola ed età delle gomme, carburante, meteo, aiuti attivi, ripartizione di frenata e differenziale, validità del giro, auto.
- Nuovo argomento del bus `lap.completed` con il `LapTrace`, pubblicato a fine giro. I campioni ad alta frequenza non passano da `state.updated`. È una modifica ai contratti: commit `core:` e `docs/CONTRACTS.md` aggiornato.
- Libreria dei giri su disco, in una cartella locale esclusa da git, con un limite di spazio. Formato compatto e documentato.
- Esporta e importa un giro di riferimento come file unico.
- Comandi: elenco dei giri salvati, scelta del riferimento per una pista.

### Fase B — Curve e confronto sul tempo

- Divisione della pista in curve: automatica dalla traccia (frenate e minimi di velocità), con i numeri ufficiali delle curve quando i dati della pista sono disponibili.
- Per ogni curva, rispetto al riferimento: punto di frenata, durata e intensità della frenata, velocità minima, punto di ritorno al gas, velocità d'uscita, marcia, traiettoria, **tempo perso o guadagnato**.
- Classifica delle curve per tempo perso, e una causa probabile per ciascuna (frena presto, entra piano, torna tardi sul gas, traiettoria diversa).

### Fase C — Gomme

- Per curva e per ruota: bloccaggi in frenata, pattinamento in uscita, scivolamento laterale, picchi di temperatura.
- Un indice di "fatica" della gomma per curva, da confrontare con l'usura misurata a fine giro.
- Classifica delle curve che costano più gomma, confronto tra i propri giri gentili e aggressivi e con il riferimento.

### Fase D — Energia

- Mappa di dove la batteria si scarica e si ricarica lungo il giro.
- Segnalazione degli usi poco redditizi e confronto con il riferimento quando i suoi dati di energia sono disponibili.

### Fase E — Regolazioni dal volante

- Solo ciò che si cambia in pista: ripartizione di frenata e differenziale in accelerazione. Verificare cosa permette davvero F1 25.
- Regole semplici e dichiarate come indicazioni, non certezze. Esempi: bloccaggi anteriori ricorrenti, ripartizione più verso il posteriore; posteriore instabile in frenata, più verso l'anteriore; pattinamento in uscita e usura posteriore, differenziale più aperto.
- **Misura dell'effetto**: dopo un cambio, confrontare i giri prima e dopo (bloccaggi, pattinamenti, tempo) e dirlo al pilota. È la parte che rende credibile il consiglio.

### Fase F — Come lo dice

- A fine giro, al massimo **un** consiglio: quello che vale più tempo. Evento `coach.*` per la radio, con frasi italiane nel catalogo.
- In gara: priorità bassa e disattivabile. In prove libere e prove a tempo: più loquace.
- Domande a voce: le domande sulla guida ("dove perdo", "dove consumo le gomme", "dove sbaglio con l'energia", "cosa cambio") ricevono il **riassunto del coach** al posto del riassunto di gara. Al massimo circa 400 token, da 5 a 8 scoperte. Risposte locali senza modello per le più comuni.
- Report di fine sessione: sezione coach con velocità sulla distanza sovrapposta al riferimento e mappa delle perdite per curva.

## Fuori dallo scopo

Suggerimenti in tempo reale del tipo "frena adesso" (idea per dopo). Assetto da box: ali, sospensioni, pressioni. Dati della Formula 1 reale. Analisi video.

## Da riusare

- Dati delle curve per pista di TracingInsights (Apache-2.0), già citati in `THIRD_PARTY_NOTICES.md` per i tempi ai box.
- Solo idee, niente codice: apexmind-f1-coach (AGPL) e AiMotor (commerciale). Vedi `docs/SOURCES.md`.

## Dati per sviluppare

Le registrazioni contengono tutti i pacchetti, quindi si lavora senza console. Oggi c'è la gara di Silverstone (sette giri). Servono da Filippo:

1. Prova a tempo o prove libere, una sola pista, almeno dieci giri: alcuni tirati, alcuni volutamente sbagliati (frenata lunga, gas troppo presto).
2. Una sessione con un riferimento più veloce in pista: l'amico con telemetria pubblica, oppure IA a difficoltà alta.
3. Una sessione con un cambio di ripartizione di frenata a metà.

Versioni ridotte entrano nei dati di prova, come per l'area 1.

## Vincoli

- Nessuna traccia grezza al modello. Riassunto del coach entro circa 400 token.
- Deve pesare poco: sul PC dell'amico gira accanto al gioco. L'analisi parte a fine giro, non a ogni campione.
- Dati mancanti (avversari con telemetria limitata, pacchetti persi): il giro si scarta o si usa in parte, senza inventare.
- Tutto su macOS e Windows.

## Fatto quando

- **A**: da una registrazione vera escono i `LapTrace` di tutti i giri del pilota e di almeno un'altra auto; un giro esportato si reimporta.
- **B**: sulla registrazione con giri volutamente sbagliati, il coach indica le curve giuste e la causa giusta. Filippo conferma che corrisponde a ciò che ha fatto.
- **C**: le curve indicate come più pesanti per le gomme corrispondono ai giri con più usura misurata.
- **D**: la mappa dell'energia di un giro corrisponde a quando Filippo ha usato il tasto.
- **E**: dopo il cambio di ripartizione registrato, il coach riporta l'effetto con numeri.
- **F**: in una sessione vera, a fine giro arriva un consiglio sensato a voce, e le tre domande di Filippo ("dove sto sbagliando", "dove consumo di più le gomme", "dove sbaglio con l'energia") ricevono una risposta basata sui dati.
- Test su registrazioni vere per ogni fase, senza console e senza rete.
- `docs/PLAN.md` aggiornato: area 9 nella tabella, coaching e prove a tempo dentro lo scopo.

## Decisioni aperte

- Passo della griglia di distanza.
- Solo Python standard oppure `numpy` come dipendenza facoltativa `coach`.
- Quanto parla il coach in gara.
- Da quale pista cominciare.

## Registro

Aggiornato il 16 novembre 2026, ramo `area/09-coach`, worktree `../muretto-coach`.

**Decisioni prese con Filippo (16/11/2026)**:

- L'area 9 tocca `src/muretto/telemetry/`, che è dell'area 1 (chiusa), solo per tre cose: leggere i pacchetti Motion, MotionEx, CarSetups e TimeTrial, costruire le tracce (`telemetry/laps.py`) e pubblicare `lap.completed`. Commit separati con prefisso `telemetry:`. Libreria, export e import, comandi e analisi stanno in `src/muretto/coach/`.
- Passo della griglia: 5 m. Solo Python standard, niente `numpy`.
- Formato dei giri: un file `.mulap` per giro (JSON compresso con gzip, contesto più una colonna per canale), uguale per la libreria e per l'export. Cartella `laps/` esclusa da git, limite predefinito 200 MB: si cancellano prima i giri più vecchi, mai i riferimenti.
- Dati di prova del coach in `tests/coach/data/`, ricavati dalla registrazione intera di Silverstone, entro circa 2-3 MB.
- Si comincia da Silverstone. Quanto parla il coach in gara si decide nella fase F.

**Cose viste nei dati**: nella registrazione intera Motion, MotionEx, LapData, CarTelemetry e CarStatus arrivano a circa 19 al secondo (un campione ogni 4,4 m a 300 km/h), CarSetups a circa 2 al secondo. Nessun pacchetto TimeTrial: servirà una prova a tempo. Il campione ridotto dell'area 1 ha solo 16 pacchetti Motion e al coach non basta.

**Fatto**:

- A1, commit `core:`: `LapTrace`, `LapContext`, `Assists`, `CarSetup` in `core/types.py`, argomento `LAP_COMPLETED`, `sample_lap_trace()` in `core/testing.py`, `CONTRACTS.md` sezione 13. Verifica: `uv sync --all-extras && uv run pytest` (1085 test verdi) e `uv run ruff check . && uv run ruff format --check .`.
- A2, commit `telemetry:`: `packets.py` legge Motion (`PacketMotion`, tutte le auto), MotionEx (`PacketMotionEx`, solo il pilota), CarSetups (`PacketCarSetups`) e TimeTrial (`PacketTimeTrial`), più gli aiuti del pacchetto Session (sterzo, frenata, cambio, linea ideale…). `encode()` li riscrive. Disposizione presa dal file "F1 25 Telemetry Output Structures.txt" allegato alla pagina EA (si apre solo da un browser vero: ai client automatici risponde 403). Sulla registrazione intera: nessuno scarto su 130210 pacchetti, dimensioni 1349, 273, 1133 e 101 byte come da specifica. 1090 test verdi.
- A3: `tests/coach/data/silverstone_laps.murec.gz` (3,5 MB, 12679 pacchetti, approvato da Filippo), fatto con `make_sample.py` lì accanto; il `README.md` dice cosa contiene. Fixture `lap_sample` in `tests/coach/conftest.py`, fatti del campione fissati in `tests/coach/test_sample.py`. 1094 test verdi.
- A4, commit `telemetry:`: `telemetry/laps.py`. `LapTraceBuilder().feed(pacchetto)` restituisce i `LapTrace` dei giri appena finiti, `flush()` alla fine; `traces_from_recording(file)` li ricava da una registrazione. I pacchetti di uno stesso fotogramma (`overall_frame`) diventano un campione per auto; a fine giro il giro si ricampiona su 5 m, col cronometro del gioco e il tempo ufficiale sulla linea. Buchi oltre 25 m restano `None`, giri visti per meno di metà si scartano, i flashback cancellano i campioni annullati e il giro si ripubblica (lo stesso sessione/auto/giro sostituisce il precedente). Per le auto con telemetria privata la velocità viene dalla velocità nel mondo (pubblica), i comandi sono `None`. Sulla registrazione intera: 140 giri in circa 10 s, i tre giri lanciati della qualifica completi con 89.905, 92.087 e 91.387. Test in `tests/telemetry/test_laps.py` (17, sul campione vero e su flussi costruiti con `encode()`). 1111 test verdi.
- A5, commit `telemetry:` più un commit `core:` di sola documentazione: `TelemetryModule` passa ogni pacchetto anche a `LapTraceBuilder` e pubblica ogni `LapTrace` su `lap.completed`, con una riga nel log per i giri del pilota (quelli delle altre auto a livello DEBUG). Un errore nelle tracce si scrive una volta nel log e non ferma lo stato. Costo misurato leggendo la registrazione intera un pacchetto alla volta, sul Mac: 0,3% di un core, 0,07 ms per pacchetto (99° percentile), circa 9 ms a fine giro, 62 ms al massimo. Prova vera: `muretto run` su una porta di prova e `muretto replay tests/coach/data/silverstone_laps.murec.gz --speed 5 --port <porta>`; nel log compare `Lap trace: LECLERC lap 1, 89.905 s, 1179 of 1179 points`. 1113 test verdi. Non provato su Windows né sul PC dell'amico.
- A6: pacchetto `src/muretto/coach/`. `lapfile.py` scrive e legge i `.mulap` (JSON compresso con gzip, scritto in modo atomico; formato in `docs/formats/mulap.md`). `library.py`: `LapLibrary` con `save`, `entries`, `load`, `delete`, `export`, `import_lap`, riferimenti per pista in `references.json`, `enforce_limit` (prima i più vecchi, mai i riferimenti). `module.py`: `CoachModule` salva in un thread ogni giro del pilota e, con `save_other_cars = "best"`, il miglior giro pulito (completo, valido, senza corsia box) di ogni altra auto nella sessione. `[coach]` in `config.example.toml`, `laps/` in `.gitignore`. Commit `core:` a parte: `coach` aggiunto a `RUNTIME_AREAS` in `app.py` e alla sezione 11 di CONTRACTS. Prova vera: `muretto run` col replay del campione salva tre giri in `laps/silverstone/` (Leclerc, Tsunoda, Hülkenberg). Un giro del pilota pesa circa 43 kB, uno di un'altra auto circa 20 kB. 1140 test verdi.
- A7: `src/muretto/coach/commands.py`, comandi `muretto coach extract FILE [--other-cars best|all|none]`, `coach laps [PISTA]`, `coach reference [show [PISTA]]`, `coach reference set GIRO`, `coach reference clear PISTA`, `coach export GIRO [-o FILE|CARTELLA]`, `coach import FILE`. Un giro si indica con qualsiasi inizio non ambiguo del nome del file. Le regole su cosa tenere stanno in `LapKeeper` (`coach/module.py`), uguali per `muretto run` ed `extract`. Corretto anche un errore trovato da un test che falliva ogni tanto: alla chiusura `CoachModule.stop()` cancellava il giro che il thread stava ancora scrivendo; ora lo aspetta (al massimo 10 s). README: tabella dei comandi e sezione "Saved laps". Prova sulla registrazione intera: `muretto coach extract ../muretto/recordings/20261114-192801.murec.gz` legge 140 giri e ne tiene 30 (8 del pilota, il migliore pulito di 22 altre auto tra qualifica e gara), 0,8 MB. 1150 test verdi.

**Cose viste costruendo le tracce**:

- In corsia box, all'uscita dal garage e prima del via guida il gioco, e CarStatus/CarSetups riportano le sue regolazioni: ABS acceso, TC pieno, differenziale al 90%. Quei campioni non contano per aiuti, assetto e `setup_changed`; il contesto di un giro iniziato ai box si prende quando il pilota riprende l'auto. Il gioco però guida ancora per qualche centinaio di metri dopo l'uscita dalla corsia (nella gara: da 379 a 572 m) e nessun campo lo dice: nei giri con `pit_lane` aiuti e `setup_changed` possono essere quelli del gioco. Il coach non deve confrontare giri con `pit_lane`.
- Il gioco continua a contare la distanza un po' oltre la lunghezza della pista prima di cambiare giro: la linea si mette col tempo ufficiale.
- Nella gara vera la ripartizione di Filippo resta al 58% per tutta la gara.

**Cose viste nel campione, per A4**:

- In gara un buco vero: nessun pacchetto per 3,9 s attorno alla linea del giro 3, poi quelli in coda arrivano tutti insieme. Il tempo dei campioni va preso dall'orologio di sessione del gioco (`session_time_s`, con `frame`), mai dall'orario di arrivo.
- In qualifica il giro di lancio è "giro 1" con distanza negativa, e il giro lanciato tiene lo stesso numero quando la distanza diventa positiva. Il giro comincia quando la distanza passa da negativa (o da quasi la lunghezza della pista) a quasi zero, non al cambio di numero.
- Il giro 1 di gara parte da 121 m.
- Flashback, soste e prove a tempo non sono nel campione: vanno costruiti nei test con `encode()`.

**Cose viste nei pacchetti nuovi**:

- Lo slittamento laterale (`wheel_slip_angle`) è in radianti (da -0,22 a 0,34 in gara), anche se la specifica non lo dice: in A4 va convertito nei gradi di `LapTrace.wheel_slip_angle_deg`. Lo slittamento longitudinale va da -1 (ruota bloccata) a circa 3,4 (pattinamento).
- Anche le auto dell'IA mandano il loro assetto completo.
- Aiuti di Filippo nella registrazione: cambio manuale, linea ideale completa, TC e ABS spenti.
- Esiste un secondo formato UDP, "2026 Season Pack" (`packet_format` 2026), con dimensioni diverse quasi ovunque. Muretto legge solo il 2025.

**Da fare** (fase A):

1. A8: verifica sulla registrazione intera, Registro, PR in bozza, CI verde.

**Dubbi aperti**:

- Formato 2026: se l'amico non ha mai giocato a F1 25 prima della Season Pack, il gioco gli manda il 2026 e muretto non legge nulla. Riguarda tutto il progetto (area 1 e 7), non solo il coach: da decidere con Filippo.

**Richieste ad altre aree**: nessuna.
