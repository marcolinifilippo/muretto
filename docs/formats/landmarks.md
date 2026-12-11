# Cartelli di frenata (`laps/landmarks.json`)

Un solo file, nella cartella dei giri (`[coach] library_directory`), con i cartelli (150, 100, 50 metri) che il pilota ha segnato, per pista. Si esporta dentro lo zip dei giri (scheda Giri del pannello, "Esporta tutto") o da solo, e si importa con lo stesso pulsante.

```json
{"version": 1,
 "tracks": {"monza": {"length_m": 5793.0,
                      "corners": {"1": {"150": 270.4, "100": 322.1, "50": 371.8}}}}}
```

- **Chiave della pista**: il nome della cartella dei giri (`monza`, `abu-dhabi`, `track-12`).
- **`length_m`**: la lunghezza del giro del gioco. Un'altra lunghezza è un altro tracciato: i cartelli non si mescolano (ricominciano da capo in calibrazione, restano quelli propri in importazione).
- **`corners`**: l'etichetta della curva nella mappa stabile dell'area 13 (`corners.json`, numero ufficiale). Per ogni curva, la distanza dalla linea del traguardo (`lap_distance_m`) dei cartelli segnati; si salva solo la curva con tutti e tre.
- **Importazione**: quello che il pilota ha già segnato non si tocca; il file dell'amico riempie solo le curve e le piste che mancano. Si controlla tutto (versione, piste, curve, numeri finiti dentro il giro); un file non nostro è rifiutato per intero.
- **Chi lo legge**: `aids/landmarks.py` (`LandmarkStore`). Il punto di frenata si dice rispetto al cartello della curva entro 60 m (`spoken_sign`); più lontano non si cita nessun cartello e il consiglio resta in metri.
