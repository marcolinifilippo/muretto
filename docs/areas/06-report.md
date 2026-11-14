# Area 6 — Report di fine sessione

**Obiettivo**: a fine sessione, un file che racconta com'è andata e dove si è perso tempo.

**Dipende da**: aree 0 e 1. Migliora con 2 e 3. Può procedere in parallelo con l'area 5.

## Cosa costruire

- **Registratore di sessione**: salva in una cartella locale i dati per giro di tutte le auto, gli eventi di gioco, gli eventi dell'ingegnere e i messaggi pronunciati. Formato semplice e documentato.
- **Report** generato alla fine della sessione, o a comando (`muretto report <sessione>`), come singolo file HTML che si apre senza internet:
  - risultato e riepilogo in poche righe;
  - tempi sul giro con soste e safety car evidenziate;
  - posizione giro per giro;
  - tratti: mescola, durata, degrado misurato;
  - settori: dove si è perso rispetto al proprio riferimento;
  - strategia: quella fatta contro quella suggerita;
  - cronologia dei messaggi dell'ingegnere.
- **Elenco delle sessioni** registrate (`muretto sessions`).
- **Esporta e importa** una sessione come file unico, in vista del confronto tra i due piloti.
- Pulizia: limite configurabile allo spazio occupato dalle registrazioni.

## Fuori dallo scopo

Confronto tra due piloti (idea per dopo: qui si prepara solo il formato). Analisi curva per curva. Commento scritto dal modello linguistico: eventualmente facoltativo e solo alla fine.

## Fatto quando

- Dopo una gara simulata esiste un report che si apre con un doppio clic e mostra tutte le sezioni.
- Una sessione interrotta a metà produce comunque un report parziale.
- Una sessione esportata si reimporta su un altro computer.
- I grafici si leggono anche su telefono.

## Decisioni aperte

- Formato di salvataggio: file JSON per sessione o SQLite.
- Libreria per i grafici: deve funzionare dentro un file HTML autonomo.

## Registro

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
