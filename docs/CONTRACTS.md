# Contratti tra i moduli

Questo file descrive i tipi e le interfacce che i moduli si scambiano. È l'intenzione di progetto: l'area 0 li realizza in `src/muretto/core/` e da quel momento **il codice è la fonte di verità**. Chi cambia il codice aggiorna anche questo file, nella stessa modifica.

Regole generali:

- I tipi sono immutabili (dataclass `frozen`). Chi riceve uno stato non lo modifica.
- Un dato mancante è `None`, mai uno zero inventato. Le regole devono reggere i `None`.
- Unità sempre nel nome o nel commento: secondi, millisecondi, giri, percentuale, gradi Celsius.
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

**CarState** (uno per vettura; `player` è la vettura del pilota)
- identità: `index`, `driver_name`, `team`, `is_player`, `is_ai`
- gara: `position`, `grid_position`, `current_lap`, `sector`, `lap_distance_m`, `result_status`
- tempi: `last_lap_ms`, `best_lap_ms`, `current_lap_ms`, `sector_times_ms`
- distacchi: `gap_to_leader_ms`, `gap_to_ahead_ms`
- gomme: `compound_visual`, `compound_actual`, `tyre_age_laps`, `wear_pct` (4 ruote), `surface_temp_c`, `inner_temp_c`
- box: `pit_status` (none, pitting, in_pit_area), `pit_stops`, `stints` (mescola e giri per ogni tratto)
- carburante: `fuel_kg`, `fuel_remaining_laps`
- energia: `ers_store_pct`, `ers_mode`, `drs_allowed`
- danni: ali, fondo, motore, cambio, in percentuale
- penalità: `penalties_s`, `warnings`, `unserved_drive_through`, `unserved_stop_go`
- guida (solo `player`): `speed_kph`, `throttle`, `brake`, `steer`, `gear`

**RaceState**
- `timestamp`, `session: SessionInfo`, `player: CarState`, `cars: tuple[CarState, ...]` ordinati per posizione
- `lap_history`: per il pilota, una riga per giro concluso (tempo, settori, mescola, usura e carburante a fine giro, posizione)
- comodità: `car_ahead`, `car_behind`

## 2. GameEvent

Evento grezzo del gioco, emesso da `telemetry`: `type`, `timestamp`, `car_index` (se riguarda un'auto), `data`.

Tipi minimi: `session_started`, `session_ended`, `lights_out`, `chequered_flag`, `fastest_lap`, `retirement`, `penalty_issued`, `safety_car`, `red_flag`, `overtake`, `collision`, `drs_enabled`, `drs_disabled`, `udp_action`.

`udp_action` porta `action` (numero da 1 a 12) e `pressed` (vero alla pressione, falso al rilascio).

## 3. EngineerEvent

Fatto derivato dalle regole di `strategy`. **Contiene dati, non frasi.**

- `type`: identificatore stabile, ad esempio `tyre.wear_high`, `gap.ahead_closing`, `weather.rain_soon`, `pit.window_open`
- `priority`: `CRITICAL`, `HIGH`, `NORMAL`, `LOW`
- `data`: valori strutturati (numeri, nomi, mescole)
- `valid_for_s`: dopo quanto il messaggio non ha più senso
- `dedupe_key`: due eventi con la stessa chiave non si ripetono a breve distanza
- `lap`, `timestamp`

La frase si ottiene dal catalogo (sezione 6) usando `type` e `data`.

## 4. RadioMessage

Quello che la radio deve pronunciare.

- `text`, `lang`
- `priority`, `valid_for_s`
- `source`: `rule`, `llm`, `system`
- `interrupts`: se può interrompere un messaggio in corso (solo `CRITICAL`)

## 5. RaceBrief

Riassunto testuale compatto di `RaceState` per il modello linguistico, al massimo circa 600 token. Lo costruisce `conversation` a partire dal solo `RaceState` e dagli ultimi messaggi radio. Non contiene mai telemetria grezza.

## 6. Catalogo delle frasi

- Un file per lingua. Ogni `EngineerEvent.type` ha più varianti di frase con segnaposto, per non ripetersi.
- Le frasi delle regole le scrive l'area 2. I messaggi di sistema li scrive l'area 3.
- `it` è completa, `en` segue. Una frase mancante in una lingua è un errore nei test.

## 7. Interfacce a moduli

Definite come `Protocol` in `core`. Ogni implementazione si sceglie dalla configurazione.

| Interfaccia | Metodo essenziale | Implementazioni previste |
|---|---|---|
| `TextToSpeech` | `synthesize(text, lang) -> audio` | scelta nell'area 3 |
| `AudioOutput` | `play(audio)`, `stop()` | `local` (area 3), `discord` (area 8) |
| `MicInput` | `start()`, `stop() -> audio` | dispositivo locale (area 4) |
| `SpeechToText` | `transcribe(audio, lang) -> text` | Whisper locale, API (area 4) |
| `LLMClient` | `complete(messages, max_tokens) -> text` | compatibile OpenAI con catena di riserva (area 4) |

## 8. Bus degli eventi

Bus interno pubblica/sottoscrivi su `asyncio`. I lavori lenti (sintesi, trascrizione, chiamate di rete) girano fuori dal ciclo principale.

| Argomento | Chi pubblica | Contenuto |
|---|---|---|
| `state.updated` | telemetry | `RaceState`, al massimo qualche volta al secondo |
| `game.event` | telemetry | `GameEvent` |
| `engineer.event` | strategy | `EngineerEvent` |
| `radio.message` | radio, conversation | `RadioMessage` da mettere in coda |
| `radio.spoken` | radio | messaggio effettivamente pronunciato |
| `ptt.pressed`, `ptt.released` | telemetry | tasto "parla" |
| `session.started`, `session.ended` | telemetry | cambio di sessione |

## 9. Tasti (UDP Action)

Assegnazione predefinita, modificabile da configurazione:

| Azione | Funzione |
|---|---|
| 1 | Parla con l'ingegnere (tenere premuto) |
| 2 | Ripeti l'ultimo messaggio |
| 3 | Riepilogo della situazione |
| 4 | Silenzia o riattiva la radio |

## 10. Configurazione

Un solo file `config.toml` locale, escluso da git. Nella repo c'è `config.example.toml`. Sezioni previste: `[driver]`, `[telemetry]`, `[radio]`, `[audio]`, `[conversation]`, `[llm]`, `[dashboard]`, `[report]`, `[discord]`. Ogni area aggiunge e documenta le proprie chiavi.

## Registro delle modifiche ai contratti

- 2026-11-14: prima stesura.
