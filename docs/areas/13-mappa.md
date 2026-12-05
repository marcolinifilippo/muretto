# Area 13 — Curve e minimappa

**Obiettivo**: far dire a muretto sempre la stessa cosa di una curva, con il numero ufficiale quando esiste, e poter dire com'è fatta ("la sinistra in seconda dopo il tornante"). Poi mostrare la pista dal vivo nel pannello, con le curve numerate, le auto e il tempo perso.

Decisione di Filippo del 5 dicembre 2026, dopo la prova a tempo di Shanghai del 4/12 (`logs/muretto.log` 19:30-20:15, `laps/shanghai/`). Ramo `area/13-mappa`, una PR. Si fanno nell'ordine, un commit per punto, in due tappe: **1, 2 e 3**, poi stop e prova a tempo a Shanghai; **4** dopo la prova. Niente release: la decide Filippo dopo la prova.

**Dipende da**: aree 0 (tipi, config), 1 (telemetria, `LapTrace`), 4 (strumenti e domande), 3 (radio e catalogo), 5 e 10 (pannello, scheda "In pista"), 6 (report), 9 (coach: curve, libreria dei giri), 12 (ingegnere: `losses.py`).

## Problemi visti a Shanghai (4/12)

- I numeri delle curve non sono quelli ufficiali: `coach/data/corners.json` ha solo Silverstone e Spa, altrove le curve sono numerate in ordine.
- I numeri cambiano secondo i giri in libreria: con il solo fantasma (`2d6a183c151e7c50-car07-lap03.mulap`) escono 15 curve, con i giri del pilota 8. Oggi `coach/analysis.py::track_map` ricalcola la mappa a ogni giro dai giri puliti che ha sotto mano.
- Alla domanda "Qual è curva 6?" il modello ha risposto quattro volte "una curva a destra con uscita a sinistra": inventato. `coach_corner_detail` non dà la forma. La 6 del coach è una sinistra in seconda a ~92 km/h prima della destra lunga che porta sul rettilineo lungo.
- Dalla Xbox la minimappa del gioco non ha i numeri: non si sa quale curva sia.

## Principi

- **Le regole calcolano, il modello parla**: direzione, marcia, tipo e "cosa c'è prima" si misurano dal giro; il modello riceve i campi e non descrive mai la forma di una curva che lo strumento non gli ha dato.
- **Dato mancante = `None`**: senza sterzo la direzione è `None`; senza posizione x/z nessun disegno inventato; una curva senza nome ufficiale ha il suo numero e basta.
- **Una sola mappa per pista**: coach, strumenti, radio, report, ingegnere e minimappa leggono la stessa. Mai numeri diversi tra un giro e l'altro.
- **Confini**: il codice nuovo sta in `src/muretto/coach/` (mappa, forme, nomi), e per il punto 4 in `src/muretto/panel/` e `src/muretto/dashboard/`. Gli agganci negli altri moduli (ingegnere, radio, conversazione, report) sono modifiche minime con commit col prefisso dell'area. Per `core` vale la regola solita (`core:` e `docs/CONTRACTS.md`).

## Punto 1 — Una mappa delle curve per pista, stabile

- **Dove sta**: `laps/<pista>/corners.json`, accanto ai giri. Contiene la versione del formato, il giro da cui viene (nome del file, tempo, tipo: `reference` o `best`), il nome e la lunghezza della pista, e per ogni curva: indice, numero ufficiale, punto più lento, inizio frenata, velocità minima e (punto 3) la forma. Il file è autosufficiente: se il giro d'origine viene cancellato dalla libreria la mappa resta.
- **Da cosa si calcola**: dal riferimento scelto per la pista (`references.json`); se non c'è, dal miglior giro pulito del pilota; se non c'è nemmeno quello, al primo giro pulito che finisce (la mappa nasce lì, e da quel momento non cambia).
- **Quando si ricalcola**: solo se non c'è, o se è cambiato il riferimento (si imposta o si cambia con `muretto coach reference set` o dal pannello, o la mappa viene da un giro `best` e ora c'è un riferimento). Un giro migliore del pilota **non** la cambia. Ogni ricalcolo si dice nel log, una riga: `Corner map of shanghai: rebuilt from reference lap 3 of car 7 (reference changed), 14 corners`.
- **Chi la usa**: `coach/analysis.py::track_map` (e quindi `SessionCoach`, i comandi `muretto coach ...`, gli strumenti del coach), `engineer/losses.py` (briefing e resoconto), la radio e il report tramite il riassunto del coach, la minimappa. Nessuno costruisce più una mappa per conto suo, salvo i test e il comando `muretto coach corners --fresh` che mostra cosa uscirebbe ricalcolando.
- **Fatto quando**: stessa pista, tre insiemi di giri diversi (solo il fantasma, solo i giri del pilota, tutti) = stesse curve e stessi numeri; cambiare il riferimento ricalcola e lo dice una volta; un file rovinato o di versione vecchia viene ricalcolato senza errore.

## Punto 2 — Numeri ufficiali su tutte le piste

- **Fonte**: TracingInsights 2025 (Apache-2.0), `<Gran Premio>/Race/corners.json`, come per Silverstone e Spa. Si tiene il numero (con la lettera, se c'è) e la distanza dalla linea, arrotondati; il tracciato di riferimento (anno del layout) si annota. Aggiornati `THIRD_PARTY_NOTICES.md` e `docs/SOURCES.md`.
- **Piste**: le 24 del gioco (`telemetry/gamedata.py::TRACKS`), con le chiavi col nome del gioco. I tracciati al contrario (Silverstone, Zandvoort, Red Bull Ring) non hanno numeri ufficiali: si tiene l'ordine 1, 2, 3, senza "b".
- **Verifica con i giri di `laps/`**: per Shanghai, Bahrain (Sakhir), Losail e Abu Dhabi, tabella numero / distanza / velocità minima / direzione nel Registro; ogni curva ufficiale deve cadere sulla curva giusta. Dove non cade (curva in pieno, due curve unite, layout diverso da quello del gioco) lo si scrive.
- **Fatto quando**: tabella nel Registro per le quattro piste; test che controllano i dati (24 piste, numeri crescenti, distanze entro la lunghezza) e la numerazione sui giri veri brevi tenuti in `tests/coach/data/`.

## Punto 3 — Curve dette a parole

Per ogni curva della mappa si salva, dal giro d'origine:

- **direzione** (`left` / `right`): dal segno dello sterzo all'apice;
- **marcia all'apice**;
- **tipo**: `hairpin` (tornante), `chicane` (due curve opposte vicine), `slow`, `medium`, `fast`, `almost_flat` (quasi in pieno), da velocità minima e calo di velocità, con soglie in un'unica tabella;
- **cosa c'è subito prima**: la curva precedente (con il suo tipo) se è vicina, altrimenti un rettilineo (lunghezza in metri, `long` oltre una soglia); "dopo il tornante", "in fondo al rettilineo lungo". Per la forma lunga anche cosa c'è dopo;
- **nome noto** (Copse, Eau Rouge, Parabolica...) da una tabella piccola `coach/data/corner_names.json` con la fonte di ogni voce; solo dove la fonte e i giri concordano.

Uso:

- **Radio**: la forma corta insieme al numero, dal catalogo (`catalog/{it,en}/coach.toml`): "alla 6, la sinistra in seconda".
- **Strumento `corner_info`**: "Dov'è la curva 6?" / "Qual è curva 6?" dà la forma lunga, con cosa c'è prima e dopo. `coach_corner_detail` e ogni strumento che nomina curve (dove perdo, gomme, energia, ingegnere) restituiscono gli **stessi campi** (un solo costruttore, `coach/shape.py`).
- **Istruzione al modello**: mai descrivere la forma di una curva se lo strumento non la dà (nel prompt e nella descrizione degli strumenti).
- **Eval**: domande nei casi di `muretto ask eval`, compresa "Qual è curva 6?" a Shanghai (risposta: sinistra, seconda, sul tornante o sul rettilineo prima della destra lunga; il caso controlla che i campi dello strumento siano nella risposta e che non ci siano forme inventate).
- **Fatto quando**: a Shanghai la curva 6 esce come sinistra in seconda a ~92 km/h; frasi corte e lunghe in italiano e inglese; i cinque strumenti che nominano curve hanno gli stessi campi; casi eval aggiunti (non eseguibili senza chiave: lo si dice).

## Punto 4 — Minimappa dal vivo nel pannello (dopo la prova)

Scheda "In pista" del pannello, comoda sul telefono, SVG o canvas, niente librerie pesanti.

- Il disegno viene dalla traiettoria (x, z) del giro della mappa del punto 1; se non c'è, si costruisce durante il primo giro. Rotazione automatica per stare nello schermo, con un tasto per girarla.
- Il numero di ogni curva all'apice.
- Auto dal vivo dal pacchetto Motion (~10 aggiornamenti al secondo sul websocket della dashboard): il pilota in evidenza, auto davanti e dietro col nome, le altre come punti, il fantasma della prova a tempo con un colore suo.
- Curve colorate per il tempo perso nell'ultimo giro; un tocco su una curva mostra com'è (punto 3), quanto si è perso e il consiglio.
- Dettagli (formato dei messaggi, rate limit, come si ferma il disegno senza dati) si fissano all'inizio del punto 4 e vanno nel Registro.

## Dati di prova

- `laps/shanghai/`: `2d6a183c151e7c50-car07-lap03.mulap` (fantasma), `5ffdb6559ea6765d-car00-lap01..09.mulap` (giri del pilota), `imported-09994261b70849a8-car00-lap01.mulap`.
- `laps/` e `recordings/` non sono in git: i test usano giri sintetici (`core/testing.py::sample_lap_trace`) e brevi giri veri messi in `tests/coach/data/`.

## Fatto quando (area)

I punti 1-4 chiusi, ognuno col suo "Fatto quando", test e `ruff` verdi, CI verde su macOS e Windows (`gh pr checks`), ogni domanda nuova in `muretto ask eval`, Registro aggiornato. Windows e il pannello sul telefono non provati dal vivo: lo si dice. Niente release da questa area.

## Decisioni aperte

1. **Mappa dal solo giro d'origine**: una mappa da un giro solo può perdere una curva presa quasi in pieno o trovarne una di troppo, mentre quella di oggi è votata da metà dei giri. Proposto: la mappa si calcola dal giro d'origine ma una curva compare anche se la trovano almeno metà degli altri giri puliti della pista al momento del calcolo; poi resta ferma.
2. **Soglie dei tipi di curva** (punto 3): da tarare sui giri di Shanghai, Bahrain, Losail e Abu Dhabi.

## Registro

**Fatto**: scheda scritta il 5 dicembre 2026, piano aggiornato. Worktree `.claude/worktrees/area-13-mappa`, ramo `area/13-mappa` da `main` (PR 29 area 12 già unita). Dati di TracingInsights scaricati per le 24 piste.

**Da fare**:

1. Punto 1: mappa stabile in `laps/<pista>/corners.json`.
2. Punto 2: 24 piste in `corners.json` del coach, avvisi di licenza, tabella di verifica.
3. Punto 3: forma delle curve, nomi, `corner_info`, istruzione al modello, eval.
4. Stop: Filippo prova una prova a tempo a Shanghai. Poi il punto 4.

**Dubbi aperti**: le decisioni aperte qui sopra.

**Richieste ad altre aree**: nessuna.
