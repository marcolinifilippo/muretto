# Il file di un giro, `.mulap`

Un giro di un'auto, come muretto lo salva nella libreria dei giri e come lo si passa a qualcun altro. Lo scrive e lo legge `src/muretto/coach/lapfile.py`; i tipi sono `LapTrace` e `LapContext` in `src/muretto/core/types.py` (vedi `docs/CONTRACTS.md`, sezione 13).

## Disposizione

Un oggetto JSON in UTF-8, compresso con gzip:

```json
{
  "format": "muretto-lap",
  "version": 1,
  "origin": "recorded",
  "saved_at": 1794830000.123,
  "step_m": 5.0,
  "points": 1179,
  "context": { "car_index": 19, "lap": 1, "track_name": "Silverstone", "...": "..." },
  "channels": {
    "time_s": [0.0, 0.054, 0.108, "..."],
    "speed_kph": [298.4, 298.9, "..."],
    "tyre_surface_temp_c": [[95.0, 96.0, 92.0, 92.0], "..."],
    "wheel_slip_ratio": null
  }
}
```

- `format` vale sempre `muretto-lap`. `version` sale quando chi legge la versione vecchia potrebbe capire male il file nuovo; muretto rifiuta una versione che non conosce.
- `origin`: `recorded` (guidato su questo computer) oppure `imported` (di qualcun altro).
- `saved_at`: tempo Unix in secondi.
- `points` punti della griglia, uno ogni `step_m` metri dalla linea: `distance_m[i] = i * step_m`. Le distanze non si scrivono.
- `context`: i campi di `LapContext`, con gli stessi nomi. Gli enum si scrivono col loro valore (`"qualifying"`, `"soft"`), `assists` e `setup` come oggetti con i campi di `Assists` e `CarSetup`, un `Wheels` come oggetto con `front_left`, `front_right`, `rear_left`, `rear_right`. Chi legge ignora le chiavi che non conosce. Una chiave che manca vale `null`: i giri salvati prima del 17 novembre 2026 non hanno `tyre_wear_start_pct` e `tyre_wear_end_pct`, e si leggono con l'usura sconosciuta.
- `channels`: una lista per canale, lunga `points`:

| Canale | Valori | Decimali |
|---|---|---|
| `time_s` | secondi dalla linea | 3 |
| `speed_kph` | km/h | 1 |
| `throttle`, `brake` | da 0 a 1 | 3 |
| `steer` | da -1 (sinistra) a 1 (destra) | 3 |
| `gear` | -1 retromarcia, 0 folle, da 1 a 8 | intero |
| `x_m`, `y_m`, `z_m` | posizione nel mondo in metri, `y` verso l'alto | 2 |
| `drs_open` | vero o falso | |
| `ers_store_pct` | da 0 a 100 | 1 |
| `ers_mode` | `none`, `medium`, `hotlap`, `overtake` | |
| `ers_deployed_mj`, `ers_harvested_mj` | energia spesa e recuperata dalla linea, MJ (dal 17 novembre 2026; nei file di prima manca e vale `null`) | 4 |
| `tyre_surface_temp_c` | °C, per ruota | 1 |
| `wheel_slip_ratio` | per ruota: 0 rotola, sotto 0 blocca, sopra 0 pattina | 4 |
| `wheel_slip_angle_deg` | gradi, per ruota | 2 |
| `wheel_lat_force_n` | newton, per ruota (dal 17 novembre 2026; nei file di prima manca e vale `null`) | 0 |
| `gap_ahead_s` | secondi dall'auto davanti; `null` dove non c'è o il gioco non lo dà (dal 2 dicembre 2026; nei file di prima manca e vale `null`) | 3 |
| `safety_car` | vero con safety car, virtuale o giro di formazione (dal 2 dicembre 2026; nei file di prima manca e vale `null`) | |

Un valore per ruota è una lista di quattro numeri nell'ordine anteriore sinistra, anteriore destra, posteriore sinistra, posteriore destra. Un valore mancante è `null`; un canale che il gioco non ha mandato per quell'auto è `null` per intero. I primi sei canali (da `time_s` a `gear`) ci sono sempre come liste. `x_m`, `y_m`, `z_m` possono essere `null` per intero in un giro preso da un altro programma (per esempio F1Laps) che non ha la traiettoria: muretto lo legge con tutti i punti mancanti e per quel giro non dice nulla sulla traiettoria.

Il giro del fantasma della prova a tempo è un giro come gli altri: `car_index` del rivale, `is_player` falso, tempo, settori, validità e aiuti dal pacchetto TimeTrial, e in `time_trial_rival` la descrizione del rivale. Il gioco gli dà velocità, gas, freno, sterzo, marcia e posizione, ma non slittamento, energia né temperatura delle gomme, che restano `null`.

Un giro del pilota pesa circa 45 kB, uno di un'altra auto (senza slittamento) circa 20 kB.

## Nella libreria

```
laps/
  silverstone/
    6b9c3f0d1e2a4b55-car19-lap01.mulap
    imported-6b9c3f0d1e2a4b55-car03-lap01.mulap
  references.json
```

- Una cartella per pista, col nome della pista in minuscolo e `-` al posto di tutto ciò che non è lettera o cifra.
- Un giro registrato si chiama `<session uid in 16 cifre esadecimali>-car<NN>-lap<NN>.mulap`; salvare di nuovo lo stesso giro (dopo un flashback) lo sostituisce. I giri importati cominciano con `imported-`.
- `references.json` associa a una cartella di pista il suo giro di riferimento, come percorso relativo alla libreria con le barre in avanti, uguale su macOS e Windows: `{"silverstone": "silverstone/imported-…mulap"}`.
- Oltre il limite di spazio si cancellano prima i file più vecchi. Un riferimento non si cancella mai.
