# Area 12 — Ingegnere di gara

**Obiettivo**: quattro funzioni prese dal confronto con altri ingegneri virtuali (AiMotor, PITWALL ONE, T1): inoltrare la telemetria ad altri programmi, un briefing prima della sessione e un resoconto a voce alla fine, un ingegnere di qualifica (taglio, aria pulita, batteria, tempo che resta) e un radar di undercut e overcut.

Decisione di Filippo del 4 dicembre 2026. Ramo `area/12-ingegnere`. Si fanno una alla volta, un commit ciascuna, in due tappe: **1 e 2**, poi stop e prova dal vivo; **3 e 4** dopo la prova. Niente release: la decide Filippo dopo la prova.

**Dipende da**: aree 0 (config, bus, tipi), 1 (telemetria, `RaceState`), 2 (strategia, piano soste), 3 (radio), 4 (strumenti e domande), 6 (report), 9 (coach, libreria dei giri), 10 (pannello), 11 (aiuti e loro tabella).

## Principi

- **Le regole calcolano, il modello parla**: soglie di eliminazione, distacchi in pista, guadagno dell'undercut, curve dove si perde: tutto calcolato dal codice. Il testo viene dal catalogo (`catalog/<lingua>/ingegnere.toml`); il modello riceve al massimo le conclusioni come strumenti, e scrive solo la risposta a una domanda.
- **Dato mancante = `None`**: senza dati l'ingegnere tace o dice che non sa. Nessun numero inventato.
- **Ogni messaggio nuovo passa dalla tabella degli aiuti** (area 11, `aids/policy.py` e `[aids]`): una riga per funzione, con le tre colonne prova a tempo / qualifica / gara, e una priorità. I bip di frenata e gli eventi `CRITICAL` hanno sempre la precedenza.
- **Confini**: il codice nuovo sta in `src/muretto/engineer/` (briefing, resoconto, qualifica, radar). Gli agganci nelle altre aree (telemetria, radio, aiuti, pannello, strategia, report) sono modifiche minime, in commit separati col prefisso dell'area (`telemetry:`, `aids:`, `panel:`, `strategy:`, `report:`) e elencate nel Registro. Per `core` vale la regola solita (`core:` e `docs/CONTRACTS.md`).

## Coordinamento con l'area 11

L'area 11 (ramo `area/11-aiuti`: bip di frenata, cartelli, ERS) lavora in parallelo sulla radio e su `[aids]`. La fase A è già in `main`.

- Nuove righe nella tabella degli aiuti (`KINDS` in `aids/config.py`, `kind_of` in `aids/policy.py`, riga del pannello): `briefing`, `debrief`, `quali`, `undercut`. Ognuna con la sua tabella `[aids.<tipo>]` e il suo valore predefinito per colonna (sotto).
- Se l'area 11 si unisce a `main` prima di me, mi riallineo (`git merge origin/main`) prima di toccare di nuovo quei file. I conflitti probabili sono `aids/config.py`, `aids/policy.py`, la vista degli aiuti del pannello e `config.example.toml`.
- Priorità: nessun messaggio di quest'area è `CRITICAL`. Briefing e resoconto sono bassa priorità (aspettano che la radio sia libera e non interrompono nulla); gli avvisi di qualifica e di undercut sono `HIGH` solo quando cambiano una decisione imminente (dentro/fuori, via adesso, ferma ora).

| Aiuto | Prova a tempo | Qualifica | Gara | Note |
|---|---|---|---|---|
| `briefing` | spento | acceso | acceso | una volta a inizio sessione, anche a richiesta |
| `debrief` (resoconto) | spento | acceso | acceso | una volta a fine sessione, anche a richiesta |
| `quali` | spento | acceso | spento | taglio, aria pulita, batteria, tempo che resta |
| `undercut` | spento | spento | acceso | soste delle auto vicine |

## Funzione 1 — Inoltro della telemetria

`[telemetry] forward = ["127.0.0.1:20778", ...]`: muretto ripete ogni pacchetto UDP così com'è, appena ricevuto, verso quegli indirizzi.

- **Dove**: in `telemetry/receiver.py`, nel punto dove arriva il datagramma, **prima** di interpretarlo. Un solo socket UDP di invio, non bloccante (`sendto` sul trasporto asyncio, che non aspetta nessuno). Un pacchetto è inoltrato senza modifiche, byte per byte.
- **Non rallenta, non si ferma**: un errore di invio (destinazione assente, ICMP "unreachable", indirizzo non risolto) si conta e si registra una volta sola, mai un'eccezione verso la ricezione; l'invio non fa niente di lento (niente DNS nel percorso dei pacchetti: gli indirizzi si risolvono all'avvio).
- **Controlli all'avvio** (errore di config chiaro, `muretto run` non parte): formato `host:porta` non valido, porta fuori da 1-65535, destinazione uguale all'ascolto di muretto (anello infinito: lo stesso host e la stessa porta di `[telemetry]`). Un duplicato si ignora.
- **Statistiche**: `ReceiverStats` conta pacchetti inoltrati ed errori per destinazione; il pannello e `muretto status` possono mostrarli.
- **Pannello**: campo "Inoltra la telemetria a" nella scheda Impostazioni, una destinazione per riga. Lo schema dei moduli nasce da `config.example.toml`: se non gestisce già un elenco di testi, si aggiunge il tipo.
- **Guida Windows** (`docs/guida-windows.md`): come impostare AiMotor sulla porta 20778 e il gioco sempre sulla 20777 verso muretto, con `forward = ["127.0.0.1:20778"]`. Prima litigavano per la 20777. Aggiornare anche la riga dei problemi comuni sulla porta occupata.
- **Fatto quando**: test con un ricevitore UDP vero su porte locali: ogni pacchetto arriva identico a tutte le destinazioni; con una destinazione chiusa la ricezione continua e conta gli errori; velocità di ricezione non peggiorata in modo misurabile (test con migliaia di pacchetti); config sbagliata = errore chiaro; campo nel pannello; guida aggiornata.

## Funzione 2 — Briefing e resoconto a voce

### Briefing (inizio qualifica e gara)

Una volta all'inizio della sessione, al massimo ~20 s di parlato. Contenuto, nell'ordine, saltando quello che non c'è:

1. Le 2-3 curve dove ho perso di più nelle sessioni precedenti **su questa pista**, dalla libreria dei giri del coach (`laps/<pista>/`).
2. Posizione di partenza (in gara) o tipo di sessione (in qualifica).
3. Piano gomme e finestra di sosta del gioco, dal piano soste dell'area 2 (`PlanKeeper`: lo stesso piano che dice la radio).
4. Meteo: ora e previsione.

Se non c'è storico su questa pista, la parte 1 non si dice; se non c'è un piano, non si inventa. Il testo è un catalogo con frasi corte e `valid_for_s` breve: se la sessione parte prima che la radio sia libera, il briefing salta le parti vecchie.

**Quando parte**: sull'inizio della sessione (`session.started`), una volta per sessione, dopo che lo stato ha pista e tipo di sessione. A richiesta: domanda a voce "briefing" (strumento `engineer_talk`, `which = briefing`). Il testo intero esce dalla radio da solo, per regole, senza passare dalle due frasi di una risposta del modello; il modello dice solo due parole. La richiesta parla sempre, anche se l'aiuto è spento.

**Curve dove ho perso**: `engineer/losses.py`, `worst_corners(laps, n)`. Per ogni curva (mappa del coach) il tempo del tratto di ogni giro pulito del pilota contro il suo migliore lì: la perdita media è il costo della curva. Serve solo giri propri della pista, quindi dice la stessa cosa prima (giri salvati in `laps/`) e dopo (giri della sessione). Non cambia il coach. Meno di due giri puliti = nessuna curva, nessun numero.

### Resoconto (fine sessione)

Circa 30 s di parlato, una volta. Contenuto: posizione finale, giro migliore e distacco dal migliore della sessione, le curve dove ho perso di più **in questa sessione**, come sono andate le gomme (mescole, giri, usura finale) e la strategia (soste fatte, con il piano). Lo **stesso testo** va nel report (`report/`): un aggancio che lo scrive nella pagina e nel JSON della sessione.

**Quando parte**: alla bandiera a scacchi, a sessione conclusa (`session.ended` con risultato), quando il pilota ha ancora il controllo. A richiesta: "com'è andata?" (stesso strumento, `which = debrief`, anche durante la sessione: parla di quello che c'è finora).

I numeri vengono tutti dal codice (stato, `LapTrace`, report); il catalogo ha le frasi.

### Tabella degli aiuti

Righe `briefing` e `debrief`: vedi tabella sopra; tipi di evento `briefing.*` e `debrief.*`.

### Fatto quando

- Briefing in una qualifica e in una gara su una pista con storico (registrazioni di Losail e Abu Dhabi del 3/12): ≤ 20 s, nell'ordine giusto, con le curve vere dei giri salvati.
- Su una pista senza storico: niente curve né numeri inventati.
- Resoconto a fine di una gara e di una qualifica registrate: ≤ 30 s, con gli stessi numeri del report; il testo compare nel report.
- "briefing" e "com'è andata?" funzionano a voce e come strumento; aggiunti ai casi di `muretto ask eval`.
- Un aiuto spento non parla da solo ma risponde alla domanda. In prova a tempo il resoconto non parla (l'aiuto è spento) ma il testo va comunque nel report.

## Funzione 3 — Ingegnere di qualifica

Per qualifica e prove libere (`qualifying` e `practice`, colonna della qualifica). Nella qualifica a **tentativo unico** niente consigli durante il giro, come già oggi (si dice prima, a giro finito).

### Soglia di eliminazione (Q1 e Q2)

- Il tipo di sessione del gioco dice Q1, Q2 o Q3 (da verificare in `SessionInfo`; se manca, vedi Richieste ad altre aree). Numero di auto in pista: dalla classifica.
- Il taglio è il tempo dell'ultima auto che passa: P16 in Q1 con 20 auto, P10 in Q2 (con meno auto si scala: regola 2025 del gioco, da verificare sulle registrazioni). Il tempo del taglio è il giro migliore di quella posizione nella classifica attuale.
- Dice: "sei P14, il taglio è 1:23.4, ti mancano 2 decimi", una volta quando conta (a fine del giro, o quando il tempo del taglio cambia in modo che incide).
- **Quando cambia per i giri degli altri**: avvisa solo se cambia la mia situazione, cioè sono passato da dentro a fuori o da fuori a dentro. Con isteresi (soglia in `[aids.quali]`, in centesimi) per non ripetere sul filo del taglio.
- Q3: nessun taglio; si dice solo la posizione per la pole.

### Aria pulita nel giro di lancio

- La posizione **in pista** (distanza di giro `lap_distance_m` di ogni auto), non quella in classifica: davanti e dietro, in secondi, con la velocità attuale, prima della linea.
- Consiglio: "rallenta, Norris è a 1,5 s davanti" se c'è un'auto lanciata troppo vicina davanti (entro una soglia); "via adesso, hai 5 s liberi" quando davanti e dietro sono liberi per almeno la soglia. Soglie in `[aids.quali]`.
- Solo nel giro di uscita e di lancio (auto con `driver_status` di uscita o lancio e non in corsia box), non nel giro buono.
- Senza distanze degli altri (online con telemetria privata) l'ingegnere tace.

### Batteria e tempo che resta

- Alla linea del giro lanciato, se la batteria non è piena, lo dice ("batteria al 60%, aspetta mezzo giro"); con batteria piena dice di partire. Solo dove il gioco simula l'energia (come per l'ERS dell'area 11).
- "Hai tempo per un altro giro?": dal tempo che resta nella sessione (`session_time_left_s`) contro la durata di un giro lanciato dell'ultimo giro valido del pilota (più il giro di uscita e di rientro dai box). Risponde sì, no o "solo se parti ora". Anche come domanda a voce (strumento `quali_status`).

### Tabella degli aiuti

Riga `quali`: acceso in qualifica, spento altrove. Tipi `quali.*`.

### Fatto quando

- Sulle qualifiche di Losail e Abu Dhabi del 3/12 il taglio coincide con la classifica vera delle registrazioni; l'avviso di dentro/fuori parte quando cambia e non si ripete sul filo del taglio (test sintetici con cambi di classifica).
- Il consiglio di aria pulita parte dalla posizione in pista (test con auto vicine in pista e lontane in classifica, e il contrario).
- "Hai tempo per un altro giro?" risponde con i numeri; nel tentativo unico niente durante il giro.
- Domande nuove in `muretto ask eval`.

## Funzione 4 — Radar undercut e overcut (area 2)

Tocca `strategy/`: l'aggancio è un modulo nuovo in `strategy/rules/` (commit `strategy:`) più il codice di calcolo in `engineer/`.

### Cosa segue

Le soste delle auto **vicine**: entro ~25 s di gara davanti o dietro (soglia in `[aids.undercut]`). Per ognuna: giro di sosta, mescola nuova, giro di rientro, posizione rientrata.

### Cosa stima, quando una si ferma

- Se l'undercut le riesce: il tempo che l'auto avrà dopo il suo giro di uscita dai box (gomme nuove) contro il mio se mi fermo al giro dopo, a partire dal distacco attuale e dal tempo perso ai box di questa pista (`strategy/pitloss.py`).
- Se conviene rispondere: "Norris si è fermato: se ti fermi al prossimo giro rientri davanti di ~1 s", oppure "copri l'undercut", oppure "non rispondere, il suo passo non regge".
- **Il guadagno con gomme nuove non è un valore fisso**: si misura dai giri delle auto **dopo la sosta, in questa sessione** (il passo dei primi giri con gomme nuove contro il passo di prima, a parità di mescola quando si può). Il valore fisso resta come ripiego quando non ci sono ancora misure (dichiarato nel messaggio: "stima").
- **Verifica da fare prima di fidarsi**: su un forum EA si dice che l'usura delle gomme dell'IA non è simulata davvero. Si controlla sulle registrazioni (`recordings/20261203-212201.murec.gz`, carriera a 2 del 3/12: qualifiche e gare di Losail e Abu Dhabi con soste dell'IA; `recordings/20261202-124004.murec.gz`, Bahrain): le auto dell'IA con gomme vecchie rallentano? e dopo la sosta ritrovano il passo? Il risultato si scrive nel Registro, con i numeri. Se l'IA non degrada, la stima dell'undercut contro l'IA usa il guadagno misurato dopo la sosta e non un modello di usura, e lo si dice.

### Come si rapporta al piano

- **Non cambia il piano da solo**: rispetta l'isteresi del piano soste (`PlanKeeper`: `PLAN_SHIFT_LAPS`, `SWITCH_S`, `SETTLE_LAPS`) e lo dice come informazione ("se ti fermi ora…"). Se conviene rispondere l'evento è un suggerimento, non una nuova finestra.
- **Domanda da far funzionare**: "Se mi fermo ora rientro davanti a X?" (strumento `pit_rejoin`, da `RaceState` e dal tempo ai box: posizione in cui rientro e distacco con quelli che escono con gomme diverse). Nuovo caso di `muretto ask eval`.

### Tabella degli aiuti

Riga `undercut`: acceso in gara, spento altrove. Tipi `undercut.*` (`undercut.threat`, `undercut.chance`, `undercut.covered`).

### Fatto quando

- Sulle gare di Losail e Abu Dhabi del 3/12 (soste dell'IA): quando un'auto vicina si ferma l'evento parte una volta, con il guadagno misurato; nessuna sosta lontana > 25 s.
- Il guadagno misurato sulle registrazioni è dello stesso ordine dei giri veri (confronto scritto nel Registro).
- "Se mi fermo ora rientro davanti a X?" risponde con i dati veri.
- L'isteresi del piano soste non cambia (test del piano già esistenti verdi).

## Fuori dallo scopo

Cambiare da solo il piano soste. Prevedere il traffico dopo la sosta oltre l'auto vicina. Conoscere i tempi dei compagni nelle sessioni online con telemetria privata. Un briefing diverso per pilota. Modificare i giri o le curve del coach oltre `worst_corners`.

## Dati di prova

- `recordings/20261203-212201.murec.gz`: carriera a 2 del 3/12, qualifiche e gare di Losail e Abu Dhabi, con soste dell'IA.
- `recordings/20261202-124004.murec.gz`: Bahrain.
- Le cartelle `recordings/` e `laps/` non sono in git: vedono i file di `/Users/fill/Developer/muretto/`. Nei test si usano registrazioni brevi costruite dal simulatore e giri sintetici.

## Fatto quando (area)

Le quattro funzioni chiuse, ciascuna con il suo "Fatto quando", test e `ruff` verdi, CI verde su macOS e Windows (`gh pr checks`), ogni domanda nuova in `muretto ask eval`, Registro aggiornato. Windows non provato dal vivo: lo si dice. Niente release da questa area.

## Decisioni aperte

1. **Soglia Q1/Q2** (funzione 3): il tipo di sessione dà la parte (fatto, `core:`), ma le quote 15 su 20 in Q1 e 10 in Q2 sono la regola reale di F1 e non le ho potute verificare sul gioco (nessuna registrazione ha Q1/Q2). Se il gioco usa altre quote si cambia `ADVANCE_SHARE`.
2. **Livelli di priorità** di briefing e resoconto: proposti bassi, per non competere con i bip e gli avvisi.
3. **Forward con nomi di host**: proposto di accettare anche nomi (risolti all'avvio), non solo IP.

## Registro

**Fatto** (4 dicembre 2026): scheda scritta, piano aggiornato. Worktree `.claude/worktrees/area-12-ingegnere`, ramo `area/12-ingegnere` da `main` (PR 27 area 11 fase A e PR 28 `fix/domande-3-12` già unite). **Tutte e quattro le funzioni scritte e provate con test; 1, 2 e 4 anche sulle registrazioni vere; nessuna provata dal vivo.**

- **Funzione 1, inoltro**: `[telemetry] forward = ["127.0.0.1:20778"]` (`core:` per il campo e la validazione, CONTRACTS aggiornato). `telemetry/receiver.py`: `Forwarder`, un socket suo (mai quello d'ascolto), invio non bloccante, gli errori si contano e si dicono una volta per destinazione, i nomi si risolvono all'avvio, prima di interpretare il pacchetto. `ReceiverStats.forwarded` e `forward_errors`. Il pannello mostra il campo come lista separata da virgole (già supportata). Guida Windows: punto 10, AiMotor sulla porta 20778. Prova: `uv run pytest tests/telemetry/test_receiver.py tests/core/test_config.py`.
- **Funzione 2, briefing e resoconto**: `src/muretto/engineer/` (`losses.py` curve dove si perde, `talk.py` testi, `module.py` bus, `tools.py` lo strumento `engineer_talk`), frasi in `catalog/{it,en}/engineer.toml`, aiuti `briefing` e `debrief` (spenti in prova a tempo, `auto` altrove; `aids:`), `engineer` in `RUNTIME_AREAS` tra coach e conversazione (`core:`), il testo del resoconto nel report (`report:`), caso eval e scenario `engineer` (`conversation:`). Limiti di parole: briefing 50 (~20 s), resoconto 75 (~30 s); se non ci stanno cadono i pezzi in fondo (il meteo e la pioggia prima delle curve).
- **Verifica**: `uv run pytest` (1740 test), `uv run ruff check .`, `uv run ruff format --check .`. Sulla registrazione `recordings/20261203-212201.murec.gz` (Losail e Abu Dhabi, qualifiche e gare) i testi escono per ognuna delle sei sessioni, con le curve vere dai giri di `laps/`: es. "Su questa pista perdi di più alla 7, alla 9 e alla 6. Parti dalla posizione 1. Parti con le medie. Il gioco consiglia la sosta tra il giro 7 e il giro 18. Meteo: sereno, pista a 24 gradi."
- **Non provato**: radio e voce vere, il briefing prima di una partenza vera, Windows, `muretto ask eval` (serve `MURETTO_EVAL_GROQ_KEY`: i tre casi nuovi non sono stati eseguiti).
- **Scelte da sapere**: (1) le curve si misurano contro il migliore del pilota stesso, non contro `session_reference` (la regola del 1.1.0 vale per i consigli del coach, qui serve solo "dove perdo di più su questa pista"); (2) il briefing parte quando lo stato ha griglia e gomme (al massimo dopo 10 s) e una volta per sessione; (3) il resoconto parte a `session.ended` con l'ultimo stato e va prima del report perché `engineer` parte prima di `report`; (4) il resoconto di una sessione chiusa subito (senza giro) non c'è; (5) un solo strumento `engineer_talk` per non pesare sulla quota Groq: il limite dello schema degli strumenti sale da 4700 a 5000 caratteri; (6) in qualifica non c'è piano gomme né finestra: solo curve, minuti rimasti e meteo.
- **Funzione 3, ingegnere di qualifica** (`engineer/quali.py`, aiuto `quali`, acceso solo in qualifica): (a) taglio in Q1 e Q2 (15 passano su 20 in Q1, 10 in Q2, stesse quote con altro numero di auto: ipotesi, vedi Dubbi), "Sei P17, il taglio è 1:24.5, ti mancano 3 decimi" dopo il tuo giro e quando cambia per i giri degli altri **solo** se passi da dentro a fuori o viceversa (isteresi 50 ms); (b) aria pulita: dalla posizione **in pista** (`lap_distance_m`, non la classifica) nell'ultimo tratto (1200-120 m) prima della linea del giro di uscita dai box, "Rallenta, Norris è a 1.5 secondi davanti" se c'è un'auto entro 5 s davanti, "Via adesso, hai 5 secondi liberi" se è libero, "ma la batteria è al 64 per cento" se non è piena (sotto il 90%); le auto in corsia box non contano; (c) "hai tempo per un altro giro?" e la posizione rispetto al taglio sono nello strumento `engineer_talk` con `which = quali`; (d) qualifica a giro singolo: niente. `core:` `SessionInfo.qualifying_part` e `one_shot_qualifying` (dal tipo di sessione del gioco 5-7, 10-12; 9 e 14 giro singolo).
- **Funzione 4, radar undercut** (`engineer/undercut.py`, aiuto `undercut`, acceso solo in gara): quando un'auto entro 25 s si ferma dice cosa succede se ti fermi al prossimo giro: auto dietro ("rientri davanti di circa 2.0 secondi" o "ti passa di circa 0.6 secondi anche se ti fermi"), auto davanti ("rientri circa 4.0 secondi dietro di lui"), con "il piano diceva il giro N" letto da `strategy_options` (sola lettura: il piano e la sua isteresi non cambiano mai). Il guadagno delle gomme nuove è la **mediana** misurata in sessione sulle soste viste (passo dei 2 giri prima contro i 2 dopo i giri di box, per tutte le auto), con almeno 4 soste; sotto, un valore fisso di 0,7 s e il messaggio dice "a occhio circa". Mai sotto zero. La domanda "Se mi fermo ora rientro davanti a X?" è `engineer_talk` con `which = pit_rejoin` e `who`: posizione di rientro e margine con la perdita ai box della pista (`strategy/pitloss.py`); se X non si è ancora fermato lo dice.
- **Verifica sull'usura dell'IA** (registrazioni `20261203-212201` Losail e Abu Dhabi, `20261202-124004` Sakhir; 20 auto dell'IA per gara, gare di 8-14 giri, tutte le auto si fermano una volta):
  - L'usura dell'IA **sale**, ed è pubblica: 2,6 punti a giro a Losail, 2,8 ad Abu Dhabi, 4,5 a Sakhir (il pilota: 4,3, 5 e 6).
  - Il passo **cala** con l'età delle gomme: regressione sul tempo del giro contro i giri di gomma, dentro ogni gruppo di giri, +0,10 s per giro per l'IA (572 giri) e +0,18 per il pilota (42 giri), senza correggere per il carburante (che lo nasconderebbe un po'). Il rapporto tra secondi e punti di usura è simile (0,036 e 0,042 s per punto). **Quindi non si conferma che l'usura dell'IA non sia simulata** nelle nostre registrazioni: lo è, in forma più dolce di quella del pilota.
  - Il guadagno alla sosta, però, non si vede con chiarezza: differenza tra il passo prima e dopo le soste dell'IA: media -0,36 s a Losail (40 misure) e +0,36 ad Abu Dhabi (38), con dispersione di circa ±1 s (i giri vicini a quelli di box hanno traffico). Con stint di 6-8 giri e 0,1 s a giro il guadagno atteso è 0,6-0,8 s, dentro il rumore. Per questo la mediana è sul campione intero della sessione e non sulla singola auto.
  - Idea per dopo, se il guadagno misurato non convince dal vivo: usare la pendenza del passo (0,1 s per giro di gomma) per l'età delle gomme dell'auto che si ferma, con molti più campioni di una differenza tra due coppie di giri.
- **Verifica**: `uv run pytest` (1793 test), `ruff` pulito. Radar sulle registrazioni: a Losail (gara 2) un messaggio, al giro 8, "NORRIS si è fermato davanti a te, a 10.8 secondi: se ti fermi al prossimo giro rientri a occhio circa 11.5 secondi dietro di lui." (era una stima fissa: poche soste già viste). Ad Abu Dhabi il pilota era ultimo e fuori dai 25 s da chi si fermava: nessun messaggio, come deve essere. Qualifica: **le registrazioni non hanno nessuna Q1/Q2** (solo giro singolo, breve e prove): il taglio è provato solo con test sintetici; aria pulita e batteria sulla qualifica breve di Sakhir ("Via adesso, hai 5 secondi liberi").
- **Scelte da sapere**: le soglie del taglio e dell'aria pulita sono costanti nel codice (non tabelle `[aids.quali]`); lo strumento è uno solo (`engineer_talk`) con `which` in briefing, debrief, quali, pit_rejoin; il limite dello schema degli strumenti sale a 5300 caratteri (era 4700); "ho tempo per un altro giro" assume che un giro iniziato prima della fine conti fino in fondo (regola di F1 25 da verificare) e 25 s dal box alla linea; il radar non è su `strategy/rules/` perché non cambia il piano: è in `engineer/`.
- **Non provato**: voce e radio vere, qualifiche Q1/Q2 vere, Windows, `muretto ask eval` (nove casi nuovi non eseguiti).

**Da fare**:

1. Filippo prova le quattro funzioni dal vivo; in particolare una qualifica con Q1 e Q2 (il taglio e la quota 15/10 non sono verificati sul gioco) e una gara con soste vicine.
2. Eseguire `muretto ask eval --all` con la chiave di prova.
3. Se il guadagno misurato alla sosta è instabile, usare la pendenza del passo (vedi sopra).

**Dubbi aperti**: le decisioni aperte qui sopra. Nuovo: "0.3 secondi" nel resoconto è scritto come gli altri distacchi (punto decimale): da sentire con la voce.

**Richieste ad altre aree**: nessuna aperta. Agganci fatti: `core:` (`forward`, `engineer` in `RUNTIME_AREAS`), `telemetry:` (inoltro), `aids:` (due righe), `report:` (testo del resoconto), `conversation:` (scenario eval, limite schema).

## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**: briefing e debrief sono NORMAL. Nel briefing automatico di gara non ripete griglia e gomme (le ha appena dette la partenza). Il debrief c'è anche nella qualifica a un giro solo. La pioggia dopo la bandiera è detta come tale.

**Verifica**: sulle sei registrazioni c'è un briefing per ogni sessione e un debrief per ogni qualifica e gara finita.
