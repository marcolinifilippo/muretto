# Tracciati della minimappa (`outlines/<pista>.json`)

File dentro il pacchetto, `src/muretto/coach/data/outlines/<pista>.json`, uno per pista: le 24 del gioco (`telemetry/gamedata.py::TRACKS`, col nome della cartella dei giri: `shanghai`, `abu-dhabi`...) e i tre tracciati al contrario (`silverstone-reverse`, `austria-reverse`, `zandvoort-reverse`, id 39, 40, 41 del gioco).

```json
{"format": 1, "track": "Shanghai", "folder": "shanghai",
 "source": "bacinger/f1-circuits circuits/cn-2004.geojson (MIT)",
 "source_length_m": 5451, "game_length_m": 5445, "aligned_with": "...",
 "points": [[x, y], ...]}
```

- **`points`**: 400 punti, in metri, x verso est e y verso nord (disegnata con y in su è la pista vera, non la sua immagine allo specchio; le x, z del gioco sono uno specchio). Il punto `j` è dove sta l'auto dopo `j / 400` del giro, contato dalla linea del traguardo e nel verso del giro. Il giro si chiude: dopo l'ultimo punto c'è il primo.
- **Posizione di un'auto, di una curva, del fantasma**: sempre `lap_distance / lunghezza del giro del gioco`, interpolando tra i punti (`coach/outlines.py::Outline.at`, e lo stesso calcolo in `dashboard/static/index.html::carPlace`). Nessuna coordinata del gioco serve a metterla sulla mappa. Il numero di una curva sta dove sta un'auto alla distanza del suo apice, quindi il pallino passa sul numero quando il coach dice di essere lì.
- **Al contrario**: stesso disegno, percorso al contrario dalla stessa linea (il punto 0 è lo stesso, il punto `j` del contrario è il punto `400 - j` dell'altro). Non c'è un giro registrato per controllare dove parte il traguardo del tracciato al contrario: è l'ipotesi, da verificare dal vivo.
- **Come sono fatti** (`tools/build_outlines.py`, da lanciare a mano con `uv run --with numpy python tools/build_outlines.py --laps <laps> --recordings <recordings>`): 1) con un giro registrato (x, z e distanza), la curva della fonte è confrontata col giro in tutti i punti di partenza, nei due versi e nei due specchi (correlazione circolare); la migliore dà inizio e verso. Poi ogni punto del giro è cercato sulla linea della fonte, e quella corrispondenza (le piccole differenze tra i metri del gioco e quelli della mappa) è tenuta nel file. 2) Controllo indipendente: i numeri ufficiali delle curve (`corners.json`, distanza dal via) devono cadere dove la linea curva (almeno 20 gradi entro 70 m); è anche un test (`tests/coach/test_outlines.py`). Per le piste senza un giro con posizioni, inizio e verso vengono solo da questo secondo metodo, con una scala uniforme.
- **Pista senza file**: la minimappa usa la linea del giro da cui nasce la mappa delle curve (`Outline.from_trace`), calcolata una volta; con z girato, per non disegnare l'immagine allo specchio.
- **Fonte e licenza**: bacinger/f1-circuits, MIT. Vedi `THIRD_PARTY_NOTICES.md` e `docs/SOURCES.md`.
