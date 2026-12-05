# Mappa delle curve di una pista (`laps/<pista>/corners.json`)

Una mappa per pista, calcolata una volta e poi tenuta ferma (area 13). La leggono il coach, gli strumenti del modello, la radio, l'ingegnere e la minimappa.

**Quando si ricalcola**: se non c'è, se il formato è cambiato, se la lunghezza della pista cambia di oltre 25 m (un altro tracciato), o se cambia il riferimento della pista. Un giro più veloce del pilota non la cambia. Ogni ricalcolo è una riga nel log: `Corner map of shanghai: built from reference lap 3 of car 7 (reference changed), 15 corners`.

**Da quale giro**: il riferimento scelto; senza, il miglior giro pulito del pilota; senza, il primo giro pulito che finisce. Le curve sono quelle trovate in quel giro e in almeno metà degli altri giri puliti di ritmo simile (entro il 3%) al momento del calcolo.

```json
{
  "format": 2,
  "track": "shanghai",
  "track_length_m": 5441.0,
  "source": {"kind": "reference", "lap": "2d6a183c151e7c50-car07-lap03.mulap",
             "lap_time_ms": 91292, "car_index": 7, "lap_number": 3},
  "corners": [
    {"index": 4, "number": "6", "apex_m": 1602.0, "entry_m": 1500.0, "min_speed_kph": 81.0,
     "shape": {"direction": "right", "gear": 1, "kind": "hairpin", "heading_change_deg": 150.3,
               "before": {"what": "straight", "distance_m": 465.0, "corner": null, "corner_kind": null},
               "after": {"what": "corner", "distance_m": 112.0, "corner": "6b", "corner_kind": "fast"},
               "name": null}}
  ]
}
```

- `number`: il numero ufficiale (da `coach/data/corners.json`), `"11-12"` se due curve ufficiali sono una sola per il coach, `"6b"`, `"6c"` per una curva che la pista non numera; senza dati per la pista (tracciati al contrario) l'ordine, 1, 2, 3.
- `shape.direction`: `left` o `right`, dallo sterzo al punto più lento; `null` senza sterzo. `gear`: la marcia più bassa entro 10 m dal punto più lento. `kind`: `hairpin`, `chicane`, `slow`, `medium`, `fast`, `almost_flat`.
- `before` e `after`: `long_straight` (600 m e oltre), `straight` (250 m e oltre) o `corner` (la curva vicina, con la distanza tra i due punti più lenti).
- Un valore che non si può misurare è `null`. Formato non riconosciuto o file rovinato: si ricalcola.
