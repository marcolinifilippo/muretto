# Area 4 — Conversazione

**Obiettivo**: tenere premuto un tasto, fare una domanda a voce e ricevere una risposta breve e corretta in meno di 3 secondi.

**Dipende da**: aree 0, 1 e 3.

## Cosa costruire

- **Tasto**: ascolto di `ptt.pressed` e `ptt.released`. Modalità predefinita "tieni premuto", in alternativa "premi per iniziare, premi per finire". Suono di conferma all'inizio e alla fine.
- **Microfono**: dispositivo d'ingresso scelto per nome dalla configurazione. Durata massima di una registrazione.
- **Trascrizione** attraverso l'interfaccia `SpeechToText`, con due implementazioni: Whisper locale sul processore e un servizio via API. La scelta è una riga di configurazione: locale sul Mac di Filippo, via API sul PC dell'amico per non pesare sul gioco. Al momento dell'implementazione verificare quali servizi di trascrizione sono davvero gratuiti.
- **Niente risposte a parole chiave** (decisione di Filippo del 2/12/2026): ogni domanda va al modello con gli strumenti, anche "ripeti", "silenzio" e "parla di meno" (strumento `radio_control`). Prima del 2/12 c'erano risposte locali per i dati più comuni: sono state tolte perché sbagliavano su domande leggermente diverse.
- **Modello linguistico** per tutto il resto, attraverso `LLMClient` compatibile con l'interfaccia OpenAI:
  - catena di fornitori in ordine (Groq, poi Gemini, Ollama facoltativo), con passaggio automatico al successivo in caso di limite raggiunto, errore o risposta troppo lenta;
  - nomi dei modelli nella configurazione. Verificare al momento quali modelli sono disponibili nel piano gratuito, perché cambiano spesso;
  - una chiave API per persona.
- **RaceBrief**: riassunto compatto dello stato di gara, al massimo circa 600 token, più gli ultimi messaggi radio e gli ultimi scambi della conversazione.
- **Istruzioni al modello**: ingegnere di pista, italiano, al massimo due frasi, usa solo i dati del riassunto, se un dato manca lo dice.
- **Risposta in voce**: il testo va alla radio come `RadioMessage`. Se il modello trasmette la risposta a pezzi, pronunciare la prima frase appena è completa.
- **Comandi a voce** semplici (silenzio radio, parla di meno, parla di più, ripeti): sono lo strumento `radio_control`, il modello non dice altro.
- **Bilancio dei consumi**: contatore di richieste e token della giornata, con avviso quando ci si avvicina al limite.

## Fuori dallo scopo

Calcoli di strategia (li fa l'area 2; il modello li riceve già pronti). Ascolto continuo senza tasto. Ascolto attraverso Discord.

## Da riusare

Struttura della catena vocale e impianto di valutazione delle risposte di agentic-race-engineer (MIT).

## Fatto quando

- Con il simulatore in corsa: tasto, domanda detta al microfono, risposta corretta a voce.
- Tempo tra rilascio del tasto e primo suono misurato e annotato: obiettivo 3 secondi (dal 2/12 non ci sono più risposte locali).
- Il passaggio al fornitore di riserva è provato simulando un errore di limite.
- Senza internet ogni domanda riceve un "non riesco a collegarmi" e gli avvisi automatici continuano. (Cambiato il 15/11/2026 con Filippo: la trascrizione è solo via API, quindi senza rete nessuna domanda arriva.)
- Un insieme di domande di prova con risposta attesa, eseguibile a comando, per confrontare modelli diversi.
- Prova vera: il microfono del Mac capisce Filippo alla distanza a cui gioca. Se non basta, annotarlo e proporre l'alternativa.
- Ai servizi esterni vanno solo testo e riassunto di gara, oltre all'audio della domanda se la trascrizione è via API. È scritto nel README.

## Decisioni aperte

- Modelli predefiniti per Groq e Gemini.
- Grandezza del modello Whisper locale: compromesso tra precisione e velocità.

## Registro

Lavoro nel worktree `../muretto-conversazione`, ramo `area/04-conversazione` (partito da `origin/main` il 15/11/2026). Verifica di tutto: `uv sync --all-extras`, poi `uv run pytest tests/conversation` e `uv run ruff check src tests`.

**Fatto**

- Passo 1: `[conversation]` e `[llm]` in `conversation/config.py`, documentate in `config.example.toml`. Una tabella per fornitore (`[llm.groq]`, `[llm.gemini]`, `[llm.ollama]`) con `model`, `api_key`, `base_url`, `daily_requests`. Un fornitore senza modello, o senza chiave (tranne ollama), si salta con un avviso. I nomi dei modelli sono vuoti apposta: si scelgono dopo aver letto i limiti veri (vedi Dubbi).
- Passo 2: `conversation/ptt.py`, tasto "tieni premuto" o "premi/premi". Dopo `max_listen_s` (15 s) la registrazione si chiude da sola anche se il rilascio si perde; il rilascio che arriva dopo viene ignorato. Le pressioni sotto `min_listen_s` sono scartate. Bip di inizio e fine in `beeps.py`.
- Passo 3: `conversation/mic.py`, microfono a 16 kHz mono scelto per nome come l'uscita audio; resta aperto solo mentre ascolta. `uv run muretto mic devices` e `uv run muretto mic test` (registra e riascolta). Provato sul Mac di Filippo il 15/11: trova "Microfono MacBook Air", registrazione e riascolto vanno. **Non provato alla distanza di gioco.**
- Passo 4: trascrizione **solo via API**, Groq Whisper (`stt.py`, `GroqWhisper`, chiave di `[llm.groq]`). Decisione di Filippo del 15/11: Whisper locale rallenterebbe il PC dell'amico. faster-whisper è escluso anche per licenza (PyAV carica FFmpeg con x264 e x265 GPL, vedi `docs/SOURCES.md`). pywhispercpp (MIT) era stato provato e poi tolto, modelli cancellati. Nota dalla prova: la voce Eddy di macOS è trascritta malissimo da ogni Whisper, Alice benissimo. **Non provato con la chiave vera.**
- Passo 5: risposte locali in `local.py` (distacco davanti e dietro, posizione, gomme, carburante, meteo), frasi in `catalog/<lingua>/conversation.toml`. Le domande di consiglio ("conviene", "quando", "devo"…) e quelle con più argomenti vanno sempre al modello. Un dato mancante si dice mancante.
- Passo 6: `brief.py`, RaceBrief di circa 270 token con `sample_race_state`; si accorcia da solo fino a stare sotto i 600.
- Passo 7: `llm.py`, `ChainClient` compatibile OpenAI solo con `urllib`, a pezzi (SSE). Passa al fornitore successivo con 429, errori del server, chiave rifiutata, rete assente o nessun primo pezzo entro `timeout_s`. `sentences()` dà ogni frase appena è completa. `usage.py`: richieste e token del giorno per fornitore in `sessions/llm_usage.json`, con i limiti dichiarati da Groq nelle intestazioni (`x-ratelimit-*`) e un avviso nel log al `warn_at_pct`. Provato con un server HTTP finto, compreso il limite raggiunto.
- Passo 8: `module.py` e `create_module`. Tasto, microfono, trascrizione, risposta locale o modello, frasi alla radio come `RadioMessage` CRITICAL senza `interrupts`. Senza rete: "non riesco a collegarmi". Comandi a voce (15/11, dopo aver unito il ramo `area/03-radio-control` dell'area 3): "ripeti", "silenzio radio", "riattiva la radio", "parla di meno", "parla di più" vanno alla radio come `radio.control` (`repeat`, `mute`, `unmute`, `less`, `more`); la conferma a voce la dà la radio. Con lo stesso ramo la radio non applica più l'anti-ripetizione alle risposte (`source` `llm` e `system`). Test con bus vero e oggetti finti.

- Passo 9: domande di prova in `conversation/evals_it.toml` (26 casi: 16 con risposta locale o comando radio, 10 per il modello con le parole che la risposta deve o non deve contenere e al massimo due frasi). `uv run muretto ask eval` le esegue tutte, `--local-only` solo quelle locali (senza rete), `--provider gemini` e `--model <nome>` per confrontare. `uv run muretto ask <domanda>` fa una domanda scritta. Il riepilogo dà il tempo al primo pezzo di risposta e i consumi del giorno, con i limiti dichiarati dal fornitore. Le domande locali passano tutte; quelle per il modello **non sono ancora state provate** (mancano le chiavi). La prova ha trovato un errore: "quanto mi manca dal primo" riceveva i distacchi davanti e dietro, ora c'è la risposta locale `conversation.gap_leader`.

- Passo 10 (in parte, 15/11, chiavi di Filippo). **Groq**: limiti letti dalle intestazioni, 1000 richieste al giorno e 8000 token al minuto per i modelli di testo (una domanda usa circa 1200 token). Modelli di testo generici del piano gratuito: `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`. Risultati di `muretto ask eval`: Qwen 23/24 (unico errore dell'eval, corretto), primo pezzo di risposta in 0,14–0,52 s, mediana 0,26 s; gpt-oss-120b 23/24, si ferma a metà frase; gpt-oss-20b 21/24, inventa e risponde in inglese. I gpt-oss vogliono `reasoning_effort = "low"`, altrimenti consumano tutti i token ragionando e rispondono vuoto. **Scelto da Filippo: `qwen/qwen3.8-27b`**, messo nel suo `config.toml`. Una risposta di Qwen ha detto "Russell che ci preme", ma Russell è davanti: va tenuto d'occhio. Groq Whisper (`whisper-large-v3-turbo`) su due domande dette con la voce Alice: 0,2–0,3 s, testo giusto. **Gemini**: la chiave di Filippo (comincia con `AQ.`) viene rifiutata con "Invalid Auth key"; va rifatta da AI Studio. Finché manca non c'è riserva.

- Strategia nel riassunto (15/11): `strategy_view.py` scrive il piano più rapido calcolato dall'area 2 (`strategy.rules.pits.plan_for`, `pitloss.pit_loss_s`), le alternative più lente con i secondi in più e il costo di una sosta. Le istruzioni al modello dicono di seguire quella riga per le domande di strategia e di dire che manca il calcolo se non c'è. Prova sulla registrazione di Silverstone a metà del giro 4 (P3, morbide da 3 giri), domanda «Posso mettere le hard invece delle medie?». Prima: «Sì, puoi montare le hard al prossimo pit stop.» Dopo: «No, il piano calcolato prevede le medie a fine giro 6 per gestire l'usura al 53% al traguardo. Le hard non sono nel piano e non ho dati per valutarle.» Primo suono dopo 1,8 s, voce Eddy compresa, domanda scritta. Poi, con `strategy.options.strategy_options` dell'area 2 (ramo `area/02-strategia-opzioni`, unito qui il 15/11), il riassunto ha anche il confronto per mescola della prossima sosta (a Silverstone: medie il piano, dure +1,9 s, morbide +14,6 s) e per numero di soste. Risposta: «No, le hard costerebbero 1.9 secondi in più rispetto al piano. Il calcolo indica che le medie sono la scelta più veloce per la sosta a fine giro 6.» Primo suono dopo 1,3 s. Su richiesta di Filippo le istruzioni dicono che i secondi della strategia sono stime del modello di gara, da dire arrotondate: «No, le hard costerebbero circa due secondi in più rispetto alle medie nel piano calcolato.» (primo suono dopo 2,9 s in quella prova: la latenza di Groq varia).

- README (15/11): sezione "Asking the engineer" con le domande locali, i comandi radio, la configurazione di Groq e "What leaves your computer": l'audio della domanda va a Groq, il testo della domanda va al modello con il riassunto di gara, gli ultimi messaggi radio e gli ultimi scambi. Scritto che senza internet non si possono fare domande. Nuovi comandi nella tabella. La riga **Status** in cima al README è di un'altra area e non l'ho toccata: oggi dice che la radio non c'è ancora, ed è superata.

- Prova con la voce di Filippo (15/11): domande registrate col microfono del MacBook Air alla distanza di gioco (picco -19 dBFS), poi trascritte e risposte sulla registrazione di Silverstone al giro 4. «Dimmi il distacco da Hamilton» e «A che giro ci dobbiamo fermare?» trascritte perfettamente in 0,32 s. Primo suono dalla fine della registrazione: 1,6 s per tutte e due, sia locale sia modello. Per la risposta locale l'obiettivo di 1 s non è raggiunto: 0,3 s di trascrizione, il resto è la sintesi della voce Eddy con l'effetto radio (area 3). La prova ha portato a: distacco da un pilota nominato (`_gap_to`, dalla differenza dei distacchi dal primo), domande su un altro pilota diverse dal distacco mandate al modello, nomi in maiuscolo scritti normalmente (`display_name` dell'area 2 nelle risposte locali, titolo nel riassunto).
- **Blocco del microfono, corretto (15/11)**. Alla terza domanda registrata lo script si era fermato dentro PortAudio: `FinishStoppingStream` → `AudioOutputUnitStop`, che aspetta per sempre un mutex di CoreAudio (PortAudio V19.7.0 di `sounddevice` 0.5.6, macOS 27.0.1, MacBook Air). Riprodotto senza voce: aprendo e chiudendo lo stream ogni 0,6 s si blocca al ciclo 8 con `stop()` e al 38 con `abort()`. Soluzione scelta da Filippo: `LocalMic` apre lo stream una volta (`open`, all'avvio del modulo, in un thread) e lo chiude solo a `close` (alla fine). `start` e `stop` decidono soltanto quale audio tenere, senza chiamare PortAudio: l'audio fuori dalla pressione del tasto viene scartato subito. Apertura e chiusura girano in un thread di aiuto con `timeout_s` (3 s): se CoreAudio si blocca, muretto smette di aspettare e va avanti. Prova sul Mac, 4 volte 100 domande: nessun blocco, start più stop al massimo 85 ms; la chiusura finale si è bloccata 2 volte su 4, abbandonata dopo 3 s, e il programma è uscito normalmente. Conseguenza: l'indicatore del microfono di macOS resta acceso finché muretto gira (scritto nel README). Verifica: `uv run pytest tests/conversation/test_mic.py`.

- Chiusura (15/11): Filippo ha approvato il cambio di `docs/PLAN.md` (riconoscimento vocale solo via API) e del criterio "senza internet". La prova completa col simulatore (tasto del simulatore, microfono, risposta a voce, tutto insieme) non è stata fatta: Filippo ha deciso di aprire la PR fidandosi delle prove a pezzi (tasto con i test, microfono e trascrizione con la sua voce, risposte sulla registrazione di Silverstone).

- **Correzioni dopo il collaudo di Spa (16/11/2026, ramo `fix/collaudo-spa`)**. Dalla gara vera (log e `radio.jsonl`) sono usciti questi difetti, tutti trattati:
  - Ricerche locali nuove (`lookup.py`, senza modello): giri fatti e mancanti, settori propri (ultimo giro e migliori) e di un altro pilota (solo il giro in corso: i giri passati degli altri non sono nello stato), tempo ultimo e migliore, giro più veloce, posizione e gomme di un pilota nominato (con il distacco da te), vita stimata delle gomme (cifra del gioco se c'è, altrimenti stima al 75%), danni completi e solo ali (anche "intatta"). Un dato assente si dice assente. Il modello riceve solo le righe che servono alla domanda (`extra_lines`), così il riassunto non cresce.
  - Strategia: il riassunto non ha più la parola "Strategy" né "riassunto" nelle istruzioni, e `clean_answer` toglie "nel riassunto di gara" dalle risposte. Senza piano, "qual è la strategia?" riceve una risposta locale con il motivo (`strategy.options.missing_reason`); per le altre domande il riassunto dice al modello che non c'è un piano e perché. Sotto safety car o VSC "ci fermiamo?" è locale (`strategy.scadvice`): sì o no con gli stessi criteri di `sc.box`, e la posizione di rientro stimata.
  - Trascrizione (`hearing.py`): lingua sempre inviata, `temperature` 0, vocabolario e piloti presenti come prompt di Whisper, correzione dei nomi sui piloti della sessione (difflib), "Hers" in ERS e "safety card" in safety car. Risposta `verbose_json`: se `avg_logprob` è sotto -1 o la frase è tronca o è una parola sola, "non ho capito, ripeti" invece di rispondere.
  - Niente modello per le registrazioni senza voce (livello sotto `min_voice_dbfs` per meno di `min_voice_s`, il log dice il livello), per i "grazie" e per le frasi inventate da Whisper sul silenzio. Un testo vuoto non fa più dire "non ho capito": silenzio.
  - Riserva: `fallback_model` nella stessa tabella del fornitore, provato subito dopo il primo modello e prima del fornitore successivo. Un timeout non dice più "nessun collegamento" ma "risposta non arrivata, ripeti".
  - Domande di Spa aggiunte a `muretto ask eval` (35 casi, tutti i locali passano senza rete; i casi per il modello sono da provare con la chiave).
  - **Non provato**: soglia `-46 dBFS` e `-1.0` di Whisper su voce e microfono veri; i casi per il modello; la riserva con la chiave. Nel `config.toml` di Filippo va aggiunto `fallback_model` (file fuori da git, non toccato).

- **Correzioni dopo il collaudo del pomeriggio (16/11/2026, ramo `fix/collaudo-2`)**:
  - Risposte locali solo per richieste di un dato: una domanda con "se", "quindi", "allora", "perché", "ipotesi", "nel caso", "e se", "neanche" va al modello (`local.asks_for_reasoning`). Eccezione: "mi fermo con la safety car?" ha un numero calcolato dalle regole e resta locale, tranne con "quindi" o "perché". Se la risposta locale non ha il dato (`conversation.no_data`) la domanda passa al modello invece di dire "non ho il dato" (se lo stato manca del tutto resta la frase locale).
  - Qualifica e prove: `timing.with_best_lap_gaps` riempie i distacchi dai tempi migliori (primo, chi precede, chi segue) sullo stato che riceve il modulo; il riassunto e le risposte locali li usano.
  - Meteo: la risposta dice il primo campione con pioggia o probabilità almeno al 50% (`RAIN_PCT`), non l'ultimo, e cosa vuol dire per le gomme (intermedie se si hanno le slick).
  - Squadre: "i piloti della Haas" (`lookup.team_cars`, nomi alternativi per Red Bull, Racing Bulls, Aston Martin, Sauber/Audi); le squadre vanno anche nel suggerimento a Whisper e "ass" diventa "Haas". Una squadra non presente va al modello.
  - Nomi: `[driver] name` (se diverso da "Driver") al posto del gamertag e `[driver] teammate_name` al posto di "Utente" per il compagno di squadra (`core.names.apply_names`, commit `core:`). Va applicato da chi parla: l'ho fatto in strategia e conversazione, le altre aree (report, coach, dashboard) no.
  - Motore e cambio: i due valori del pacchetto CarDamage (`engineDamage`, `gearBoxDamage`) crescono con l'uso e in carriera si portano da una gara all'altra (nella registrazione di Silverstone 0-3% in sette giri, a Spa 61 e 38). Ora si dicono "usura", separati dai danni di carrozzeria (ali, fondo), nelle risposte, nel riassunto e nelle frasi di `damage.engine` e `damage.gearbox`. **Non verificato sulla specifica EA** (la pagina risponde 403): il nome si basa su quello che abbiamo registrato.
  - "Ripeti": la radio (area 3, commit `radio:` a parte, una riga in `on_session_ended`) dimentica l'ultimo messaggio a fine sessione.
  - `muretto ask eval`: 10 casi nuovi con gli scenari `qualifying`, `haas`, `rain_forecast` (42 casi, tutti i locali passano senza rete; i 3 per il modello non provati con la chiave).
  - **Sprint: non fatto.** La specifica EA non si è potuta leggere (403 dal forum EA) e nessuna delle 8 sessioni di oggi è una sprint (`meta.json`: time_trial, qualifying, race, practice). `telemetry/gamedata.session_type` mette 5-14 in `QUALIFYING` e 15-17 in `RACE`. Per distinguere qualifica sprint e gara sprint servono i valori veri di `m_sessionType` (e, se c'è, un campo che separi la gara sprint dalla gara) e una sessione registrata: è lavoro dell'area 1, vedi Richieste.

- **Strumenti per il modello (ramo `fix/strumenti`, 1/12/2026)**. Il modello non riceve più solo il riassunto: `ChainClient.stream` gli offre il registro di `conversation/tools.py` (nove strumenti: pilota, settori, giro più veloce, passo, gara, danni, piano soste, meteo, energia) e ne esegue le chiamate sullo stato corrente, al massimo 3 giri di chiamate. Prima servono comunque `core: CarLap` e la storia dei giri di ogni auto (area 1, SessionHistory). Ordine in `handle_question`: comando radio, risposta locale, modello con gli strumenti. Le risposte locali e i comandi radio restano davanti al modello (decisione di Filippo del 1/12: sono più veloci e senza token); le parole chiave non sono sparite, ma fanno solo questo. Una domanda locale senza dato, o una domanda di ragionamento, va al modello con gli strumenti. Il log dice quali strumenti ha usato (`tools: ...`).
  - `muretto ask eval` ha `--pause <s>` (Groq: 8000 token al minuto, senza pausa le ultime domande prendono 429) e `--no-tools` (confronto sullo stesso codice). Il riepilogo di ogni caso mostra gli strumenti usati. Verifica: `uv run muretto ask eval --pause 25 [--no-tools]`.
  - Prova con la chiave di Filippo, Qwen 3.8 27b, 53 casi, pausa 25 s: **53/53 sia senza strumenti sia con**. Il primo pezzo di risposta (mediana) passa da 0,27 s a 0,74 s (max 0,66 s → 1,92 s); sette risposte hanno chiamato strumenti (`pit_plan`, `energy`, `pace`, `race`, `driver`). Costo: 15.900 token per l'intera prova senza strumenti, circa 64.000 con (4 volte): con 8000 token al minuto servono pause, e in gara le domande ravvicinate possono prendere 429 (la riserva c'è solo se Gemini è configurato).
  - Tempi tra fine della frase e primo suono, con la voce Alice sulla registrazione di prova (4 domande, 1 prova ciascuna, 22 s tra una e l'altra): trascrizione 0,31 s (max 0,37), modello con strumenti 0,84 s (max 1,39), senza 0,67 s (max 1,91). **La sintesi della voce non è inclusa**: nella prova del 15/11 il resto del tempo era la sintesi (1,3 s sul locale). Stima: circa 2,5 s con il modello e gli strumenti. **Non misurato con tasto e microfono veri.**
  - Limite visto: nella prova di «Com'è il mio passo rispetto a Russell?» il modello ha chiamato `pace`, che non aveva i giri (lo stato di prova non ha la storia dei giri) e ha detto «non ho il dato». Ora `pace` dà anche `last_lap` e `best_lap`, ma una prova successiva con la chiave ha risposto lo stesso «non ho l'ultimo giro di Russell» anche con il dato presente. Con i dati veri di SessionHistory i giri ci sono, ma **va riprovato in gara**. Senza strumenti la stessa domanda riceveva la risposta giusta dal riassunto.

**Da fare**

1. Riprovare le domande sul passo degli altri piloti con dati veri (vedi sopra); se il modello ignora ancora i dati degli strumenti, rafforzare la descrizione di `pace` o rimettere `last_lap` del riassunto.
2. Prova completa col simulatore e con una gara vera su Xbox: tasto del gioco, microfono, risposta a voce, tutto insieme. Annotare i tempi tra rilascio e primo suono (obiettivo 1 s locale, 3 s modello; nelle prove a pezzi 1,3–2,9 s).
3. Quando Filippo vuole: Gemini come riserva (vedi Dubbi).
4. Ridurre il tempo delle risposte locali (1,6 s contro 1 s), che oggi va quasi tutto nella sintesi della voce (area 3).

**Dubbi aperti**

- Gemini rimandato da Filippo (15/11): per ora nessuna riserva, solo Groq. Quando si riprende: chiave nuova da AI Studio (quella attuale, che comincia con `AQ.`, è rifiutata), scegliere il Flash-Lite e provare il passaggio di riserva. Il passaggio è già provato con server finti.
- Idea rimandata da Filippo: far imparare all'area 2 il passo vero di ogni mescola e l'usura per pista dalle gare registrate di Filippo, al posto dei valori fissi di `strategy/pitmodel.py`. Oggi i secondi del confronto mescole sono stime e l'ingegnere li dice come tali.
- `sample_race_state` riempie `fuel_remaining_laps` come giri di benzina, mentre nei dati veri è il margine (già segnalato dalle aree 2 e 5). Le risposte locali lo trattano come margine.

**Richieste ad altre aree**

- Area 1: sprint. Incollare qui o in `docs/formats` la tabella `m_sessionType` di F1 25 (la pagina EA non si apre da qui), registrare una qualifica sprint e una gara sprint, poi distinguere i due tipi in `SessionType` (commit `core:`). Dopo, strategia e conversazione le trattano come qualifica e gara.
- Area 1: applicare `core.names.apply_names` una volta sola nello stato che pubblica, così nomi e compagno valgono per tutte le aree.

- Area 3: l'uscita audio (`radio/output.py`) apre e chiude uno stream PortAudio per ogni messaggio. Sul Mac di Filippo la chiusura di uno stream PortAudio si blocca a volte dentro CoreAudio (vedi il blocco del microfono). Non l'ho visto capitare all'uscita, ma conviene provarlo con molti messaggi di fila e, se capita, usare la stessa difesa (stream aperto o chiusura con tempo massimo).

- Fatte: `radio.control` e anti-ripetizione (area 3, ramo `area/03-radio-control`) e `strategy_options` (area 2, ramo `area/02-strategia-opzioni`), tutti e due uniti in questo ramo il 15/11. Vanno uniti a `main` prima o insieme a questo.

- **Correzioni del 2/12/2026 (ramo `fix/domande`, PR #20)**, dalle decisioni di Filippo dopo le sessioni di Las Vegas e Losail del 1/12:
  - Niente più risposte a parole chiave: tolti `local.py` e `lookup.py` e le frasi del catalogo collegate. Ogni domanda va al modello con gli strumenti; "ripeti", "silenzio", "parla di meno/più" sono lo strumento `radio_control` (dopo di lui il modello non parla: `llm.SILENT_TOOLS`). Senza rete solo "non riesco a collegarmi".
  - Se la prima frase dice "non ho il dato" senza aver chiamato uno strumento, la domanda si rifà con `tool_choice=required` (`llm.LACKS_DATA`).
  - Quota: istruzioni e strumenti uguali a ogni domanda e in testa, dati di gara in fondo (`module.build_messages`). `muretto ask eval` stampa token per domanda e token presi dalla cache. Prima (Qwen su Groq): circa 3.550 senza strumenti, 7.300-9.500 con un giro di strumenti. Dopo: circa 3.700 e 7.500, con circa 2.000 per giro dalla cache. Il totale lordo scende poco; **non verificato** se Groq conti i token in cache nel limite di 8.000 al minuto. Nell'eval completa (81 casi) la media è stata 7.660 token e Qwen ha preso molti 429, con il fallback `openai/gpt-oss-120b` (ora predefinito, `PROVIDER_DEFAULTS`) a rispondere.
  - Decisioni del pilota: strumento `compare_options` (`conversation/decisions.py`): piano delle regole, alternativa (mescola, sosta prima o ora, nessuna sosta) con secondi persi, usura a fine gara, posizione al rientro, distacco dalle auto vicine. Le istruzioni vietano "segui il piano".
  - Strategia del gioco: `core:` ha `SessionInfo.pit_window_ideal_lap`, `pit_window_latest_lap`, `pit_rejoin_position` e `TyreSet.recommended`; strumento `game_strategy` con il confronto con il piano. Verifica sulle registrazioni: `20261201-193705` è una prova a tempo a Monaco, tutti zeri; in quella di Silverstone del 14/11 la finestra va 6-12, 5-10, poi 0 dopo la sosta, rientro P20. **Da fare con la registrazione di Filippo**: cambiare la strategia nel menu e confrontare cosa cambia nei pacchetti Session e TyreSets (`recommended_session`).
  - Piano soste stabile (area 2, `strategy/planning.py`, evento `pit.plan_why`): il piano cambia solo se non regge più o se un altro è più veloce di almeno 2 s (4 s nei 3 giri dopo un cambio); un cambio piccolo si segue in silenzio, uno grande si dice con il motivo. Conversazione e riassunto leggono lo stesso piano.
  - Eval: 81 casi (quelli del 1/12 inclusi), `--match` per sceglierne alcuni, `--pause` per il limite di Groq. Ultima passata sui casi falliti: 16 su 23. **Ancora falliti**: "distacco dal primo" in qualifica (risposta senza nome), "se piove... intermedie" (non nomina le intermedie), "come sono andate le qualifiche" e "ho messo le medie..." (risposta vuota di gpt-oss dopo il 429 di Qwen), "ma le medie mi durano 10 giri" e "previsioni, Matteo?" (strumento sbagliato, gpt-oss). Quasi tutti con il modello di riserva perché Qwen era al limite: da rifare con più pausa.
  - **Non provato**: tasto e microfono veri, tempi di risposta in gara, domande ravvicinate (rischio 429).

**Da fare (2/12)**

1. Registrare una gara cambiando la strategia nel menu e leggere i campi del gioco (punto 4).
2. Rifare l'eval completa con pause lunghe e, se serve, ridurre ancora strumenti e riassunto (token per domanda).
3. Area 9: la scheda dice ancora "risposte locali senza modello" per il coach; non esistono più.
