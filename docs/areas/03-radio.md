# Area 3 — Radio

**Obiettivo**: far parlare l'ingegnere con una buona voce italiana, al momento giusto e sul dispositivo giusto.

**Dipende da**: area 0. Può procedere in parallelo con l'area 2 usando eventi finti.

## Cosa costruire

- **Coda dei messaggi**: riceve `EngineerEvent` e `RadioMessage`, li ordina per priorità, scarta quelli scaduti, evita le ripetizioni. Un messaggio critico interrompe quello in corso.
- **Quando parlare**: i messaggi non critici aspettano un tratto tranquillo (gas aperto, sterzo dritto), ricavato da `RaceState`. Mai mentre il pilota sta parlando col tasto premuto.
- **Dalla frase al suono**: resa della frase dal catalogo, poi sintesi vocale attraverso l'interfaccia `TextToSpeech`.
- **Scelta del motore vocale** con una prova comparativa in italiano su qualità, ritardo e licenza. Candidati: Kokoro, voci di sistema di macOS e Windows, edge-tts. Piper solo come programma esterno, per via della licenza. Obiettivo: meno di 700 ms tra richiesta e primo suono per una frase breve.
- **Memoria delle frasi frequenti** già sintetizzate, per rispondere subito.
- **Uscita audio locale** (`AudioOutput` `local`): dispositivo scelto per nome dalla configurazione. Comando `muretto audio devices` per elencarli e `muretto audio test` per provarli.
- **Controlli**: silenzia e riattiva, ripeti l'ultimo messaggio, livello di loquacità (essenziale, normale, completo). Collegati alle UDP Action 2 e 4.
- **Effetto radio** facoltativo: filtro e bip di apertura.
- Pubblicazione di `radio.spoken` per dashboard e report.

## Fuori dallo scopo

Microfono e domande (area 4). Uscita su Discord (area 8): l'interfaccia `AudioOutput` deve però permetterla senza modifiche alla coda.

## Fatto quando

- `muretto audio test` pronuncia una frase in italiano sul dispositivo scelto, su Mac.
- Test della coda: priorità, scadenza, interruzione, anti-ripetizione, attesa del tratto tranquillo.
- Con le aree 1 e 2: una gara simulata intera viene raccontata a voce senza sovrapposizioni e senza messaggi fuori tempo.
- Il motore vocale scelto e le alternative scartate sono annotati nel Registro, con le misure.

## Decisioni aperte

- Motore vocale predefinito (esito della prova comparativa).
- Voce maschile o femminile, e se dare un nome all'ingegnere.

## Registro

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
