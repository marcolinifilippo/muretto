# Area 2 — Strategia

**Obiettivo**: capire cosa sta succedendo in gara e produrre gli avvisi giusti al momento giusto, senza audio e senza modello linguistico.

**Dipende da**: aree 0 e 1. Può procedere in parallelo con l'area 3.

## Cosa costruire

Un motore di regole che ascolta `state.updated` e `game.event` e pubblica `EngineerEvent`. Ogni regola è una funzione pura e provabile, con priorità, tempo di attesa tra due avvisi uguali e chiave anti-ripetizione.

Famiglie di regole per la prima versione:

- **Inizio e fine**: riepilogo alla partenza (gomme, meteo previsto, piano soste), ultimi giri, bandiera a scacchi.
- **Distacchi**: auto davanti o dietro entro un secondo, tendenza su più giri (si avvicina, si allontana), sorpassi subiti e fatti.
- **Gomme**: soglie di usura, vita stimata della mescola, temperature fuori finestra, foratura.
- **Carburante**: giri di margine, consiglio di risparmiare quando il margine è negativo.
- **Meteo**: cambio previsto entro pochi minuti, inizio pioggia, momento di passare tra slick, intermedie e full wet.
- **Safety car, virtual safety car, bandiera rossa**: ingresso, occasione di sosta economica, rientro.
- **Soste**: confronto tra una e due soste con il degrado misurato in gara, apertura della finestra, rischio di undercut quando un rivale vicino si ferma, traffico previsto all'uscita dai box.
- **Penalità e bandiere**: penalità ricevute, avvisi per i limiti di pista, penalità da scontare.
- **Danni**: ala, fondo, motore, con indicazione se conviene fermarsi.
- **Passo**: a fine giro, confronto con il proprio riferimento e settore in cui si è perso di più. Leggero: è l'unico riscontro sulla guida della prima versione.

Inoltre:

- **Catalogo delle frasi in italiano** per ogni tipo di evento, con più varianti. Struttura pronta per l'inglese.
- **Limite di rumore**: tetto al numero di avvisi non critici per giro.
- **Qualifica e prove libere**: solo l'essenziale (tempi, traffico, meteo). La gara è il centro.

## Fuori dallo scopo

Decidere quando parlare e con che voce (area 3). Consigli sull'assetto. Coaching curva per curva. Funzioni della carriera.

## Da riusare

- Modello a soste di engenheiro (MIT): perdita di tempo per punto di usura, tempo ai box per pista.
- Dati per pista di TracingInsights (Apache-2.0), da citare.
- Idee per le frasi da engenheiro e dal gioco stesso. Le frasi vanno riscritte, non tradotte in blocco.

## Fatto quando

- Ogni regola ha test con stati costruiti a mano, compresi i casi con dati mancanti.
- Una gara simulata con seme fisso produce una cronologia di eventi sensata, salvata come riferimento per i test.
- Nessuna raffica di avvisi: il limite per giro è rispettato anche con safety car e pioggia insieme.
- Tutte le frasi italiane esistono e i segnaposto corrispondono ai dati degli eventi.

## Decisioni aperte

- Soglie di usura e margini: partire dai valori di engenheiro e tararli sulle gare vere.
- Quanto fidarsi della previsione meteo del gioco.

## Registro

Aggiornato il 15 novembre 2026, ramo `area/02-strategia` (non ancora pubblicato su GitHub).

**Piano a passi** (approvato da Filippo il 14 novembre 2026):

1. Impianto: motore, memoria, attese, anti-ripetizione, limite per giro, modulo, `[strategy]`, catalogo, banco di prova con la gara simulata. **Fatto.**
2. Inizio e fine: riepilogo alla partenza, ultimi giri, bandiera a scacchi. **Fatto.**
3. Distacchi: davanti e dietro entro 1 s, tendenza su 3 giri, sorpassi. **Fatto.**
4. Gomme: soglie di usura, vita stimata, temperature, foratura (se si riesce a riconoscerla). **Fatto**, senza foratura e senza gomme fredde (vedi Dubbi aperti).
5. Carburante: giri di margine, risparmio, via libera a spingere. **Fatto.**
6. Meteo: cambio previsto, inizio pioggia, passaggio tra slick, intermedie e full wet. **Fatto.**
7. Safety car, virtual safety car, bandiera rossa: ingresso, sosta economica, rientro. **Fatto.**
8. Penalità e danni. **Fatto.**
9. Soste: una o due soste a confronto, finestra, undercut, traffico all'uscita. **Fatto.**
10. Passo a fine giro e settore peggiore. **Fatto.**
11. Qualifica e prove libere: solo l'essenziale. **Fatto.**
12. Collaudo: cronologia di riferimento, registrazione di Silverstone, test con safety car e pioggia insieme, README e Registro. **Fatto.**

**Criteri "Fatto quando"**: tutti soddisfatti, su macOS e senza hardware vero.

- Ogni regola ha test con stati costruiti a mano, compresi i dati mancanti (`None` in ogni campo usato): `tests/strategy/test_*.py`, uno per famiglia.
- La gara simulata con seme fisso produce una cronologia sensata (24 eventi, letta per intero in italiano il 15 novembre), salvata in `tests/strategy/data/sim_timeline.json` e controllata da `test_timeline.py`. La sessione vera di Silverstone ha la sua cronologia attesa in `test_recording.py`.
- Nessuna raffica: `test_noise.py` prova un giro con safety car, pioggia, distacchi, carburante corto, gomme al limite, avvisi, penalità e danni tutti insieme (passano tutti i CRITICAL e solo 4 altri, nessuno LOW), una gara di 40 giri di caos casuale con seme fisso, e le due cronologie di riferimento.
- Tutte le frasi italiane esistono, con almeno due varianti, e i segnaposto corrispondono ai dati: `test_catalog.py` le rende tutte con l'esempio di ogni `EventSpec`; `muretto doctor` dice "Phrase catalog is consistent (en: 74, it: 74)".

**Fatto** (provato su macOS, Python 3.12.13; non su Windows, non con la Xbox):

- `core`: `[strategy]` aggiunta all'elenco delle sezioni in `CONTRACTS.md` (commit `core:` a parte).
- `strategy/config.py`: `StrategyConfig` con `max_events_per_lap` (predefinito 4) e `low_priority_reserve` (predefinito 2), documentate in `config.example.toml`.
- `strategy/events.py`: `EventSpec` dichiara un tipo di evento (priorità, `valid_for_s`, `cooldown_s`, `example`). `spec.make(state, data, key=..., priority=..., timestamp=...)` costruisce l'`EngineerEvent` e rifiuta dati con chiavi diverse dall'esempio o con valori `None`, così una frase non riceve mai un segnaposto mancante o la parola "None". `ONCE` è l'attesa infinita (una volta per sessione).
- `strategy/engine.py`: `StrategyEngine(rules, specs, config)`. `on_state(state)` e `on_game_event(event)` restituiscono gli eventi che passano i filtri. Una regola (`Rule`) è una funzione su `RuleContext` (stato attuale, stato precedente, `new_lap`, primo stato di ogni giro del pilota, `seen` con l'istante in cui ogni tipo di evento di gioco è arrivato la prima volta nella sessione, `player_laps` con il pilota di ogni stato degli ultimi 3 giri completati), con le sessioni in cui è attiva (predefinito: gara). I filtri sono uguali per tutti: stessa `dedupe_key` entro `cooldown_s` scartata; al massimo `max_events_per_lap` eventi non critici per giro, i più urgenti per primi; LOW solo se restano almeno `low_priority_reserve` posti; CRITICAL sempre. Un evento scartato non fa partire la sua attesa. Il tempo è quello degli stati e degli eventi, mai l'orologio, quindi a parità di ingresso l'uscita è sempre la stessa. Il motore si azzera da solo a un `session_uid` nuovo; dopo un flashback dimentica i giri annullati. Una regola che solleva un'eccezione viene registrata nel log una volta sola e non ferma le altre; gli eventi di gioco che arrivano prima di qualsiasi stato vengono ignorati.
- `strategy/rules/`: un modulo per famiglia, con `SPECS` e `RULES`, elencato in `FAMILIES`. `common.py` ha i calcoli condivisi: `is_racing`, `laps_to_go`, `race_minutes_left` (stima dai tempi sul giro, o dalla lunghezza della pista a 60 m/s se non c'è ancora un giro), `rain_expected_in` (primo campione di previsione con pioggia, escluso "adesso").
- `strategy/rules/race.py`, inizio e fine gara:
  - `race.start`, `race.start_dry`, `race.start_rain` (con `minutes`), `race.start_wet`: riepilogo prima del via con `position` (casella in griglia), `compound` (mescola visiva) e `total_laps`. Se la mescola non è ancora nota aspetta lo stato successivo. Parte al primo stato di gara se il pilota è al giro 1 e lo spegnimento dei semafori non è ancora arrivato; se muretto si accende a gara iniziata non dice nulla. La pioggia conta solo se prevista prima della fine stimata della gara. Una volta per sessione, valido 20 secondi.
  - `race.laps_to_go` (`laps`): a 5 giri dalla fine se la gara ne ha almeno 10, a 3 se ne ha almeno 6. `race.last_lap` (HIGH) all'inizio dell'ultimo giro. Niente se il pilota si è ritirato.
  - `race.won`, `race.finished_podium`, `race.finished_points`, `race.finished` (`position`, HIGH): quando lo stato del pilota passa a `finished`. Non uso l'evento della bandiera a scacchi, perché online non è verificato cosa voglia dire (forse arriva quando taglia il traguardo il primo).
- `strategy/rules/gaps.py`, distacchi e sorpassi. I distacchi si leggono sul traguardo (primo stato di ogni giro), mai sotto safety car o virtual safety car, mai se il pilota o l'altra auto sono in corsia box o fuori gara:
  - `gap.ahead_close`, `gap.behind_close` (`driver`, `gap_s`): un'auto entra sotto il secondo. Detto quando succede, non a ogni giro; di nuovo solo se cambia l'auto o se si era allontanata. Sotto il decimo le auto sono affiancate e non si dice nulla (ci pensa il sorpasso). Dal traguardo del primo giro in poi.
  - `gap.ahead_closing`, `gap.ahead_pulling_away`, `gap.behind_closing`, `gap.behind_dropping` (`driver`, `gap_s`, `rate_s` al giro): stessa auto per 3 giri, nessuna sosta in mezzo, almeno 0,6 s in tutto, nessun giro in senso opposto oltre 0,1 s, distacco attuale tra 1 e 8 s. Le due "buone notizie" (si allontana davanti, si stacca chi è dietro) hanno priorità LOW. Al massimo una volta ogni 5 minuti per auto.
  - `overtake.made` (LOW), `overtake.lost` (NORMAL) (`driver`, `position`): dall'evento di gioco, solo se il pilota è coinvolto, nessuna delle due auto è in corsia box ed entrambe sono nello stesso giro (niente doppiaggi). La posizione è la migliore o la peggiore delle due, così è giusta anche se lo stato è di un attimo prima dello scambio.
  - Nomi: `common.display_name` usa il nome del pilota, oppure la squadra se il nome è nascosto. Un nome uguale per due auto conta come nascosto (è quello che succede online con "Utente").
- `strategy/rules/tyres.py`, gomme (solo il pilota). Valori di partenza presi da engenheiro (solo le idee e i numeri, il codice è scritto da zero):
  - `tyre.wear` (`wheel`, `wear_pct`): sul traguardo, quando la gomma più consumata supera 40 (LOW), 60 (NORMAL) o 70 per cento (HIGH). Una volta per soglia e per tratto di gomme; entrando a gara iniziata, solo la soglia più alta. Con almeno 3 giri del tratto, la media dell'usura per giro (ultimi 6 giri) trasforma l'avviso in `tyre.wear_to_finish` (`finish_pct`: come arrivano alla fine, se entro il 75) oppure `tyre.wear_limit_in` (`limit_pct`, `laps`: tra quanti giri arrivano al 75, solo se almeno 2).
  - `tyre.at_limit` (`wear_pct`, CRITICAL): al 75 per cento con più di 3 giri alla fine, "box in questo giro". Una volta per tratto.
  - `tyre.overheating_front`, `tyre.overheating_rear` (`wheel`): nel giro appena finito la superficie di una gomma è stata sopra 125 °C per almeno l'8% degli stati. Non nel primo giro, non nei giri con sosta, non con meno di 20 stati. Al massimo una volta ogni 5 minuti per ruota. Due tipi perché il consiglio cambia: davanti meno sterzo, dietro gas più dolce.
  - Catalogo: `[terms.wheel]` per le quattro ruote.
- `strategy/rules/fuel.py`, carburante. Usa il margine del gioco (`fuel_remaining_laps`, il valore del display: giri di benzina oltre il traguardo, negativo se manca). Letto sul traguardo dal giro 2; il primo giro visto non conta (è la griglia, o un punto a metà giro se muretto si accende a gara iniziata). Tre stati con isteresi: corto sotto -0,2 giri e di nuovo a posto solo da 0; abbondante da 1,0 giri e di nuovo normale solo sotto 0,6.
  - `fuel.save` (`short_laps`, HIGH): finché si è corti, ripetuto ogni 5 minuti. A 3 giri dalla fine o meno diventa CRITICAL, con la sua chiave, così parte subito.
  - `fuel.on_target` (LOW), `fuel.plenty` (`margin_laps`, LOW): solo quando lo stato cambia.
- `strategy/rules/weather.py`, meteo:
  - `weather.rain_soon` (`minutes`): asciutto adesso, pioggia nella previsione entro 10 minuti (e prima della fine stimata della gara). Dal giro 2, perché prima ne parla il riepilogo di partenza. Una volta ogni 10 minuti.
  - `weather.dry_soon` (`minutes`): piove adesso, un campione asciutto entro 10 minuti e nessuna pioggia (né campioni sconosciuti) nei 15 minuti dopo.
  - `weather.rain_started`, `weather.rain_heavier`, `weather.rain_lighter` (LOW), `weather.rain_stopped`: cambi di `weather_now` tra asciutto, pioggia leggera e pioggia forte o temporale.
  - `tyre.crossover_wet`, `tyre.crossover_dry` (`compound`, `gain_s`, HIGH): idea di engenheiro. Sul traguardo, dal giro 3, si confronta l'ultimo giro delle auto con gomme dell'altro tipo (asciutto o bagnato) con quello delle auto con il tipo del pilota; se sono meno di 2, con il giro del pilota. Il cambio si chiama sopra 1 secondo al giro, con almeno 2 auto dell'altro tipo. Esclusi i giri di entrata e di uscita dai box (tratto di gomme cominciato nel giro in corso o in quello prima), le auto in corsia box, quelle senza tempo o doppiate. `compound` è la mescola più comune tra le auto più veloci.
- `strategy/rules/safety.py`, neutralizzazioni:
  - `sc.deployed`, `vsc.deployed` (CRITICAL): dall'evento del gioco con fase `deployed` e, se il pacchetto si perde, dal cambio di `safety_car` nello stato. Lo stesso tipo da tutte e due le strade: l'attesa fa passare solo il primo. Ignorati lo stato `none` con `resume_race` che il gioco manda alle partenze e il giro di formazione.
  - `sc.ending`, `vsc.ending` (HIGH): fase `returning`. `sc.green` (HIGH): lo stato torna `none` dopo una safety car o una VSC.
  - `sc.box`, `vsc.box` (HIGH): insieme all'ingresso, se fermarsi conviene. Servono almeno 3 giri alla fine, nessuna sosta nel giro in corso o in quello prima, il pilota fuori dalla corsia box, e una di queste due cose: la sosta obbligatoria ancora da fare (una sola mescola da asciutto usata finora), oppure gomme consumate almeno al 25% con la safety car o al 40% con la VSC.
  - `race.red_flag` (CRITICAL): dall'evento del gioco.
- `strategy/rules/penalties.py`, penalità e danni del pilota:
  - Penalità lette dai contatori dello stato, non dagli eventi (online arrivano a decine, quasi tutti avvisi e giri annullati). Un contatore che scende (penalità scontata) non è una notizia.
  - `penalty.time` (`seconds`, `total_s`, HIGH): `penalties_s` sale.
  - `penalty.warnings` (`count`): `warnings` sale, dal secondo avviso in poi (il primo il pilota lo vede a schermo). Una raffica diventa un solo messaggio (attesa 60 s).
  - `penalty.drive_through`, `penalty.stop_go` (HIGH): il contatore delle penalità da scontare sale. Finché resta sopra zero, `penalty.drive_through_due` / `penalty.stop_go_due` sul traguardo, al massimo ogni 150 s, non in corsia box. Le frasi non dicono entro quanti giri va scontata: non è verificato.
  - `damage.wing` (`wing`, `damage_pct`): ala anteriore (la peggiore delle due metà) o posteriore oltre il 25% (NORMAL) o il 50% (HIGH). Oltre il 50% con più di 3 giri alla fine diventa `damage.wing_box` ("box per l'ala nuova").
  - `damage.floor` (25/50), `damage.engine`, `damage.gearbox` (70/85, come engenheiro) (`damage_pct`).
  - Solo quando una soglia viene superata rispetto allo stato prima, e solo la più alta. Una soglia vale una volta fino alla sosta successiva. Un danno già presente quando muretto si accende non viene detto.
  - Catalogo: `[terms.wing]` (anteriore, posteriore).
- `strategy/pitloss.py`: tempo perso ai box per pista (verde, safety car, VSC), dalla tabella di engenheiro (`mapas/curvas.json`, MIT), che lo ricava dai dati di TracingInsights 2025 (Apache-2.0, licenza verificata il 15 novembre 2026). Moltiplicato per 0,85, come fa engenheiro: nel gioco i box sono un po' più rapidi. Pista sconosciuta: 21,5 s reali. Annotato in `THIRD_PARTY_NOTICES.md` con i testi delle licenze; `docs/SOURCES.md` aggiornato.
- `strategy/pitmodel.py`: confronto tra nessuna, una e due soste (idea e numeri di engenheiro, codice nostro). Un giro costa una differenza fissa per mescola (morbida -0,45 s, dura +0,40 s rispetto alla media) più 0,018 s per punto di usura; l'usura per giro è quella misurata per la mescola montata e, per le altre, in proporzione (morbida 1,45, media 1, dura 0,72); ogni sosta costa il tempo ai box della pista; nessuna gomma oltre il 75%; con l'asciutto servono due mescole diverse (tranne nelle gare di 10 giri o meno). Lasciati fuori: l'usura che cala con il serbatoio più leggero (il modello è un po' pessimista a fine gara), i treni di gomme rimasti (si assume un treno nuovo per mescola), traffico e safety car.
- `strategy/rules/pits.py`, sul traguardo, solo all'asciutto, con gomme da asciutto, in bandiera verde, dopo 3 giri del tratto (serve la misura dell'usura):
  - `pit.plan_none` (`finish_pct`), `pit.plan_one` (`lap`, `compound`), `pit.plan_two` (`lap`, `compound`, `second_lap`, `second_compound`): il piano migliore. Le versioni `_vs` aggiungono `alt_stops` e `gain_s` (quanto è meglio del miglior piano con un altro numero di soste), solo se la differenza è almeno 1 s. Detto la prima volta che si può calcolare e poi quando cambia il numero di soste o la prima sosta si sposta di 3 giri o più. `lap` è il giro alla fine del quale fermarsi.
  - `pit.window_open` (`lap`, `compound`): la sosta prevista è entro 3 giri. Una volta per tratto.
  - `pit.box_now_rejoin` (`compound`, `position`, HIGH): la sosta prevista è a fine di questo giro, con la posizione stimata all'uscita (dai distacchi dal primo); `pit.box_now` (`compound`) se i distacchi mancano. Ogni 4 minuti se il pilota non si ferma.
  - `pit.exit_traffic` (`driver`): all'uscita il pilota sarebbe a meno di 1,5 s dietro a un'auto.
  - `pit.undercut_risk` (`driver`, HIGH), `pit.rival_ahead_pitted` (`driver`): l'auto subito dietro o subito davanti, a meno di 5 s, entra in corsia box. Solo se il pilota ha almeno 5 giri sulle gomme, mancano almeno 4 giri, in bandiera verde.
  - Catalogo: `[terms.stops]` ("una sosta", "due soste", "non fermarsi").
- `strategy/rules/pace.py`, passo (LOW, l'unico riscontro sulla guida):
  - `pace.personal_best` (`lap_time`, come "1:31.8"): il giro appena finito è il migliore della gara. Non il primo giro pulito, che lo è per forza.
  - `pace.slower` (`loss_s`, `sector`): il giro perde più di 0,5 s rispetto al migliore dello stesso treno di gomme, oltre a quello che spiega l'usura in più (0,018 s per punto, come il modello delle soste). Il settore è quello in cui si è perso di più rispetto a quel giro. Al massimo ogni 3 minuti.
  - Esclusi: il giro 1, i giri di entrata e uscita dai box, i giri con safety car all'inizio o alla fine, i giri passati in corsia box, i giri senza tempo o senza i tre settori.
- `strategy/rules/session.py`, qualifica e prove libere (sessioni `qualifying` e `practice`):
  - `session.fastest` (`lap_time`), `session.personal_best` (`lap_time`, `position`, `gap_s`): il miglior giro del pilota migliora (lo decide il gioco, che conta solo i giri validi). Tempi ai millesimi.
  - `session.lap_invalidated` (HIGH): evento di penalità del pilota con `penalty` tra i giri annullati.
  - `session.traffic` (`driver`, `gap_s`): un'auto in pista (non ai box) entro 4 s, all'inizio del primo giro lanciato di un'uscita, sopra 200 km/h. In queste sessioni il giro di uscita e il primo giro lanciato sono entrambi il giro 1 (il primo con distanza negativa): l'inizio si riconosce dalla distanza che passa per zero, oppure dal traguardo dopo un giro cominciato ai box. Dopo un giro in pista non si può sapere se il successivo è lanciato o di rallentamento, quindi niente avviso.
  - `session.minutes_left` (`minutes`): mancano 3 minuti (come engenheiro).
  - `strategy/rules/weather.py`: `weather.rain_soon`, `weather.dry_soon` e i cambi di pioggia valgono ora in gara, qualifica e prove (non in prova a tempo). Fuori dalla gara l'orizzonte è il tempo che resta alla sessione.
- Gara simulata: la cronologia di riferimento ha 24 eventi (nessuna penalità né danno per il pilota; nessun riscontro sul passo, perché i giri puliti sono pochi tra safety car, soste e pioggia; nessun piano di soste, perché quando il tratto sulle dure ha tre giri piove già). Safety car al giro 3 con "box, box" (il pilota del simulatore si ferma davvero in quel giro), rientro annunciato al giro 5, bandiera verde al giro 6. Al giro 2 `weather.rain_soon` e `fuel.plenty` occupano i posti, e i sorpassi di quel giro restano fuori dal limite. Pioggia annunciata al giro 2, inizio pioggia al giro 5. Il cambio gomme non scatta: nel copione tutte le auto montano le intermedie negli stessi giri del pilota, quindi non c'è mai un giro pulito da confrontare prima della sua sosta. Nessun evento sulle gomme: nel simulatore l'usura arriva al 26% e la superficie non supera 97 °C. Con le auto molto vicine del simulatore escono avvisi di distacco quasi a ogni giro; dopo la safety car i sorpassi sono sette e ne passano tre, perché il limite per giro trattiene gli altri (sono LOW).
- Sessione vera di Silverstone (`tests/strategy/test_recording.py`): 15 eventi, uno trattenuto dal limite per giro. In qualifica: `session.fastest` con 1:29.905 (poi Norris ha fatto meglio). All'inizio del giro lanciato Hulkenberg era a 4,9 s, anche lui in un giro lanciato: nessun avviso di traffico, giusto. In gara: Al via `race.start_dry` con P2, morbide e 13 giri, 6,7 secondi prima dello spegnimento dei semafori (partenza senza giro di formazione). Poi: Piastri dietro a 0,3, carburante abbondante (+2,5 giri), Piastri che passa (P3), Piastri davanti a 0,6 e Hamilton dietro a 0,3, e il sorpasso vero su Piastri al giro 7 con le medie nuove (P11). I circa venti sorpassi durante le soste, del pilota e degli altri, sono scartati. Sulle gomme: all'inizio del giro 5 l'anteriore sinistra è al 44% e consuma 11-13 punti a giro, quindi "al 75 tra circa 2 giri" (Filippo si è fermato alla fine di quel giro); piano al giro 4, "una sosta al giro 7 per le medie, circa 15 secondi meglio di due soste", e al giro 5 "si apre la finestra, l'ideale è il giro 6"; al giro 5 anche "giro più lento di 1.0, soprattutto nel settore 1" (il giro 4 contro il 2, di cui solo 0,4 s spiegati dall'usura), che prende l'ultimo posto LOW del giro e lascia fuori il sorpasso dubbio su Piastri prima della sosta; al giro 8 "miglior giro personale, 1:31.8"; surriscaldamento dell'anteriore sinistra nei giri 3 e 7 (sopra 125 °C per il 9,5% e il 9,3% del giro; nel giro 4 l'11%, ma era nel tempo d'attesa).
- `strategy/module.py`: `StrategyModule` (via `create_module`) ascolta `state.updated`, `game.event` e `session.started`, e pubblica su `engineer.event`. Nel log scrive una riga `Engineer: tipo [PRIORITÀ] dati` per ogni evento e, alla chiusura, i contatori (`EngineStats`).
- `core`, approvato da Filippo: tabelle di termini nel catalogo (`[terms.<nome>]`, commit `core:` a parte, `CONTRACTS.md` sezione 6). Traducono i valori di `data` che sono parole del gioco: la tabella si sceglie dal nome della chiave (`compound`, ma anche `new_compound`). Un valore senza parola è un `CatalogError`, e `check_languages()` segnala le parole mancanti in una lingua. Le parole vanno senza articolo.
- Catalogo: `catalog/it/strategy.toml` e `catalog/en/strategy.toml`, con `[terms.compound]` per le cinque mescole visive. `tests/strategy/test_catalog.py` controlla che per ogni `EventSpec` esistano frasi in it e in en, che usino solo chiavi dell'esempio, che ogni variante si renda, che in italiano ci siano almeno due varianti, e che ogni valore possibile di una chiave con termini (oggi `compound`) abbia la sua parola in it e in en.
- Banco di prova: `tests/strategy/timeline.py` fa passare la gara simulata (12 giri, seme 1) per parser, stato e traduttore veri, senza rete, e la dà al motore. La cronologia di riferimento è `tests/strategy/data/sim_timeline.json`. `recording_inputs()` e `feed()` fanno lo stesso con una registrazione vera. Gli ingressi si calcolano una volta per sessione di test (circa 3 secondi), poi ogni motore li rilegge in pochi millisecondi.
- Prova insieme (15 novembre): `muretto run` più `muretto sim --laps 12 --speed 40`. 23 righe `Engineer:` nel log, dalla safety car al risultato, nessun errore, uscita pulita. A 40x mancano il riepilogo di partenza (lo spegnimento dei semafori arriva prima del primo stato pubblicato, quindi la partenza risulta già avvenuta) e la posizione giusta in un sorpasso (lo stato pubblicato è indietro di 8 secondi di gara): sono effetti della velocità, a 1x non succedono.
- Costo: in mediana 0,015 ms per stato, al massimo 3,8 ms (quando ricalcola il piano delle soste). Trascurabile anche sul PC dell'amico.
- Nomi: il gioco li scrive in maiuscolo ("PIASTRI"); `display_name` li porta a "Piastri", altrimenti una voce sintetica potrebbe leggerli come sigle.
- README: sezione "What the engineer tells you", stato del progetto aggiornato.

Per verificare:

```
uv run pytest                 # 680 test, circa 21 secondi
uv run ruff check . && uv run ruff format --check .
uv run python -m tests.strategy.timeline   # riscrive la cronologia di riferimento
uv run muretto run            # in un terminale...
uv run muretto sim --speed 10 # ...e questo nell'altro: righe "Engineer:" nel log
```

**Opzioni di strategia per l'area 4** (15 novembre 2026, ramo `area/02-strategia-opzioni`, richiesta dell'area 4):

- `muretto.strategy.options.strategy_options(state: RaceState) -> StrategyOptions | None`. È una funzione pura che riusa `rules.pits.all_plans`, cioè gli stessi piani di `plan_for` (che ora la usa anche lui). Dà `None` con pioggia, con gomme da bagnato, con usura sconosciuta, con meno di 2 giri alla fine o senza giro corrente.
- `StrategyOptions` (frozen): `fastest: PlanOption`; `by_stops: dict[int, PlanOption]` (chiavi 0, 1, 2, solo i numeri di soste che hanno un piano valido); `by_next_compound: dict[VisualCompound, PlanOption]` (il piano più rapido che monta quella mescola alla prossima sosta; manca se la mescola non ha piani validi).
- `PlanOption` (frozen): `stop_laps: tuple[int, ...]` (giro di gara alla fine del quale si fa ogni sosta); `compounds: tuple[VisualCompound, ...]` (la mescola montata a ogni sosta, nello stesso ordine); `delta_s: float` (secondi persi rispetto al piano più rapido, arrotondati a 0,1; vale 0.0 per il più rapido); `stops` (proprietà: il numero di soste).
- `delta_s` confronta i tempi del modello e non tempi reali: dice di quanto un piano è peggiore di un altro, non quanto dura un giro. Non viene esportata da `muretto.strategy.__init__`, che deve restare leggero: si importa da `muretto.strategy.options`.
- Verifica: `uv run pytest tests/strategy/test_options.py`.

**Correzioni dopo il collaudo di Spa (16/11/2026, ramo `fix/collaudo-spa`)**:

- Sorpassi ai box: `RuleContext.last_in_pits` (istante dell'ultimo stato con il pilota in corsia box) e `PIT_QUIET_S = 25` in `gaps.py`: nessun `overtake.made` né `overtake.lost` per 25 secondi dopo i box. A Spa la raffica di 17 "ti ha passato" in sosta era già filtrata, ma il primo (lo stato dei box arriva dopo) e quelli dopo l'uscita passavano. Resta possibile che il primo sorpasso in ingresso ai box esca ancora: lo stato è in ritardo di qualche secondo e non c'è modo di saperlo prima.
- `strategy/scadvice.py`: `neutralised_stop_advice(state)` dà `StopAdvice(status, verdict, rejoin_position)`. Il verdetto è `rules.safety.stop_verdict` (ora condiviso con `sc.box`): `due`, `worn` sì; `not_needed`, `too_late`, `just_stopped`, `in_pits`, `unknown` no. La posizione di rientro usa `pits.rejoin` con il tempo ai box della safety car. Sotto safety car il gruppo si compatta, quindi è una stima e viene detta tale.
- `strategy/options.py`: `missing_reason(state)` dice perché non c'è un piano (`no_lap`, `rain`, `tyres`, `wear`, `few_laps`, `race_over`). Lo usa l'area 4.
- Test: `test_gaps.py` (due casi), `test_scadvice.py`.

**Correzioni dopo il collaudo del pomeriggio (16/11/2026, ramo `fix/collaudo-2`)**:

- Qualifica: `session.traffic` ignora un'auto a meno di 30 m in pista (`TRAFFIC_MIN_M`): in coda all'uscita dei box dava "Utente a 0.0". Usa già la distanza in pista, non i distacchi (che in qualifica valgono 0).
- Piano soste (`rules/pits.py`):
  - un'ala davanti o dietro al 50% o più, con più di 3 giri alla fine (`wing_needs_stop`, stessa soglia di `damage.wing_box`), obbliga la sosta a fine giro: `all_plans` tiene solo i piani con la prima sosta al giro in corso. Niente più "nessuna sosta" dopo "rientra per l'ala";
  - pioggia prevista entro 15 minuti (o prima della fine): nessun piano sulle slick, evento `pit.plan_rain` (intermedie quando la pista si bagna). Pioggia in pista con le slick: `pit.plan_inters`;
  - piano provvisorio dal primo giro: `estimated_rate` (usura vista sul set diviso per i giri fatti, dopo almeno mezzo giro) e `is_estimate`. Eventi `pit.plan_estimate` e `pit.plan_estimate_none`, detti come stima; quando la velocità di usura è misurata il piano normale arriva come conferma. Sulla registrazione di Silverstone la stima al giro 1 dà la sosta al giro 8, il piano misurato al giro 4 la dà al 7.
- `strategy/options.py`: `StrategyOptions.estimate` e `wing_stop`; `missing_reason` ha anche `rain_soon`.
- `strategy/module.py` applica `core.names.apply_names` allo stato (nome del pilota e del compagno da configurazione).
- Contratti: nuovi eventi in `CONTRACTS.md` sezione 3 (commit `core:`). Riferimenti di prova rigenerati (`sim_timeline.json` e `test_recording.py`: il piano provvisorio e la pioggia previste cambiano la cronologia).

**Da fare**, in ordine:

1. Decidere con Filippo i dubbi qui sotto, almeno il limite per giro e dove documentare i tipi di evento.
2. Aprire la pull request verso `main` (la CI prova anche Windows).
3. Seguire una gara vera con `muretto run` e registrarla con `muretto record`, meglio se lunga, con safety car o pioggia: è il primo vero collaudo di quasi tutte le regole. Poi tarare le soglie (vedi sotto) e aggiungere la registrazione ai dati di prova se dice cose nuove.
4. Con l'area 3: sentire come la voce legge "P6", "0.8" e "1:31.8", e se la coda della radio scarta bene i messaggi scaduti (`valid_for_s`).
5. Quando l'area 1 le aggiunge: foratura (danno delle gomme) e treni di gomme rimasti nel piano delle soste.

**Dubbi aperti** (proposti a Filippo, in attesa di risposta):

- Limite per giro: 4 eventi non critici, LOW solo con almeno 2 posti liberi. È il valore predefinito, si cambia da configurazione. Proposto, non ancora confermato.
- Elenco dei tipi di evento: da documentare in `CONTRACTS.md` sezione 3 (commit `core:`) oppure basta questo Registro? Le `EventSpec` nel codice restano comunque la fonte di verità. Le aree 3, 5 e 6 ne avranno bisogno.
- Riepilogo di partenza senza giro di formazione: arriva pochi secondi prima del via. La radio dovrebbe scartarlo se non riesce a dirlo prima dello spegnimento dei semafori (vale 20 secondi). Si potrebbe anche spostarlo all'inizio del secondo giro, con un contenuto diverso.
- Nomi nascosti online ("Utente"): un nome uguale per due auto conta come nascosto e si usa la squadra. Se l'area 1 metterà `driver_name = None` in quel caso, funziona lo stesso.
- Foratura: `CarState` non ha il danno delle gomme. Il pacchetto CarDamage del gioco lo manda (`tyresDamage`, per ruota; engenheiro lo legge): vedi Richieste ad altre aree. Senza quello una foratura non si riconosce con sicurezza.
- Modello delle soste: tutti i numeri sono di partenza. Sulla gara vera il piano è coerente con quello che ha fatto Filippo (fermo un giro prima del suggerito), ma va tarato su gare più lunghe: differenza di passo tra mescole, rapporti di usura, fattore 0,85 sul tempo ai box. Le medie a Silverstone hanno consumato circa 10 punti nel primo giro intero, contro gli 8 che il modello ricava dalle morbide.
- Treni di gomme: il gioco manda quelli rimasti (pacchetto TyreSets), lo stato no. Con quei dati il piano saprebbe se c'è ancora un treno nuovo di una mescola, e con che usura. Vedi Richieste ad altre aree.
- Penalità e danni del pilota non sono mai comparsi in una registrazione: nella gara online seguita dal vivo dall'area 1 c'erano molti eventi di penalità, ma senza pacchetti salvati. Da verificare che `penalties_s`, `warnings` e i contatori da scontare si muovano come la specifica dice.
- Danni a motore e cambio: nel gioco crescono con l'usura (0-3% in sette giri a Silverstone) e in carriera si portano da una gara all'altra. Per questo si dice solo quando una soglia viene superata durante la sessione.
- Safety car e bandiera rossa non sono mai comparse in una gara vera registrata (vale anche per l'area 1): le fasi `returning`, `returned` e `resume_race` vengono dalla specifica e dal simulatore. Non so se nel gioco la bandiera rossa permetta di cambiare gomme: per prudenza le frasi non lo dicono.
- Sosta obbligatoria: la deduco dalle mescole usate (due mescole da asciutto diverse, nessun obbligo con le gomme da bagnato). Il gioco ha un'opzione per toglierla, che non arriva nella telemetria. Dal 11/12/2026 il modello non la applica nelle gare di 10 giri o meno (`pitmodel.SHORT_RACE_LAPS`): prima in una gara da 3-10 giri con una sola mescola "nessuna sosta" non era un piano legale e Muretto chiedeva una sosta da 21 s. **La soglia di 10 è una scelta, non un dato del gioco**: da verificare da che lunghezza F1 25 impone davvero le due mescole.
- Previsione meteo: quanto fidarsi resta aperto. Nel simulatore la previsione dà la pioggia a 15 minuti dal via e arriva al decimo. Nessuna gara vera con pioggia registrata: servirebbe per tarare `weather.rain_soon` e il confronto dei tempi.
- Gomme fredde: non c'è una regola. Engenheiro non ne ha, e le finestre di temperatura per mescola non sono documentate. Nella gara vera la carcassa delle medie era a 67 °C all'uscita dai box e a 84 °C dopo mezzo giro. Si può aggiungere quando avremo più gare registrate.
- Soglie delle gomme: sono quelle di engenheiro. A Silverstone le morbide di Filippo consumavano 11 punti a giro: gli avvisi a 40, 60 e 70 arrivano a un giro l'uno dall'altro. Da rivedere dopo qualche gara.
- Il sorpasso del giro 5 nella gara vera: il gioco lo segnala pochi secondi prima che Piastri ripassi in corsia box, e l'ingegnere dice "P2". Non so se in pista sia successo davvero o se sia un effetto dell'ingresso ai box. Filippo se lo ricorda?
- Qualifica: non distinguo Q1, Q2 e Q3 né la zona di eliminazione (engenheiro la segnala). Il formato 2025 dà un solo tipo `qualifying` nello stato; servirebbe il tipo di sessione del gioco.
- I tempi sul giro escono come "1:31.8" (in qualifica "1:29.905"). Da sentire con la sintesi vocale, come i distacchi.
- I distacchi nelle frasi escono come "0.8" (punto, non virgola). Da sentire con la sintesi vocale: in italiano potrebbe servire "otto decimi".
- La gara simulata è campionata a 2 stati al secondo, contro i 5 dal vivo, per tenere i test veloci. Le regole non devono dipendere dalla frequenza; se una ne avesse bisogno, va scritto qui.

**Richieste ad altre aree**:

- Area 3: il catalogo ora ha le tabelle di termini (`CONTRACTS.md` sezione 6). Nulla cambia per `system.toml`; se la radio ha bisogno di parole del gioco, può usare le stesse tabelle senza ridefinirle (un nome di tabella vale per tutti i file della lingua).

- Area 0: in `core/testing.py`, `fake_game_events()` usa chiavi di `data` diverse dai contratti (`overtaken_index` invece di `overtaken_car_index`, `other_index` invece di `other_car_index`, `penalty_s` invece di `time_s` e `penalty`, `status` della safety car come stringa senza `phase`). Le regole di strategia non lo usano per questo motivo; sarebbe da allineare.
- ~~Area 1 (eventuale): i treni di gomme del pilota dal pacchetto TyreSets (mescola, usura, disponibile), per il piano delle soste. È un tipo nuovo in `core`.~~ **Fatto il 15 novembre 2026** (manutenzione): `CarState.tyre_sets`, tuple di `TyreSet`, solo per il pilota. Arriva a rotazione, quindi può essere `None` per qualche secondo; nei dati ridotti di prova e nel simulatore è sempre `None`. `life_left_laps` sono i giri rimasti. Vedi `CONTRACTS.md` sezione 1.
- ~~Area 1: aggiungere a `CarState` il danno delle gomme per ruota (`tyre_damage_pct: Wheels`, dal campo `tyresDamage` di CarDamage), almeno per il pilota. Serve per riconoscere la foratura. È un campo nuovo in `core/types.py`, quindi un commit `core:`.~~ **Fatto il 15 novembre 2026** (manutenzione): `CarState.tyre_damage_pct`, per tutte le vetture che non nascondono i dati. **Ma** nella gara vera registrata `tyresDamage` è sempre uguale all'usura arrotondata: non permette ancora di riconoscere una foratura. Va verificato con una gara con una foratura vera prima di scrivere la regola.
- Area 1 (o 0): in `core/types.py` e in `CONTRACTS.md` scrivere cosa significa `fuel_remaining_laps`. Nei dati veri è il margine oltre il traguardo (+2,4 al giro 2 di 13 con 27 kg), non i giri di benzina nel serbatoio. Il simulatore lo manda già così. Nessun significato cambia: va solo scritto.
- Area 1: quando si capisce quale campo segnala i nomi nascosti, mettere `driver_name = None` in quel caso (come proposto nel Registro dell'area 1).
- Area 1 (eventuale): copioni del simulatore con virtual safety car, bandiera rossa e doppiati, e una pioggia in cui le auto si fermano per le intermedie in giri diversi (così si vede il cambio gomme suggerito dal confronto dei tempi). Per ora le relative regole si provano con stati costruiti a mano.

**Note per chi riparte**:

- Una regola nuova va anche nella tabella di `docs/CONTRACTS.md` sezione 3 (tipo, priorità, chiavi di `data`): `tests/strategy/test_contracts.py` confronta la tabella con le `EventSpec` e fallisce se non coincidono.

- Una regola nuova: dichiara le `EventSpec` e le `Rule` in un modulo di `strategy/rules/`, aggiungilo a `FAMILIES`, scrivi le frasi in `catalog/it/strategy.toml` e `catalog/en/strategy.toml` con gli stessi segnaposto dell'`example`.
- Gli eventi causati da un evento di gioco vanno costruiti con `timestamp=event.timestamp`: l'attesa e il limite per giro usano quel tempo.
- I test dei distacchi (`test_gaps.py`) usano `lap_start(giro, davanti_s, dietro_s, cars=...)`; `run()` fa vedere al motore un giro prima del primo stato dato, altrimenti il primo stato non è un inizio giro e i test "non dice nulla" passerebbero senza provare niente.
- I test usano `tests/strategy/helpers.race_state(t, lap, ...)`, che parte da `sample_race_state()` di `core`. In `test_race.py` c'è `ctx(...)`, che costruisce un `RuleContext` a mano per provare una regola da sola.
- Una regola che ha bisogno di tutto il giro e non solo del traguardo (temperature, ritmo) usa `ctx.player_laps[giro]` quando `ctx.new_lap` è vero.
- Una chiave nuova con valori del gioco (ruota, meteo, penalità): aggiungi `[terms.<chiave>]` in it e en e la riga corrispondente in `TERMS` di `tests/strategy/test_catalog.py`, che controlla che ci siano tutti i valori.
- Le frasi dicono le posizioni come "P6". Da verificare con la sintesi vocale dell'area 3 come le legge; in alternativa "posizione 6".
- Al posto del nome può arrivare il nome della squadra ("Ferrari"): nelle frasi niente pronomi riferiti all'altro pilota ("lo prendi", "gli prendi").
- Frasi senza genere grammaticale per il pilota ("Concentrazione", non "Concentrato"): i piloti sono due e non è detto che siano entrambi uomini.

## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**:
- Perdita ai box con safety car e VSC: non più i valori della F1 vera ma una quota della perdita a bandiera verde, 0,85 (SC) e 0,75 (VSC). È una **stima** dalle nostre registrazioni (SC: 21 soste a Miami, mediana 0,88; VSC: una sola sosta, 0,73). Il verde (85% del reale) torna entro pochi secondi su 6 piste.
- Niente annuncio del piano sopra il "box in questo giro" (tranne per l'ala da cambiare).

**Da fare**: rivedere le due quote quando ci saranno più soste con SC/VSC, e su piste diverse.

**Dubbi aperti**: con SC al secondo giro le regole non propongono la sosta perché considerano il primo treno "appena montato": lasciato così (scelta prudente), corretta solo la spiegazione data al modello.
