# Area 11 — Aiuti alla guida

**Obiettivo**: le funzioni che aiutano a guidare un giro migliore (consigli del coach, bip di frenata, riferimenti ai cartelli, consigli sull'ERS) diventano "aiuti" che si accendono, si spengono e si regolano dal pannello, separatamente per prova a tempo, qualifica e gara. Poi si aggiungono tre aiuti nuovi: i bip di frenata, i riferimenti a terra e l'ERS (dati degli altri e piano energetico).

È una decisione di Filippo del 3 dicembre 2026, versione 1.2.0. Ramo `area/11-aiuti`. Si lavora a fasi (A, B, C, D); a fine di ogni fase si fermano test e CI e Filippo prova dal vivo prima di passare alla successiva.

**Dipende da**: aree 0 (config, bus), 1 (stato e `lap_distance_m`), 2 (eventi di strategia), 3 (radio, uscita audio), 4 (strumenti del modello), 8 (uscita Discord), 9 (coach, riferimenti, energia), 10 (pannello).

## Principi

- **Le regole calcolano, il modello parla**: bip, punti di frenata e piano ERS sono calcolati dal codice. Il modello riceve al massimo le conclusioni (strumenti), come per il coach.
- **I bip sono suoni generati**, mai sintesi vocale (la voce è troppo lenta e variabile per un punto di frenata).
- **Dato mancante = `None`**: nessun aiuto inventa un numero. Senza riferimento, senza calibrazione o senza dati dell'auto, l'aiuto tace.
- **Confini**: il codice nuovo sta in `src/muretto/aids/`. Dove serve un aggancio nelle altre aree (radio, coach, pannello, telemetria) è una modifica minima, in un commit a parte col prefisso dell'area (`radio:`, `coach:`, `panel:`) e elencata nel Registro; per `core` vale la regola solita (`core:` e `docs/CONTRACTS.md`).

## Fase A — Personalizzare l'aiuto dal pannello

### Tipi di aiuto

| Chiave | Cosa governa | Fase |
|---|---|---|
| `coach` | consigli del coach a fine giro (`coach.*`) | A |
| `braking_beeps` | conto alla rovescia di bip prima della frenata | B |
| `landmarks` | "frena subito prima del cartello dei 50" | C |
| `ers` | consigli sull'ERS, avviso sulla batteria di chi segue (`ers.*`) | D |
| `strategy` | avvisi di strategia: gomme, carburante, soste, meteo, safety car, penalità, danni, passo | A |
| `gaps` | distacchi e traffico (`gap.*`, `overtake.*`, `session.traffic`) | A |

Gli aiuti delle fasi B, C e D aggiungono la propria tabella `[aids.<tipo>]` e la propria riga nel pannello quando arrivano la loro fase: niente controlli che non fanno nulla.

### Sessioni

Tre colonne: **prova a tempo** (`time_trial`), **qualifica** (`qualifying`: anche le prove libere, che il gioco tratta come "giro lanciato"), **gara** (`race`: anche lo sprint). Una sessione `unknown` usa la colonna della gara.

### Quanto parla

Per ogni tipo e colonna un livello: `auto` (predefinito: segue `[radio] verbosity`), `off`, `essential`, `normal`, `full`. I livelli hanno lo stesso significato di `[radio] verbosity` (soglia sulla priorità dell'evento). La loquacità della radio resta il tetto generale: vale il più silenzioso dei due. Gli eventi `CRITICAL` (safety car, bandiera rossa, gomme al limite) passano sempre, anche con `strategy = off`: è una regola di sicurezza della radio, non un aiuto.

### Configurazione

Sezione `[aids]` di `config.toml`, una sottotabella per tipo con una chiave per colonna:

```toml
[aids.coach]
time_trial = "normal"
qualifying = "normal"
race = "essential"
```

Valori predefiniti uguali al comportamento di 1.1.0, così chi non tocca nulla non nota differenze (`[coach] speak_in_race` resta valido come tetto per la colonna gara, ma si sposta nella sezione Aiuti del pannello). Le chiavi di `[coach]` e `[radio]` che governano la stessa cosa restano e non cambiano significato.

### Come si applica

- **Un solo punto di decisione**: `aids.policy.allows(event, session_type) -> bool`, chiamata dalla radio prima di mettere un evento `engineer.event` in coda. L'evento si assegna a un tipo di aiuto dal prefisso di `type` (tabella in `aids/kinds.py`, controllata da un test come quella dei contratti: un tipo di evento senza aiuto fa fallire il test).
- **Senza riavvio**: il pannello scrive `config.toml` come sempre e manda a `run` la riga `reload` sullo stdin (oggi solo `stop`); `run` rilegge soltanto `[aids]`. Se `run` non è avviato dal pannello, o è un `run` vecchio, vale "serve riavviare".
- **Pannello**: scheda Impostazioni, modulo "Aiuti" con una tabella tipo × sessione di menu a tendina e una riga di spiegazione per aiuto. Lo schema generico dei moduli nasce da `config.example.toml`; la tabella ha una vista propria, perché una griglia non è un modulo per sezione.

### Fatto quando (A)

- Dal pannello si spegne `gaps` in gara, si salva, e da quel momento nessun `gap.*` viene detto senza riavviare `run` (test con bus finto e policy; prova dal vivo).
- `coach` spento in prova a tempo: nessun consiglio a fine giro, ma l'analisi e i giri salvati continuano; le domande al modello sul coach continuano a rispondere.
- Un `[aids]` sbagliato non viene scritto dal pannello e non ferma `run` (valori sconosciuti = errore di config chiaro all'avvio).
- Con `[aids]` assente il comportamento è identico a 1.1.0 (test).

## Fase B — Bip di frenata

Prima della frenata di ogni curva, un conto alla rovescia di bip: tre bip, il terzo esattamente nel punto di frenata. Suoni di `conversation/beeps.py` (`tone`), generati.

### Dove si frena

- **Prova a tempo**: il riferimento scelto (`LapLibrary`, fantasma accettato o importato).
- **Qualifica e gara**: la stessa logica per curva delle altre auto (`session_reference`, area 9), oppure il proprio giro migliore, a scelta (`reference_for_beeps = "session" | "best"`).
- Il punto di frenata di una curva è la distanza di giro dove nel giro di riferimento il freno supera la soglia che il coach usa per `brake_m`. Si calcola una volta per giro e per riferimento, sulla mappa delle curve del coach.
- Senza riferimento per quella pista o curva: niente bip per quella curva.

### Il bip deve arrivare in tempo

Il bip suonato nel punto di frenata arriva in ritardo di quanto ci mette l'uscita: a 250 km/h, 100 ms sono 7 m. Quindi:

- `delay_s` = ritardo dell'uscita attiva + correzione dell'utente (`[aids] beep_lead_s`, regolabile dal pannello con un cursore in ms).
- Il bip parte quando la distanza alla frenata, calcolata con la velocità attuale e `delay_s`, è uguale a quella dell'intervallo previsto. Con velocità diverse (giro più lento del riferimento) l'intervallo tra i bip resta quello in tempo, non in metri.
- **Misura del ritardo, onestà sui limiti**: locale = latenza del dispositivo di uscita dichiarata dal sistema più il tempo di avvio misurato del clip; Discord = tempo che passa tra l'invio dei frame e l'RTT del canale vocale (misurabili da noi), ma non il percorso fino alle cuffie della Xbox, che non si misura da software. Per quella parte conta la **prova "bip di calibrazione"**: dal pannello suona un conto alla rovescia su un punto di riferimento che il pilota riconosce (un bip finale a intervalli regolari) e lui sposta il cursore finché il terzo bip coincide con quello che sente; il valore resta in `config.toml`.
- Il campionamento della posizione oggi è `publish_hz = 5` (circa 17 m a 300 km/h). Si estrapola dalle ultime due letture e dal tempo trascorso. Se non basta si valuta un canale più veloce per sola posizione e velocità (sarebbe una modifica `core:`, da concordare).

### Precedenza sulla voce

- La radio, prima di far partire una frase, chiede a `aids` se nei prossimi secondi (durata stimata della frase) c'è una zona di frenata. Se sì, la frase aspetta (ma scade con `valid_for_s` come sempre).
- Un bip ha la precedenza anche su una frase già in corso: la ferma con `stop()` e poi la frase riparte dalla coda (stessa regola di "interrompe" delle `CRITICAL`, qui solo per i bip).
- Gli eventi `CRITICAL` non aspettano.

### Quali curve

`[aids] beep_corners = "all" | "worst"`. `worst`: le curve dove nei giri recenti perdo di più (dalle scoperte del coach, ultimi 5 giri puliti, al massimo 5 curve). `all`: tutte.

### Fatto quando (B)

- Test sintetici: dato un giro di riferimento e una posizione che avanza, i bip cadono entro 1 m (a velocità costante) dal punto calcolato, con e senza ritardo.
- Con frase lunga in coda e frenata tra 2 s, la frase aspetta; con `CRITICAL` no.
- Filippo prova dal vivo: tre bip, terzo nel punto di frenata, con uscita locale e con Discord, e regola il cursore con la prova di calibrazione. Le prove a tempo del 2/12 (Monaco, Spa) danno riferimento e giri di prova.

## Fase C — Riferimenti a terra

Il gioco non manda la posizione dei cartelli (pacchetti Session, LapData, Motion: nessuno ha i cartelli). Proposta: **calibrazione fatta dal pilota**.

- Durante un giro lento il pilota preme una UDP Action quando passa un cartello. `aids` salva la distanza sul giro (`lap_distance_m`), la curva più vicina (mappa del coach) e il cartello (150, 100, 50 in ordine di pressione verso la curva).
- Salvataggio per pista in `laps/landmarks.json`, esportabile come file unico per l'amico (come lo zip dei giri; dal pannello, scheda Giri).
- **Attenzione al tasto**: l'Action 2 è già "ripeti l'ultimo messaggio" (`[radio] repeat_action`, CONTRACTS sezione 9). Si propone `[aids] landmark_action = 5`, da assegnare nel gioco. Se Filippo preferisce proprio la 2 serve spostare `repeat_action`. **Decisione aperta.**
- Dove c'è la calibrazione il coach dice il punto di frenata rispetto al cartello ("frena dieci metri dopo il cento"); dove manca, in metri rispetto a dove si frena adesso. Il testo è del catalogo (`aids.toml`), i numeri del codice.
- **Fonte esterna dei cartelli**: prima di scrivere codice si cerca una fonte affidabile e con licenza compatibile; se la si trova, si propone a Filippo (e va in `docs/SOURCES.md`) prima di usarla. Nessun codice AGPL/GPL.

### Fatto quando (C)

- Si calibra una pista con un giro lento e le pressioni; il file si esporta e si importa; il consiglio cita il cartello più vicino al punto di frenata.
- Senza calibrazione il consiglio è in metri rispetto al punto di frenata attuale.

## Fase D — ERS

### Prima di tutto: quali regole usa il gioco

Si verifica sulle registrazioni (`recordings/20261202-124004.murec.gz`, Bahrain qualifica e gara) prima di scrivere regole: modalità di erogazione 2025 (nel codice `ErsMode`: none, medium, hotlap, overtake), contatori dell'energia a giro, limite di energia per giro (oggi 4 MJ nel codice), batteria piena in qualifica. Nelle prove a tempo il gioco non simula l'energia (a Spa: "the game does not simulate the energy here"): lì il piano ERS dice che non c'è e non inventa niente. Se le regole del gioco 2025 non coincidono con quelle già nel coach, si scrive qui cosa cambia.

### D1. ERS degli altri

- Strumento per i piloti (`drivers` e nuovo strumento `ers_of`): per ogni auto batteria (%, MJ), modalità, energia spesa e recuperata nel giro. Le auto dell'IA sono pubbliche (CarStatus); online solo con telemetria pubblica, altrimenti la risposta è `"dato privato"`.
- `CarState` ha già `ers_store_pct` e `ers_mode`; mancano spesa e recupero nel giro in corso (`ers_deployed_lap_mj`, `ers_harvested_lap_mj`, `None` se non noti): è una modifica `core:` con `docs/CONTRACTS.md`, da fare all'inizio della fase.
- Domande da far funzionare: "Quanto ERS ha Verstappen?", "Chi ha più batteria tra me e chi mi sta dietro?". Sono casi del `muretto ask eval`.
- **Battaglia**: se l'auto dietro è entro un secondo (soglia in `[aids]`) e ha molta più batteria di me (differenza oltre una soglia), evento `ers.rival_more_battery` alla radio, con isteresi per non ripeterlo. Aiuto `ers`.

### D2. Piano ERS

Per ogni rettilineo dove serve spendere (modalità sorpasso), fino a che livello di batteria, e dove recuperare: "sul rettilineo principale sorpasso fino al 25%, poi medio fino alla 4".

- Calcolato dai giri del pilota (`LapTrace`: velocità, gas, `ers_store_pct`, `ers_mode`, `ers_deployed_mj`, `ers_harvested_mj`): guadagno di tempo per MJ speso su ogni rettilineo, recupero per giro, limite di energia per giro.
- **Qualifica**: giro singolo, batteria piena da spendere: dove conviene spendere tutto. **Gara**: bilancio sul giro (spesa ≈ recupero), con attacco e difesa. Due piani diversi.
- Strumento del modello `coach_energy_plan` e risposta a "Come uso l'ERS su questa pista?". Il piano si calcola nel codice e si legge, mai calcolato dal modello.
- Servono giri propri con energia simulata sulla pista. Meno di tre giri puliti: il piano dice "troppi pochi dati" invece di un numero.

### Fatto quando (D)

- "Quanto ERS ha Verstappen?" e "Chi ha più batteria tra me e chi mi sta dietro?" rispondono con i dati veri nella gara di Bahrain riprodotta (`muretto replay`); online privato risponde "dato privato".
- L'avviso di battaglia parte nel replay quando serve e non si ripete.
- Il piano per Bahrain (qualifica e gara) ha almeno un rettilineo con livello di spesa e un punto di recupero, e il guadagno per MJ è confrontabile con i giri veri.
- Prova a tempo: "non simula l'energia", nessun numero.

## Fuori dallo scopo

Aiuti diversi per pilota o per auto, profili salvati, un editor di cartelli sulla mappa, modificare l'ERS del gioco (il programma non guida).

## Dati di prova

- `recordings/20261202-124004.murec.gz` (Bahrain, qualifica e gara): ERS degli altri e piano ERS.
- Prove a tempo del 2/12 (`recordings/20261202-*.murec.gz`, Monaco e Spa): bip e riferimenti.

## Fatto quando (area)

Le quattro fasi chiuse, ciascuna con "Fatto quando" soddisfatto, CI verde su macOS e Windows, e Registro aggiornato. Windows non provato dal vivo: lo si dice.

## Decisioni

Tutte chiuse (Filippo, 11 dicembre 2026 per le ultime):

1. **UDP Action dei cartelli** (fase C): la 5, `[aids] landmark_action = 5`; la 2 resta "ripeti".
2. **`CRITICAL` sempre ammessi** anche con aiuto spento (fase A): sì.
3. **Prove libere** nella colonna della qualifica (fase A): sì.
4. **Canale più veloce della posizione** per i bip (fase B): non serve (Registro, fase B).
5. **Fonte dei cartelli** (fase C): cercata, non esiste (Registro, fase C); solo calibrazione.

## Registro

**Fatto** (fase A, 3 dicembre 2026; le fasi B, C e D sono nelle sezioni sotto): scheda scritta, piano aggiornato, fase A scritta e testata.

- Modulo `src/muretto/aids/`: `config.py` (`[aids.coach]`, `[aids.strategy]`, `[aids.gaps]`, una chiave per colonna `time_trial`/`qualifying`/`race`; livelli `auto`, `off`, `essential`, `normal`, `full`; predefinito `auto` = comportamento di 1.1.0), `policy.py` (`AidsPolicy.allows`, `kind_of` dal prefisso di `type`, `column_of` dal tipo di sessione), `module.py` (segue la sessione da `state.updated`, `reload()`, `request_reload()` sicura da altri thread).
- Aggancio nella radio (`radio:`): `on_engineer_event` chiede alla policy attiva prima di mettere in coda. `CRITICAL` passa sempre.
- Aggancio nel pannello (`panel:`): la riga `reload` sullo stdin del launcher; `RunManager.reload()`; `SaveResult.reload_run`; se cambiano solo `aids.*` e `run` è acceso, il pannello gli manda `reload` invece di dire "riavvia" (se non si può, dice di riavviare). Scheda Impostazioni: una tabella "Aiuti" (aiuto × sessione) al posto di tre moduli.
- `core:` minimo in `app.py`: `aids` in `RUNTIME_AREAS`, prima della radio (CONTRACTS, registro modifiche).
- Verifica: `uv run pytest` (1658 test verdi), `uv run ruff check .`, `uv run ruff format --check .`. Tabella guardata nel browser su un pannello di prova.
- **Non provato**: `run` vero con il gioco o con `muretto sim` e il cambio da pannello mentre gira; Windows.
- Solo i tre aiuti della fase A hanno una tabella in `[aids]` (le altre righe arrivano con le fasi B, C, D, ognuna aggiunge la sua tabella e la sua riga nel pannello): la scheda diceva "in arrivo" nel pannello, non l'ho fatto per non mostrare controlli che non fanno niente.

**Da fare** (aggiornato l'11 dicembre 2026, dopo le fasi C e D; una chat nuova riparte da qui):

1. **Unire le PR**, nell'ordine: [#34](https://github.com/marcolinifilippo/muretto/pull/34) (fase C) poi [#35](https://github.com/marcolinifilippo/muretto/pull/35) (fase D, impilata sulla #34); entrambe in bozza, CI verde su macOS e Windows. Prima di unirle Filippo fa la prova dal vivo; nessuna release (la decide lui).
2. **Prove dal vivo di Filippo**, tutte non fatte: A (tabella e pannello, `run` vero), B (bip in cuffia, calibrazione), C (Action 5 nel gioco, taratura di una pista, consiglio col cartello, tacche sulla minimappa, Esporta e Importa), D (piano a inizio sessione e promemoria su una pista con almeno 3 giri puliti, avviso sul rivale, le quattro domande con un modello vero via `muretto ask eval`). Windows non provato a mano in nessuna fase.
3. Dopo la prova: tarare le soglie della D (avviso sul rivale 20 punti, promemoria 15) e il raggio del cartello (60 m); riguardare con le loro aree le descrizioni degli strumenti accorciate (coach, engineer, conversation) e il ritocco della minimappa (area 7).

**Dubbi aperti** (per Filippo, nessuno blocca):

- Fase B: `worst` senza dati usa tutte le curve; un bip taglia anche una frase `CRITICAL`; i bip sono spenti di default.
- Fase C: con `[aids.landmarks]` spenta anche le conferme della taratura tacciono; si salvano solo le curve con tutti e tre i cartelli; il cartello si cita entro 60 m dal punto di frenata.
- Fase D: soglie 20 e 15 punti; in gara il piano vale quanto le gare passate.

**Richieste ad altre aree**: tutte soddisfatte. Radio (area 3) per policy e precedenza dei bip, pannello (area 10) per la tabella e `reload`, `CarState.ers_deployed_lap_mj` e `ers_harvested_lap_mj` (`core:`, fatto nella fase D). Nessuna aperta.

### Fase B — bip di frenata (5 dicembre 2026)

**Fatto** (scritto e provato con test; **non provato dal vivo**, né con voce, né con Discord, né su Windows):

- **Misura del campionamento** (decisione 4). Sulle prove a tempo del 2/12 (`20261202-141426`, `20261202-222907`): il gioco manda LapData ogni 50 ms; con `state.updated` a 5 Hz e velocità costante dall'ultimo stato, il punto di frenata si prevede a 0,2 m di mediana (90° percentile 2,2 m) nell'istante del terzo bip, 1,3 m a 0,5 s prima e 3 m a 1 s prima. Con 20 Hz cambia pochissimo (0,17 m e 2,2 m): l'errore viene dal pilota che alza o accelera, non dal campionamento. **Si resta a 5 Hz, nessuna modifica `core:`.** Script: non nel repo, ripetibile con `Parser` e `read_recording`.
- `src/muretto/aids/brakepoints.py`: punti di frenata dal riferimento (`CornerResult.reference.brake_point_m` del coach, stessa soglia `BRAKE_ON` di `brake_m`), oppure dalla libreria (`from_library`: riferimento scelto, poi il miglior giro proprio). `WorstCorners`: le curve dove si è perso di più negli ultimi 5 giri (al massimo 5).
- `src/muretto/aids/beeps.py`: pianificatore puro. Tre bip a `beep_interval_s` (0,5 s) l'uno dall'altro **in tempo**, il terzo `delay_s` prima del punto, dove `delay_s` = ritardo dell'uscita + `beep_lead_s`. Una curva troppo vicina alla precedente non ha il conto alla rovescia. Un bip in ritardo di oltre 80 ms si scarta. Su un giro vero (Monaco, ghost 1:12.662) a 5 Hz il terzo bip cade a 0,7 m di mediana e 4 m al massimo dal punto.
- `aids/module.py`: segue la posizione dello stato, pianifica a ogni stato, un task suona i bip a tempo. Riferimento: prova a tempo = libreria all'inizio, poi quello che il coach confronta; qualifica e gara = il confronto del coach (dal secondo giro) con `reference_for_beeps = "session"`, oppure il miglior giro proprio dalla libreria con `"best"`. Niente bip in corsia box, sotto 40 km/h, con una mappa di un'altra pista, o con stato più vecchio di 0,6 s. `beep_corners = "worst"` senza dati ancora usa tutte le curve (scelta mia, vedi Dubbi).
- Config: `[aids.braking_beeps]` (`auto` = acceso, `off`; **predefinito spento ovunque** finché non si calibra), `[aids] beep_lead_s`, `beep_interval_s`, `beep_corners`, `reference_for_beeps`. Valori sbagliati = errore di config chiaro.
- Radio (`radio:`): prima di far partire una frase chiede ad `aids` se c'è un conto alla rovescia nei secondi che la frase dura (+0,3 s): se sì, aspetta (e scade con `valid_for_s`). `CRITICAL` non aspetta. Un bip ferma la frase in corso (`stop()`), suona, e la frase torna in coda e riparte se non era quasi finita. Un'uscita con `latency_s()` dice il suo ritardo; `LocalOutput` lo misura (tempo di apertura dello stream + latenza di PortAudio) all'avvio e a ogni clip.
- Pannello (`panel:`): riga "Bip di frenata" (Acceso/Spento) nella tabella, sezione con le impostazioni, cursore della correzione in ms (-300…+300), pulsanti "Avvia la prova di calibrazione" e "Ferma la prova". La prova: con `run` acceso, i bip contano alla rovescia verso il traguardo a ogni giro, in qualsiasi sessione; il pilota passa dalla linea a velocità costante e sposta il cursore finché il terzo bip coincide. Il comando passa dalla riga `calibrate on|off` sullo stdin del launcher, come `reload`.
- Verifica: `uv run pytest` (1830 test verdi), `uv run ruff check .`, `uv run ruff format --check .`.

**Non fatto**:

- **Ritardo di Discord** (fatto dopo il tuo via, commit `discord:`): `DiscordOutput.latency_s()` = un fotogramma da 20 ms più metà RTT del canale vocale (`average_latency` di discord.py), o il ritardo dell'uscita locale quando suona il ripiego; non provato con Discord vero. Il percorso fino alle cuffie della Xbox non si misura da software in nessun caso: conta il cursore.
- Il tono dei bip (880 Hz due volte, 1320 Hz più lungo il terzo) è una mia scelta, da sentire.

**Da provare dal vivo** (Filippo): accendere `braking_beeps` in prova a tempo dal pannello, prova a tempo a Monaco o Spa con un riferimento in `laps/`; fare la prova di calibrazione sul traguardo con l'uscita locale e poi con Discord; controllare che tre bip precedano la frenata e il terzo cada dove si inizia a frenare; una frase lunga in coda con frenata vicina deve aspettare.

**Dubbi aperti**: (1) `worst` senza dati usa tutte le curve: ti va bene o preferisci silenzio? (2) (3) un bip taglia anche una frase `CRITICAL` già in corso (che riparte se valida): confermato nel piano, da sentire. (3) la calibrazione usa il traguardo: a velocità di gara è difficile giudicare, meglio un giro a 100-150 km/h.

### Correzioni del 5 dicembre 2026 (ramo `fix/discord-bip-mappa`)

Dopo la prova a tempo di Shanghai: i bip erano **spenti** (predefinito, nel `config.toml` di Filippo non c'è `[aids]`), la calibrazione contava verso il traguardo senza dirlo, e con Discord non pronto i bip arrivavano a 3, 6, 9 s dal traguardo.
- **Mai in ritardo**: la radio (`play_beep(clip, due_at)`) scarta un bip che, quando l'uscita è libera, è già più di 80 ms oltre l'ora; l'uscita Discord non aspetta più (vedi area 8): non pronta = uscita locale subito. Test con un conto alla rovescia di tre bip e Discord "non pronto": escono in orario dall'uscita locale (`tests/discord/test_output.py`).
- **Pannello**, scheda Stato: "Bip di frenata" mostra acceso/spento per prova a tempo, qualifica e gara, con l'avviso "Bip spenti in prova a tempo: accendili da Impostazioni"; **Prova bip** (tre bip subito, anche con i bip spenti; `beep test` sullo stdin del launcher, `POST /api/aids/test`); testo che spiega la calibrazione (conta verso il traguardo, non verso le curve, anche con i bip spenti, a ogni giro) sia lì sia in Impostazioni.
- **Radio**: all'avvio della calibrazione dice "Calibrazione: bip al traguardo" (e, se i bip sono spenti in quella sessione, che lo sono); alla fine "Calibrazione finita". Meccanismo: `RADIO_CONTROL` con `say:system.<frase>`.
- **Log**: una riga per giro, `Beeps of lap N: X played (discord a, local b), Y dropped late, Z not played [beeps are off in this session] [calibration]`; l'ultima riga è anche nel pannello.
- **Non provato**: i bip veri in cuffia dopo queste correzioni; Windows. **Da decidere (Filippo)**: se tenere i bip spenti di default (ora lo sono e il pannello lo dice).

### Fase C — cartelli di frenata (11 dicembre 2026, ramo `area/11-aiuti-cd`)

**Fonte esterna dei cartelli: non c'è.** Cercato in rete (dati aperti F1: F1DB CC-BY 4.0, TracingInsights Apache-2.0 e CC0, bacinger/f1-circuits MIT per i tracciati): nessuno ha la posizione dei cartelli 150/100/50, né per le piste reali né per il gioco. Non c'è nulla da proporre; **si va con la sola calibrazione** (come da tua indicazione). Formato del file: `docs/formats/landmarks.md`.

**Fatto** (scritto e provato con test; **non provato dal vivo**):

- `aids/landmarks.py`: `LandmarkStore` (`laps/landmarks.json`, scrittura atomica, file rovinato = vuoto con un avviso), `Calibrator` (la pressione prende la curva della mappa stabile dell'area 13 più vicina *davanti* entro 450 m, e il cartello è il prossimo di 150, 100, 50; una pressione lontana dall'ultima ricomincia la curva; si salva la curva a tre cartelli), `spoken_sign` (punto di frenata rispetto al cartello entro 60 m, arrotondato a 5 m).
- `[aids] landmark_action = 5` (la 2 resta "ripeti"). `[aids.landmarks]` è una riga della tabella con le tre colonne, **auto/off** (non ha livelli): spenta, i consigli tornano in metri; segnare i cartelli funziona comunque. Tutte le frasi passano da `kind_of`: `landmarks.*` è la riga "Consigli sui cartelli di frenata".
- Taratura: dal pannello, scheda **Giri**, "Segna i cartelli" (riga `landmarks on` sullo stdin del launcher, `POST /api/aids/landmarks`). Serve la mappa delle curve della pista (quella salvata in `laps/<pista>/corners.json`); senza dice "Non ho ancora la mappa". A ogni pressione della Action 5 la radio dice "cento, curva 6" (priorità HIGH, dopo i bip e i CRITICAL come sempre); a fine di ogni giro "Giro di cartelli finito: 3 curve su 14. Mancano la 4, 7…" (o "tutte"). "Ferma" chiude.
- Consiglio: `coach.mistake.brakes_early` e `coach.mistake.overshoots` hanno una variante `.sign` ("Alla 6 freni troppo presto: frena 10 metri dopo il 100"), scelta dalla radio quando `aids.module.sign_for` trova il cartello. Il punto è `reference.brake_point_m` del confronto del coach per quella curva (lo stesso dei bip). Senza cartelli resta la frase di prima, in metri rispetto a dove freni ora. Testi in `catalog/{it,en}/aids.toml`, numeri dal codice.
- Pannello, scheda Giri: scheda "Cartelli di frenata" (pulsanti, aiuto, curve segnate per pista). Lo stesso pulsante "Importa" prende zip, `.mulap` e `landmarks.json`; "Esporta tutto" e "Esporta la pista" mettono `landmarks.json` nello zip. L'importazione non cambia quello che hai già.
- Minimappa: `/api/map` ha `landmarks: [{board, corner, d}]`; la pagina li disegna come tacche (grigia 150, gialla 100, arancio 50) sull'outline, con titolo "100 m, curva 6" (`dashboard/module.py`, `dashboard/static/index.html`: sono ritocchi minimi in un'altra area, chiesti da te; da riguardare con area 7).
- Verifica: `uv run pytest` (tutta la suite), `uv run ruff check .`, `uv run ruff format --check .`.

**Non fatto / non provato**: il giro vero con la Action 5 (la `UDP_ACTION` arriva come per la PTT, ma il tasto va assegnato nel gioco); la minimappa nel browser; Windows. La frase `.sign` esiste solo per frenata anticipata e lunga: gli altri errori restano come sono.

**Come provarla (Filippo)**: 1) nel gioco assegna la UDP Action 5 a un tasto; 2) `muretto panel`, Stato, avvia Muretto e fai due o tre giri in prova a tempo sulla pista (serve la mappa delle curve in `laps/<pista>/corners.json`: si fa da sola dai giri); 3) scheda Giri, "Segna i cartelli", poi un giro lento: premi il tasto a ogni cartello 150, 100, 50 prima di ogni curva e ascolta "cento, curva 6"; a fine giro senti il riepilogo; 4) "Ferma"; 5) in un giro dopo, frena presto o tardi a una curva segnata: il consiglio a fine giro cita il cartello. Controlla le tacche nella minimappa del cruscotto e prova Esporta tutto / Importa.

**Dubbi aperti**: (1) con `[aids.landmarks]` spenta anche le conferme della taratura tacciono (passano dalla stessa riga): preferisci che la taratura parli sempre? (2) si salva una curva solo con i tre cartelli: va bene, o salvo anche quelli parziali? (3) il cartello è cercato entro 60 m dal punto di frenata: più largo o più stretto?

### Fase D — ERS (11 dicembre 2026, ramo `area/11-aiuti-d`)

**Verifica: l'ERS dell'IA è simulato davvero? Sì.** Metodo come l'area 12 per le gomme: per ogni auto e ogni giro, dai pacchetti CarStatus/CarTelemetry/LapData delle registrazioni (batteria, modalità, energia spesa e recuperata nel giro, gas, freno, velocità; giri senza box). Script: non nel repo, ripetibile con `Parser` e `read_recording`.

| | Bahrain `20261202-124004` | Losail e Abu Dhabi `20261203-212201` |
|---|---|---|
| auto IA / giri puliti | 19 / 94 | 20 / 252 |
| spesa per giro, IA (mediana, 10°-90° percentile) | 2,16 MJ (1,77-2,62) | 1,94 MJ (1,63-2,97) |
| spesa per giro, io | 2,03 MJ (5 giri) | 2,85 MJ (8 giri) |
| recupero per giro, IA / io | 4,41 / 4,26 MJ | 4,03 / 5,83 MJ |
| escursione della batteria nella sessione (mediana IA) | 75 % | 70 % |
| modalità dell'IA | 72 % medio, 8 % sorpasso, 4 % giro lanciato, 16 % nessuna | 82 % medio, 12 % sorpasso, 4 % giro lanciato, 2 % nessuna |
| correlazione tra variazione della batteria e freno / gas / velocità (IA) | +0,35 / -0,43 / -0,30 | +0,19 / -0,24 / -0,12 |
| (io) | +0,46 / -0,60 / -0,47 | +0,12 / -0,18 / -0,13 |

- Nessuna auto ha la batteria ferma. La batteria **scende** col gas a fondo e la velocità, **risale** frenando, con lo stesso segno del pilota e valori più bassi (l'IA sta quasi sempre in "medio" e non usa sorpasso e giro lanciato come noi). Spesa e recupero per giro dell'IA sono dello stesso ordine dei miei.
- Un limite: la variazione della batteria in un giro **non** è recuperato meno speso, né per l'IA né per me (errore mediano 2,0-2,4 MJ; correlazione 0,4-0,5 per l'IA, 0,8-1,0 per me). I contatori del gioco non sono il bilancio della batteria: per i consigli si usano sempre la **batteria** e i contatori presi separatamente, mai la loro differenza.
- **Conseguenza**: gli avvisi di battaglia contro l'IA restano accesi (`AI_ERS_SIMULATED = True` in `aids/ers.py`; se un giorno una verifica dicesse il contrario, basta metterlo a `False` e l'avviso tace contro le auto IA e le risposte lo dicono; online con avversari umani restano comunque). Per prudenza l'avviso scatta solo con 20 punti di batteria in più di distanza.

**Fatto D1 — ERS degli altri** (scritto e provato con test; **non provato dal vivo**):

- `core:` `CarState.ers_deployed_lap_mj` e `ers_harvested_lap_mj` (megajoule dalla linea, recuperato = MGU-K + MGU-H; `None` se il gioco non li dà). Valorizzati da `telemetry/state.py` per ogni auto (già nel CarStatus), documentati in `docs/CONTRACTS.md`. Nessun significato di campi esistenti cambia.
- Strumento `ers_of` (`aids/tools.py`): batteria, modalità e MJ del giro di un pilota, di una squadra o mio; senza `who`, io contro l'auto davanti e dietro con "most_battery"; con dati nascosti (online) una nota e `null`, nessun numero inventato.
- Evento `ers.rival_more_battery.{ahead,behind}` (aiuto `ers`): un'auto entro 1,5 s con almeno 20 punti di batteria più di me; una volta, di nuovo solo dopo che il vantaggio è sceso sotto 8 punti (isteresi).
- Nuova riga della tabella `[aids.ers]` (tre colonne, livelli come le altre; **prova a tempo spenta** di default).

**Fatto D2 — piano ERS**:

- `aids/ers.py` (`make_plan`, `plan_from_library`): dai giri puliti propri della pista nella libreria (almeno 3, al massimo 12), con la mappa stabile dell'area 13 e la mappa dell'energia del coach (`coach/energy.py`). Per ogni tratto (curva più rettilineo che segue): metri a gas pieno (rettilineo se almeno 250 m), spesa massima e mediana, recupero, batteria all'inizio. **Qualifica**: si spende tutta l'energia ammessa (4 MJ) nei rettilinei più lunghi, in ordine, finché ci sta (al massimo 4); **gara**: bilancio sul giro (si spende al più quello che si recupera, meno 0,4 MJ di riserva per attaccare e difendere) e "in difesa arriva al rettilineo principale con almeno X per cento". I livelli di batteria (a passi del 5 %) camminano lungo il giro con spesa e recupero misurati. Recupero = il gruppo di curve consecutive che recuperano di più ("recupera dalla 11 alla 13").
- Senza dati la risposta lo dice e non inventa: meno di 3 giri puliti, nessun giro con batteria, **energia non simulata nei giri salvati** (la prova a tempo a Spa: batteria ferma e contatori a zero).
- Strumento `coach_energy_plan` (`aids/tools.py`), parametro facoltativo `mode` (qualifying o race; se manca dalla sessione). Dà i numeri e la forma corta delle curve; le frasi le dice il modello.
- Radio, con l'aiuto `ers` acceso (non in prova a tempo): il piano **una volta** a inizio sessione (una riga per modo, una per rettilineo, il recupero e, in gara, la difesa); un promemoria breve ("Poca batteria per la 6: sei al 40 per cento, il piano dice 70") quando, a 150 m da un rettilineo del piano, la batteria è 15 punti sotto il livello previsto; una volta per passaggio (si riarma quando ti allontani). Priorità: piano NORMAL, promemoria HIGH, avviso sul rivale NORMAL; passano tutti dal filtro della tabella e le precedenze della radio (bip, poi CRITICAL) non cambiano. Testi in `catalog/{it,en}/aids.toml`.
- Domande della valutazione (`muretto ask eval`, scenario `ers`): "Quanto ERS ha Verstappen?", "Chi ha più batteria tra me e chi mi sta dietro?", "Come uso l'ERS su questa pista?", "Qual è la strategia per la batteria per questa gara?". **Non girate con un modello vero** (servono le chiavi e Filippo): i test controllano solo che gli strumenti rispondano.

**Lunghezza degli schemi degli strumenti** (test `test_the_schemas_stay_small`): prima della fase D 5403 caratteri su 5500; con i due strumenti nuovi sarebbero stati 5749. **Il limite non è stato toccato**: ho accorciato le descrizioni di 12 strumenti (`driver`/`events`/`sectors`/`WHO`, `compare_options`, `energy`, `game_strategy`, `coach_lap_losses`, `coach_tyres`, `coach_energy`, `coach_setup`, `coach_corner_detail`, `corner_info`, `engineer_talk`; stessi significati, meno esempi) e ora sono 5478: +75 caratteri in tutto, circa +20 token a ogni domanda. Le descrizioni accorciate stanno in file di altre aree (coach, engineer, conversation): solo testo, nessuna logica; da riguardare con le loro aree.

**Non fatto / non provato**: il piano e il promemoria su un giro vero con la batteria vera (le prove sono su giri costruiti); nessun giro reale con tutte le curve e l'energia nei test; le domande con un modello vero; Windows. Il piano non conosce il vento, il traffico, né dove si sorpassa davvero: è un bilancio dei **tuoi** giri puliti, non un ottimo; in qualifica con pochi giri (3-4) i livelli sono di massima.

**Da provare dal vivo (Filippo)**: 1) in gara o qualifica su una pista con almeno 3 giri puliti salvati, a inizio sessione senti il piano (e controlla che i rettilinei e le curve siano quelli giusti); 2) arriva a un rettilineo con la batteria bassa: un promemoria; 3) con un'auto IA vicina con molta più batteria di te: l'avviso una volta; 4) chiedi le quattro domande.

**Dubbi aperti**: (1) soglia dell'avviso sul rivale (20 punti) e del promemoria (15): da tarare; (2) in gara il piano vale quanto le tue gare passate: se le hai guidate con la batteria quasi sempre "media", i livelli non sono quelli di un giro lanciato.

## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**:
- La fase D (ERS) è in `main` (PR #37: la #35 era finita su un ramo e non in `main`).
- Il piano batteria è un discorso solo, 12 secondi dopo l'inizio; prima ne scadeva la metà.
- Promemoria batteria: solo in gara, dopo il piano, non al primo né all'ultimo giro, non con SC/VSC, al massimo uno ogni 4 giri. Batteria dei rivali: al massimo una ogni 3 giri, con il nome scritto bene.

**Da fare**: provare dal vivo se i limiti sono giusti; "Utente davanti" resta quando il gioco non dà il nome.
