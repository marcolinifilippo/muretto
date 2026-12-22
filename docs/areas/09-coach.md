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

Verificato il 2 dicembre 2026 su due registrazioni (Monaco e Spa): nelle prove a tempo il gioco manda **tutta la telemetria dell'auto fantasma** (LapData con distanza e tempo sul giro, CarTelemetry con velocità, gas, freno, sterzo e marce, Motion con la posizione). Il fantasma è quindi un riferimento esterno completo: il suo giro si salva come `.mulap` e si confronta curva per curva. Il pacchetto TimeTrial dà pilota (car_index), tempo, settori e aiuti.

**Riferimenti per tipo di sessione (decisioni di Filippo del 2/12/2026, sostituiscono l'ordine sopra dove diverge)**:

| Sessione | Riferimento |
|---|---|
| Prova a tempo | Il fantasma, oppure un riferimento importato. |
| Qualifica (non a tentativo unico) e prove libere | Per ogni curva, l'auto più veloce della stessa sessione. |
| Gara (e sprint) | Per ogni curva, l'auto più veloce negli ultimi 3-5 giri con la stessa mescola e un'età delle gomme simile. In più il confronto con i propri giri dello stesso tratto di gomme. |
| Qualifica a tentativo unico | Nessun confronto durante la sessione: solo un riepilogo dopo il giro. |

- **Solo giri validi e puliti**: niente giro di lancio, rientro, box, traffico, scia o DRS, safety car. Stessa mescola.
- **Precedenza** tra le auto candidate: il compagno di squadra, poi le auto con prestazioni simili (velocità massima e tempi sul giro), poi le altre.
- **Dire sempre con chi ci si confronta e in quale curva.** Con un riferimento composto per curva, l'auto può cambiare da una curva all'altra: ogni scoperta nomina la sua.
- **Verifica online**: cosa arriva davvero delle auto con telemetria Restricted (si controlla su una registrazione online, vedi Registro).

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

Aggiornato il 3 dicembre 2026 (release 1.1.0: riferimento per tipo di sessione, vedi la prima voce "Fatto"). Il fantasma della prova a tempo è nel ramo `area/09-fantasma` (worktree `../muretto-fantasma`, vedi la voce "Fatto (fantasma)"); il resto su `area/09-coach`, worktree `../muretto-coach`. **Fase A unita in `main` (PR #11)**. Fasi B, C, D e F minima finite nel codice, nella PR #14 con le decisioni del 1/12 (strumenti, causa principale, un errore per giro, riferimenti, registrazione in `muretto run`). Da verificare su hardware: C (gomme) e D (energia) con una registrazione nuova, tutto il coach dal vivo. **Prossima sessione: fase E su un ramo nuovo `area/09-coach-2`, insieme alla confrontabilità dei riferimenti.**

**Fatto** (release 1.1.0, 3/12/2026, ramo `release/1.1.0`, dalla prova di Sakhir del 2/12; test verdi su macOS, CI da guardare, non provato dal vivo):

- **Riferimento per tipo di sessione** (`coach/reference.py`, `order_for`). Nel log di Sakhir (qualifica e gara, `12:42-12:59`) il coach confrontava ogni giro con il fantasma di Hofland della prova a tempo ("against the chosen lap, +6.7 s") e il giro 1 della gara; `coach_energy` ripeteva "deficit di 6,7 s sul riferimento". Ora: prova a tempo = ordine di prima; qualifica, sprint e gara = **solo** `session_reference`; prova libera e sconosciuta = ordine di prima senza il riferimento scelto. Se nessuna auto è più veloce: nessun riassunto, nessun "Ti confronto con". `review(by_session=False)` per `muretto coach review/compare --with`, che resta una scelta a mano.
- **Strumenti**: `coach_tools.latest.comparison` ora si azzera con la sessione (prima restava il confronto della sessione precedente finché non ne arrivava uno nuovo, quindi in gara si parlava del fantasma).
- **Log**: "Coach: lap N not compared" usciva ~20 volte per giro (a ogni giro chiuso da un'altra auto, con lo stesso motivo; 294 righe nel log). Ora una volta per motivo, solo sui giri del pilota. Il lavoro di analisi per le auto degli altri è solo un'aggiunta alla lista; la qualifica a tentativo unico rifà il riassunto a ogni giro altrui (voluto, il riferimento può cambiare).
- Verifica con i dati veri: registrazione `20261202-124004.murec.gz`, 163 giri, rimessa nel coach: qualifica giro 1 e gara giri 3-5 confrontati con `session` (+0,09; +0,27; +1,05; +1,68 s), nessun "chosen"; giro 1 della gara (250 m di buco), 6 e 7 (corsia box) scartati con il motivo; giri 2 e 8 senza nessun'auto più veloce: nessun confronto. Test nuovi in `tests/coach/test_session_reference.py` e `test_module.py` su giri sintetici (le sessioni di Filippo non sono nella repo).
- `Da sapere`: in gara il confronto "contro il tuo giro migliore con queste gomme" (`stint`) vive dentro il riassunto: senza auto più veloce non c'è riassunto e quindi nemmeno lui. Se si vuole anche senza riferimento, va staccato dal riassunto.

**Fatto** (correzioni del 2/12/2026, ramo `fix/coach-griglia`, worktree `../muretto-coach-fix`):

- **Schemi**: `test_the_schemas_stay_small` falliva su `main` (4515 caratteri contro 4500) per `coach_setup`. Accorciate le descrizioni di `coach_setup`, `coach_lap_losses` e `coach_energy`: ora 4250, limite invariato. Nuova domanda in `muretto ask eval` per `coach_setup`; con il modello vero (gpt-oss-120b) le quattro domande del coach e quella sul setup chiamano lo strumento giusto.
- **Griglia diversa** (Melbourne 1053 contro 1056 punti, Las Vegas, Losail): `coach/regrid.py` ricampiona il riferimento sulla griglia del giro, a parità di frazione di giro (le curve restano al loro posto entro pochi metri); interpolazione lineare, marcia/DRS/modalità ERS dal punto più vicino, un valore tra due punti solo se li ha entrambi, i canali assenti restano assenti. Se le lunghezze differiscono di oltre il 2% solleva `GridError`. `compare()` lo usa; `SessionCoach` prende l'errore, salta quel giro con `why = "lap N not compared: the reference does not fit: ..."` e il coach continua con i giri dopo.
- **Fantasma scartato in silenzio** (Shanghai, Duncan Hofland 1:31.292, 43 punti mancanti): ora il log dice perché un giro del fantasma non viene salvato (`LapKeeper`) né proposto (`ghost.propose`): buco di N metri, nessun tempo, non più veloce del riferimento o di quello già tenuto, già riferimento/rifiutato/proposto. Il giro viene riparato con `mend` anche prima di proporlo, come per il salvataggio.
- Test: `tests/coach/test_regrid.py` con i tre giri di Melbourne in `tests/coach/data/melbourne/`, `test_ghost.py`, `test_compare.py`. 1543 test e ruff verdi su macOS; non provato su Windows né dal vivo.
- **Resta**: i giri di Las Vegas e Losail non sono nel repository, solo Melbourne è coperto da un test con file veri. Il buco di 43 punti (3,7 s) del fantasma resta troppo lungo per il riempimento (50 m): il giro non è un riferimento utilizzabile, ora almeno si sa il perché.

**Decisioni di Filippo del 2/12/2026** ("coach parte 2", ramo `area/09-coach-2`, worktree `../muretto-coach2`, da `origin/main` all'8806909, con la PR #14 già dentro). Il testo completo sta nella tabella "Riferimenti per tipo di sessione" sopra. Ordine: 1-4 riferimenti per sessione, puliti, con precedenza e nome di chi è il riferimento; 5 verifica online; 6 fase E. **Si scrive codice solo quando Filippo dice che il fantasma (ramo `area/09-fantasma`, un'altra chat: salvataggio del fantasma della prova a tempo come riferimento) è unito in `main`.** Fino ad allora solo piano e scheda. Pull request a CI verde, in bozza finché non lo è.

**Piano della parte 2** (proposto il 2/12, in attesa del via di Filippo): vedi "Da fare".

**Decisioni di Filippo del 1/12/2026** (in quest'ordine; D2 ed E solo dopo):

1. **Allineamento**: `fix/strumenti` è in `main` (tool calling, storia dei giri di ogni auto, `conversation/tools.py`). Aggiornare il ramo su `origin/main` tenendo le loro modifiche nei conflitti. Togliere `topic()`, `LOSSES` e `DRIVING` da `conversation/coaching.py` ed esporre il coach come strumenti del registro: "dove perdo tempo" e "dettaglio curva N". Il consiglio a voce di fine giro resta com'è. Domande sulla guida in `muretto ask eval`.
2. **Causa principale**: collegare frenata, velocità minima e uscita, anche tra curve consecutive, per risalire al primo errore. Costo stimato sostituendo il tratto del giro con quello del riferimento.
3. **Un solo errore per giro**, in tre passi: problema, impatto, conseguenza, con i secondi in gioco. Vale per il consiglio di fine giro e per lo strumento "dove perdo tempo".
4. **Riferimenti**: senza riferimento impostato, il giro più veloce con dati completi tra IA, compagno e propri; dire sempre con chi ci si confronta. In più il riferimento progressivo (a metà tra il proprio migliore e quello di riferimento) e il fantasma della prova a tempo (`m_timeTrialRivalCarIdx`) come riferimento (all'inizio si pensava di soli tempi, ma il gioco ne manda tutta la telemetria: vedi "Fatto (fantasma)"). Un'altra chat importa giri da F1Laps in `.mulap` senza traiettoria: accettare riferimenti con `x`, `y`, `z` vuoti e saltare per quelli i consigli sulla traiettoria.
5. **Registrazione in `muretto run`**: salvataggio della registrazione grezza, attivabile da configurazione.
6. Poi D2 e la fase E.

Pull request solo a CI verde.

**Fatto** (fix della prova a tempo, 1/12/2026, ramo `fix/prova-a-tempo`, worktree `../muretto-tt`):

- **Causa**: in prova a tempo "riavvia giro" azzera il cronometro, mette l'auto su una rincorsa prima della linea (a Monaco 543 m: distanza 2780-3323, cronometro a 0) e **tiene lo stesso numero di giro**. Il filtro `distance_m > last` di `telemetry/laps.py` teneva la rincorsa e scartava il giro vero finché la distanza non la superava. Registrazione vera: `recordings/20261201-193705.murec.gz` (Monaco, giro 3 riavviato due volte). A Zandvoort (`laps/zandvoort/77e348f2589915cd-*`) i metri dopo 2835 hanno `time_s = 0`: sono la rincorsa.
- `telemetry/laps.py`: se con lo stesso numero di giro il cronometro scende di oltre 1 s è un riavvio; si buttano i campioni del giro e si aspetta il cronometro che riparte (`waiting_for_line`). Monaco: da 2 giri completi a 4 (665 punti su 665).
- `coach/fit.py`: `mend()` riempie per interpolazione i buchi fino a 50 m (`MAX_HOLE_M`), mai quelli più lunghi; `unfit()` dà il motivo per cui un giro non si confronta (`pit_lane`, `invalid`, `hole` con i metri, `time` se il tempo torna indietro). I file `.mulap` non cambiano: si ripara la copia letta da libreria, comandi e `SessionCoach`.
- `SessionCoach.why` e `coach/tools.py`: gli strumenti non dicono più "servono due giri puliti" ma il motivo del giro scartato, con i giri scartati prima. Nel log: `Coach: lap N not compared: ...`. Il consiglio a voce di fine giro non annuncia lo scarto da solo (servirebbe un evento `coach.*` nuovo: da decidere).
- Test: `tests/coach/data/monaco_time_trial.murec.gz` (1,3 MB, vedi README), `tests/telemetry/test_laps.py` (riavvio vero, riavvio inventato, riavvio doppio sulla rincorsa), `tests/coach/test_fit.py`. 1487 test verdi su macOS; non provato su Windows né dal vivo con la voce.
- I giri già salvati a Zandvoort restano com'erano: quelli con la coda a zero non fanno da riferimento (`unfit`: `time`).

**Decisioni prese con Filippo (16/11/2026)**:

- L'area 9 tocca `src/muretto/telemetry/`, che è dell'area 1 (chiusa), solo per leggere i pacchetti nuovi, costruire le tracce (`telemetry/laps.py`) e pubblicare `lap.completed`, con commit `telemetry:`. Tutto il resto sta in `src/muretto/coach/`.
- Passo della griglia 5 m. Solo Python standard, niente `numpy`.
- Giri in file `.mulap` (formato in `docs/formats/mulap.md`), uguali per libreria ed export. Cartella `laps/` esclusa da git, 200 MB al massimo, mai cancellati i riferimenti.
- Campione di prova da 3,5 MB in `tests/coach/data/`.
- Si comincia da Silverstone.
- Ordine dopo la A (deciso il 16/11): B, poi una F minima solo sul tempo (un consiglio a voce a fine giro e la risposta a "dove sto sbagliando"), poi C, D, E, ognuna aggiungendo le sue scoperte allo stesso canale.
- Per la domanda a voce l'area 9 fa la modifica minima in `src/muretto/conversation/` (area 4), con commit `conversation:`, più un argomento del bus `coach.summary` con il tipo `CoachSummary` in `core` (commit `core:`).
- In gara il coach parla a priorità LOW, ed è disattivabile con `[coach] speak_in_race`. Parla solo se la curva peggiore vale almeno 0,15 s. Le soglie delle cause partono dai valori di `Thresholds` in `coach/compare.py` e si tarano sulla registrazione con errori voluti.

**Fatto** (fase A, provato su macOS con Python 3.12; non provato su Windows né con la console accesa):

- `core:` `LapTrace`, `LapContext`, `Assists`, `CarSetup` in `core/types.py`, argomento `lap.completed`, `sample_lap_trace()` in `core/testing.py`, `coach` in `RUNTIME_AREAS` (`app.py`). `CONTRACTS.md` sezioni 8, 10, 11, 12 e 13.
- `telemetry/packets.py` legge Motion, MotionEx, CarSetups, TimeTrial e gli aiuti di Session. Disposizione dal file "F1 25 Telemetry Output Structures.txt" della pagina EA (si apre solo da un browser vero, ai client automatici risponde 403). Nessuno scarto sulla registrazione intera.
- `telemetry/laps.py`: `LapTraceBuilder` (un campione per auto a ogni fotogramma, ricampionamento a fine giro, buchi oltre 25 m lasciati vuoti, giri visti per meno di metà scartati, flashback, corsia box) e `traces_from_recording()`. `TelemetryModule` pubblica su `lap.completed`. Costo sul Mac: 0,3% di un core, circa 9 ms a fine giro.
- `coach/`: `lapfile.py` (file `.mulap`), `library.py` (`LapLibrary`: cartella per pista, riferimenti in `references.json`, limite di spazio, export e import), `module.py` (`CoachModule` e `LapKeeper`: tutti i giri del pilota, per le altre auto il miglior giro pulito della sessione), `commands.py` (`muretto coach extract|laps|reference|export|import`), `config.py` (`[coach]` in `config.example.toml`). README: comandi e sezione "Saved laps".
- Criterio "Fatto quando" della fase A verificato sulla registrazione intera di Silverstone: escono i giri del pilota (qualifica giro 1, gara giri 1-7) e di altre 19 auto; i 140 giri esportati e reimportati tornano con lo stesso contesto e i valori entro l'arrotondamento del formato.
- `docs/PLAN.md`: area 9 nella tabella, coach e prove a tempo dentro lo scopo, traguardo T7.

**Fatto** (fase B, codice e test; criterio non ancora verificato):

- `coach/corners.py`: una curva è un calo di almeno 20 km/h rispetto ai picchi entro 400 m, con una frenata o un rilascio prima; minimi entro 100 m sono la stessa curva. `corner_map(giri)` tiene le curve trovate in almeno metà dei giri puliti (qualsiasi auto). Il giro si divide in un tratto per curva, da dove si comincia a rallentare a dove si comincia a rallentare per la successiva: i tratti sommati fanno il giro.
- `coach/numbering.py` e `coach/data/corners.json`: numeri ufficiali delle curve da TracingInsights (solo Silverstone per ora; altre piste si aggiungono allo stesso file). Silverstone con tutti i giri della registrazione: 3, 4, 6, 7, 9, 12-13, 14, 15, 16-17.
- `coach/compare.py`: per curva punto di frenata, picco e lunghezza della frenata, primo rilascio, velocità minima, ritorno al gas pieno, velocità 150 m dopo il punto più lento, marcia minima, tempo del tratto, tempo perso prima e dopo il punto più lento, distanza tra le traiettorie. Cause: `brakes_early`, `overshoots`, `slow_apex`, `late_throttle`, `slow_exit`, `line`.
- `coach/reference.py`: riferimento scelto, poi ideale della sessione, poi migliore della sessione (per le prove a tempo vale qualsiasi sessione); solo giri completi, validi e senza corsia box. `differences()`: pista, asciutto o bagnato, mescola, TC e ABS, auto, ali, benzina (oltre 5 kg, non detta tra giri della stessa sessione).
- `coach/analysis.py`: `review(giro, giri_propri, altri_giri)`. Non analizza i giri con corsia box; analizza quelli annullati dal gioco, che però non fanno da riferimento.
- Comandi `muretto coach review REGISTRAZIONE [--with GIRO|ideal|best] [--top N]` e `muretto coach compare GIRO [--with ...]`. 1177 test verdi.

Per verificare:

```
uv sync --all-extras
uv run pytest                     # 1150 test, circa un minuto
uv run ruff check . && uv run ruff format --check .
uv run muretto coach extract tests/coach/data/silverstone_laps.murec.gz
uv run muretto coach laps         # tre giri lanciati: Leclerc 1:29.905, Tsunoda, Hulkenberg
uv run muretto run                # in un terminale, e nell'altro:
uv run muretto replay tests/coach/data/silverstone_laps.murec.gz --speed 5
```

Con `muretto run` il log scrive `Lap trace: LECLERC lap 1, 89.905 s, 1179 of 1179 points` e il giro finisce in `laps/silverstone/`.

**Note per chi riparte**:

- Il tempo dei campioni viene dal cronometro del gioco (LapData), mai dall'orario di arrivo: dopo un buco di Wi-Fi i pacchetti arrivano tutti insieme (nella gara vera: 3,9 s senza niente attorno alla linea del giro 3).
- Un giro comincia quando la distanza torna vicino a zero, non al cambio di numero: in qualifica il giro di lancio è "giro 1" con distanza negativa e il giro lanciato tiene lo stesso numero. Il giro 1 di gara parte dalla griglia, a 121 m.
- In corsia box, all'uscita dal garage e prima del via guida il gioco e riporta le sue regolazioni (ABS acceso, TC pieno, differenziale al 90%): quei campioni non contano. Il gioco guida ancora per qualche centinaio di metri dopo l'uscita dai box senza dirlo, quindi **il coach non deve confrontare giri con `pit_lane`**, e deve confrontare solo giri `complete` e `valid`.
- Lo slittamento laterale arriva in radianti (la specifica non lo dice) e in `LapTrace` è in gradi. Slittamento longitudinale: -1 ruota bloccata, oltre 0 pattinamento (fino a 3,4 visto).
- Anche le auto dell'IA mandano telemetria, ERS e assetto completi. Online, chi ha la telemetria privata (`your_telemetry` 0) ha solo posizione e velocità.
- Nella gara vera la ripartizione di Filippo resta al 58% per tutta la gara. Aiuti: cambio manuale, linea ideale completa, TC e ABS spenti.
- `test_heavy_packet_loss_still_gives_the_same_race` (area 1) ora estrae a caso solo tra i pacchetti che lo stato usa: con i pacchetti nuovi il seme 3 perdeva l'ultimo giro per caso.

**Fatto** (F minima, solo tempo sul giro):

- `core:` `CoachSummary`, `CoachFinding`, argomento `coach.summary`, `sample_coach_summary()`; CONTRACTS sezione 14 con gli eventi `coach.lap_loss` e `coach.lap_loss_time` (non nella sezione 3, che il test dei contratti riserva alla strategia).
- `coach/session.py`: `SessionCoach` ricorda i giri del pilota e i giri puliti delle altre auto della sessione, più i giri della pista salvati in libreria e il riferimento scelto; confronta ogni giro del pilota appena finito. Si confronta solo con giri già fatti: il primo confronto arriva al secondo giro pulito della sessione (nella gara di Silverstone solo al giro 7, perché i giri 1-3 sono incompleti e 5-6 passano dai box).
- `coach/summary.py`: scoperte (fino a 8 curve sopra 0,05 s, con le misure), testo in inglese per il modello (entro circa 1600 caratteri), consiglio di fine giro (`advice`).
- `coach/module.py`: dopo il salvataggio in libreria, analisi in un thread, `coach.summary` e, se la curva peggiore vale almeno `min_loss_s`, un evento su `engineer.event`. Un errore dell'analisi si scrive una volta nel log e non ferma la libreria.
- Frasi in `catalog/it/coach.toml` e `catalog/en/coach.toml`, con le tabelle `[terms.cause]` e `[terms.reference]`. Esempio: "Alla 16-17 lasci 0.2, torni tardi sul gas."
- `[coach] speak_in_race = true` e `min_loss_s = 0.15` in `config.example.toml`.
- `conversation:` `conversation/coaching.py` riconosce le domande sulle perdite ("dove sto sbagliando", "dove perdo", "dove posso migliorare"…) e risponde senza modello con le due o tre curve peggiori; le altre domande sulla guida (curva, frenata, traiettoria, gas…) mandano al modello il riassunto del coach al posto di quello di gara. Nessuna delle 26 domande di prova dell'area 4 cambia strada.
- `coach/data/corners.json`: aggiunta Spa (19 curve, tracciato 2021).
- 1218 test verdi. Non provato con la voce vera né col modello vero.

**Fatto** (dopo la prima sessione con errori voluti, 16/11):

- Registrazione `recordings/20261116-145745.murec.gz` sul Mac di Filippo (6,9 MB, fuori da git): prova a tempo a Spa, 5 giri, i primi 4 buoni (il 3 annullato dal gioco), il 5 sbagliato apposta. Migliore 1:45.829 (giro 4), giro 5 1:48.538.
- Numerazione corretta: ogni curva ufficiale va alla curva trovata col punto più lento più vicino, purché stia tra l'inizio della frenata e 100 m dopo; una curva trovata senza numero prende quello più vicino con la "b". A Spa: 1, 5-6, 7, 8, 9, 10, 11, 12-13, 13b, 14, 18-19.
- Regola nuova `lift`: alzare il piede o frenare dopo una curva dove il riferimento resta in pieno è una scoperta a sé, col numero della curva ufficiale dove succede e il tempo da lì alla fine del tratto. Nel giro 5 un rilascio di 130 m a Eau Rouge (curva 2) costa 0,535 s e prima veniva messo in conto a La Source.
- Regola nuova `brakes_soft`: picco di pressione del freno almeno 15 punti sotto il riferimento. Nel giro 5 a La Source non scatta: a 300 m la pressione era al 76% ma poi arrivava al 100%, quindi era una frenata anticipata, non leggera.
- Giro 5 visto dal coach: curva 2 0,535 s (rilascio), curva 1 0,487 s (frena 15 m prima), curva 11 0,448 s (40 km/h più piano), curva 18-19 0,339 s, curva 13b 0,257 s (gas pieno 140 m dopo). Alla radio: "Curva 2, perdi 0.5: alzi il piede dove si può stare in pieno."
- 1229 test verdi.

**Fatto** (criterio della fase B e taratura, 17/11):

- Filippo conferma gli errori voluti nel giro 5: frenata anticipata alla curva 1 e piede alzato a Eau Rouge; il resto del giro è sbagliato ma non apposta. Il coach li mette primo e secondo: **criterio della fase B verificato**.
- Taratura sui giri buoni (1, 2, 4) contro l'ideale degli altri: le traiettorie distano fino a 2,5 m al punto più lento (3,3 m nel giro annullato), quindi `line_m` passa da 2 a 4 m. Le distanze vanno a passi di 5 m (la griglia): 10 m per frenata e gas sono due passi e restano.
- Regola nuova `half_s = 0.03`: una causa si dice solo dove si è perso tempo. Frenata anticipata o leggera se l'ingresso ha perso almeno 0,03 s; gas tardi o uscita lenta se l'uscita ha perso almeno 0,03 s; centro curva lento o arrivo troppo forte se l'intera curva ha perso almeno 0,03 s (chi frena tardi guadagna in ingresso e perde in uscita). Prima "uscita lenta" usciva anche a tempo d'uscita uguale (giro 1 curva 8, giro 5 curva 12-13).
- Dopo la taratura "traiettoria" non esce più su nessun giro di Spa; il giro 5 non cambia nelle prime due voci.
- `tests/coach/data/spa/`: i giri 1, 2, 4, 5 come file `.mulap` (160 kB in tutto, nome del pilota sostituito con "Player"), descritti in `tests/coach/data/README.md`. `tests/coach/test_spa.py` controlla numerazione, errori voluti al primo e secondo posto, e niente traiettoria o rilascio nei giri buoni.
- Per rifare la misura: lo script usato è nel log della sessione; in breve, `review()` di ogni giro contro gli altri con tutte le soglie a zero, stampando le differenze per curva.
- 1233 test verdi.

**Decisione di Filippo (17/11/2026)**: un'altra chat sta sostituendo lo smistamento delle domande a parole chiave con il tool calling (il modello sceglie lo strumento, il codice legge il dato). Quando sarà in `main`: aggiornare il ramo, togliere `topic()` e le liste `LOSSES` e `DRIVING` da `conversation/coaching.py`, ed esporre il coach come strumenti di quel sistema: "dove perdo tempo" (le curve che costano di più, con la causa) e "dettaglio curva N". Le frasi del catalogo restano per il consiglio a voce di fine giro, che non cambia. Intanto la fase C non tocca `conversation/`.

PR in bozza marcolinifilippo/muretto#14 (fasi B e F minima, con `main` unito il 17/11). Non va chiesto di unirla.

**Dati per la fase C (17/11)**:

- Prova a tempo (Spa): usura sempre 0 e temperatura superficiale fissa a 93 °C su tutte le ruote, il gioco non simula le gomme. Bloccaggi e pattinamenti invece ci sono (slip ratio sotto -0,2 in 4-12 punti per giro).
- Gara di Silverstone (`recordings/20261114-192801.murec.gz`): usura vera, temperatura superficiale tra 41 e 161 °C. Si consuma soprattutto l'anteriore sinistra: con la soft 9-13 punti a giro (contro 5-6 dell'anteriore destra e 3-5 delle posteriori), con la medium 10 al giro 7. Il gioco dà l'usura a punti interi: la risoluzione è di un punto per giro e per ruota. Giri completi e senza box confrontabili: solo il 4 (soft) e il 7 (medium). Per il criterio della fase C serve una sessione nuova.

**Fatto** (fase C, passo C1, 17/11):

- `core:` `LapContext.tyre_wear_start_pct` e `tyre_wear_end_pct` (`Wheels`, dal pacchetto CarDamage, `None` per le auto con telemetria privata). CONTRACTS sezione 13 e registro delle modifiche.
- `telemetry:` `LapTraceBuilder` legge CarDamage: inizio quando il giro comincia (o quando il pilota prende l'auto), fine al primo campione del giro dopo, cioè sulla linea.
- I file `.mulap` senza questi campi (salvati prima) si leggono con l'usura `None`; nessun cambio di versione. Nota in `docs/formats/mulap.md`.
- Verifica: nel campione di Silverstone il giro lanciato di Leclerc va da 3/2/2/2 a 9/5/5/4 (FL/FR/RL/RR); nella gara intera i giri hanno l'usura per giro elencata sopra. 1292 test verdi.

**Fatto** (fase C, passo C2, 17/11):

- `coach/tyres.py`: `tyre_measures(giro, mappa)` dà per ogni curva e ogni ruota i metri di bloccaggio (slip ratio sotto -0,3 frenando), di pattinamento (sopra 0,2 col gas), di scivolamento (angolo oltre 11° davanti, 6° dietro), con i picchi, più temperatura superficiale massima e quanto sale nel tratto. Solo per i giri del pilota (lo slittamento lo manda solo per lui); sotto 50 km/h i punti non contano; temperatura ferma per tutto il giro (prova a tempo) = sconosciuta.
- Soglie dalla gara di Silverstone: frenando al limite le anteriori stanno tra -0,15 e -0,25 in quasi ogni curva, i bloccaggi veri vanno a -0,6/-1,0 per 30-50 m (curva 3 anteriore destra nei giri 4, 5, 6 e 7; curva 6 anteriore sinistra nel giro 4). Le posteriori pattinano a 0,10-0,15 in uscita dalle lente ogni giro. Il gioco non dà mai più di circa 12° di angolo davanti: 11° prende solo il sottosterzo pieno.
- Sul giro lanciato di Leclerc: Copse (curva 9) scivola 70 m con l'anteriore sinistra e la porta a 154 °C (+101), la curva più calda; nessun bloccaggio; un solo pattinamento, posteriore destra alla 16-17.
- `tests/coach/test_tyres.py`: 12 test, sintetici e sul campione di Silverstone. 1304 test verdi.

**Fatto** (fase C, passo C3 sui dati di Silverstone, 17/11):

- Indice di fatica = **lavoro d'attrito laterale** della gomma: forza laterale per tangente dell'angolo di deriva, lungo la distanza, in kJ (`WheelMeasures.work_kj` per curva, `lap_work()` per il giro). Serve la forza laterale: `core:` canale nuovo `LapTrace.wheel_lat_force_n` (solo pilota, dal pacchetto MotionEx, che lo mandava già), `telemetry:` lo riempie, `.mulap` lo salva (assente nei file di prima = `None`), `sample_lap_trace()` ne ha uno.
- Perché quello: provati tre indici sul solo slittamento (metri slittati, al quadrato, pesati con la velocità) e non distinguono anteriore sinistra e destra, che slittano uguale ma si consumano 2 a 1: manca il carico. Con la forza: sui giri puliti di Silverstone (qualifica 1, gara 3, 4, 5, 7) il lavoro laterale mette le quattro ruote nell'ordine dell'usura misurata in ogni giro, e `usura = k × lavoro` sta entro circa 1 punto (la risoluzione del gioco); il lavoro longitudinale (frenata e trazione) non migliora.
- Gara, giro 4: anteriore sinistra 1921 kJ contro 1206, 999, 709; per curva Copse 404 kJ, 16-17 375 (il tratto comprende anche Abbey e Farm, in pieno), Stowe 336, Maggotts-Becketts 246.
- La costante k cambia con la sessione: in qualifica circa 3 punti per MJ, in gara circa 6. L'indice serve a confrontare curve e giri della stessa sessione, non a prevedere l'usura assoluta.
- Il lavoro si conta su tutto il tratto della curva, rettilineo dopo compreso: una curva con un tratto lungo che passa per curve in pieno somma anche quelle (nel campione ridotto la "13-14" va da Maggotts a Hangar e supera Copse).
- 1308 test verdi. Da verificare sulla registrazione di Filippo con giri gentili e aggressivi (criterio della fase C).

**Fatto** (fase C, passo C4, 17/11):

- Causa nuova `lockup`: in una curva che perde almeno 0,03 s in ingresso, una ruota bloccata per almeno 10 m più che nel riferimento. Con i dati `lock_wheel` e `lock_m`; frase "blocchi in frenata". Il consiglio a fine giro resta uno solo, sul tempo: dice il bloccaggio quando spiega la curva peggiore.
- `LapComparison.tyres` e `reference_tyres` (le misure di C2-C3 per curva), calcolate in `analysis.review`. Il riferimento non si confronta con se stesso: quando l'ideale prende una curva dal giro stesso, il riferimento di quella curva è `None`.
- Scoperte `tyres` nel `CoachSummary`, dopo quelle `time`: il giro (lavoro per ruota, usura misurata se il gioco consuma le gomme, lavoro del riferimento), le tre curve che costano di più alla ruota più usata, i tre bloccaggi o pattinamenti più lunghi. Sezione "Tyres" nel testo per il modello; se il testo è troppo lungo si tolgono prima le perdite di tempo più piccole. CONTRACTS sezione 14.
- Gara di Silverstone, giro 7 (unico con un riferimento: l'ideale tra 4 e 7, che però è tutto del giro 7, più veloce di 1,4 s con la medium nuova): anteriore sinistra 1846 kJ e +10 punti; più care 16-17, Stowe, Copse; pattinamenti dietro alla 16-17 (50 e 35 m), bloccaggio anteriore destra alla 3 (25 m).
- Spa giro 5: radio invariata ("Alla 2 lasci 0.5, alzi il piede..."), in più il lavoro gomme senza usura (prova a tempo).
- 1320 test verdi. `tests/coach/test_tyre_findings.py`.

**Fatto** (fase C, passo C5, 17/11):

- `muretto coach tyres REGISTRAZIONE [--top N]`: per ogni giro del pilota mescola ed età, usura misurata (non per i giri ai box né in prova a tempo), lavoro per ruota, le N curve più care per la ruota più usata (con scivolamento e temperatura massima), e tutti i bloccaggi e pattinamenti di almeno 10 m. Non serve un riferimento. Uscita solo ASCII. README aggiornato anche con `review` e `compare`.
- Per verificare: `uv run muretto coach tyres tests/coach/data/silverstone_laps.murec.gz` (qualifica di Leclerc: usura +6 +3 +3 +2, lavoro 1887 1159 1133 791). Sulla gara intera i bloccaggi più frequenti sono dell'anteriore destra alla 3 (giri 1, 3, 4, 5, 6, 7, fino a 50 m a -1,00).
- 1322 test verdi.

**Fase C**: codice finito (C1-C5). Il criterio "le curve indicate come più pesanti per le gomme corrispondono ai giri con più usura misurata" è verificato solo per ruota (sui giri puliti di Silverstone l'ordine del lavoro è quello dell'usura) e non ancora tra giri gentili e aggressivi: serve la registrazione di Filippo.

**Piano della fase D (energia), approvato il 17/11**: D1 contatori di energia nella traccia; D2 mappa per curva (batteria inizio, fine e minima, MJ spesi e recuperati, metri per modalità; per il giro dove si tocca il limite di 4 MJ e il saldo); D3 regole dichiarate (metri in pieno a batteria vuota, modalità sorpasso fuori dal pieno, in qualifica energia non spesa, in gara batteria che cala giro dopo giro) e causa "meno energia" per il tempo perso dove il riferimento spende di più; D4 scoperte `energy` nel riassunto, catalogo, CONTRACTS; D5 `muretto coach energy`. Per verificare serve una sessione in cui Filippo annota dove ha premuto il tasto della modalità sorpasso.

**Dati di energia (gara di Silverstone)**: il gioco manda per ogni giro i contatori di energia spesa e recuperata (MGU-K e MGU-H), che ripartono dalla linea. Qualifica 4,00 MJ spesi (il limite del giro), gara 1,9-3,3 MJ. Batteria vuota per 340 m nel giro 4 (Hangar Straight, da 4580 m, in pieno a 308-323 km/h) e 420 m nel giro 5. Modalità: in qualifica hotlap e sorpasso, in gara medium e sorpasso a tratti.

**Fatto** (fase D, passo D1, 17/11):

- `core:` canali `LapTrace.ers_deployed_mj` e `ers_harvested_mj` (MJ dalla linea; recuperata = MGU-K + MGU-H), anche in `sample_lap_trace()`. `telemetry:` li riempie da CarStatus, per tutte le auto con telemetria pubblica. `.mulap` li salva con 4 decimali; nei file di prima valgono `None`.
- I contatori del gioco a volte scendono di 1 kJ (arrotondamenti): trascurabile, chi li usa non deve contare su una salita perfetta.
- Verifica: giro di qualifica di Leclerc nel campione, 4,00 MJ spesi e 4,71 recuperati; nella gara intera i valori di fine giro tornano con quelli del gioco. 1322 test verdi.

**Fatto** (decisione 1 del 1/12, allineamento):

- `main` unito (tool calling di `fix/strumenti`, storia dei giri): nei due conflitti (`conversation/module.py` e il suo test) tenuta la versione di `main`.
- `conversation:` tolto `conversation/coaching.py` (con `topic()`, `LOSSES`, `DRIVING` e la risposta locale) e il suo test: la conversazione è di nuovo uguale a `main`. Tolte dal catalogo le frasi `coach.answer_*`, `coach.finding*` e `[terms.reference]`; restano `coach.lap_loss*` per il consiglio di fine giro, che non cambia.
- `coach/tools.py`: due strumenti per il modello, registrati con `conversation.tools.register` all'import. `coach_lap_losses` (le tre perdite più care con causa, misure contro il riferimento e bloccaggi o pattinamenti; con chi è il confronto: tipo, pilota e giro) e `coach_corner_detail` (argomento `corner`: "15", "curva 13" trova "12-13", "2" a Spa trova il rilascio di Eau Rouge; misure del giro e del riferimento, tempo in ingresso e in uscita, gomme ruota per ruota). Leggono `coach.tools.latest`, che `CoachModule` aggiorna dopo ogni giro confrontato (`SessionCoach.last_comparison`). Nomi non `coach_corner`: lo usa già un test di `main` per l'aggancio.
- `app.py`: il coach parte prima della conversazione (che costruisce il registro degli strumenti quando nasce).
- `muretto ask eval`: scenario `coach` (un giro finto che frena 20 m prima alla 1 e blocca l'anteriore destra, `coach.tools.use_sample()`) e tre domande. Col modello vero (Groq, 1/12): tutte e tre passano e chiamano lo strumento giusto; il modello però arrotonda male i secondi ("un terzo di secondo" per 0,13) e una volta ha detto "posteriore" per l'anteriore, corretto mettendo i bloccaggi per esteso nel risultato. Il limite al minuto del piano gratuito si raggiunge facendo le domande di fila.
- 1385 test verdi.

**Fatto** (decisione 2 del 1/12, causa principale):

- `coach/rootcause.py`: `mistakes(confronto)`. Il giro si scorre lungo la distanza, non curva per curva: un errore si apre dove il giro è più lento del riferimento di oltre 3 km/h e si chiude dove le velocità restano entro 3 km/h per 50 m, oppure all'ingresso di una curva successiva in cui il giro arriva non più lento (lì comincia un errore nuovo). Così frenata, centro curva, uscita e rettilineo sono un solo errore, e un errore che arriva più lento alla curva dopo si porta dietro anche quella.
- Costo = tempo perso sul tratto contro un solo giro di riferimento, quello della curva dove l'errore comincia: quanto si guadagnerebbe sostituendo quel tratto con quello del riferimento. Le velocità coincidono ai due estremi, quindi lo scambio è coerente.
- A chi appartiene: alla curva del tratto in cui comincia; a quella successiva se comincia entro 100 m dal suo ingresso, frenando o alzando il piede, dopo l'apice della curva in corso (la frenata anticipata comincia prima del solito punto); a un rilascio se comincia lì. Due tratti della stessa curva a meno di 100 m sono uno.
- Spa giro 5: Pouhon (10) 0,73 s, 44 km/h più piano, trascinato fino a 11, 12-13, 13b; La Source (1) 0,57 s, frena presto da 215 m; Eau Rouge (2) 0,51 s, rilascio. Giro 2: 5-6 bloccaggio 0,38 s trascinato fino a 7 e 8. La somma degli errori torna col distacco dal riferimento (giro 5: 2,92 contro 2,95); manca quello che si perde andando più piano di meno di 3 km/h su tratti lunghi (giro 1: 0,15 s su 1,43), e la somma supera il distacco quando il giro guadagna altrove.
- `muretto coach review` mostra gli errori (`--corners` per le perdite curva per curva come prima); `coach_lap_losses` li dà per primi, con dove comincia, dove si torna al passo e le curve attraversate.
- 1390 test verdi. Un test della radio (`test_non_critical_waits_for_a_straight`) è fallito una volta su una suite lenta (110 s) e passa da solo e alla ripetizione: dipende dai tempi.

**Fatto** (decisione 3 del 1/12, un solo errore per giro):

- Errore del giro = il più costoso di `mistakes()`. Impatto: la velocità persa al massimo nel tratto e dove (`braking`, `apex`, `exit`, `straight`, misurato dall'apice della curva; `straight` per un rilascio).
- Scoperta `mistake` in testa al `CoachSummary` (problema con la sua cifra, impatto, costo, curve attraversate) e prima riga del testo per il modello. CONTRACTS sezione 14 (`core:`).
- Consiglio di fine giro: evento `coach.mistake.<causa>`, una frase per causa in tre passi, per esempio "Alla 5-6 blocchi la gomma anteriore destra in frenata: 16 all'ora in meno in uscita, 0.4 persi fino a due curve dopo." Tabelle `[terms.impact_at]` e `[terms.through]` (quante curve dopo: da "in quella curva" a "per quattro curve e oltre"); la gomma usa `[terms.wheel]` della strategia. Senza la cifra della causa: `coach.mistake.unknown`. `coach.lap_loss*` resta solo per un giro senza errore da seguire.
- `coach_lap_losses` dà solo l'errore (problema, impatto, conseguenza) e quanti altri ce ne sono. Eval col modello vero: le tre domande passano e i numeri ora sono quelli giusti.
- Spa dal vivo (SessionCoach giro per giro): giro 2 zitto (0,14 s, sotto 0,15), giro 3 "Curva 10, freni con 30 metri di anticipo...", giro 4 zitto, giro 5 "Alla 10 sei lento a centro curva: 49 all'ora in meno a centro curva, 0.7 persi fino a tre curve dopo." **Nel giro 5 la radio non dice più La Source né Eau Rouge**: il Pouhon trascinato per tre curve costa di più (0,73 contro 0,57 e 0,51).
- 1413 test verdi.

**Fatto** (decisione 4 del 1/12, riferimenti):

- Ordine nuovo: scelto, poi `fastest` (il giro più veloce della sessione con dati completi, cioè tempo, velocità, gas e freno in ogni punto, di qualunque auto: IA, compagno, propri; un'auto online con telemetria privata non conta), poi ideale, poi migliore. Quando il più veloce è il giro stesso si passa all'ideale. Gara di Silverstone: riferimento il giro 2 di Norris (IA, 1:31.534), con le differenze dette (aiuti, auto, ali). Spa: il proprio giro 4.
- Con chi: `CoachSummary.reference_driver`, `reference_is_player`, `reference_lap`, `reference_lap_time_s` (`core:`); il testo per il modello e `coach_lap_losses` lo dicono. Alla radio `coach.reference_driver` ("Riferimento: il giro di NORRIS, 1:31.5."), `coach.reference_own` o `coach.reference_progressive` quando il riferimento cambia, prima del consiglio. I propri giri (migliore, più veloce, ideale) contano come uno: si alternano giro dopo giro e ripeterlo sarebbe rumore.
- Progressivo (`[coach] progressive = true`, `--with progressive`): un giro finto col tempo, in ogni punto, a metà tra il proprio migliore e il riferimento (o il più veloce); velocità ricavata da quel tempo; frenate, gas, marce e traiettoria del giro vero, così le cause si misurano su un giro guidato. Solo se il proprio migliore è più lento del riferimento.
- Fantasma della prova a tempo: `LapContext.sector_times_ms` e `time_trial_rival` (tipo `TimeTrialLap`, dal pacchetto TimeTrial) (`core:` e `telemetry:`). Scoperta `rival`: distacco sul giro e per settore, e come ha guidato il fantasma (dal 2/12 il suo giro completo è anche un riferimento: vedi "Fatto (fantasma)"). Spa giro 5: Williams 1:45.337 con TC, ABS, cambio automatico e auto uguali, +3,20 s, settori +1,31, +1,59, +0,30. Il gioco cambia rivale quando lo batti (McLaren 1:46.432 fino al giro 4).
- Giri senza traiettoria: `.mulap` con `x_m`, `y_m`, `z_m` `null` si legge con tutti i punti mancanti; il confronto non dice nulla sulla traiettoria e il resto funziona.
- 1421 test verdi.

**Fatto** (decisione 5 del 1/12, registrazione in `muretto run`):

- `core:` `[telemetry] save_recording` (predefinita falsa), in `config.example.toml` e CONTRACTS. `telemetry:` con la chiave accesa `TelemetryModule` scrive ogni pacchetto grezzo, prima di leggerlo, in `recordings_directory/<data>-<ora>.murec.gz`, lo stesso formato di `muretto record`; il log dice dove e quanti pacchetti a fine corsa. Un file che non si apre o un disco pieno si scrivono nel log una volta e la gara va avanti senza registrazione. README aggiornato.
- Provato con i test (pacchetti veri mandati in UDP al modulo: il file riletto è uguale; niente file a chiave spenta; cartella non scrivibile). Non ancora provato con la console.
- 1424 test verdi.

**Fatto** (fase D, passo D2, 1/12):

- `coach/energy.py`: `energy_map(giro, mappa)` per ogni tratto batteria a inizio, fine e minima, MJ spesi e recuperati (dai contatori del gioco; il tratto che passa dal traguardo somma i due pezzi e per la batteria finisce sulla linea), metri per modalità, metri in pieno a batteria vuota (sotto 2%); per il giro spesi, recuperati, batteria all'inizio e sulla linea, dove finisce il limite di 4 MJ. Anche per le auto dell'IA.
- Qualifica di Silverstone: 4,00 MJ spesi, limite finito a 5760 m (dentro Club); più energia nel tratto della 14 (0,94 MJ, 595 m in modalità sorpasso). Gara, giro 4: batteria a 0 nel tratto della 14, 320 m in pieno senza spinta elettrica.
- **Prova a tempo di Spa: batteria sempre al 100% e contatori a 0, modalità sempre hotlap**: il gioco non simula l'energia. `LapEnergy.simulated` è falso in quel caso e il coach non dovrà dire nulla.
- 1429 test verdi.

**Fatto** (fase D, passi D3-D5, 1/12):

- Regole dichiarate in `coach/energy.py` (`issues`), indicazioni e non certezze, solo dove il gioco simula l'energia: `empty_battery` (almeno 50 m in pieno con la batteria sotto il 2%), `overtake_off_throttle` (almeno 50 m in modalità sorpasso fuori dal pieno), `unspent` (giro di qualifica o prova a tempo che finisce con almeno 0,2 MJ del limite e il 10% di batteria ancora da spendere), `draining` (gara: tre giri puliti di fila con la batteria che cala di almeno 3 punti; dice in quanti giri si svuota). La serie si azzera al cambio di sessione e a ogni giro non pulito.
- Causa `less_energy`: una curva più lenta in uscita (almeno 0,03 s) nel cui tratto il riferimento ha speso almeno 0,1 MJ in più; si aggiunge in fondo alle altre cause; frase di fine giro `coach.mistake.less_energy`.
- `LapComparison.energy` e `reference_energy`; scoperte `energy` nel `CoachSummary` (il giro, poi le regole) e righe "Energy" nel testo per il modello. CONTRACTS sezione 14 (`core:`).
- Strumento `coach_energy` (energia del giro, problemi trovati, le tre curve che spendono di più); domanda "Dove sbaglio con l'energia?" nelle eval (scenario `coach`, `conversation:`).
- `muretto coach energy REGISTRAZIONE [--top N]`. Gara di Silverstone: giro 1 modalità sorpasso fuori dal pieno alla 12-13 (125 m) e alla 14 (165 m); giro 4 batteria vuota 320 m alla 14; giro 5 vuota alla 4, 9 e 14. Spa: "the game does not simulate the energy here".
- 1441 test verdi.

**Fase D**: codice finito (D1-D5). Criterio "la mappa dell'energia corrisponde a quando Filippo ha usato il tasto" da verificare con una sessione in cui si annota dove si preme il tasto della modalità sorpasso.

**Fatto (fantasma)** (2/12/2026, ramo `area/09-fantasma`, su `origin/main` dopo la PR #18):

- Registrazione `recordings/20261201-193705.murec.gz` (Monaco, 1/12; fuori da git). Il pacchetto TimeTrial indica il rivale: auto 4, Ferrari, 1:12.662, settori 19.081, 34.457, 19.123, ABS e cambio automatico (il livello del controllo di trazione non c'è). Per l'auto 4 arrivano LapData, CarTelemetry (velocità, gas, freno, sterzo, marce) e Motion. Anche a Spa (auto 3 e 11).
- Come si comporta il fantasma nel gioco: il suo cronometro è quello del pilota (stessi millisecondi), la distanza arriva a fine pista (3323 m) e lì resta ferma, mentre il cronometro continua, finché il pilota non passa la linea; allora il giro del fantasma ricomincia. Il numero di giro del fantasma non avanza e `last_lap_time_ms` è fisso. Il pacchetto TimeTrial arriva anche vuoto (tutto zero): si tiene l'ultimo con un rivale.
- `telemetry:` `LapTraceBuilder` prende l'auto del rivale anche con `result_status` 0, solo in prova a tempo. Il giro finisce quando il cronometro torna indietro o la distanza ricade sulla linea; il tempo è quello del pacchetto TimeTrial, accettato solo se l'ultimo campione prima della linea è entro 0,5 s (altrimenti il giro si scarta). Un giro del fantasma si pubblica una volta sola per (auto, tempo): il fantasma lo ripete a ogni giro del pilota. Settori, validità e aiuti vengono dal pacchetto, non da LapData (che per il fantasma ha settori senza senso). Nessuna modifica a `core`.
- `coach/ghost.py`, `library.py`, `module.py`: il giro del fantasma si salva come gli altri (`...-car04-lap02.mulap`, il numero di giro è un contatore del fantasma). Se è completo, con dati pieni e più veloce del riferimento della pista (o senza riferimento) il coach lo mette in `laps/proposals.json` e lo dice alla radio (`coach.ghost_faster`). **Non cambia mai il riferimento da solo**: serve `muretto coach reference accept [TRACK]` (o `decline`, e quel giro non si ripropone). Un giro proposto non viene cancellato dal limite di spazio.
- Comandi: `muretto coach reference set --ghost REGISTRAZIONE` (il giro del fantasma più veloce e completo di una registrazione, subito come riferimento), `reference accept`, `reference decline`; `reference show` elenca anche le proposte; `extract` mostra i giri del fantasma.
- Verifica sulla registrazione di Monaco: giro del fantasma 665 punti, tutti con velocità, gas, freno, sterzo, marcia e posizione; l'ultimo punto della griglia (3 m prima della linea) è a 72,615 s contro 72,662 del pacchetto (differenza 0,047 s, quello che la macchina percorre in 3 m); traiettoria rispetto al giro 1 del pilota: distanza mediana 1,16 m, massima 3,57 m. `muretto coach review` sul campione: il giro 1 (1:14.493) è +1,809 s dal fantasma, con le curve 5, 3 e 1 come perdite maggiori; il distacco sul tempo torna con quello del pacchetto.
- Dati di prova: `tests/coach/data/monaco_ghost.murec.gz` (1,1 MB, i primi 100 s; i nomi di tutti i partecipanti sono sostituiti, perché in prova a tempo sono id online di persone vere). Test in `tests/coach/test_ghost.py` e `test_module.py`.
- Non provato con la console accesa né in una sessione dal vivo con `muretto run`. Da vedere dal vivo: il giro del fantasma arriva a fine giro del pilota, quando il fantasma riparte.

**Fatto** (parte 2, 2/12/2026, ramo `area/09-coach-2`, worktree `../muretto-coach2`; 1554 test verdi su macOS, non provato su Windows né dal vivo):

- **P1 Verifica online**: nelle quattro registrazioni nessuna auto di un altro è Restricted (il solo `your_telemetry` 0 è il pilota stesso, offline). La regola della specifica resta non verificata. Il codice per un'auto Restricted tiene Motion e LapData, ricava la velocità dal vettore velocità di Motion e lascia gas, freno, sterzo e marcia a `None`: non fa da riferimento. Serve una registrazione online.
- **P2 Giri puliti per curva**: `core:` canali `LapTrace.gap_ahead_s` e `safety_car`; `telemetry:` li riempie (il distacco 0 del gioco, che vale "nessun distacco", resta sconosciuto: in qualifica era 0 per tutto il giro); `coach/disturbance.py`: traffico o scia (auto davanti entro 1,0 s), DRS, safety car, **per curva** (almeno 20 m del tratto). Il DRS conta solo se i due giri differiscono: quasi ogni tratto ha un rettilineo con DRS, e un giro senza non sarebbe mai riferimento. `.mulap` salva i canali nuovi.
- **P3 Precedenza**: `coach/peers.py`: compagno (stessa squadra, stessa sessione), poi auto simili (velocità massima entro 3 km/h, ignorando DRS e scia, e tempo entro l'1%), poi le altre.
- **P4 Riferimento per curva**: nuovo `session` in `coach/reference.py` (`session_reference`, `eligible`), ora al secondo posto dell'ordine (dopo il riferimento scelto, prima di ideale e migliore). Per ogni curva il passaggio pulito più veloce delle altre auto, scegliendo il primo gruppo (compagno, simili, altre) che è più veloce del pilota in quella curva; dove nessuno lo è, o dove il pilota stesso era in traffico, il riferimento è il giro stesso (nessuna perdita). Stessa mescola (sconosciuta non è una differenza); in gara solo gli ultimi 5 giri e gomme entro 3 giri di età. Non per la prova a tempo, dove vale il riferimento scelto (il fantasma accettato, o un giro importato). `fastest` resta richiamabile con `--with fastest`. Qualifica a tentativo unico: `LapContext.one_shot_qualifying` (`core:`, `telemetry:`), niente radio, e il riassunto si rifà a ogni giro pulito che le altre auto finiscono dopo.
- **P5 Con chi e dove**: ogni scoperta `mistake` e `time` porta `reference_driver`, `reference_lap`, `reference_is_player` della sua curva; il testo per il modello dice "against NORRIS lap 4"; evento `coach.reference_corner` ("Alla 5 mi confronto con NORRIS, giro 4") subito prima del consiglio, solo se è un'altra auto; `coach_lap_losses` e `coach_corner_detail` hanno `compared_with` e le curve lasciate fuori.
- **P6 Gara, propri giri**: `coach/stint.py` e scoperta `stint`: il giro contro il miglior giro precedente sulle stesse gomme (stessa mescola, età cresciuta dei giri tra i due). Sta nel testo per il modello e nello strumento, non alla radio.
- **P7 Prova a tempo**: verificato con test che in prova a tempo le altre auto non fanno da riferimento e che un giro scelto o importato sì.
- **P8 Fase E**: `coach/setup.py`. F1 25 permette di cambiare in pista solo ripartizione di frenata e differenziale in accelerazione (fonti: guide di terzi e consigli EA, non la specifica UDP). Regole dichiarate come indicazioni: bloccaggi anteriori in 3 giri su 4 con le stesse regolazioni = ripartizione più indietro (-2); bloccaggi posteriori = più avanti (+2); pattinamento posteriore in uscita = differenziale più aperto (-5); se bloccano entrambi gli assi, niente sulla ripartizione. **Effetto**: dopo un cambio, almeno 2 giri puliti per lato (giri con un cambio dentro esclusi): metri di bloccaggio e pattinamento a giro prima e dopo, esito `better`/`worse`/`unclear` sulla misura a cui il cambio mirava (almeno il 20% e 5 m), tempo medio solo a pari mescola; due cambi insieme = `mixed`. Scoperte `setup` e `setup_effect`, eventi `coach.setup.*` e `coach.setup_effect.*` alla radio solo in un giro senza altro consiglio e una volta sola, strumento `coach_setup`, `muretto coach setup REGISTRAZIONE`. `telemetry:` la ripartizione del giro viene ora da CarStatus (il valore dell'auto) e non da CarSetups, che potrebbe non seguire un cambio fatto in pista.
- Da sapere: i test di P8 sono su giri sintetici. In nessuna registrazione la ripartizione cambia; il differenziale viene ancora da CarSetups (un thread sul forum EA parla di un errore per cui i cambi in gara partono dal valore del garage): se non si muove, l'effetto del differenziale non si vede.

**Da fare** (in ordine):

0. Provare il fantasma dal vivo (`muretto run` con `save_recording = true`, prova a tempo): proposta alla radio, `reference accept`, confronto col riferimento scelto.

1. **Parte 2 (ramo `area/09-coach-2`): codice finito, PR da aprire a CI verde.** Resta da provare con dati veri: P1 (una registrazione online con un'auto Restricted), la qualifica a tentativo unico (id 9 del pacchetto Session, mai visto in una registrazione), un cambio vero di ripartizione e differenziale (fase E), e il tutto dal vivo.
2. Provare il coach dal vivo con `muretto run`, `save_recording = true`, voce e modello veri.
3. Verificare la fase C (almeno 10 giri con la stessa mescola, gentili e aggressivi) con `muretto coach tyres`, e la fase D (annotando dove si preme il tasto della modalità sorpasso) con `muretto coach energy`; ritarare `TyreLimits` e le soglie di `energy.py` se serve.

**Dubbi aperti**:

- (2/12, deciso da me, da confermare) Soglie usate: traffico/scia = auto davanti entro 1,0 s; età gomme simile = entro 3 giri; auto simili = velocità massima entro 3 km/h e tempo entro l'1%; una curva è disturbata con almeno 20 m. Da tarare su una registrazione con traffico vero.
- (2/12) Riferimento composto per curva: i pezzi di auto diverse hanno velocità d'ingresso diverse ai bordi del tratto, come per l'ideale: il tempo perso nel tratto contiene anche quella differenza. Non corretto.
- (2/12) Il consiglio nomina solo l'auto della curva dell'errore; un errore trascinato per più curve prende il riferimento della curva dove comincia.
- (2/12) Interpretazione di "qualifica a tentativo unico: solo riepilogo dopo il giro": nessuna parola alla radio, riassunto aggiornato quando finiscono le altre auto e disponibile alle domande. Se invece vuoi una frase a voce una volta sola a fine sessione, serve un evento nuovo.
- (2/12) Il DRS conta come disturbo solo se i due giri lo hanno aperto per tempi diversi (almeno 20 m di differenza nel tratto): una scelta mia rispetto a "niente DRS", spiegata nel registro.
- (2/12) Mescola in gara: ora il confronto con le altre auto vale solo a pari mescola, quindi dopo una sosta con mescola diversa dal gruppo di solito ripiega sull'ideale o sul migliore proprio.

- (Risolto il 2/12, vedi "Fatto (fantasma)") Fantasma della prova a tempo: la nota del 1/12 ("LapData arriva solo per l'auto del pilota, il fantasma non ha distanza sul giro") era sbagliata. LapData, CarTelemetry e Motion arrivano per l'auto del rivale; il costruttore dei giri scartava quell'auto perché il suo LapData dice `result_status` 0 (come uno slot vuoto) e `driver_status` 0 o 1.

- Col tool calling: oltre a "dove perdo tempo" e "dettaglio curva N", proporre a Filippo uno strumento "dove consumo le gomme" che legge le scoperte `tyres` (è una delle tre domande del criterio della fase F).

- Formato UDP 2026 (Season Pack): ha dimensioni diverse quasi ovunque e muretto legge solo il 2025. Secondo EA chi non ha mai giocato a F1 25 prima riceve il 2026 in automatico: se è il caso dell'amico, muretto da lui non legge nulla. Riguarda le aree 1 e 7.
- Quanto parla il coach in gara (fase F).

**Richieste ad altre aree**:

- Aree 1 e 7: decidere cosa fare col formato 2026 (leggerlo, oppure spiegare nella guida come impostare il 2025 nel gioco).

- **Strumento `coach_tyres` (4/12/2026, ramo `fix/domande-3-12`)**: legge l'analisi gomme del coach (`LapComparison.tyres`) e dice la gomma più lavorata, le curve che costano di più con la fase (frenata, centro curva, uscita) e i settori (le curve si assegnano al settore dal punto di corda, con i tempi di settore del giro). Senza tempi di settore dà solo le curve. `coach_lap_losses` dice nella descrizione di non usarlo per le gomme. `use_sample()` ora ha i tempi di settore.

## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**: in gara errori e tempo perso sono NORMAL (uno per giro); i riferimenti (`coach.reference_*`) restano LOW. Il nome "Utente"/"Player" del gioco non viene più detto come riferimento di una curva.
