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

**Quando parte**: sull'inizio della sessione (`session.started`), una volta per sessione, dopo che lo stato ha pista e tipo di sessione. A richiesta: comando radio e domanda a voce "briefing" (strumento `engineer_briefing`, che restituisce i fatti già in ordine). La domanda a voce risponde sempre, anche se l'aiuto è spento.

**Curve dove ho perso**: nuova funzione del coach, `worst_corners(track, n)`, che legge i giri salvati della pista e ordina le curve per tempo perso medio contro il riferimento (con la regola del 1.1.0: in qualifica e gara il riferimento è `session_reference`, in prova a tempo il riferimento scelto). È un aggancio in `coach/` (commit `coach:`); se la libreria non ha giri puliti della pista restituisce vuoto.

### Resoconto (fine sessione)

Circa 30 s di parlato, una volta. Contenuto: posizione finale, giro migliore e distacco dal migliore della sessione, le curve dove ho perso di più **in questa sessione**, come sono andate le gomme (mescole, giri, usura finale) e la strategia (soste fatte, con il piano). Lo **stesso testo** va nel report (`report/`): un aggancio che lo scrive nella pagina e nel JSON della sessione.

**Quando parte**: alla bandiera a scacchi, a sessione conclusa (`session.ended` con risultato), quando il pilota ha ancora il controllo. A richiesta: "com'è andata?" (strumento `engineer_debrief`, anche durante la sessione: parla di quello che c'è finora e lo dice).

I numeri vengono tutti dal codice (stato, `LapTrace`, report); il catalogo ha le frasi.

### Tabella degli aiuti

Righe `briefing` e `debrief`: vedi tabella sopra; tipi di evento `briefing.*` e `debrief.*`.

### Fatto quando

- Briefing in una qualifica e in una gara su una pista con storico (registrazioni di Losail e Abu Dhabi del 3/12): ≤ 20 s, nell'ordine giusto, con le curve vere dei giri salvati.
- Su una pista senza storico: niente curve né numeri inventati.
- Resoconto a fine di una gara e di una qualifica registrate: ≤ 30 s, con gli stessi numeri del report; il testo compare nel report.
- "briefing" e "com'è andata?" funzionano a voce e come strumento; aggiunti ai casi di `muretto ask eval`.
- Un aiuto spento non parla da solo ma risponde alla domanda.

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

1. **Soglia Q1/Q2** (funzione 3): numero di auto che passano e come si ricava il tipo Q1/Q2/Q3 dal gioco. Da leggere sulle registrazioni; se `SessionInfo` non lo dice serve un campo (`core:`).
2. **Livelli di priorità** di briefing e resoconto: proposti bassi, per non competere con i bip e gli avvisi.
3. **Forward con nomi di host**: proposto di accettare anche nomi (risolti all'avvio), non solo IP.

## Registro

**Fatto** (4 dicembre 2026): scheda scritta, piano aggiornato. Worktree `.claude/worktrees/area-12-ingegnere`, ramo `area/12-ingegnere` da `main` (PR 27 area 11 fase A e PR 28 `fix/domande-3-12` già unite).

**Da fare**:

1. Funzione 1: inoltro della telemetria.
2. Funzione 2: briefing e resoconto. **Poi stop e prova dal vivo con Filippo.**
3. Funzione 3: ingegnere di qualifica.
4. Funzione 4: radar undercut e overcut, con la verifica sull'IA.

**Dubbi aperti**: le decisioni aperte qui sopra.

**Richieste ad altre aree**: da riempire. Già previste: `coach:` `worst_corners` (area 9); `aids:` quattro righe nella tabella (area 11); `report:` testo del resoconto (area 6); `strategy:` regola dell'undercut (area 2); `telemetry:` inoltro nel ricevitore (area 1); `panel:` campo dell'inoltro e righe degli aiuti (area 10).
