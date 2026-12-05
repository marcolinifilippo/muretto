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

## Punto 4 — Minimappa dal vivo nel pannello

Scheda "In pista" del pannello, comoda sul telefono, SVG o canvas, niente librerie pesanti.

- Il disegno viene dalla traiettoria (x, z) del giro della mappa del punto 1; se non c'è, si costruisce durante il primo giro. Rotazione automatica per stare nello schermo, con un tasto per girarla.
- Il numero di ogni curva all'apice.
- Auto dal vivo dal pacchetto Motion (~10 aggiornamenti al secondo sul websocket della dashboard): il pilota in evidenza, auto davanti e dietro col nome, le altre come punti, il fantasma della prova a tempo con un colore suo.
- Curve colorate per il tempo perso nell'ultimo giro; un tocco su una curva mostra com'è (punto 3), quanto si è perso e il consiglio.
- Dettagli scelti (messaggi, frequenza, rotazione, giro senza mappa): nel Registro, sezione "Punto 4".

## Dati di prova

- `laps/shanghai/`: `2d6a183c151e7c50-car07-lap03.mulap` (fantasma), `5ffdb6559ea6765d-car00-lap01..09.mulap` (giri del pilota), `imported-09994261b70849a8-car00-lap01.mulap`.
- `laps/` e `recordings/` non sono in git: i test usano giri sintetici (`core/testing.py::sample_lap_trace`) e brevi giri veri messi in `tests/coach/data/`.

## Fatto quando (area)

I punti 1-4 chiusi, ognuno col suo "Fatto quando", test e `ruff` verdi, CI verde su macOS e Windows (`gh pr checks`), ogni domanda nuova in `muretto ask eval`, Registro aggiornato. Windows e il pannello sul telefono non provati dal vivo: lo si dice. Niente release da questa area.

## Decisioni aperte

1. **Mappa dal giro d'origine più i giri di ritmo simile** (deciso nel codice, da confermare): la mappa nasce dal giro d'origine, e una curva c'è se la trova almeno metà dei giri puliti della pista entro il 3% di tempo da quel giro. Così i molti giri lenti del pilota non coprono quelli di un riferimento veloce (era il difetto: 15 curve dal fantasma, 8 dai giri del pilota). Con un riferimento importato da F1Laps (senza x/z) le curve trovate sono la metà o meno (Losail e Abu Dhabi: 8 su 16): le altre sono prese in pieno o troppo dolci per il calo di 20 km/h.
2. **Soglie dei tipi di curva** (`coach/shape.py`, una tabella): tarate a occhio sui giri di Shanghai, Sakhir, Losail e Abu Dhabi; da rivedere con una prova dal vivo.
3. **Nomi delle curve**: solo Silverstone (da Wikipedia: Abbey, Copse, Becketts, Stowe...) e La Source / Eau Rouge a Spa. Le altre piste non hanno nome finché una fonte e i giri non concordano.

## Registro

**Fatto** (5 dicembre 2026): scheda e piano, punti 1, 2 e 3 scritti e provati con test e sui giri veri di `laps/`. Worktree `.claude/worktrees/area-13-mappa`, ramo `area/13-mappa` da `main` (PR 29 area 12 già unita). **Il punto 4 (minimappa) è fatto e provato nel browser con auto finte su Shanghai; non su una partita vera.** Filippo non ha avuto tempo per la prova a tempo, quindi i punti 1-4 vanno insieme.

- **Punto 1, mappa stabile** (`coach/trackmap.py`): `laps/<pista>/corners.json`, formato in `docs/formats/corners.md`. `stable_map(library, giro, giri)` la legge o la fa e la salva; la usano `SessionCoach` (coach, strumenti, radio, report), `engineer/losses.py` (briefing e resoconto) e i comandi `muretto coach review|tyres|energy|setup` (questi senza scrivere). Si ricalcola solo senza mappa, a formato o lunghezza cambiati, o se cambia il riferimento; lo dice nel log (`Corner map of ...: built from ... (reference changed), N corners`). Comando `muretto coach corners PISTA [--fresh]`. Con `laps/shanghai/` copiata e il fantasma come riferimento: 16 curve, e dal miglior giro del pilota escono meno curve (8) ma con gli stessi numeri ufficiali nelle stesse zone (2, 6, 8, 11-12, 14-15, 16), vedi sotto.
- **Punto 2, numeri ufficiali**: `coach/data/corners.json` con le 24 piste del gioco da TracingInsights (Apache-2.0, `<GP>/Race/corners.json`); aggiornati `THIRD_PARTY_NOTICES.md` e `docs/SOURCES.md`. I tracciati al contrario (id 39-41 del gioco, non in `TRACKS`) non hanno nome di pista: ordine 1, 2, 3. Le curve senza numero ufficiale prendono la lettera ("6b", poi "6c"): prima potevano avere lo stesso "6b" due volte. Lunghezze: quelle ufficiali; le lunghezze del gioco stanno entro lo 0,5% (Messico: il gioco dice 4525 m, noi 4304, e le curve cadono bene lo stesso con la scala).
- **Punto 3, curve a parole** (`coach/shape.py`): per ogni curva direzione (sterzo al punto più lento), marcia (la più bassa entro 10 m), tipo, cosa c'è prima e dopo, nome. Radio: `corner_shape` ("left_2") nei dati degli eventi del coach; `radio/module.py` lo trasforma, con `[terms.shape]` del catalogo, in "Alla 6, la sinistra in seconda, freni 12 metri prima". Strumento `corner_info` (e `coach_corner_detail`, `coach_lap_losses`, `coach_tyres`, `coach_energy`, `engineer_talk`) con gli stessi campi (`shape.fields`). Il prompt dice di non descrivere mai la forma di una curva senza strumento. Eval: quattro casi nuovi con lo scenario `shanghai` ("Qual è curva 6?" a Shanghai, 11, 14, 20).
- **Punto 4, minimappa** (`coach/minimap.py`, `dashboard/`): la scheda "In pista" del pannello mostra la pagina della dashboard (`/live`), che ora ha la sezione "Mappa" (SVG, nessuna libreria). Dati:
  - `GET /api/map` (sola lettura): `{"layout": {...}|null, "losses": {...}}`. `layout` ha `track`, `length_m`, `outline` (punti `[x, z]` ogni 10 m del giro da cui è nata la mappa del punto 1: il riferimento, il miglior giro o il primo) e `corners` (per ogni curva `label`, `apex_m`, `x`, `z` e tutti i campi di `shape.fields`: direzione, marcia, tipo, prima e dopo, nome). `losses` ha `lap` e, per etichetta di curva, `lost_s`, `cause` e `advice` (la causa a parole, nella lingua del pilota, dal catalogo). La pagina lo richiede a ogni giro e ogni 10 s finché non c'è un tracciato; il server rilegge `corners.json` solo se il file cambia.
  - Websocket `/ws`: `state.map_cars` a ogni stato, una voce per auto con posizione nota: `i` (indice), `x`, `z`, `role` (`me`, `ahead`, `behind`, `ghost`, `other`), `pos`, `name` (solo per me, davanti e dietro), `d` (distanza di giro). In prova a tempo l'altra auto è il fantasma.
  - **Core**: `CarState.world_x_m` e `world_z_m` dal pacchetto Motion (commit `core:`, `docs/CONTRACTS.md`); `telemetry/state.py` li riempie. `None` finché Motion non arriva.
  - Pagina: la rotazione automatica porta il lato lungo della pista sul lato lungo dello schermo (telefono in piedi = pista in piedi); "Ruota" aggiunge quarti di giro e lo ricorda in `localStorage`. Numero in ogni apice; colore per il tempo perso nell'ultimo giro (grigio senza dato, verde fino a 0,05 s, giallo 0,15, arancio 0,30, rosso oltre); un tocco su una curva mostra forma, prima/dopo, tempo perso e consiglio. Pilota bianco col bordo verde, davanti giallo, dietro blu, fantasma viola tratteggiato, gli altri punti grigi; le auto scivolano tra un aggiornamento e l'altro.
  - Senza mappa della pista la pagina disegna il giro in corso (un punto ogni 10 m) e si ferma quando la distanza di giro riparte da zero; al primo giro chiuso il coach salva la mappa e la pagina passa al disegno vero.
  - **Frequenza**: la mappa aggiorna alla frequenza degli stati (`[telemetry] publish_hz`, 5 per default), non a 10: il disegno non cambia con la frequenza ma le auto sono meno fluide. Per 10 al secondo basta `publish_hz = 10` (pesa su tutti i moduli che ascoltano lo stato, perciò non l'ho cambiato).
  - **Provato**: test (`tests/coach/test_minimap.py`, `tests/dashboard/test_server.py`, `tests/telemetry/test_state.py`) e, nel browser, la pagina con le laps vere di Shanghai e 12 auto finte: telefono (375x812) e schermo largo, tocco su una curva, colori del tempo perso (simulati nella pagina), disegno del primo giro. **Non provato**: una partita vera con Motion, il fantasma vero della prova a tempo (non so ancora se la Xbox lo manda nei pacchetti come auto a sé: il codice lo cerca come unica altra auto), telefono vero in rete locale, Windows.
- **Verifica dei numeri sui giri veri** (laps/ del 3-4/12): le tabelle sono sotto. A Shanghai la 6 ufficiale è il tornante a destra in prima (81 km/h) dopo un rettilineo di 465 m; la sinistra in seconda a ~92 km/h che il coach chiamava 6 è la **11-12**.
- **Verifica**: `uv run pytest` (tutti verdi, vedi il conteggio nella PR), `uv run ruff check .`, `uv run ruff format --check .`. **Non provato**: radio e voce vere, `muretto ask eval` (serve la chiave: i quattro casi nuovi non sono stati eseguiti), Windows (CI), una prova a tempo vera con la mappa nuova.

#### Tabelle numero / distanza / velocità minima / direzione

Dai giri di `laps/` col riferimento di ogni pista (`muretto coach corners PISTA --fresh`). "Distanza" è il punto più lento sul giro del gioco; le ufficiali sono più indietro di 20-70 m (il segnaposto sta all'ingresso).

#### shanghai: reference lap 3 car 7, 16 found of 16 official, length 5441
| Numero | Distanza (m) | Min (km/h) | Direzione | Marcia | Tipo |
|---|---|---|---|---|---|
| 2 | 808 | 96 | destra | 2 | slow |
| 3 | 908 | 92 | sinistra | 2 | hairpin |
| 4 | 1005 | 158 | sinistra | 4 | medium |
| 6 | 1602 | 81 | destra | 1 | hairpin |
| 6b | 1715 | 184 | destra | 4 | fast |
| 7b | 1820 | 232 | - | 6 | fast |
| 8 | 2385 | 175 | destra | 4 | fast |
| 9 | 2545 | 119 | sinistra | 2 | medium |
| 10 | 2660 | 172 | sinistra | 4 | fast |
| 11-12 | 3158 | 94 | sinistra | 2 | slow |
| 12b | 3255 | 122 | destra | 2 | medium |
| 13 | 3375 | 193 | destra | 5 | fast |
| 14-15 | 4808 | 69 | destra | 1 | hairpin |
| 15b | 4910 | 212 | destra | 5 | fast |
| 16 | 5170 | 202 | sinistra | 6 | fast |
| 16b | 5300 | 296 | - | 8 | almost_flat |

Numeri ufficiali senza una curva trovata (presi in pieno, sotto i 20 km/h di calo): 1, 5

#### sakhir: reference lap 1 car 13, 18 found of 15 official, length 5408
| Numero | Distanza (m) | Min (km/h) | Direzione | Marcia | Tipo |
|---|---|---|---|---|---|
| 1 | 730 | 71 | destra | 1 | hairpin |
| 2 | 840 | 166 | sinistra | 4 | medium |
| 3 | 950 | 215 | destra | 5 | fast |
| 4 | 1525 | 119 | destra | 3 | medium |
| 4b | 1630 | 165 | destra | 4 | medium |
| 5 | 1745 | 226 | sinistra | 6 | fast |
| 8 | 2265 | 48 | destra | 1 | hairpin |
| 8b | 2375 | 98 | - | 2 | slow |
| 9b | 2475 | 132 | - | 3 | medium |
| 10 | 2745 | 46 | sinistra | 1 | hairpin |
| 10b | 2885 | 119 | - | 2 | medium |
| 11 | 3470 | 98 | sinistra | 2 | slow |
| 11b | 3575 | 114 | sinistra | 2 | medium |
| 12b | 3680 | 132 | sinistra | 3 | medium |
| 13 | 4135 | 89 | destra | 2 | slow |
| 14-15 | 4930 | 132 | destra | 3 | medium |
| 15b | 5035 | 194 | destra | 5 | fast |
| 15c | 5135 | 240 | - | 6 | almost_flat |

Numeri ufficiali senza una curva trovata (presi in pieno, sotto i 20 km/h di calo): 6, 7

#### losail: reference lap 1 car 0, 8 found of 16 official, length 5410
| Numero | Distanza (m) | Min (km/h) | Direzione | Marcia | Tipo |
|---|---|---|---|---|---|
| 1 | 810 | 169 | destra | 4 | medium |
| 2 | 1135 | 174 | sinistra | 4 | fast |
| 4 | 1810 | 221 | destra | 6 | fast |
| 5 | 1910 | 219 | destra | 6 | fast |
| 6 | 2225 | 102 | sinistra | 3 | slow |
| 7-8 | 2690 | 160 | sinistra | 4 | medium |
| 10 | 3185 | 150 | sinistra | 4 | medium |
| 16 | 5010 | 170 | destra | 4 | fast |

Numeri ufficiali senza una curva trovata (presi in pieno, sotto i 20 km/h di calo): 3, 9, 11, 12, 13, 14, 15

#### abu-dhabi: reference lap 1 car 0, 8 found of 16 official, length 5270
| Numero | Distanza (m) | Min (km/h) | Direzione | Marcia | Tipo |
|---|---|---|---|---|---|
| 1 | 420 | 153 | sinistra | 4 | medium |
| 2 | 605 | 240 | sinistra | 6 | almost_flat |
| 5 | 1470 | 106 | sinistra | 3 | slow |
| 6-7 | 2680 | 79 | sinistra | 3 | slow |
| 9 | 3745 | 181 | sinistra | 5 | fast |
| 12-13 | 4390 | 113 | destra | 3 | chicane |
| 14 | 4510 | 139 | sinistra | 3 | chicane |
| 16 | 5135 | 140 | destra | 3 | medium |

Numeri ufficiali senza una curva trovata (presi in pieno, sotto i 20 km/h di calo): 3, 4, 8, 10, 11, 15


**Da fare**:

1. Filippo prova una prova a tempo a Shanghai (vedi sotto cosa guardare), con la minimappa aperta nel pannello.
2. Eseguire `muretto ask eval --all` con la chiave di prova: casi "Qual è curva 6?" e gli altri tre.
3. Se il fantasma non si vede, guardare come la Xbox lo manda (indice dell'auto e Motion) e correggere `coach/minimap.py::cars`.
4. Valutare `publish_hz = 10` per auto più fluide.

**Cosa provare a Shanghai**: lanciare `muretto run` e fare 2-3 giri in prova a tempo. Nel log, una sola riga `Corner map of shanghai: built from ...` e nessuna altra nei giri dopo. `uv run muretto coach corners shanghai` deve dare 15-16 curve con i numeri della tabella. A voce: "Qual è curva 6?" deve dire destra, prima marcia, tornante, dopo il rettilineo (non una forma inventata); "Qual è curva 11?" la sinistra in seconda. Il consiglio a fine giro deve dire "Alla 6, la destra in prima, ...". Nel pannello, scheda "In pista": la pista col numero di ogni curva, il pilota in bianco, il fantasma viola; dopo un giro le curve si colorano e un tocco sulla 6 dice "destra in prima, tornante".

**Dubbi aperti**: le decisioni aperte qui sopra.

**Richieste ad altre aree**: nessuna aperta. Agganci fatti fuori da `coach/`: `radio:` (`corner_shape` nelle frasi), `conversation:` (prompt, scenario e casi eval, limite dello schema degli strumenti 5500), `engineer:` (curve con la forma), `core:` e `telemetry:` (posizione delle auto da Motion), `dashboard:` (sezione Mappa, `/api/map`).

### Correzioni del 5 dicembre 2026 (ramo `fix/discord-bip-mappa`): tracciati già pronti

**Cosa cambia.** Il disegno non viene più dalla traiettoria del giro e non si ridisegna a ogni giro. Viene da un file per pista dentro il pacchetto (`coach/data/outlines/<pista>.json`, formato in `docs/formats/outlines.md`) fatto da `tools/build_outlines.py` partendo da bacinger/f1-circuits (MIT; `THIRD_PARTY_NOTICES.md`, `docs/SOURCES.md`). 24 piste del gioco + Silverstone, Austria e Zandvoort al contrario (stesso disegno percorso al contrario dalla stessa linea).
- **Posizione per distanza**: auto, fantasma e numeri delle curve stanno sul punto `lap_distance / lunghezza del giro` (`coach/outlines.py::Outline.at`, e `carPlace` in `dashboard/static/index.html`). Nessuna coordinata del gioco si allinea. Il pallino passa sul numero di una curva quando l'auto è alla distanza del suo apice, per costruzione.
- **Una volta per sessione**: la pagina chiede `/api/map` una volta; a fine giro chiede `/api/map?layout=0` (solo i tempi persi) e cambia solo il colore dei cerchi; se la mappa delle curve arriva dopo, aggiunge solo i numeri. Si ridisegna solo con ridimensionamento o "Ruota". Il disegno c'è dal primo secondo, senza aspettare il primo giro.
- **Pista senza file**: la linea del giro da cui nasce la mappa delle curve (`outlines.from_trace`), calcolata una volta. Se non c'è nemmeno quella, la pagina disegna il giro in corso come prima.
- **Specchio**: le x, z del gioco sono l'immagine allo specchio della pista vera (lo mostra il confronto con la fonte: sempre un riflesso). Il disegno vecchio era quindi specchiato; ora, anche nel ripiego, `y = -z` e la pista ha il verso giusto.
- **Come sono stati trovati inizio e verso del giro**: con un giro registrato (x, z, distanza) si confronta la curva della fonte con il giro in tutte le partenze, nei due versi e con/senza specchio; poi ogni punto del giro è cercato sulla linea (stiramento tra metri del gioco e della mappa, tenuto nel file). Tutte le piste con un giro registrato (20) danno specchio sì, verso uguale (solo Singapore al contrario): errore del pallino rispetto al giro vero **mediano 2,5-4 m, 95° percentile ≤ 11,5 m, massimo ≤ 20 m**. Controllo indipendente con i numeri ufficiali delle curve (nessun dato del gioco): partenza e verso trovati da soli concordano con quelli dei giri veri entro 1-66 m su tutte e 20 le piste che hanno entrambi, e la linea curva (≥ 20 gradi entro 70 m) dove sono le curve ufficiali (test `tests/coach/test_outlines.py`, soglia 80%).
- **Quattro piste senza giro con posizioni** (Monza, Texas, Austria, Baku; Silverstone è stata fatta da una registrazione): inizio e verso solo dai numeri ufficiali (Monza 10/11 curve, Texas 20/20, Austria 9/10, Baku 18/20) e scala uniforme: l'errore lungo il giro non è misurato, può essere di qualche decina di metri. Da guardare dal vivo con un giro.
- **Verifica con le curve della mappa del coach** (curve del coach sul disegno): Shanghai 14 su 16 curve su una curvatura di almeno 20 gradi entro 40 m dal punto, Sakhir 14 su 18, Losail 8 su 8, Abu Dhabi 8 su 8. Quelle che non sono su una curva sono le "quasi in pieno" del coach (6b, 7b, 16b a Shanghai; 4b, 5, 8b, 9b, 10b, 15c a Sakhir), dove la pista non gira ma si perde velocità. Scarto mediano tra apice del coach e picco di curvatura 14-27 m, coerente con le 20-70 m della tabella sopra (il coach mette l'apice al punto più lento, il segnaposto ufficiale all'ingresso).
- **Provato nel browser**: replay della registrazione di Shanghai di oggi su `muretto run` con la dashboard: disegno dal primo secondo, pallino sulla linea, numeri delle curve aggiunti dopo il primo giro senza ridisegnare.
- **Non provato**: una partita vera con Motion e il fantasma; telefono vero; Windows; i tracciati al contrario (nessun giro registrato: si assume la stessa linea del traguardo).
