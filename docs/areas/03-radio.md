# Area 3 — Radio

**Obiettivo**: far parlare l'ingegnere con una buona voce italiana, al momento giusto e sul dispositivo giusto.

**Dipende da**: area 0. Può procedere in parallelo con l'area 2 usando eventi finti.

## Cosa costruire

- **Coda dei messaggi**: riceve `EngineerEvent` e `RadioMessage`, li ordina per priorità, scarta quelli scaduti, evita le ripetizioni. Un messaggio critico interrompe quello in corso.
- **Quando parlare**: i messaggi non critici aspettano un tratto tranquillo (gas aperto, sterzo dritto), ricavato da `RaceState`. Mai mentre il pilota sta parlando col tasto premuto.
- **Dalla frase al suono**: resa della frase dal catalogo, poi sintesi vocale attraverso l'interfaccia `TextToSpeech`.
- **Scelta del motore vocale** con una prova comparativa in italiano su qualità, ritardo e licenza. Candidati: Kokoro, voci di sistema di macOS e Windows, edge-tts. Piper solo come programma esterno, per via della licenza. Obiettivo: circa un secondo tra richiesta e primo suono, accettato da Filippo (prima era 700 ms).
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

- ~~Motore vocale predefinito~~: deciso, Kokoro `im_nicola` (vedi Registro).
- ~~Voce maschile o femminile~~: maschile. Resta da decidere se dare un nome all'ingegnere.

## Registro

**Fatto**

- Prova comparativa delle voci italiane (14 novembre 2026, Mac di Filippo, frase di prova di 3 frasi brevi). Tempi per la frase intera:
  - voci di sistema di macOS (Alice, Eddy, Flo, Reed, Rocko, Sandy, Shelley): circa 0,9 s;
  - Kokoro `if_sara` e `im_nicola`: 1,1 s sul processore, più 1,5 s di caricamento;
  - edge-tts Diego, Elsa, Isabella: 0,8–0,9 s al primo suono; Giuseppe multilingue: 2,1 s;
  - Piper `paola` medium: 1,3 s; `riccardo` x_low: 0,4 s (tutti e due compreso l'avvio).
- **Scelta di Filippo: Kokoro `im_nicola`** (locale, Apache-2.0). Scartate: edge-tts Diego, piaciuta ma online, con un servizio non ufficiale e in contrasto con "sintesi locale" di PLAN.md; edge-tts Giuseppe, accento francese su "medie"; Piper, GPL e qualità inferiore; voci di macOS, meno naturali ma tenute come riserva. Le voci "Avanzate" di macOS (Federica, Luca) non sono state provate.
- Kokoro su Mac: l'italiano passa da espeak-ng (`espeakng-loader`), che fallisce con `phontab: No such file or directory` se il percorso dei dati è troppo lungo (per esempio dentro una cartella temporanea profonda). Con i dati copiati in un percorso corto funziona.
- Passo 1: `RadioConfig` (`[radio]`: `verbosity`, `repeat_window_s`, `max_queued`) in `radio/config.py`, coda dei messaggi in `radio/queue.py`. La coda gestisce priorità, ordine d'arrivo, scadenza (calcolata da `created_at`, e da ricontrollare dopo la sintesi con `is_expired`), interruzione dei `CRITICAL` con `interrupts`, anti-ripetizione per `dedupe_key` (il testo, se la chiave manca), sostituzione di un messaggio in attesa con uno più fresco, filtro di loquacità, limite di lunghezza. Verifica: `uv run pytest tests/radio`.
- Passo 2: `TalkGate` in `radio/gate.py`. Col tasto "parla" premuto non si parla mai, nemmeno per un critico; dopo `ptt_max_s` (30 s) la pressione si considera rilasciata, nel caso il pacchetto del rilascio sia andato perso. I messaggi non critici aspettano un tratto tranquillo: gas almeno 0,9, sterzo entro 0,15, freno al massimo 0,05, il tutto per 0,5 s. Contano come tranquilli anche la corsia box, l'auto ferma, gli input di guida sconosciuti e lo stato fermo da più di 2 s (pausa, menu), così la radio non resta muta per mancanza di dati. Soglie in `[radio]`. Verifica: `uv run pytest tests/radio`.

**Da fare**

3. `TextToSpeech` con Kokoro `im_nicola`, modello caricato all'avvio, memoria delle frasi fisse, riserva sulla voce di sistema (`say` su Mac, SAPI su Windows). Risolvere il percorso dei dati di espeak-ng in modo valido su Mac e su Windows.
4. Uscita audio locale con `sounddevice`, più i comandi `muretto audio devices` e `muretto audio test`.
5. `create_module`: bus, catalogo (`system.toml`), coda, sintesi, uscita; pubblicazione di `radio.spoken`.
6. Controlli: UDP Action 2 e 4, loquacità.
7. Effetto radio facoltativo.
8. Gara simulata completa e misure finali.

**Dubbi aperti**

- Nome dell'ingegnere (non urgente).
- Le soglie del tratto tranquillo sono stime: vanno provate in una gara vera. Se un messaggio NORMAL resta troppo a lungo in attesa scade e non viene detto; per ora va bene così.

**Richieste ad altre aree**

- Area 7: Kokoro porta con sé PyTorch e un modello da circa 330 MB; il peso sul PC dell'amico durante il gioco va misurato.
