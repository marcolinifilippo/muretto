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

- ~~Motore vocale predefinito~~: deciso, voci di sistema (vedi Registro).
- ~~Voce maschile o femminile~~: maschile. Resta da decidere se dare un nome all'ingegnere.

## Registro

**Fatto**

- Prova comparativa delle voci italiane (14 novembre 2026, Mac di Filippo, frase di prova di 3 frasi brevi). Tempi per la frase intera:
  - voci di sistema di macOS (Alice, Eddy, Flo, Reed, Rocko, Sandy, Shelley): circa 0,9 s;
  - Kokoro `if_sara` e `im_nicola`: 1,1 s sul processore, più 1,5 s di caricamento;
  - edge-tts Diego, Elsa, Isabella: 0,8–0,9 s al primo suono; Giuseppe multilingue: 2,1 s;
  - Piper `paola` medium: 1,3 s; `riccardo` x_low: 0,4 s (tutti e due compreso l'avvio).
- Prima scelta di Filippo: Kokoro `im_nicola`. **Poi scartata**: per l'italiano Kokoro passa da `misaki`, che importa `phonemizer-fork` (GPL-3.0 o successiva) e carica la libreria espeak-ng (GPL-3.0), tutte e due dentro il processo. La strada alternativa (modello con `onnxruntime` ed espeak-ng come programma esterno) non è stata provata.
- **Scelta finale di Filippo: voci di sistema** (`say` su macOS, SAPI su Windows): nessuna dipendenza, offline, nessun problema di licenza. Altre scartate: edge-tts Diego, piaciuta ma online, con un servizio non ufficiale e in contrasto con "sintesi locale" di PLAN.md; edge-tts Giuseppe, accento francese su "medie"; Piper, GPL e qualità inferiore; edge-tts, anche per la licenza LGPL e la rete. Le voci "Avanzate" di macOS (Federica, Luca) non sono state provate.
- Kokoro su Mac: l'italiano passa da espeak-ng (`espeakng-loader`), che fallisce con `phontab: No such file or directory` se il percorso dei dati è troppo lungo (per esempio dentro una cartella temporanea profonda). Con i dati copiati in un percorso corto funziona.
- **Voce predefinita su Mac: Alice** (16/11/2026, scelta di Filippo dopo una seconda prova d'ascolto). Eddy, Reed, Rocko, Flo, Sandy e Shelley sono voci "Eloquence" vecchie, Alice è la voce compatta moderna; nessuna voce Avanzata o Premium era installata. Misure sul Mac (M1, 8 GB), frase di 3,6 s: Alice 0,9 s e 0,24 core, le altre 0,7–0,8 s e 0,35 core. Nella seconda prova sono stati confrontati anche: Pocket TTS (MIT, pesi CC-BY-4.0; primo suono 0,06 s in streaming, 1,6 core, circa 1 GB), Kokoro (1,1 s, 3,8 core) e KittenTTS 2 (nano 0,3 s, 3,8 core): Kokoro e KittenTTS per l'italiano usano espeak-ng (GPL), MOSS-TTS-Nano è troppo lento e pesante (2,3–2,9 s, 4,8 core, 1,7 GB) e non ha voci italiane. Se le voci di sistema non bastassero, la via più semplice resta Pocket TTS come extra facoltativo (`PocketSpeech` che implementa `TextToSpeech`, attribuzioni in `THIRD_PARTY_NOTICES.md`).
  - **Trappola da ricordare**: `say -v Eddy` col nome corto prende una voce inglese omonima (Eddy esiste in 15 lingue) e legge l'italiano con accento inglese. L'app non ha il problema, perché `MacSay` passa il nome completo (`Eddy (Italiano (Italia))`) letto da `say -v '?'`. Chi scrive prove a mano deve usare il nome completo.
- Passo 1: `RadioConfig` (`[radio]`: `verbosity`, `repeat_window_s`, `max_queued`) in `radio/config.py`, coda dei messaggi in `radio/queue.py`. La coda gestisce priorità, ordine d'arrivo, scadenza (calcolata da `created_at`, e da ricontrollare dopo la sintesi con `is_expired`), interruzione dei `CRITICAL` con `interrupts`, anti-ripetizione per `dedupe_key` (il testo, se la chiave manca), sostituzione di un messaggio in attesa con uno più fresco, filtro di loquacità, limite di lunghezza. Verifica: `uv run pytest tests/radio`.
- Passo 3: `radio/speech.py`. `MacSay` usa `say`, che scrive un WAV a 16 bit e 22050 Hz; `WindowsSapi` usa PowerShell e `System.Speech`, con lo script passato come `-EncodedCommand` e voce e percorso in variabili d'ambiente. Il testo entra sempre dallo standard input, mai sulla riga di comando. La voce si sceglie per lingua con `voice_it` e `voice_en`: basta il nome corto ("Eddy"), mentre un nome vuoto prende la predefinita scelta da Filippo, Eddy su Mac (poi cambiata in Alice, vedi sotto) e Microsoft Cosimo su Windows, o la prima voce installata per la lingua se manca. `CachedSpeech` tiene in memoria le ultime `cached_phrases` frasi (predefinito 64) e ha `prewarm` per prepararle all'avvio. Misure sul Mac per "Box, box questo giro. Montiamo le medie.", 3,6 s di audio: Eddy 638 ms, Reed 689 ms, Rocko 705 ms; frase già in memoria: meno di 0,1 ms. **Windows non è provato**: i test controllano solo il comando costruito. Verifica: `uv run pytest tests/radio` (su Mac gira anche una sintesi vera).
- Passo 8 (in parte, 15/11/2026): gara simulata di 8 giri (`SimRace`, seed 1) ricevuta dal modulo telemetry vero via UDP e raccontata dal modulo radio vero, con Eddy, l'effetto radio e gli altoparlanti del Mac. Siccome l'area 2 non è ancora in `main`, gli `EngineerEvent` li ha prodotti una strategia finta di prova: semaforo, fine giro, giro veloce, safety car, una raffica di tre messaggi di priorità diverse, bandiera a scacchi, con frasi di prova. Il programma di prova era nella cartella temporanea della chat, non nella repo.
  - **Velocità reale (1×)**: 13 messaggi detti, **0 sovrapposizioni, 0 detti dopo la scadenza**. Safety car detta 1,1 s dopo l'evento; HIGH dopo 1,4–2,2 s; NORMAL dopo 1,4–11 s, in attesa del tratto tranquillo. Nella raffica l'ordine è stato HIGH, poi i NORMAL nell'ordine d'arrivo; il LOW è stato scartato dalla loquacità. Il simulatore ha premuto UDP Action 2 e il messaggio è stato ripetuto subito. Un NORMAL è andato perso: "fine giro 2" (validità 15 s) è arrivato insieme a un giro veloce ed è scaduto aspettando il rettilineo successivo.
  - **Velocità 4×**: 0 sovrapposizioni e 0 messaggi in ritardo, ma la gran parte dei NORMAL e anche il semaforo (HIGH, 10 s) sono scaduti. A 4× i tratti dritti del simulatore durano meno di 0,5 s, quindi non è un'indicazione per la gara vera.
  - **Replay della gara vera di Silverstone** (registrazione completa del 14/11 in `recordings/20261114-192801.murec.gz` sul Mac di Filippo: qualifica breve più 7 giri con una sosta; velocità reale, guida vera di Filippo, stessa strategia finta più un avviso "box"): **18 messaggi detti, 0 sovrapposizioni, 0 detti dopo la scadenza, nessun NORMAL perso**. Il tratto tranquillo copre il 56% degli stati di gara. NORMAL detti dopo 0–7 s, HIGH dopo 0–3,9 s (il semaforo dopo 3,9 s, in partenza). Un "giro veloce" è stato scartato di proposito, perché la stessa chiave era stata detta 48 s prima (finestra anti-ripetizione di 60 s). Con la guida vera il problema del messaggio perso visto col simulatore non si ripresenta.
  - Da rifare con l'area 2 unita: `muretto sim` più `muretto run` con le regole e le frasi vere.
- Passo 7: effetto radio facoltativo in `radio/effect.py`, acceso per impostazione predefinita su scelta di Filippo (`radio_effect = true`, `radio_beeps = true`). In Python puro, senza numpy: banda 300–3400 Hz (due passa-alto e due passa-basso biquad, formule dell'"Audio EQ Cookbook" di R. Bristow-Johnson, nessun codice copiato), un po' di saturazione morbida, picco all'80%; doppio bip a 1400 Hz prima e bip a 900 Hz dopo. Si applica prima della memoria delle frasi, quindi una frase ripetuta non lo ricalcola. Costo misurato: 110 ms per 3,6 s di voce. Si confronta con `uv run muretto audio test --no-effect`. Verifica: `uv run pytest tests/radio`.
- Passo 6: controlli da tasto, con `GameEvent` `udp_action` (solo la pressione, non il rilascio). `repeat_action` (predefinito 2) ripete l'ultimo messaggio detto; se non è stato detto ancora niente, risponde «Niente da ripetere». `mute_action` (predefinito 4) silenzia la radio: svuota la coda, interrompe il messaggio in corso, lascia passare solo i critici e conferma a voce; premendolo di nuovo la radio si riattiva. Con 0 il controllo è spento. Conferme e ripetizioni sono CRITICAL senza `interrupts`: passano il silenzio, la loquacità e l'attesa del rettilineo, ma non interrompono e non diventano "l'ultimo messaggio". Frasi nuove in `system.toml`, in `it` e `en`: `system.nothing_to_repeat`, `system.radio_muted`, `system.radio_unmuted`. La loquacità resta solo da configurazione (`verbosity`): nessun tasto. Verifica: `uv run pytest tests/radio`.
- Passo 5: `create_module` in `radio/__init__.py` e `RadioModule` in `radio/module.py`. Gli `EngineerEvent` diventano frasi con il catalogo nella lingua di `[driver] language`: diventano `RadioMessage` con `interrupts` solo se critici, con `dedupe_key` e con la scadenza contata dal `timestamp` dell'evento. Un evento senza frase nel catalogo finisce nel log come avviso e viene saltato. Anche i `RadioMessage` pubblicati da altri vanno in coda. Un solo task parla un messaggio alla volta: sintesi e riproduzione girano in thread. Dopo la sintesi il messaggio torna in coda se nel frattempo è arrivato qualcosa di più urgente, viene scartato se è scaduto, e aspetta di nuovo il tratto tranquillo se serve. `radio.spoken` si pubblica quando il messaggio comincia a suonare. La pressione del tasto "parla" interrompe subito il messaggio in corso. A fine sessione la coda si svuota. Se la voce o il dispositivo mancano, `create_module` fallisce e `muretto run` salta l'area con un messaggio nel log. Prova dal vivo su Mac (15/11/2026): un messaggio NORMAL è partito dopo 0,65 s; una safety car pubblicata a 1,8 s lo ha interrotto ed è stata detta a 2,6 s; un LOW è stato scartato dalla loquacità "normal". Verifica: `uv run pytest tests/radio`.
- Passo 4: uscita audio locale in `radio/output.py` (`LocalOutput`, con `sounddevice` nell'extra `radio`). Il dispositivo si sceglie per nome in `[audio] output_device`: un nome esatto vince, altrimenti basta una parte del nome purché sia unica; vuoto vuol dire l'uscita predefinita del sistema. `play` scrive a blocchi di 50 ms, così `stop`, chiamato da un altro thread, interrompe entro circa 50 ms. Comandi: `uv run muretto audio devices` elenca le uscite e segna la predefinita; `uv run muretto audio test` pronuncia la prova radio del catalogo. Con `--device` si prova un'altra uscita, con `--text` un'altra frase. **Provato su Mac il 15/11/2026**: Eddy sugli altoparlanti del MacBook Air, sintesi in 1044 ms per 3,7 s di audio; `--device teams` sceglie "Microsoft Teams Audio"; un nome sbagliato elenca le uscite disponibili. Windows non è provato.
- Stop prima di play (15/11/2026): uno `stop()` che arriva dopo `RADIO_SPOKEN` ma prima che il clip parta sul suo thread non si perde più. `LocalOutput.play()` non azzera lo stop all'inizio: se la richiesta c'è già, la consuma e torna senza suonare; a fine `play()` scarta quella rimasta. Cambio di contratto in `core` (commit `core:` separato, `docs/CONTRACTS.md` aggiornato): `AudioOutput.stop()` ferma il clip in corso **oppure annulla quello che sta per partire**. La firma non cambia. `FakeOutput` dei test ha la stessa regola e un `start_delay_s` per ritardare l'avvio del clip; con questo ritardo i due test di manutenzione passano senza `wait_playing`, che è stato tolto. Nuovi test: `test_stop_before_play_cancels_that_clip`, `test_stop_during_the_last_block_does_not_cut_the_next_clip`, `test_talk_button_before_the_clip_starts_keeps_it_silent`, `test_critical_before_the_clip_starts_replaces_it`; col vecchio `clear()` i test del modulo falliscono. Verifica: `uv run --all-extras pytest tests/radio`. **Non provato con audio vero**, solo con dispositivo finto. Resta una finestra di meno di un millisecondo: uno `stop()` dopo la fine naturale del clip e prima di `queue.finish()` resta pendente e può saltare il clip successivo (messaggio dato per detto). Si chiude solo con un `reset()` nell'interfaccia, rinviato.
- Passo 2: `TalkGate` in `radio/gate.py`. Col tasto "parla" premuto non si parla mai, nemmeno per un critico; dopo `ptt_max_s` (30 s) la pressione si considera rilasciata, nel caso il pacchetto del rilascio sia andato perso. I messaggi non critici aspettano un tratto tranquillo: gas almeno 0,9, sterzo entro 0,15, freno al massimo 0,05, il tutto per 0,5 s. Contano come tranquilli anche la corsia box, l'auto ferma, gli input di guida sconosciuti e lo stato fermo da più di 2 s (pausa, menu), così la radio non resta muta per mancanza di dati. Soglie in `[radio]`. Verifica: `uv run pytest tests/radio`.

- Comandi da altre aree e anti-ripetizione delle risposte (15/11/2026, richiesta dell'area 4). Argomento nuovo `radio.control` (`RADIO_CONTROL` in `core/bus.py`, descritto in CONTRACTS.md) con una stringa: `repeat` ripete l'ultimo messaggio come il tasto; `mute` e `unmute` sono espliciti (se la radio è già in quello stato si ripete solo la conferma); `less` e `more` spostano la loquacità di un livello (essential, normal, full) per la sessione, partendo da `verbosity`, con conferma a voce; agli estremi rispondono "già al minimo/massimo". Un comando sconosciuto va nel log come avviso. La loquacità corrente sta in `MessageQueue.verbosity`. Frasi nuove in `system.toml` (it, en): `system.verbosity_essential`, `_normal`, `_full`, `_min`, `_max`. I `RadioMessage` del bus con `source` `llm` o `system` hanno ognuno una chiave propria, quindi non sono mai scartati come doppioni; quelli con `source` `rule` usano ancora il testo. Le risposte diventano "l'ultimo messaggio" e si possono ripetere. Verifica: `uv run pytest tests/radio`.
**Manutenzione** (15 novembre 2026, ramo `maint/prima-passata`): due test del modulo (`test_critical_cuts_off_the_current_message`, `test_talk_button_stops_and_holds_the_radio`) fallivano sempre su Windows. Causa: `RADIO_SPOKEN` parte un attimo prima che il clip cominci sul suo thread, e `play()` cominciava con `_stop.clear()`, quindi uno `stop()` arrivato in mezzo andava perso. Il difetto è corretto, vedi "Stop prima di play" qui sopra.

**Da fare**

1. Quando l'area 2 è in `main`: unirla in questo ramo e rifare la gara simulata con le regole vere (`uv run muretto sim --laps 8` in un terminale, `uv run muretto run` nell'altro), poi una gara vera su Xbox.
2. Provare tutto su Windows (area 7).

**Dubbi aperti**

- Nome dell'ingegnere (non urgente).
- Messaggi NORMAL che scadono in attesa del rettilineo: è successo una volta col simulatore, mai nel replay di Silverstone con la guida vera. Per ora non si aggiunge un'attesa massima; da riguardare dopo una gara vera con le regole dell'area 2.
- Silenzio radio: per ora lascia passare i critici (safety car, bandiera rossa). Se lo vuoi totale, si aggiunge una chiave.
- Loquacità: ora si cambia a voce (via area 4). Serve anche un tasto?
- Le soglie del tratto tranquillo sono stime: vanno provate in una gara vera. Se un messaggio NORMAL resta troppo a lungo in attesa scade e non viene detto; per ora va bene così.

**Richieste ad altre aree**

- Area 4: `radio.control` e l'anti-ripetizione per le risposte sono pronti; pubblicare `repeat`, `mute`, `unmute`, `less`, `more` per i comandi a voce.

- Area 2: ogni `type` di `EngineerEvent` deve avere la sua frase in `strategy.toml`; quelli senza frase la radio li salta con un avviso nel log.

- Area 7: provare `muretto audio devices` e `muretto audio test` su Windows. Le wheel di `sounddevice` includono PortAudio, anche nella variante ASIO, che però non viene caricata se non la si chiede. Provare anche `WindowsSapi` su Windows vero e verificare che sia installata una voce italiana (Microsoft Cosimo o Elsa); se manca, scrivere nella guida come aggiungerla.

## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**:
- Con `verbosity = "normal"` in gara ora si sentono briefing, debrief e un errore del coach per giro (dopo strategia e distacchi). Un livello scelto in `[aids]` vale anche sopra `verbosity`.
- La stessa frase delle regole non si ripete entro la finestra, anche sotto un'altra chiave.
- A ogni nuova sessione livello e silenzio tornano quelli del config.
- A fine sessione una riga INFO "Radio this session: ..." con detti, filtrati, scaduti per tipo.

**Scelte prudenti**: chiedere a voce di parlare meno vince anche sul livello scelto in `[aids]`, fino a fine sessione. Media sulle registrazioni: 1,9 messaggi al giro (massimo 3,6 nella gara da 5 giri, per i sorpassi subiti): sotto la soglia di 3, non ho abbassato altro.

**Da fare**: provare dal vivo se all'avvio gara briefing e piano batteria (circa un minuto di parlato al primo giro) danno fastidio.

## Aggiornamento del 22 dicembre 2026 (scelta della voce, 1.2.1)

**Fatto**

- Pannello, Impostazioni > Radio: menu delle voci installate per lingua, pulsante **Ascolta** (frase da ingegnere, anche a ingegnere spento), cursore `[radio] voice_rate` (0,5–2,0; predefinito 1,0 = come prima). Il cambio si applica senza riavviare (`voice reload` sullo stdin di `run`) e la cache delle frasi riparte vuota.
- Voce configurata ma non installata: si usa la predefinita, con un avviso nel log e nel pannello (prima era un errore).
- Windows: oltre alle voci SAPI ci sono le OneCore (`Windows.Media.SpeechSynthesis` da PowerShell 5.1), senza diritti di amministratore né modifiche al registro di sistema. Elenco unito senza doppioni ("Microsoft Elsa" e "Microsoft Elsa Desktop" sono la stessa). Se una voce OneCore non parla, si passa a una SAPI. `Test-ItalianVoice` conta anche le OneCore.
- Voci Piper facoltative (`radio/piper.py`): "Piper Paola" (it) e "Piper Joe" (en), solo CC0. `piper-tts` 1.9.2 (GPL) si installa a parte in un ambiente suo, con hash bloccati, nella cartella dati dell'utente; muretto non lo importa, lo lancia e gli parla su stdin. Resta acceso, a priorità bassa. Se fallisce si torna alla voce di sistema.
- Controllo sul runner: il flusso `Voices` (`tools/check_voices.py`) elenca le voci, sintetizza e misura Piper su Windows e macOS.

Verifica: `uv run pytest tests/radio tests/panel`, `uv run python tools/check_voices.py`.

**Scelte fatte senza chiedere**

- Su Windows ora "Microsoft Cosimo" (di solito solo OneCore) viene trovata: dove prima parlava Elsa, senza scelta in configurazione parlerà Cosimo, come era previsto.
- Piper "lenta" = più di 1 s per una frase di 12 parole a modello già caricato; il primo caricamento non conta.
- Non offerta `riccardo` (italiano maschile): la sua scheda rimanda a una licenza che non ho potuto leggere. Non offerte le voci inglesi con licenze non commerciali o non chiare.
- Il modello di "paola" è rifinito da uno addestrato su dati CC BY 4.0: annotato in `THIRD_PARTY_NOTICES.md`.
- La versione MIT di Piper (2023, archiviata) non è stata usata: contiene comunque espeak-ng (GPL) e non regge le voci nuove.

**Da fare / non provato**

- Ascoltare le voci su un Windows vero (OneCore, Cosimo, Piper) e la velocità a orecchio.
- Su macOS la voce inglese predefinita è la prima dell'elenco ("Albert", scherzosa): comportamento di prima, da decidere.

## Aggiornamento del 22 dicembre 2026 (numeri letti dalla voce, 1.3.1)

**Fatto**

- `radio/spoken.py`: `speak_numbers(testo, lingua)` scrive i numeri in parole (it, en) subito prima della sintesi, per Piper, voci Windows e Mac. `SpokenSpeech` sta fuori dalla cache (`build_speech`), quindi la cache usa il testo parlato. Log, `radio.jsonl`, report e pannello tengono il testo originale.
- Tempi sul giro cifra per cifra ("uno e venti, quattro zero sette"), distacchi sotto il secondo in decimi, centesimi, millesimi senza "secondi", il resto con "virgola"; percentuali, `MJ`, `P12`, ordinali, intervalli.
- Restano in cifre, di proposito: curve con lettera ("4b"), intervalli di curve ("alla 14-15"), mescole ("C3"), cifre dentro i nomi ("Felix1907").
- Verifica: `uv run pytest tests/radio/test_spoken.py` (con `MURETTO_SESSIONS=<cartella>` prova anche le frasi registrate) e `uv run python tools/check_voices.py --piper --config config.toml` (voci vere e riascolto con Whisper). Sul Mac: 9 frasi su 10 con gli stessi numeri, con Alice e con Piper Paola; l'unica diversa è la parola "megajoule" trascritta male.

**Scelte fatte senza chiedere**

- Un intervallo che non è di curve si legge "sette, dodici", "tra i giri sette e dodici" o "i giri sette a dodici".
- "1 giri" si legge "un giro"; "alla 8" si legge "all'otto".

**Da fare / non provato**

- Ascoltare in gara se le frasi con molti numeri suonano naturali.
- Il riascolto in CI è saltato: il repository non ha il segreto `MURETTO_GROQ_KEY`.
