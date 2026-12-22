# Area 1 — Telemetria e simulatore

**Obiettivo**: trasformare i pacchetti UDP di F1 25 in un `RaceState` affidabile, e poter provare tutto senza accendere la console.

**Dipende da**: area 0.

## Cosa costruire

- **Ricevitore UDP** su porta configurabile (predefinita 20777), in ascolto su tutte le interfacce. Deve reggere sia la Xbox che manda dalla rete locale, sia il gioco su PC che manda a `127.0.0.1`.
- **Parser** dei pacchetti nel formato 2025. Struttura pronta ad accogliere il formato 2026 del Season Pack. Pacchetti sconosciuti o malformati vengono scartati con un contatore, senza fermare nulla.
- **Costruttore dello stato**: unisce i pacchetti in `RaceState` e lo pubblica su `state.updated` poche volte al secondo. Calcola quello che il gioco non dà direttamente: età delle gomme, storia dei tratti e delle soste per ogni auto, storia dei giri del pilota, auto davanti e dietro.
- **Eventi di gioco** dal pacchetto eventi, pubblicati su `game.event`. Il tasto UDP Action diventa `udp_action` e, per l'azione configurata come "parla", `ptt.pressed` e `ptt.released`.
- **Cambio di sessione**: riconoscere inizio, fine, riavvio e flashback, e ripulire lo stato di conseguenza.
- **Registratore** dei pacchetti grezzi su file e **riproduzione** a velocità variabile (`muretto replay`).
- **Simulatore** (`muretto sim`): genera una gara finta mandando veri pacchetti UDP, con almeno uno scenario che include safety car, pioggia, soste e pressioni del tasto.
- Pagina di aiuto nel README su come impostare la telemetria nel gioco.

## Fuori dallo scopo

Qualunque giudizio sulla gara (area 2). Lo stato descrive, non consiglia.

## Da riusare

- Classi dei pacchetti di Pits n' Giggles (MIT).
- Simulatore di engenheiro (MIT) come base, tradotto e adattato.
- Specifica UDP ufficiale di EA come riferimento.

Vedi `docs/SOURCES.md` per le regole.

## Fatto quando

- `muretto sim` più `muretto run` mostrano a schermo uno stato corretto per tutta la gara simulata.
- Test su pacchetti registrati per ogni tipo di pacchetto usato.
- Il tasto simulato produce `ptt.pressed` e `ptt.released`.
- Prova vera: una gara breve sulla Xbox di Filippo, registrata su file, con posizione, distacchi, gomme e meteo che corrispondono a ciò che si vede in gioco. Quel file entra tra i dati di prova.
- Nessun errore se arrivano pacchetti di un'altra sessione o se la rete perde pacchetti.

## Impostazioni del gioco da documentare

UDP Telemetry: On. Broadcast Mode: Off. IP Address: quello del computer con muretto (`127.0.0.1` se è lo stesso PC). Port: 20777. Send Rate: 20 o 30 Hz. Format: 2025. Your Telemetry: Public, se si vuole che l'altro veda i propri dati.

## Decisioni aperte

Chiuse il 14 novembre 2026 con Filippo:

- `state.updated` si pubblica 5 volte al secondo (`telemetry.publish_hz`). Eventi di gioco e tasto partono subito.
- Il formato 2026 si predispone soltanto: lo smistamento è per `packet_format`.
- Il parser lo scriviamo noi con `struct` della libreria standard seguendo la specifica EA; Pits n' Giggles serve solo da confronto. Il simulatore si riscrive prendendo le idee da engenheiro, senza tradurlo. Quindi niente codice copiato e niente voci in `THIRD_PARTY_NOTICES.md`, salvo ripensamenti.
- Le chiavi nuove di `[telemetry]` (`publish_hz`, `ptt_action`, `recordings_directory`) stanno in `core`, con commit `core:`.

## Piano a passi

Approvato da Filippo il 14 novembre 2026.

1. Ricevitore UDP e registratore, comando `muretto record`. **Fatto.**
2. Prima registrazione vera dalla Xbox (la fa Filippo). Anticipata rispetto alla scheda perché il parser nasca su dati veri. **Fatto.**
3. Parser del formato 2025: intestazione, Session, LapData, Event, Participants, CarTelemetry, CarStatus, CarDamage, SessionHistory, FinalClassification. Gli altri pacchetti riconosciuti e ignorati. **Fatto.**
4. Costruttore dello stato: `RaceState` su `state.updated`, tratti e soste per ogni auto, storia dei giri del pilota, età delle gomme quando il gioco non la manda. **Fatto.**
5. Eventi di gioco e tasto: `GameEvent`, `udp_action`, `ptt.pressed` e `ptt.released`. **Fatto.**
6. Cambio di sessione: inizio, fine, riavvio, flashback, pacchetti di un'altra sessione, buchi di rete. **Fatto.**
7. `muretto replay <file> --speed N`. **Fatto.**
8. `muretto sim` con veri pacchetti UDP e uno scenario con safety car, pioggia, soste e tasto. **Fatto.**
9. Chiusura: `create_module`, vista a schermo durante `muretto run`, pagina del README, prova con una gara vera, file di prova in `tests/data/`. **Fatto, tranne la prova con una gara vera seguita dal vivo.**

## Registro

Aggiornato il 14 novembre 2026, ramo `area/01-telemetria` (non ancora pubblicato su GitHub).

**Fatto** (provato su macOS, Python 3.12.13, e con la Xbox vera; non ancora provato su Windows):

- `core`: tre chiavi nuove in `[telemetry]`, con `CONTRACTS.md` e `config.example.toml` aggiornati.
- `telemetry/receiver.py`: `UdpReceiver`, passa ogni pacchetto a una funzione con il tempo di arrivo, tiene i contatori, non si ferma se la funzione fallisce.
- `telemetry/recording.py`: file di registrazione (`.murec`, oppure `.murec.gz` compresso). `RecordingWriter` scrive, `read_recording` rilegge. Un file troncato si legge fino all'ultimo pacchetto completo.
- `telemetry/record.py`: comando `muretto record [-o FILE] [--duration SECONDI]`. Scrive in `recordings/<data>-<ora>.murec.gz`, mostra l'avanzamento e alla fine i pacchetti contati per tipo. Senza pacchetti esce con errore, spiega le impostazioni del gioco e non lascia file.
- README: sezione "Recording a session" con le impostazioni del gioco.
- Registrazione vera del 14 novembre 2026: Silverstone, qualifica breve più sette giri di gara con una sosta, 131040 pacchetti in 15 minuti, formato 2025, gioco 1.26. Il file intero (36 MB) resta in `recordings/` sul Mac di Filippo, fuori da git. La versione ridotta è `tests/telemetry/data/silverstone_quali_race.murec.gz` (1,4 MB, 8870 pacchetti), fatta con `make_sample.py` nella stessa cartella; il `README.md` lì accanto dice cosa contiene.
- `telemetry/packets.py`: parser del formato 2025. `Parser().parse(dati)` restituisce un pacchetto oppure `None` e conta gli scarti (`ParserStats`). Legge Session, LapData, Event, Participants, CarTelemetry, CarStatus, CarDamage, SessionHistory, FinalClassification; gli altri sono contati come ignorati. I record tengono i numeri del gioco così come sono: la traduzione nei tipi di `core` è del passo 4. Ogni record dichiara la sua disposizione binaria accanto ai campi, e la stessa dichiarazione serve a scrivere i pacchetti (servirà al simulatore).
- `telemetry/gamedata.py`: tabelle che traducono i numeri del gioco nei tipi di `core` (meteo, mescole, stati, squadre, piste). Un numero che non è in tabella diventa `None`.
- `telemetry/state.py`: `StateBuilder`. `feed(pacchetto, tempo)` lo aggiorna, `snapshot()` restituisce un `RaceState` oppure `None` se non c'è abbastanza da descrivere (nessuna sessione, nessuna auto del pilota, spettatore). Ricava da solo i tratti di gomme di ogni auto e la storia dei giri del pilota; se muretto parte a gara iniziata recupera giri e tratti precedenti dalla storia che manda il gioco, lasciando `None` usura e carburante che non ha visto. A ogni `session_uid` nuovo riparte da zero.
- `telemetry/module.py`: `TelemetryModule`, collegato con `create_module`. Riceve, interpreta, aggiorna lo stato e lo pubblica su `state.updated` a `publish_hz`, solo se è arrivato qualcosa di nuovo. `muretto run` ora lo avvia e resta in ascolto (a schermo non mostra ancora nulla: è il passo 9).
- `telemetry/events.py`: `EventTranslator` trasforma i pacchetti evento in `GameEvent`. Il modulo li pubblica su `game.event` appena arrivano e, per l'azione configurata in `ptt_action`, pubblica anche `ptt.pressed` e `ptt.released`. Il contenuto di `data` per ogni tipo è in `CONTRACTS.md`, sezione 2.
- Seconda registrazione vera, un minuto a Spa con UDP Action 1 e 2 assegnate alla levetta destra: i bit dei tasti corrispondono alla specifica, e le sei pressioni dell'azione 1 (due tenute per circa 3,5 secondi) diventano sei coppie premuto/rilasciato. È nei dati di prova come `udp_actions.murec.gz` (29 kB).
- Cambio di sessione, in `state.py` e `module.py`:
  - una sessione nuova (`session_uid` nuovo) azzera lo stato e pubblica `session.started` al primo pacchetto Session, con il suo `SessionInfo`;
  - `session.ended` parte una volta sola: all'evento di fine sessione del gioco, oppure quando arriva la sessione successiva senza che la precedente abbia salutato. Alla chiusura vengono rilasciati i tasti ancora premuti, quindi parte anche `ptt.released`;
  - i pacchetti con `session_uid` 0 (menu) non appartengono a nessuna sessione, tranne i tasti, che funzionano sempre;
  - i pacchetti di una sessione già lasciata vengono scartati e contati (`stale_packets`);
  - flashback e riavvio: se l'orologio di sessione torna indietro di più di un secondo, lo stato dimentica i giri e i tratti di gomme annullati. Un evento di inizio sessione per la sessione già in corso è un riavvio: stato azzerato, `session.ended` e di nuovo `session.started`.
- `telemetry/replay.py`: comando `muretto replay FILE [--speed N] [--start SECONDI] [--host H] [--port P]`. Rimanda i pacchetti via UDP con le pause originali, senza accumulare ritardo. Provato davvero: `muretto run` in un terminale e la gara di prova rimandata a 50x nell'altro, 8870 pacchetti spediti e 8870 ricevuti, nessuno scartato.
- `packets.encode(pacchetto)`: il contrario del parser. Sui pacchetti veri, codificare e rileggere restituisce lo stesso pacchetto.
- `src/muretto/sim/`: `race.py` è il modello della gara (deterministico: stesso seme, stessa gara), `encode.py` lo traduce in pacchetti, `command.py` è `muretto sim [--laps N] [--speed N] [--seed N] [--host H] [--port P]`. Copione: partenza, contatto e ritiro al giro 3 con safety car fino a fine giro 5 (metà gruppo, pilota compreso, si ferma), penalità di 5 secondi al giro 6, pioggia poco dopo metà gara con sosta di tutti per le intermedie, tasto "parla" ai giri 2 e 9 e un altro tasto al giro 6, bandiera a scacchi, classifica finale. Scritto da zero: da engenheiro non è stato preso codice.
- `telemetry/monitor.py`: durante `muretto run` il log mostra ogni 5 secondi una riga con giro, posizione, distacchi, gomme, carburante e meteo, e una riga per ogni evento. È una vista di servizio, non la dashboard.
- Prova insieme: `muretto run` in un terminale e `muretto sim --speed 25` nell'altro, 5111 pacchetti spediti e 5111 ricevuti, lo stato a schermo segue safety car, soste e pioggia fino alla bandiera a scacchi.
- README: impostazioni del gioco, come guardare una gara, registrare, riprodurre.
- Verifica sulla gara vera: tutte le dimensioni dei pacchetti corrispondono, nessuno scarto su 131040 pacchetti, e i valori tornano con quello che Filippo ha fatto (secondo in qualifica in 1:29.905, partenza dalla seconda casella con le morbide, sosta a fine giro 5, due giri con le medie).

Per verificare:

```
uv run pytest                 # 195 test, circa 12 secondi
uv run ruff check . && uv run ruff format --check .
uv run muretto record         # poi Ctrl+C
uv run muretto run            # in un terminale...
uv run muretto sim --speed 10 # ...e questo in un altro: gara simulata
uv run muretto replay tests/telemetry/data/silverstone_quali_race.murec.gz --speed 20   # ...e questo in un altro
```

**Manutenzione** (ramo `maint/prima-passata`):

- `test_the_talk_button_becomes_ptt_pressed_and_released` era segnalato instabile. Non sono riuscito a riprodurre il guasto (0 fallimenti su 100 esecuzioni, anche con la CPU sotto carico), quindi la causa è dedotta dal codice: il test mandava i datagrammi a raffica senza controllare che arrivassero e poi aspettava un tempo fisso per gli eventi. Ora l'invio aspetta la conferma di ogni gruppo di 20 e il test aspetta il numero di voci attese invece di una pausa. Se ricompare, il sospetto passa alla CI di Windows o macOS.
- Pacchetto TyreSets (231 byte): `packets.py` lo legge (`PacketTyreSets`, 20 treni per vettura) e lo codifica, `state.py` ne fa `CarState.tyre_sets` per il pilota. Il gioco manda i treni di **una vettura alla volta, a rotazione**: sulla registrazione intera di Silverstone il pilota ne riceve uno ogni 20 pacchetti circa (827 volte), ma la versione ridotta in `tests/telemetry/data/` non ne contiene nessuno del pilota (solo di altre vetture). Per questo `tyre_sets` è `None` finché non ne arriva uno, e il test del pilota rimette a mano l'indice della vettura su un pacchetto vero.
- `CarState.tyre_damage_pct`, dal campo `tyresDamage` di CarDamage, per ogni vettura che non nasconde i dati. **Attenzione**: in tutti i 8273 pacchetti della registrazione intera, e in quelli della seconda, `tyresDamage` è uguale all'usura arrotondata (16, 7, 8, 5 a fine gara, come `wear_pct`). Su una gara pulita non distingue una foratura da un'usura alta; non ho nessuna registrazione con una foratura, quindi non so cosa faccia il gioco in quel caso. Una regola che lo legga come "foratura" va provata prima su dati veri.
- `lifeSpan` di TyreSets scende col consumo (12, 10, 8 sul treno montato): sono i giri rimasti, non quelli fatti. Il campo si chiama `life_left_laps`.
- Il simulatore (`sim/`) non manda ancora TyreSets: nelle gare simulate `tyre_sets` resta `None`.
- Verifica: `uv run pytest tests/telemetry` (test su `silverstone_quali_race.murec.gz`: lettura, ricodifica byte per byte, stato).

**Spegnimento automatico** (11 dicembre 2026, richiesta di Filippo, modifica minima fatta dall'area 0): `ReceiverStats.last_packet_awake` registra l'istante di ogni pacchetto sull'orologio che conta anche il sonno (`muretto/clock.py`); lo legge `muretto/idle.py`. Nei menu arrivano solo pacchetti Event e Session History con `session_uid` 0, vedi il Registro dell'area 0.

**Da fare**, in ordine:

1. Registrare una gara online con `muretto record` (non `run`): serve per decidere come trattare i nomi nascosti e per verificare i dati limitati degli altri piloti. Vedi "Prova dal vivo" qui sotto.
2. Registrazione breve con un flashback e un "riavvia sessione", per verificare il passo 6.
3. Provare su Windows (la CI gira anche lì, ma `record`, `replay`, `sim` e `run` non sono mai stati lanciati a mano su Windows).
4. Aprire la pull request verso `main`.

**Prova dal vivo del 14 novembre 2026** (Filippo, Xbox, gara online a Baku: qualifica breve più 5 giri, `muretto run` acceso dall'inizio alla fine):

- Ha retto tutta la sessione: 108935 pacchetti ricevuti, nessuno malformato o sconosciuto. Qualifica e gara riconosciute, cambio di sessione pulito, tasti UDP Action 1 e 2 visti anche nella lobby, `chequered flag` arrivato al traguardo. Dopo la bandiera il numero del giro resta fermo (5/5), come nel simulatore.
- Esiste solo il log, non i pacchetti: quello che segue è dedotto dalle righe a schermo.
- **Nomi nascosti**: quasi tutti gli altri piloti arrivano con lo stesso nome generico ("Utente"), quindi nelle righe non si distinguono. Va deciso cosa mettere in `driver_name` in quel caso (proposta: `None`, e chi parla usa la squadra o il numero). Serve una registrazione per vedere quale campo del gioco lo segnala.
- **Sorpassi in qualifica**: il gioco mandava decine di eventi di sorpasso mentre cambiava la classifica dei tempi. Ora `overtake` viene pubblicato solo in gara.
- **Penalità**: decine di eventi a pilota, quasi tutti senza tempo: sono avvisi e giri annullati. Ora `data` ha `penalty` in chiaro per distinguerli. La tabella viene dalla specifica; su dati veri è confermato solo `retired`.
- **Safety car "none"**: il gioco manda un evento safety car con stato `none` e fase `resume_race` all'inizio delle sessioni e poco dopo la partenza. Passa così com'è; è scritto nei contratti che non è una safety car.
- Filippo conferma che posizione e distacchi nelle righe corrispondevano a quelli del gioco.
- Non verificabile dal log: i dati limitati degli altri piloti.

**Criteri "Fatto quando"**: tutti soddisfatti. `sim` più `run` mostrano lo stato per tutta la gara simulata; ogni tipo di pacchetto usato ha test su pacchetti registrati; il tasto simulato (e quello vero) produce `ptt.pressed` e `ptt.released`; la gara vera registrata è nei dati di prova e una gara online è stata seguita dal vivo con valori corrispondenti; pacchetti di altre sessioni e pacchetti persi non danno errori. Nota: la gara registrata nei dati di prova è quella di Silverstone contro l'IA, non quella online seguita dal vivo, di cui esiste solo il log.

**Dubbi aperti**:

- L'ultimo giro di gara: quando il pilota taglia il traguardo finale lo stato prende il tempo dalla storia che manda il gioco. Nel simulatore funziona; su una gara vera finita non è mai stato visto.
- Il simulatore è volutamente semplice (niente doppiati, niente bandiera rossa, niente safety car virtuale, una sola pista). Se le aree 2 e 3 hanno bisogno di altri copioni, si aggiungono in `sim/race.py`.

- Flashback e riavvio non sono mai comparsi in una registrazione vera. I test li simulano rimandando un pezzo della gara vera con l'orologio che torna indietro, e il risultato finale coincide con la gara normale; ma come si comporta davvero il gioco (se l'orologio torna indietro, se il riavvio cambia `session_uid`) viene dalla specifica. Serve una registrazione breve con un flashback e un "riavvia sessione".
- Non c'è un controllo sui pacchetti arrivati fuori ordine dentro la stessa sessione: su una rete di casa è raro e l'effetto è una fotografia vecchia per un ventesimo di secondo. L'ho lasciato fuori apposta, perché il contatore dei fotogrammi del gioco riparte da zero a fine sessione e un filtro su quello rischierebbe di scartare pacchetti buoni.

- Eventi mai visti in una registrazione vera, tradotti seguendo la specifica: safety car, bandiera rossa, bandiera a scacchi, DRS disattivato, penalità a tempo. Servirebbe una gara finita, meglio se con una safety car.
- I codici di penalità, infrazione e motivo del ritiro passano come numeri (`*_code`). Se l'area 2 ne ha bisogno in chiaro va aggiunta una tabella, da verificare sulla specifica.
- Sessione sprint: nel formato 2025 non ho trovato un tipo di sessione che distingua la gara sprint dalla gara. Finché non si chiarisce, `SessionType.SPRINT` non viene mai prodotto.
- La mescola vera "C0" del gioco non esiste in `ActualCompound`: oggi diventa `None`. Da aggiungere ai contratti solo se serve.
- Dati limitati online ("Your Telemetry" su Restricted): per le auto degli altri con quel segno lo stato mette `None` su gomme, carburante, energia, danni e temperature, e tiene posizione, tempi, distacchi e soste. La regola viene dalla specifica; non è verificata su una gara online vera.
- Distacchi: fuori dalla gara sono `None`. In gara, uno zero del gioco per un'auto che non è in testa diventa `None` (succede mentre l'auto è ai box). Per i doppiati non ho ancora dati veri.
- Fuori dalla gara `total_laps` e `grid_position` sono `None`, perché il gioco manda valori senza significato (1 e 255).
- Tratti di gomme: se il cambio avviene dopo il traguardo (come a Silverstone) il tratto nuovo comincia dal giro in corso; se avviene prima del traguardo comincia dal giro dopo. Il secondo caso è scritto ma non verificato su una pista vera con i box prima della linea.
- Nomi delle piste e delle squadre: solo Silverstone e le dieci squadre di F1 sono verificate sui dati veri; il resto della tabella delle piste viene dalla specifica.

- `RaceState.player` è obbligatorio. Per ora l'idea è non pubblicare lo stato finché il pilota non c'è (menu, spettatore). Da confermare guardando la registrazione vera.
- `SessionInfo.flag`: il gioco non dà una bandiera unica di pista. L'idea è usare la bandiera mostrata al pilota più l'evento di bandiera rossa.
- La gara vera che entra nei dati di prova va tagliata e compressa per restare sotto qualche MB (`recordings/` è escluso da git, il file andrà in `tests/data/`).

**Richieste ad altre aree**:

- Area 0: ho toccato `tests/test_cli.py` con un commit a parte. Il test "`run` senza moduli esce subito" dava per scontato che nessuna area avesse un modulo; ora che la telemetria ne ha uno restava in ascolto per sempre. Adesso finge che non ci siano moduli.
- Area 0: ho toccato una seconda volta `tests/test_cli.py`, sempre con un commit a parte. Il test dei comandi "non ancora disponibili" elencava `sim` e `replay` per nome; ora usa un comando inventato, così non si rompe ogni volta che un'area ne consegna uno.
- Area 0: se la porta UDP è occupata, `muretto run` scrive un errore chiaro nel log ma poi mostra anche la traccia Python, perché `cmd_run` non intercetta l'errore di avvio di un modulo. Sarebbe meglio un messaggio e un codice d'uscita 1.

**Note per chi riparte**:

- Il `flag` di `SessionInfo` è la bandiera mostrata al pilota. La bandiera rossa arriva come evento `red_flag`.
- Il gioco manda i tasti solo quando cambiano. Se si perde il pacchetto del rilascio, `ptt.released` non parte: l'area 4 deve darsi una durata massima di ascolto (scritto anche in `CONTRACTS.md`). Alla fine di una sessione i tasti premuti vengono rilasciati comunque.
- Il gioco manda `retirement` per il pilota anche quando esce da una sessione (visto due volte nella registrazione): non è un ritiro vero.
- Cose viste nei dati veri:
  - `num_active_cars` non dice quali posti sono in uso: dopo un ritiro scende a 19 ma il pilota resta all'indice 19. I posti vuoti si riconoscono da `result_status` 0 in LapData.
  - Un'auto ritirata (`result_status` 7) conserva la sua posizione.
  - Tra una sessione e l'altra arrivano pacchetti con `session_uid` 0, e FinalClassification viene mandato più volte.
  - Una sessione nuova si annuncia prima con i pacchetti dei tasti (circa 7 secondi prima), poi con l'evento di inizio e i pacchetti di stato insieme.
  - Dopo l'evento di fine sessione il gioco continua a mandare pacchetti con lo stesso `session_uid` (i risultati), con il contatore dei fotogrammi ripartito da zero e l'orologio saltato in avanti.
  - In SessionHistory il tratto di gomme concluso aveva `end_lap` 4 mentre la sosta è stata a fine giro 5: non fidarsi di quel campo senza confrontarlo con i giri.
  - Il tempo della sosta finisce nel primo settore del giro di uscita.
  - In qualifica `grid_position` è 255 e i distacchi sono 0.
  - `grid_position` in LapData parte da 0 (la pole è 0), mentre `car_position` parte da 1: nel passo 4 va sommato 1. Scoperto perché Filippo ha fatto notare che era partito secondo e non primo. Da controllare lo stesso campo in FinalClassification quando ci sarà una gara finita.
  - Dopo una sosta anticipata la posizione crolla (qui da 2 a 20) e risale da sola quando si fermano gli altri: è la posizione vera in pista, non quella "a parità di soste".
  - SessionHistory manda un'auto per pacchetto, a turno: ogni auto circa una volta al secondo.
- Leggere l'intera registrazione (131040 pacchetti) richiede circa 4 secondi.

- `record.py` legge dall'intestazione solo formato (byte 0-1) e tipo di pacchetto (byte 6), per il riepilogo. Il parser vero arriva al passo 3 e la disposizione dei campi va controllata sulla specifica EA, non a memoria.
- Per provare `muretto record` da uno script, il Ctrl+C va mandato con `signal.SIGINT` da Python: un processo lanciato in background dalla shell lo ignora.

## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**: `muretto replay <registrazione> --check --out <cartella> [--laps <cartella>]` passa una registrazione a tutti i moduli con un orologio simulato, senza rete, audio né modello, e scrive per ogni sessione eventi creati, detti e scartati per tipo, testi con giro e ora, errori (`src/muretto/sim/check.py`). Le sei registrazioni girano in circa 3 minuti. La libreria dei giri viene copiata, mai toccata.

**Da fare**: niente.
