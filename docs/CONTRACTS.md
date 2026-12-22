# Contratti tra i moduli

Questo file descrive i tipi e le interfacce che i moduli si scambiano. L'area 0 li ha realizzati in `src/muretto/core/`: **il codice è la fonte di verità**, questo file ne è il riassunto. Chi cambia il codice aggiorna anche questo file, nella stessa modifica.

| Cosa | Dove |
|---|---|
| Tipi (sezioni 1-4, 13 e 14) | `core/types.py` |
| Interfacce (sezione 7) | `core/interfaces.py` |
| Bus (sezione 8) | `core/bus.py` |
| Configurazione (sezione 10) | `core/config.py` |
| Catalogo frasi (sezione 6) | `core/catalog.py`, frasi in `src/muretto/catalog/` |
| Agganci per le aree (sezione 11) | `app.py`, `cli.py` |
| Oggetti finti per i test (sezione 12) | `core/testing.py` |

Regole generali:

- I tipi sono immutabili (dataclass `frozen`). Chi riceve uno stato non lo modifica.
- Un dato mancante è `None`, mai uno zero inventato. Le regole devono reggere i `None`.
- Unità sempre nel nome o nel commento: `_s` secondi, `_ms` millisecondi, `_m` metri, `_kph` km/h, `_kg` chili, `_pct` percentuale da 0 a 100, `_c` gradi Celsius, `_laps` giri.
- Ogni `timestamp` è tempo Unix in secondi, preso alla ricezione del dato.
- I valori per ruota usano il tipo `Wheels` (`front_left`, `front_right`, `rear_left`, `rear_right`, più `max` e `min`), così nessuno deve ricordare l'ordine del gioco.
- I valori a scelta chiusa sono enum (`SessionType`, `Weather`, `SafetyCarStatus`, `Flag`, `PitStatus`, `ResultStatus`, `VisualCompound`, `ActualCompound`, `ErsMode`). Per `safety_car` e `flag`, `None` vuol dire "non ancora noto", il valore `none` vuol dire "noto, nessuna".
- Nomi in inglese nel codice.

## 1. RaceState

Fotografia coerente della sessione, prodotta solo da `telemetry`.

**SessionInfo**
- `session_uid`, `session_type` (practice, qualifying, sprint, race, time_trial, unknown)
- `track_id`, `track_name`, `track_length_m`
- `total_laps`, `time_left_s`
- `weather_now`, `track_temp_c`, `air_temp_c`
- `forecast`: lista di campioni (`minutes_ahead`, `weather`, `rain_probability_pct`, `track_temp_c`, `air_temp_c`)
- `safety_car` (none, full, virtual, formation), `flag` (none, yellow, red, …)
- `pit_speed_limit_kph`, `is_online`, `packet_format`
- `qualifying_part` (1-3 in qualifica e sprint shootout, `None` altrove e nei formati brevi), `one_shot_qualifying` (`True` nel formato a giro singolo, `False` nelle altre qualifiche, `None` fuori dalla qualifica)
- strategia del gioco: `pit_window_ideal_lap`, `pit_window_latest_lap` (giri di gara della finestra di sosta che il gioco indica) e `pit_rejoin_position` (dove il gioco dice che il pilota rientra). `None` quando il gioco manda 0: nessuna finestra, per esempio dopo la sosta o in una prova a tempo

**CarState** (uno per vettura; `player` è la vettura del pilota)
- identità: `index`, `driver_name`, `team`, `is_player`, `is_ai`
- gara: `position`, `grid_position`, `current_lap`, `sector`, `lap_distance_m`, `world_x_m`, `world_z_m` (dove sta la vettura in pista, metri del mondo del gioco visti dall'alto; `None` finché non arriva un pacchetto Motion), `result_status`
- tempi: `last_lap_ms`, `best_lap_ms`, `current_lap_ms`, `sector_times_ms` (i settori già conclusi del giro in corso: zero, uno o due valori)
- storia dei giri di ogni auto (dal pacchetto SessionHistory del gioco): `laps` (tupla di `CarLap`: `lap`, `lap_time_ms`, `sector_times_ms` a tre valori con `None` per un settore non cronometrato, `valid`, `sectors_valid`; solo i giri chiusi, dal più vecchio) e `best_sectors_ms` (il miglior tempo di ogni settore della sessione, `None` se sconosciuto). Vuoti se il gioco non dà la storia dell'auto (online un pilota può nascondere i dati). Non confondere con `RaceState.lap_history`, che è dei giri del solo pilota con usura e carburante
- distacchi: `gap_to_leader_ms`, `gap_to_ahead_ms`
- gomme: `compound_visual`, `compound_actual`, `tyre_age_laps`, `wear_pct`, `surface_temp_c`, `inner_temp_c` (gli ultimi tre sono `Wheels`), `tyre_damage_pct` (`Wheels`, 0 = integra), `tyre_sets` (solo `player`: i treni di gomme elencati dal gioco, un `TyreSet` ciascuno con mescola visiva e reale, `wear_pct`, `available`, `fitted`, `life_left_laps`, `usable_laps` (i giri di vita consigliati per la mescola), `lap_delta_ms`, `recommended` (il gioco segna il treno come consigliato per questo tipo di sessione: è la sua strategia); `None` finché non è noto)
- box: `pit_status` (none, pitting, in_pit_area), `pit_stops`, `stints` (per ogni tratto un `Stint`: mescola, `start_lap`, `end_lap`, che è `None` finché il tratto è in corso)
- carburante: `fuel_kg`, `fuel_remaining_laps`
- energia: `ers_store_pct`, `ers_mode`, `drs_allowed`, `ers_deployed_lap_mj` e `ers_harvested_lap_mj` (megajoule spesi e recuperati dalla linea del traguardo, come li conta il gioco; recuperati = MGU-K più MGU-H; `None` se il gioco non li dà). Aggiunti dall'area 11, fase D1
- danni, in percentuale: `front_left_wing_damage_pct`, `front_right_wing_damage_pct`, `rear_wing_damage_pct`, `floor_damage_pct`, `engine_damage_pct`, `gearbox_damage_pct`
- penalità: `penalties_s`, `warnings`, `unserved_drive_through`, `unserved_stop_go`
- guida (solo `player`): `speed_kph`, `throttle` e `brake` (da 0 a 1), `steer` (da -1 a 1), `gear` (-1 retromarcia, 0 folle)

**RaceState**
- `timestamp`, `session: SessionInfo`, `player: CarState`, `cars: tuple[CarState, ...]` ordinati per posizione (chi non ha posizione in fondo)
- `lap_history`: per il pilota, un `LapRecord` per giro concluso (tempo, settori, mescola, usura e carburante a fine giro, posizione)
- comodità: `car_ahead`, `car_behind`, `car_at(position)`

## 2. GameEvent

Evento grezzo del gioco, emesso da `telemetry`: `type`, `timestamp`, `car_index` (se riguarda un'auto), `data`.

Tipi minimi: `session_started`, `session_ended`, `lights_out`, `chequered_flag`, `fastest_lap`, `retirement`, `penalty_issued`, `safety_car`, `red_flag`, `overtake`, `collision`, `drs_enabled`, `drs_disabled`, `udp_action`.

`udp_action` porta `action` (numero da 1 a 12) e `pressed` (vero alla pressione, falso al rilascio).

Contenuto di `data` per tipo, come lo riempie `telemetry`. I campi `*_code` sono i numeri del gioco, non tradotti; un indice d'auto assente è `None`.

| Tipo | `car_index` | `data` |
|---|---|---|
| `session_started`, `session_ended`, `lights_out`, `chequered_flag`, `red_flag`, `drs_enabled` | no | vuoto |
| `fastest_lap` | chi l'ha fatto | `lap_time_ms` |
| `retirement` | chi si ritira | `reason_code`. Il gioco lo manda anche per il pilota quando esce da una sessione |
| `penalty_issued` | chi è punito | `penalty` (in chiaro: `time_penalty`, `warning`, `lap_invalidated`, `drive_through`, `retired`… oppure `None` se il codice è sconosciuto), `penalty_code`, `infringement_code`, `other_car_index`, `time_s`, `lap`, `places_gained` (gli ultimi quattro `None` se non si applicano). Online la gran parte sono avvisi e giri annullati, non penalità vere: guardare `penalty` |
| `safety_car` | no | `status` (`SafetyCarStatus` o `None`), `phase` (`deployed`, `returning`, `returned`, `resume_race` o `None`). Il gioco manda anche `status` `none` con `phase` `resume_race` all'inizio delle sessioni e dopo le partenze: non è una safety car |
| `overtake` | chi sorpassa | `overtaken_car_index`. Pubblicato solo in gara: in qualifica il gioco chiama sorpasso ogni cambio nella classifica dei tempi |
| `collision` | la prima auto | `other_car_index` |
| `drs_disabled` | no | `reason_code` |
| `udp_action` | no | `action`, `pressed` |

Il gioco manda lo stato dei tasti solo quando cambia: se il pacchetto del rilascio si perde in rete, il tasto resta "premuto" fino al cambio successivo. Chi usa `ptt.pressed` deve darsi una durata massima.

## 3. EngineerEvent

Fatto derivato dalle regole di `strategy`. **Contiene dati, non frasi.**

- `type`: identificatore stabile, ad esempio `tyre.wear_high`, `gap.ahead_closing`, `weather.rain_soon`, `pit.window_open`
- `priority`: `CRITICAL`, `HIGH`, `NORMAL`, `LOW`. È un enum ordinabile: il valore più basso è il più urgente, quindi ordinando in senso crescente `CRITICAL` viene per primo
- `data`: valori strutturati (numeri, nomi, mescole)
- `valid_for_s`: dopo quanto il messaggio non ha più senso
- `dedupe_key`: due eventi con la stessa chiave non si ripetono a breve distanza
- `lap`, `timestamp`

La frase si ottiene dal catalogo (sezione 6) usando `type` e `data`.

### Tipi di evento

Elenco dei `type` che le regole di `strategy` producono oggi, con la priorità e le chiavi di `data` (la fonte è `EventSpec` in `src/muretto/strategy/rules/`: `tests/strategy/test_contracts.py` fallisce se questa tabella e il codice non coincidono). Chi aggiunge una regola aggiunge anche la riga qui.

- Una chiave di `data` c'è sempre e non è mai `None`: un evento senza il dato non viene creato.
- Le unità stanno nel nome della chiave (`gap_s`, `wear_pct`, `laps`, `minutes`).
- I valori che sono parole del gioco (`compound`, `wheel`) arrivano come enum o come testo del gioco e la frase li traduce con le tabelle `terms` del catalogo (sezione 6).
- `type` è anche la chiave della frase in `catalog/<lingua>/strategy.toml`.

**Inizio e fine gara**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `race.start` | NORMAL | `compound`, `position`, `total_laps` |
| `race.start_dry` | NORMAL | `compound`, `position`, `total_laps` |
| `race.start_rain` | NORMAL | `compound`, `minutes`, `position`, `total_laps` |
| `race.start_wet` | NORMAL | `compound`, `position`, `total_laps` |
| `race.laps_to_go` | NORMAL | `laps` |
| `race.last_lap` | HIGH | nessuna |
| `race.won` | HIGH | nessuna |
| `race.finished_podium` | HIGH | `position` |
| `race.finished_points` | HIGH | `position` |
| `race.finished` | HIGH | `position` |

**Distacchi e sorpassi**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `gap.ahead_close` | NORMAL | `driver`, `gap_s` |
| `gap.behind_close` | NORMAL | `driver`, `gap_s` |
| `gap.ahead_closing` | NORMAL | `driver`, `gap_s`, `rate_s` |
| `gap.ahead_pulling_away` | LOW | `driver`, `gap_s`, `rate_s` |
| `gap.behind_closing` | NORMAL | `driver`, `gap_s`, `rate_s` |
| `gap.behind_dropping` | LOW | `driver`, `gap_s`, `rate_s` |
| `overtake.made` | LOW | `driver`, `position` |
| `overtake.lost` | NORMAL | `driver`, `position` |

**Gomme**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `tyre.wear` | NORMAL | `wear_pct`, `wheel` |
| `tyre.wear_to_finish` | NORMAL | `finish_pct`, `wear_pct`, `wheel` |
| `tyre.wear_limit_in` | NORMAL | `laps`, `limit_pct`, `wear_pct`, `wheel` |
| `tyre.at_limit` | CRITICAL | `wear_pct` |
| `tyre.overheating_front` | NORMAL | `wheel` |
| `tyre.overheating_rear` | NORMAL | `wheel` |

**Carburante**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `fuel.save` | HIGH | `short_laps` |
| `fuel.on_target` | LOW | nessuna |
| `fuel.plenty` | LOW | `margin_laps` |

**Meteo e cambio gomme**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `weather.rain_soon` | NORMAL | `minutes` |
| `weather.dry_soon` | NORMAL | `minutes` |
| `weather.rain_started` | NORMAL | nessuna |
| `weather.rain_heavier` | NORMAL | nessuna |
| `weather.rain_lighter` | LOW | nessuna |
| `weather.rain_stopped` | NORMAL | nessuna |
| `tyre.crossover_wet` | HIGH | `compound`, `gain_s` |
| `tyre.crossover_dry` | HIGH | `compound`, `gain_s` |

**Safety car e bandiera rossa**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `sc.deployed` | CRITICAL | nessuna |
| `vsc.deployed` | CRITICAL | nessuna |
| `sc.ending` | HIGH | nessuna |
| `vsc.ending` | HIGH | nessuna |
| `sc.green` | HIGH | nessuna |
| `sc.box` | HIGH | nessuna |
| `vsc.box` | HIGH | nessuna |
| `race.red_flag` | CRITICAL | nessuna |

**Penalità e danni**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `penalty.time` | HIGH | `seconds`, `total_s` |
| `penalty.warnings` | NORMAL | `count` |
| `penalty.drive_through` | HIGH | nessuna |
| `penalty.stop_go` | HIGH | nessuna |
| `penalty.drive_through_due` | HIGH | nessuna |
| `penalty.stop_go_due` | HIGH | nessuna |
| `damage.wing` | NORMAL | `damage_pct`, `wing` |
| `damage.wing_box` | HIGH | `damage_pct`, `wing` |
| `damage.floor` | NORMAL | `damage_pct` |
| `damage.engine` | NORMAL | `damage_pct` |
| `damage.gearbox` | NORMAL | `damage_pct` |

**Soste**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `pit.plan_why` | NORMAL | `why` |
| `pit.plan_estimate` | NORMAL | `compound`, `lap` |
| `pit.plan_estimate_none` | NORMAL | `finish_pct` |
| `pit.plan_rain` | NORMAL | `minutes` |
| `pit.plan_inters` | HIGH | (nessuna) |
| `pit.plan_none` | NORMAL | `finish_pct` |
| `pit.plan_one` | NORMAL | `compound`, `lap` |
| `pit.plan_two` | NORMAL | `compound`, `lap`, `second_compound`, `second_lap` |
| `pit.plan_none_vs` | NORMAL | `alt_stops`, `finish_pct`, `gain_s` |
| `pit.plan_one_vs` | NORMAL | `alt_stops`, `compound`, `gain_s`, `lap` |
| `pit.plan_two_vs` | NORMAL | `alt_stops`, `compound`, `gain_s`, `lap`, `second_compound`, `second_lap` |
| `pit.window_open` | NORMAL | `compound`, `lap` |
| `pit.box_now` | HIGH | `compound` |
| `pit.box_now_rejoin` | HIGH | `compound`, `position` |
| `pit.exit_traffic` | NORMAL | `driver` |
| `pit.undercut_risk` | HIGH | `driver` |
| `pit.rival_ahead_pitted` | NORMAL | `driver` |

**Passo**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `pace.personal_best` | LOW | `lap_time` |
| `pace.slower` | LOW | `loss_s`, `sector` |

**Qualifica e prove libere**

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `session.personal_best` | NORMAL | `gap_s`, `lap_time`, `position` |
| `session.fastest` | NORMAL | `lap_time` |
| `session.lap_invalidated` | HIGH | nessuna |
| `session.traffic` | NORMAL | `driver`, `gap_s` |
| `session.minutes_left` | NORMAL | `minutes` |

## 4. RadioMessage

Quello che la radio deve pronunciare.

- `text`, `lang`
- `priority`, `valid_for_s`
- `source`: `rule`, `llm`, `system`
- `interrupts`: se può interrompere un messaggio in corso. Solo `CRITICAL`: con un'altra priorità la creazione del messaggio dà errore

Anti-ripetizione: un `RadioMessage` pubblicato su `radio.message` con `source` `rule` non viene ripetuto se lo stesso testo è stato detto da meno di `repeat_window_s`. Con `source` `llm` o `system` non c'è anti-ripetizione: la risposta al pilota si dice sempre.

## 5. RaceBrief

Riassunto testuale compatto di `RaceState` per il modello linguistico, al massimo circa 600 token. Lo costruisce `conversation` a partire dal solo `RaceState` e dagli ultimi messaggi radio. Non contiene mai telemetria grezza.

## 6. Catalogo delle frasi

- Una cartella per lingua in `src/muretto/catalog/` (`it/`, `en/`), con dentro quanti file TOML si vuole: ogni area che scrive frasi ha il suo file, così due aree in parallelo non toccano lo stesso file. Lo stesso `type` definito in due file è un errore.
- Nel file il nome della tabella è il `type` e `variants` elenca le frasi. I segnaposto usano la sintassi di formato di Python e si riempiono con `data`:

  ```toml
  [gap.ahead_closing]
  variants = ["Sei a {gap_s:.1f} da {driver}.", "{driver} a {gap_s:.1f}."]
  ```

- `Catalog.load()` carica tutto, `catalog.render(type, data, lang)` sceglie una variante diversa dall'ultima usata. Un segnaposto senza valore in `data` è un `CatalogError`.
- **Termini**: alcuni valori di `data` sono parole del gioco in inglese (una mescola, una ruota). Una tabella `[terms.<nome>]`, in qualsiasi file della lingua, le traduce: ad esempio `[terms.compound]` con `soft = "morbide"`. `render()` sceglie la tabella dal nome della chiave: `compound` usa `terms.compound`, e così `new_compound` o `from_compound` (vale la parte finale più lunga, separata da `_`, che ha una tabella). Un valore che manca nella sua tabella è un `CatalogError`, perché la frase direbbe la parola inglese. Gli enum si cercano per `value`. Lo stesso nome di tabella in due file della stessa lingua è un errore; `catalog.terms(lang, nome)` restituisce la tabella. Le parole vanno senza articolo: le preposizioni articolate ("alle", "dalle") le scrive la frase.
- Le frasi delle regole le scrive l'area 2 (`strategy.toml`). I messaggi di sistema li scrive l'area 3 (`system.toml`, che oggi contiene solo `system.radio_check` come esempio).
- `it` è la lingua di riferimento. `catalog.check_languages()` restituisce l'elenco dei problemi: frase mancante in una lingua, frase presente solo fuori da `it`, segnaposto che `it` non usa. Lo stesso per le tabelle di termini e le loro parole. Deve essere vuoto: lo controllano un test di `core` e `muretto doctor`.

## 7. Interfacce a moduli

Definite come `Protocol` in `core`. Ogni implementazione si sceglie dalla configurazione. I metodi sono sincroni e possono bloccare: chi li chiama li esegue fuori dal ciclo principale con `asyncio.to_thread`.

L'audio viaggia come `AudioClip`: `pcm` (bytes, PCM a 16 bit con segno, little-endian, canali alternati), `sample_rate_hz`, `channels`, più `duration_s`.

| Interfaccia | Metodo essenziale | Implementazioni previste |
|---|---|---|
| `TextToSpeech` | `synthesize(text, lang) -> audio` | scelta nell'area 3 |
| `AudioOutput` | `play(audio)`, `stop()`; facoltativi: `measure_latency()` e `latency_s() -> float \| None` (quanto ci mette un suono a farsi sentire, per i bip di frenata) | `local` (area 3), `discord` (area 8) |

| `MicInput` | `start()`, `stop() -> audio` | dispositivo locale (area 4) |
| `SpeechToText` | `transcribe(audio, lang) -> text` | Whisper locale, API (area 4) |
| `LLMClient` | `complete(messages, max_tokens) -> text`, con `messages` nella forma `{"role", "content"}` | compatibile OpenAI con catena di riserva (area 4) |

`stop()` ferma il clip in corso oppure annulla quello che sta per partire: se arriva prima di `play`, il `play` successivo la consuma e ritorna senza suonare. Un clip che finisce da solo scarta le richieste rimaste.

## 8. Bus degli eventi

Bus interno pubblica/sottoscrivi su `asyncio` (`EventBus`). I lavori lenti (sintesi, trascrizione, chiamate di rete) girano fuori dal ciclo principale.

- `unsubscribe = bus.subscribe(topic, handler)`: l'handler può essere una funzione normale o `async` e riceve il contenuto.
- `await bus.publish(topic, payload)`: chiama gli handler uno dopo l'altro, nell'ordine di sottoscrizione, e torna quando hanno finito. Per questo un handler deve essere rapido: il lavoro lento lo sposta in `asyncio.to_thread` o in un proprio task.
- Un handler che solleva un'eccezione viene registrato nel log e non ferma gli altri.
- I nomi degli argomenti sono costanti in `core/bus.py` (`STATE_UPDATED`, `GAME_EVENT`, …): usare quelle, non le stringhe.

| Argomento | Chi pubblica | Contenuto |
|---|---|---|
| `state.updated` | telemetry | `RaceState`, al massimo qualche volta al secondo |
| `game.event` | telemetry | `GameEvent` |
| `engineer.event` | strategy | `EngineerEvent` |
| `radio.message` | radio, conversation | `RadioMessage` da mettere in coda |
| `radio.spoken` | radio | messaggio effettivamente pronunciato |
| `radio.control` | conversation | comando per la radio, una stringa: `repeat` (ripeti l'ultimo messaggio), `mute` e `unmute` (silenzio radio), `less` e `more` (loquacità di un livello in meno o in più per la sessione: essential, normal, full). La radio conferma a voce; un valore sconosciuto finisce nel log e viene ignorato |
| `ptt.pressed`, `ptt.released` | telemetry | tasto "parla", nessun contenuto (`None`) |
| `session.started`, `session.ended` | telemetry | cambio di sessione, con `SessionInfo` |
| `lap.completed` | telemetry | `LapTrace` (sezione 13), uno per auto a ogni giro concluso |
| `coach.summary` | coach | `CoachSummary` (sezione 14), dopo ogni giro del pilota |

## 9. Tasti (UDP Action)

Assegnazione predefinita, modificabile da configurazione. L'azione 1 è `telemetry.ptt_action`; le altre le configura l'area che le usa.

| Azione | Funzione |
|---|---|
| 1 | Parla con l'ingegnere (tenere premuto) |
| 2 | Ripeti l'ultimo messaggio |
| 3 | Riepilogo della situazione |
| 4 | Silenzia o riattiva la radio |

## 10. Configurazione

Un solo file `config.toml` locale, escluso da git. Nella repo c'è `config.example.toml`. Sezioni previste: `[driver]`, `[telemetry]`, `[logging]`, `[strategy]`, `[radio]`, `[audio]`, `[conversation]`, `[llm]`, `[dashboard]`, `[report]`, `[discord]`, `[coach]`, `[aids.*]`. Ogni area aggiunge e documenta le proprie chiavi in `config.example.toml`.

- Il file si cerca in quest'ordine: opzione `--config`, variabile d'ambiente `MURETTO_CONFIG`, `./config.toml`. Se manca valgono i valori predefiniti.
- `core` conosce solo le proprie sezioni: `config.driver` (`name`, `language`, `teammate_name`), `config.telemetry` (`host`, `port`, `publish_hz`, `ptt_action`, `recordings_directory`, `save_recording`, `forward`), `config.logging` (`level`, `directory`).
- `muretto.core.names.apply_names(state, config.driver)` dà lo stato con il nome del pilota da `[driver] name` (se diverso da "Driver") al posto del gamertag e `teammate_name` al posto di "Utente" per il compagno di squadra. Lo stato della telemetria resta quello del gioco: chi parla o risponde lo applica allo stato che riceve.
- Ogni altra area dichiara una dataclass `frozen` nella propria cartella e la legge con `config.section("radio", RadioConfig)`. I valori predefiniti dei campi sono i predefiniti della configurazione, i tipi vengono controllati, una chiave sconosciuta è un errore (di solito è un refuso), e un `__post_init__` che solleva `ValueError` serve per i controlli sugli intervalli. Gli errori sono `ConfigError` con file, sezione e chiave nel messaggio.
- **Segreti**: una chiave il cui nome contiene `key`, `token`, `secret` o `password` è un segreto. `config.secrets()` li raccoglie e il log li sostituisce con `[REDACTED]`. Chiamare le chiavi di conseguenza (`api_key`, `bot_token`). Resta vietato scriverli nel log di proposito.

## 11. Agganci per le aree

Un'area si collega al programma definendo, nel proprio `src/muretto/<area>/__init__.py`, una o entrambe queste funzioni. Non serve toccare `app.py` o `cli.py`.

- `create_module(ctx) -> Module`: restituisce la parte dell'area che gira durante `muretto run`. `ctx` è un `AppContext` con `config`, `bus` e `catalog`. Il modulo ha due metodi: `async start()` (si sottoscrive al bus e avvia i propri task, deve tornare subito) e `async stop()` (li ferma e rilascia dispositivi e porte). I moduli partono nell'ordine telemetry, strategy, aids, radio, coach, engineer, progress, conversation, dashboard, report, panel e si fermano al contrario. Un'area senza `create_module`, o che non si riesce a importare, viene saltata con un avviso.
- `register_cli(subparsers)`: aggiunge sottocomandi a `muretto` con `argparse`. Ogni sottocomando imposta `func` a una funzione che riceve gli argomenti e restituisce il codice d'uscita. `sim` e `replay` hanno un segnaposto che sparisce quando l'area 1 li registra.

L'area `setup` (area 7) ha solo `register_cli` (`muretto setup`, la configurazione guidata) ed è in `CLI_AREAS` ma non in `RUNTIME_AREAS`. Con `muretto run`, `cli.py` abbassa la priorità del processo su Windows (`[system] low_priority`, sezione letta da `setup.config.SystemConfig`) e `muretto doctor` aggiunge i controlli di `setup.doctor`. Sempre in `muretto run`, `[system] idle_shutdown_min` (60; 0 = mai) spegne il programma dopo tanto tempo senza pacchetti UDP (`muretto/idle.py`): esce con codice 75, e il pannello che l'ha avviato si chiude con lui.

L'`__init__.py` di un'area deve restare leggero: le librerie pesanti si importano dentro `create_module` o dentro il comando, non in cima al file, perché ogni avvio di `muretto` importa tutte le aree.

## 12. Oggetti finti per i test

In `core/testing.py`, senza gioco, audio o rete, e sempre uguali a parità di argomenti:

- `sample_race_state(player_position=6, current_lap=12, total_laps=27)`: gara asciutta a Monza con 20 vetture, nessuna sosta ancora. Il pilota ha tutti i dati; gli avversari non hanno i dati di guida e gli ultimi quattro non hanno usura, carburante ed energia, come succede online. Per le varianti usare `dataclasses.replace`.
- `fake_game_events()`: una gara breve raccontata in `GameEvent`, con una pressione e un rilascio del tasto "parla".
- `fake_engineer_events()`: `EngineerEvent` di tutte le priorità, con una `dedupe_key` ripetuta. I `type` e le chiavi di `data` sono esempi: quelli veri li definisce l'area 2.
- `sample_coach_summary(lap=5)`: il coach dopo un giro a Silverstone che perde tempo alla 15 (frena presto) e alla 7 (causa sconosciuta).
- `sample_lap_trace(length_m=1000, step_m=5, brake_at_m=400, min_speed_kph=120, lap=3)`: un `LapTrace` del pilota su un circuito inventato di un chilometro con una sola curva. Cambiando `brake_at_m` o `min_speed_kph` si ottiene un altro giro dello stesso circuito, da confrontare con il primo.

## 13. LapTrace

Un giro di un'auto, ricampionato su una griglia fissa di distanza. Lo costruisce `telemetry` a fine giro e lo pubblica su `lap.completed`; lo usa il coach (area 9). I campioni ad alta frequenza non passano mai da `state.updated`.

**LapTrace**
- `context: LapContext`, `step_m` (passo della griglia), `distance_m` con `distance_m[i] = i * step_m`.
- Un canale è una tupla con un valore per punto della griglia: `time_s` (dalla linea di partenza), `speed_kph`, `throttle` e `brake` (da 0 a 1), `steer` (da -1 a 1), `gear`, `x_m`, `y_m`, `z_m` (posizione nel sistema del gioco: `y` verso l'alto).
- Canali che possono mancare per intero (`None`) quando il gioco non li manda per quell'auto: `drs_open`, `ers_store_pct`, `ers_mode`, `ers_deployed_mj` e `ers_harvested_mj` (energia spesa e recuperata dalla linea, in MJ, dai contatori del gioco che ripartono a ogni giro; recuperata = MGU-K più MGU-H), `tyre_surface_temp_c` (un `Wheels` per punto), e per il solo pilota `wheel_slip_ratio` (0 rotola, sotto 0 blocca, sopra 0 pattina), `wheel_slip_angle_deg` e `wheel_lat_force_n` (forza laterale sulla gomma in newton, dal pacchetto MotionEx). Per tutte le auto, per dire dove un giro non è stato guidato da soli: `gap_ahead_s` (distacco in secondi dall'auto davanti, da LapData; `None` dove non c'è un'auto davanti o il gioco manda 0, cioè "nessun distacco": il primo, un giro di qualifica, la partenza da fermo) e `safety_car` (vero con safety car, virtuale o giro di formazione, dal pacchetto Session: uguale per tutte le auto).
- Un singolo valore è `None` dove l'auto non ha mandato dati abbastanza vicini a quel punto (pacchetti persi, giro preso a metà). `complete` è vero se tempo e velocità sono noti in ogni punto.
- Tutti i canali hanno la stessa lunghezza di `distance_m`: se no la creazione dà errore.
- Quando arriva: a ogni passaggio sulla linea, per ogni auto in pista (non per le auto nel garage), anche per i giri visti solo in parte se ne è noto almeno metà. Dopo un flashback che annulla un giro già pubblicato, lo stesso giro (stessa sessione, auto e numero) viene pubblicato di nuovo quando l'auto ripassa sulla linea: l'ultimo sostituisce il precedente.
- In corsia box e prima del via il gioco guida l'auto e riporta i suoi aiuti e le sue regolazioni. `telemetry` non li conta, ma il gioco guida ancora per qualche centinaio di metri dopo l'uscita dalla corsia senza dirlo: per un giro con `pit_lane` vero aiuti e `setup_changed` possono essere quelli del gioco.

**LapContext**: con cosa è stato guidato il giro, per confrontare solo giri confrontabili.
- auto: `car_index`, `lap`, `is_player`, `driver_name`, `team`
- sessione: `session_uid`, `session_type`, `one_shot_qualifying` (vero nella qualifica a tentativo unico: un solo giro lanciato per auto, quindi niente da confrontare finché lo si guida; `None` se il gioco non lo dice), `track_id`, `track_name`, `track_length_m`
- esito, preso sulla linea: `lap_time_ms`, `sector_times_ms` (i tre settori del gioco, il terzo ricavato dal tempo del giro; `None` se non visti), `valid` (falso se il gioco ha annullato il giro), `pit_lane` (vero se l'auto è passata dalla corsia box)
- meteo: `weather`, `track_temp_c`, `air_temp_c`
- gomme e carburante a inizio giro: `compound_visual`, `compound_actual`, `tyre_age_laps`, `fuel_kg`
- usura delle gomme per ruota (`Wheels`, da 0 a 100, dal pacchetto CarDamage): `tyre_wear_start_pct` a inizio giro, `tyre_wear_end_pct` sulla linea. Resta 0 dove il gioco non consuma le gomme (prova a tempo). In un giro con `pit_lane` la fine è del treno nuovo: la differenza ha senso solo per i giri senza box. `None` se il dato manca
- `assists: Assists`: `traction_control` (off, medium, full), `anti_lock_brakes`, `braking_assist` (off, low, medium, high), `steering_assist`, `automatic_gears`, `racing_line` (off, corners, full)
- `setup: CarSetup` a inizio giro: ali, differenziale in accelerazione e in rilascio, camber, convergenza, sospensioni, barre, altezze, pressione e ripartizione dei freni, freno motore, pressioni delle gomme (`Wheels`), zavorra, carburante caricato. Dal volante in pista si cambiano solo ripartizione di frenata e differenziale in accelerazione.
- `setup_changed`: vero se ripartizione o differenziale sono cambiati durante il giro. 
- `time_trial_rival: TimeTrialLap`: nella prova a tempo, il rivale che il gioco mostra come fantasma (pacchetto TimeTrial): `lap_time_ms`, `sector_times_ms`, `team`, e come lo ha guidato (`traction_control`, `anti_lock_brakes`, `gearbox_assist`, `equal_car_performance`, `custom_setup`, `valid`). Nel giro del pilota è il fantasma che aveva davanti. Il gioco manda tutta la telemetria del fantasma (LapData, CarTelemetry, Motion): il suo giro completo è un `LapTrace` come gli altri, con `is_player` falso, `car_index` del rivale, tempo, settori, validità e aiuti presi dal pacchetto TimeTrial (il livello del controllo di trazione non c'è: resta `None`). Quel giro mescola due regolazioni e non serve a misurarne l'effetto.

## 14. Coach

Il coach (area 9) confronta ogni giro del pilota con un riferimento e pubblica cosa ha trovato. I calcoli li fanno le regole del coach: le frasi le sceglie il catalogo, il modello riceve solo `text`.

**CoachSummary** (su `coach.summary`, dopo ogni giro del pilota che si è potuto confrontare)
- `timestamp`, `session_uid`, `lap`, `track_name`
- `reference`: `chosen` (scelto con `muretto coach reference set`), `session` (per ogni curva il passaggio più veloce delle altre auto della sessione, pulito e a parità di mescola, nell'ordine compagno di squadra, auto simili, altre; in gara solo gli ultimi 5 giri a gomme di età simile; dove nessuno è più veloce, il giro stesso), `fastest` (il giro più veloce della sessione con dati completi, di qualunque auto), `progressive` (un giro a metà tra il migliore del pilota e il riferimento o il più veloce, con `[coach] progressive`), `ideal` (il miglior passaggio in ogni curva tra i giri puliti della sessione), `best` (il giro migliore della sessione)
- `reference_driver`, `reference_is_player`, `reference_lap`, `reference_lap_time_s`: di chi è il giro di riferimento, quando è un giro solo (non per l'ideale; per `session`, quando tutte le curve usano la stessa auto); `None` se non si sa. Con un riferimento per curva, ogni scoperta `mistake` e `time` porta il suo: `data.reference_driver`, `reference_lap`, `reference_is_player` (assenti dove il riferimento è il giro stesso)
- `lap_delta_s`: differenza sul giro intero, sopra 0 più lento; `None` per un giro visto in parte
- `differences`: cosa rende diversi giro e riferimento, tra `track`, `weather`, `compound`, `assists`, `car`, `wings`, `fuel`
- `findings`: tuple di `CoachFinding`, la più importante per prima
- `text`: poche righe in inglese per il modello linguistico, entro circa 400 token. Non contiene mai la traccia del giro.

**CoachFinding**: `kind` (`mistake`, `time`, `rival`, `stint`, `tyres` o `energy`; poi le regolazioni), `corner` (etichetta della curva: il numero ufficiale come `7` o `16-17`, oppure l'ordine), `loss_s` (tempo perso), `cause` (chiave, vedi sotto, `None` se nessuna regola la spiega), `data` (le misure dietro la scoperta).

Cause del tempo perso: `brakes_early`, `brakes_soft` (frena con molta meno pressione), `overshoots` (frena dopo ma arriva troppo veloce e passa più piano), `slow_apex`, `late_throttle`, `slow_exit`, `line`, `lift`: alza il piede o frena dove il riferimento resta in pieno, e `less_energy`: esce più lento da una curva nel cui tratto il riferimento ha speso almeno 0,1 MJ di energia elettrica in più (aggiunta in fondo alle altre cause). Un `lift` è una scoperta a sé, col numero della curva ufficiale dove succede (a Spa Eau Rouge è la `2`) e il tempo perso da lì alla fine del tratto. Le traduce la tabella `[terms.cause]` del catalogo. Tra le cause c'è anche `lockup`: una ruota bloccata in frenata per almeno 10 m più che nel riferimento, in una curva che perde tempo in ingresso; `data` ha `lock_wheel` e `lock_m`.

Scoperta `mistake` (al massimo una, la prima di `findings`): l'errore del giro, cioè il tratto più costoso in cui il giro è più lento del riferimento, seguito finché le velocità tornano uguali, anche attraverso le curve dopo. `corner` dove comincia, `cause` il problema, `loss_s` quanto costa. `data`: `cost_s`, `from_m`, `back_on_pace_m`, `through` (le curve successive attraversate), `impact_kph` e `impact_at` (la velocità persa al massimo e dove: `braking`, `apex`, `exit`, `straight`), e la cifra del problema secondo la causa: `brake_m` (`brakes_early`, `overshoots`), `pressure_pct` (`brakes_soft`), `wheel` e `lock_m` (`lockup`), `min_speed_kph` (`slow_apex`), `throttle_m` (`late_throttle`), `exit_speed_kph` (`slow_exit`), `line_m` (`line`), `lift_m` (`lift`), `energy_mj` (`less_energy`).

Scoperte `energy` (fase D, per i giri in cui il gioco simula l'energia: nella prova a tempo no). `loss_s` è `None`. La prima, con `corner` e `cause` `None`, è il giro: `deployed_mj`, `harvested_mj`, `battery_start_pct`, `battery_end_pct`, `balance_pct` (sulla linea meno all'inizio), `limit_reached_at_m` (dove finisce il limite di 4 MJ, `None` se non finisce). Poi le regole, con `cause`: `empty_battery` (`corner`, `metres` in pieno con la batteria sotto il 2%), `overtake_off_throttle` (`corner`, `metres` in modalità sorpasso fuori dal pieno), `unspent` (giro di qualifica o prova a tempo: `unspent_mj` ancora spendibili, `battery_pct` sulla linea), `draining` (gara, tre giri puliti di fila con la batteria che cala di almeno 3 punti: `loss_pct_per_lap`, `laps_to_empty`).

Scoperta `stint` (gara, quando il pilota ha un giro pulito precedente sulle stesse gomme: stessa mescola, età cresciuta dei giri tra i due): il giro contro il miglior giro di quel tratto di gomme. `loss_s` è il distacco; `data`: `reference_lap`, `reference_lap_time_s`, `delta_s`, `tyre_age_laps`, e la curva peggiore (`worst_corner`, `worst_loss_s`, `worst_cause`).

Scoperte `setup` e `setup_effect` (regolazioni che si cambiano in pista: ripartizione di frenata e differenziale in accelerazione; solo per i giri del pilota). `loss_s` è `None`. `setup`: indicazione da regola dichiarata, non certezza; `cause` è `front_lockups` (ripartizione più indietro), `rear_lockups` (più avanti) o `exit_wheelspin` (differenziale più aperto); `data`: `laps` e `of` (giri col problema sugli ultimi giri puliti con le stesse regolazioni), `metres_per_lap`, `brake_bias_pct`, `diff_on_throttle_pct` (ora), `suggested_bias_pct` o `suggested_diff_pct`. `setup_effect`: i giri prima e dopo l'ultimo cambio; `cause` è `brake_bias`, `diff_on_throttle` o `both`; `data`: `bias_before_pct`, `bias_after_pct`, `diff_before_pct`, `diff_after_pct`, `laps_before`, `laps_after`, `front_lock_m_before`/`_after`, `rear_lock_m_before`/`_after`, `rear_spin_m_before`/`_after` (metri a giro), `time_delta_s` (solo a pari mescola), `target` (la misura a cui mirava il cambio, `None` se due cambi insieme) e `verdict` (`better`, `worse`, `unclear`).

Scoperta `rival` (prova a tempo, quando il gioco mostra un fantasma): il distacco sul giro e per settore. Con il giro del fantasma salvato il confronto per curva è quello normale (riferimento `fastest` o scelto). `loss_s` è il distacco sul giro; `data`: `rival_lap_s`, `delta_s`, `sector_delta_s` (tre valori, giro meno fantasma, se i settori sono noti), `team`, `traction_control`, `anti_lock_brakes`, `gearbox_assist`, `equal_car_performance`, `custom_setup`.

Scoperte `tyres` (fase C, solo per i giri del pilota), dopo quelle `time`. `loss_s` è sempre `None`. Le ruote si chiamano `front_left`, `front_right`, `rear_left`, `rear_right`.
- La prima, con `corner` `None`, è il giro: `work_kj_<ruota>` (lavoro d'attrito laterale del giro in kJ, l'indice di quanto il giro consuma la gomma), `wear_pct_<ruota>` (usura misurata nel giro, solo se il gioco consuma le gomme e il giro non passa dai box), `reference_work_kj_<ruota>` (lo stesso per il riferimento, se ne ha i dati).
- Poi le curve che costano di più alla ruota col lavoro maggiore, al massimo tre, e i bloccaggi e pattinamenti più lunghi, al massimo tre. `data`: `wheel`, `work_kj`, `share_pct` (quota del lavoro del giro di quella ruota), `reference_work_kj`, e se ci sono `lock_m`, `spin_m`, `slide_m`, `temp_peak_c`. `cause`: `lockup`, `wheelspin` o `slide` se in quella curva la ruota ha almeno 10 m di quell'evento, altrimenti `None`.

**Eventi `coach.*`** su `engineer.event` (le frasi stanno in `catalog/<lingua>/coach.toml`):

| `type` | Priorità | Chiavi di `data` |
|---|---|---|
| `coach.mistake.<causa>` (una per causa) | NORMAL, in gara LOW | `corner`, `impact_kph`, `impact_at`, `cost_s`, `through` (da `"0"` a `"4"`: quante curve dopo si porta dietro, 4 vuol dire 4 o più), e la cifra della causa come nella scoperta `mistake` |
| `coach.mistake.unknown` | NORMAL, in gara LOW | come sopra, senza la cifra della causa |
| `coach.lap_loss` | NORMAL, in gara LOW | `cause`, `corner`, `loss_s` |
| `coach.reference_driver` | NORMAL, in gara LOW | `driver`, `lap_time` (testo, come `1:31.5`) |
| `coach.reference_own` | NORMAL, in gara LOW | `reference` (`chosen`, `fastest`, `ideal`, `best`, `progressive`) |
| `coach.reference_corner` | come il consiglio | `corner`, `driver`, `reference_lap`: con chi è misurata la curva del consiglio, detto subito prima; solo se è un'altra auto |
| `coach.reference_progressive` | NORMAL, in gara LOW | `driver` (verso chi), `lap_time` (il tempo a metà, testo) |
| `coach.lap_loss_time` | NORMAL, in gara LOW | `corner`, `loss_s` |
| `coach.setup.<regola>` (`front_lockups`, `rear_lockups`, `exit_wheelspin`) | NORMAL, in gara LOW | `laps`, `of`, `suggested`, `bias`, `diff`. Solo in un giro senza altro consiglio, una volta per regola e regolazioni |
| `coach.setup_effect.<esito>` (`better`, `worse`, `unclear`, `mixed`) | NORMAL, in gara LOW | `setting` (`brake_bias`, `diff_on_throttle`, `both`), `laps_after`, e se non `mixed` `figure`, `before_m`, `after_m`. Solo in un giro senza altro consiglio, una volta per cambio |
| `coach.ghost_faster` | NORMAL | `driver`, `lap_time` (testo, `1:12.662`), `track` (cartella). Il fantasma della prova a tempo è più veloce del riferimento della pista: si cambia solo con `muretto coach reference accept` |

`coach.reference_*` arriva quando il riferimento cambia (il primo della sessione compreso), prima del consiglio: `_driver` per il giro di un altro pilota, `_own` per un giro proprio o per l'ideale. Il consiglio: al massimo uno a fine giro, e solo se vale almeno `[coach] min_loss_s`. In gara solo con `[coach] speak_in_race`. È l'errore del giro in tre passi (problema, impatto, quanto costa); `coach.lap_loss*` resta per un giro senza un errore da seguire. Le frasi traducono `impact_at` e `through` con le tabelle `[terms.impact_at]` e `[terms.through]`, `wheel` con `[terms.wheel]` della strategia.

## Registro delle modifiche ai contratti

- 2026-11-14: prima stesura.
- 2026-11-14 (area 0): allineamento al codice di `core`. Novità rispetto alla prima stesura: `Wheels` per i valori per ruota, enum per i valori a scelta chiusa, nomi dei campi dei danni, `Stint` e `LapRecord`, significato di `sector_times_ms`, `Priority` ordinabile, `AudioClip`, comportamento del bus, catalogo a cartelle per lingua in TOML (prima: un file per lingua), sezione `[logging]`, `config.section`, regola sui nomi dei segreti, sezioni 11 e 12.
- 2026-11-14 (area 1): dopo la prima gara online, `penalty_issued` ha in più `penalty` in chiaro, e `overtake` non viene pubblicato fuori dalla gara.
- 2026-11-14 (area 1): sezione 2, aggiunta la tabella del contenuto di `data` per ogni tipo di `GameEvent` e l'avviso sul rilascio del tasto. Nessun tipo cambia.
- 2026-11-14 (area 1): `[telemetry]` ha tre chiavi nuove: `publish_hz` (frequenza di `state.updated`, predefinita 5), `ptt_action` (UDP Action del tasto "parla", predefinita 1), `recordings_directory` (predefinita `recordings`). Nessun campo esistente cambia significato.
- 2026-11-14 (area 2): sezione 10, aggiunta `[strategy]` all'elenco delle sezioni previste. Le sue chiavi le documenta `config.example.toml`. Nessun campo esistente cambia.
- 2026-11-14 (area 2, approvato da Filippo): sezione 6, tabelle `[terms.<nome>]` nel catalogo per tradurre i valori di `data`. `render()` e `check_languages()` le usano; un catalogo senza tabelle si comporta come prima.
- 2026-11-15 (manutenzione, richiesta dall'area 2): `CarState` ha due campi nuovi, `tyre_damage_pct` (`Wheels`, dal campo `tyresDamage` di CarDamage) e `tyre_sets` (tuple di `TyreSet`, dal pacchetto TyreSets, solo per il pilota). Entrambi `None` se il dato manca. Nessun campo esistente cambia significato.
- 2026-11-15 (manutenzione): sezione 3, aggiunto l'elenco dei tipi di `EngineerEvent` con priorità e chiavi di `data`, controllato da un test. Nessun tipo cambia.
- 2026-11-16 (area 9, approvato da Filippo): sezione 13 nuova con `LapTrace`, `LapContext`, `Assists`, `CarSetup` e gli enum `TractionControl`, `BrakingAssist`, `RacingLine`; argomento del bus `lap.completed`; `sample_lap_trace()` tra gli oggetti finti. Nessun campo esistente cambia.
- 2026-11-16 (area 9, approvato da Filippo): sezione 14 nuova con `CoachSummary`, `CoachFinding` e gli eventi `coach.*`; argomento del bus `coach.summary`; `sample_coach_summary()` tra gli oggetti finti. Nessun campo esistente cambia.
- 2026-11-16 (area 9): sezione 13, quando arriva `lap.completed` e cosa sostituisce un giro ripubblicato dopo un flashback; avvertenza sui giri con `pit_lane`. Nessun tipo cambia.
- 2026-11-17 (area 9, approvato da Filippo): sezione 13, `LapContext` ha due campi nuovi, `tyre_wear_start_pct` e `tyre_wear_end_pct`, per la fase C del coach. `None` nei giri salvati prima. Nessun campo esistente cambia significato.
- 2026-11-17 (area 9, approvato da Filippo): sezione 13, `LapTrace` ha un canale nuovo, `wheel_lat_force_n` (solo pilota), per misurare il lavoro delle gomme nella fase C del coach. `None` nei giri salvati prima. Nessun campo esistente cambia significato.
- 2026-11-17 (area 9, approvato da Filippo): sezione 14, scoperte `tyres` e causa `lockup` per la fase C del coach. Nessun tipo cambia; `kind` aveva già previsto le gomme.
- 2026-11-17 (area 9, approvato da Filippo): sezione 13, `LapTrace` ha due canali nuovi, `ers_deployed_mj` e `ers_harvested_mj`, per la fase D del coach; `sample_lap_trace()` li ha. `None` nei giri salvati prima. Nessun campo esistente cambia significato.
- 2026-12-01 (area 9, approvato da Filippo): sezione 14, scoperta `mistake` (l'errore del giro) ed eventi `coach.mistake.<causa>` per il consiglio di fine giro in tre passi. Nessun tipo cambia.
- 2026-12-01 (area 9, approvato da Filippo): sezione 14, riferimento `fastest`, quattro campi nuovi in `CoachSummary` per dire di chi è il riferimento, ed eventi `coach.reference_driver` e `coach.reference_own`. Nessun campo esistente cambia significato.
- 2026-12-01 (area 9, approvato da Filippo): sezione 14, riferimento `progressive` ed evento `coach.reference_progressive`. Nessun campo esistente cambia significato.
- 2026-12-01 (area 9, approvato da Filippo): sezione 13, `LapContext` ha `sector_times_ms` e `time_trial_rival` (tipo nuovo `TimeTrialLap`) per il fantasma della prova a tempo. `None` nei giri salvati prima. Nessun campo esistente cambia significato.
- 2026-12-01 (area 9, approvato da Filippo): sezione 14, scoperta `rival` per il fantasma della prova a tempo. Nessun tipo cambia.
- 2026-12-01 (area 9, approvato da Filippo): `[telemetry]` ha la chiave `save_recording` (predefinita falsa): con `muretto run` i pacchetti grezzi si salvano anche in una registrazione in `recordings_directory`. Nessun campo esistente cambia significato.
- 2026-12-01 (area 9, approvato da Filippo): sezione 14, scoperte `energy` e causa `less_energy` per la fase D del coach. Nessun tipo cambia.
- 2026-12-02 (area 4, approvato da Filippo): `SessionInfo` ha tre campi nuovi, `pit_window_ideal_lap`, `pit_window_latest_lap` e `pit_rejoin_position` (dal pacchetto Session, `None` se il gioco manda 0); `TyreSet` ha `recommended` (`recommended_session` del pacchetto TyreSets uguale al tipo della sessione). Servono allo strumento `game_strategy` della conversazione. Nessun campo esistente cambia significato.
- 2026-12-02 (area 2 per richiesta dell'area 4, approvato da Filippo): sezione 3, nuovo evento `pit.plan_why`, detto prima del nuovo piano quando il piano cambia, con il motivo in `why` (`wing`, `tyres` o `faster`). Il piano non cambia più per differenze piccole (`strategy/planning.py`). Nessun altro tipo cambia.
- 2026-12-02 (area 9, approvato da Filippo): sezione 13, il giro del fantasma della prova a tempo è un `LapTrace` di un'altra auto (prima: solo tempi); sezione 14, evento `coach.ghost_faster`. Nessun tipo né campo cambia.
- 2026-12-02 (area 9, approvato da Filippo): sezione 13, `LapTrace` ha due canali nuovi, `gap_ahead_s` e `safety_car`, per scartare per curva traffico, scia e safety car dai riferimenti. `None` nei giri salvati prima. Nessun campo esistente cambia significato.
- 2026-12-02 (area 9, approvato da Filippo): sezione 13, `LapContext.one_shot_qualifying` per la qualifica a tentativo unico. `None` nei giri salvati prima. Nessun campo esistente cambia significato.
- 2026-12-02 (area 9, approvato da Filippo): sezione 14, riferimento `session` (per curva), scoperta `stint` (gara: il giro contro il migliore del pilota sulle stesse gomme), `reference_*` nei `data` delle scoperte ed evento `coach.reference_corner`. Nessun tipo cambia.
- 2026-12-02 (area 9, approvato da Filippo): sezione 14, scoperte `setup` e `setup_effect` ed eventi `coach.setup.*` e `coach.setup_effect.*` per la fase E del coach. Nessun tipo cambia.
- 2026-12-02 (area 10, approvato da Filippo): `app.py` aggiunge `panel` a `RUNTIME_AREAS` (e quindi a `CLI_AREAS`). Dentro `muretto run` il modulo non fa niente, salvo scrivere un piccolo file di stato quando `muretto panel` lo avvia (variabile `MURETTO_PANEL_STATUS`). Sezione `[panel]` nuova in `config.example.toml`. Nessun tipo e nessun campo esistente cambia.
- 2026-12-03 (area 11, approvato da Filippo): `app.py` aggiunge `aids` a `RUNTIME_AREAS` (e quindi a `CLI_AREAS`), prima di `radio`. Sezioni `[aids.coach]`, `[aids.strategy]`, `[aids.gaps]` in `config.example.toml`; la radio chiede a `muretto.aids.module.active_policy()` se un `EngineerEvent` va detto (CRITICAL sempre). Nessun tipo e nessun campo esistente cambia.
- 2026-12-04 (area 12, approvato da Filippo): `[telemetry]` ha la chiave `forward` (elenco di `"host:porta"`, predefinita vuota): ogni pacchetto UDP si ripete così com'è verso quegli indirizzi. Config sbagliata (formato, porta, o l'indirizzo su cui muretto ascolta) = errore all'avvio. Nessun campo esistente cambia significato.
- 2026-12-04 (area 12, approvato da Filippo): `app.py` aggiunge `engineer` a `RUNTIME_AREAS` (e quindi a `CLI_AREAS`), tra `coach` e `conversation`, così il resoconto di fine sessione arriva prima del report. Il modulo pubblica `EngineerEvent` di tipo `briefing.session` e `debrief.session` (priorità `LOW`, `data = {"text": ...}`, il testo intero già reso dal catalogo) e offre alla conversazione gli strumenti `engineer_briefing` e `engineer_debrief`. Sezioni `[aids.briefing]` e `[aids.debrief]` in `config.example.toml`. Nessun tipo e nessun campo esistente cambia.
- 2026-12-04 (area 12, approvato da Filippo): `SessionInfo` ha due campi nuovi, `qualifying_part` e `one_shot_qualifying`, dal tipo di sessione del gioco (5-7 e 10-12 sono le parti, 9 e 14 il giro singolo). Servono alla soglia di eliminazione dell'ingegnere di qualifica. `None` dove il gioco non lo dice. Nessun campo esistente cambia significato.
- 2026-12-05 (area 11, fase B): `AudioOutput` ha due metodi facoltativi, `measure_latency()` e `latency_s()`; chi non li ha vale come ritardo sconosciuto (0). Il modulo `aids` offre alla radio `register_beep_output`, `unregister_beep_output` e `braking_zone_within`. Sezioni `[aids]` (scalari dei bip) e `[aids.braking_beeps]` in `config.example.toml`. Nessun tipo e nessun campo esistente cambia.
- 2026-12-05 (area 13, approvato da Filippo con il piano della mappa): `CarState` ha due campi nuovi, `world_x_m` e `world_z_m`, dal pacchetto Motion (posizione di ogni vettura, ghost compreso). `None` finché il gioco non li manda. Nessun campo esistente cambia significato.
- 2026-12-11 (area 0, spegnimento automatico): sezione 11, `muretto run` si spegne dopo `[system] idle_shutdown_min` minuti senza pacchetti UDP e esce con codice 75. Nessun tipo di `core` cambia.
- 2026-12-11 (area 11, fase C): il modulo `aids` offre `request_landmarks(on)` (pannello, riga `landmarks on|off`), `sign_for(event, terms)` (la radio chiede il cartello del punto di frenata per `coach.mistake.brakes_early` e `.overshoots` e, se c'è, usa la frase `<tipo>.sign`) e `landmark_ticks()` (minimappa). Nuovo file `laps/landmarks.json` (`docs/formats/landmarks.md`), nuova riga `[aids.landmarks]` e scalare `[aids] landmark_action`. Nessun tipo e nessun campo esistente cambia.
- 2026-12-11 (area 11, fase D): `CarState.ers_deployed_lap_mj` e `ers_harvested_lap_mj` (vedi la sezione di `CarState`; `core:`). Il modulo `aids` offre gli strumenti `ers_of` e `coach_energy_plan` e gli eventi `ers.plan.*`, `ers.reminder`, `ers.rival_more_battery.{ahead,behind}` (tipi e dati in `catalog/*/aids.toml`); nuova riga `[aids.ers]`. Nessun campo esistente cambia.
- 2026-12-22 (area 14, richiesta di Filippo): `app.py` aggiunge `progress` a `RUNTIME_AREAS` (e quindi a `CLI_AREAS`), tra `engineer` e `conversation`; comando `muretto progress`, strumento `progress`, file derivato `<cartella delle sessioni>/progress.json` (giri e sessioni si leggono soltanto). Catalogo `progress.toml` con `[terms.fix]`. Nessun tipo e nessun campo esistente cambia.
