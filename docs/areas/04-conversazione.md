# Area 4 — Conversazione

**Obiettivo**: tenere premuto un tasto, fare una domanda a voce e ricevere una risposta breve e corretta in meno di 3 secondi.

**Dipende da**: aree 0, 1 e 3.

## Cosa costruire

- **Tasto**: ascolto di `ptt.pressed` e `ptt.released`. Modalità predefinita "tieni premuto", in alternativa "premi per iniziare, premi per finire". Suono di conferma all'inizio e alla fine.
- **Microfono**: dispositivo d'ingresso scelto per nome dalla configurazione. Durata massima di una registrazione.
- **Trascrizione** attraverso l'interfaccia `SpeechToText`, con due implementazioni: Whisper locale sul processore e un servizio via API. La scelta è una riga di configurazione: locale sul Mac di Filippo, via API sul PC dell'amico per non pesare sul gioco. Al momento dell'implementazione verificare quali servizi di trascrizione sono davvero gratuiti.
- **Risposte locali**: le domande più comuni (distacco davanti e dietro, gomme, carburante, meteo, posizione, ripeti) si riconoscono per parole chiave e si rispondono dai dati, senza modello. Sono più veloci e funzionano senza internet.
- **Modello linguistico** per tutto il resto, attraverso `LLMClient` compatibile con l'interfaccia OpenAI:
  - catena di fornitori in ordine (Groq, poi Gemini, Ollama facoltativo), con passaggio automatico al successivo in caso di limite raggiunto, errore o risposta troppo lenta;
  - nomi dei modelli nella configurazione. Verificare al momento quali modelli sono disponibili nel piano gratuito, perché cambiano spesso;
  - una chiave API per persona.
- **RaceBrief**: riassunto compatto dello stato di gara, al massimo circa 600 token, più gli ultimi messaggi radio e gli ultimi scambi della conversazione.
- **Istruzioni al modello**: ingegnere di pista, italiano, al massimo due frasi, usa solo i dati del riassunto, se un dato manca lo dice.
- **Risposta in voce**: il testo va alla radio come `RadioMessage`. Se il modello trasmette la risposta a pezzi, pronunciare la prima frase appena è completa.
- **Comandi a voce** semplici: silenzio radio, parla di meno, parla di più.
- **Bilancio dei consumi**: contatore di richieste e token della giornata, con avviso quando ci si avvicina al limite.

## Fuori dallo scopo

Calcoli di strategia (li fa l'area 2; il modello li riceve già pronti). Ascolto continuo senza tasto. Ascolto attraverso Discord.

## Da riusare

Struttura della catena vocale e impianto di valutazione delle risposte di agentic-race-engineer (MIT).

## Fatto quando

- Con il simulatore in corsa: tasto, domanda detta al microfono, risposta corretta a voce.
- Tempo tra rilascio del tasto e primo suono misurato e annotato: obiettivo 3 secondi con il modello, 1 secondo con le risposte locali.
- Il passaggio al fornitore di riserva è provato simulando un errore di limite.
- Senza internet le risposte locali funzionano e le altre domande ricevono un "non riesco a collegarmi".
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
- Passo 8 (in parte): `module.py` e `create_module`. Tasto, microfono, trascrizione, risposta locale o modello, frasi alla radio come `RadioMessage` CRITICAL senza `interrupts`. Senza rete: "non riesco a collegarmi". Test con bus vero e oggetti finti.

- Passo 9: domande di prova in `conversation/evals_it.toml` (21 casi: 11 con risposta locale, 10 per il modello con le parole che la risposta deve o non deve contenere e al massimo due frasi). `uv run muretto ask eval` le esegue tutte, `--local-only` solo quelle locali (senza rete), `--provider gemini` e `--model <nome>` per confrontare. `uv run muretto ask <domanda>` fa una domanda scritta. Il riepilogo dà il tempo al primo pezzo di risposta e i consumi del giorno, con i limiti dichiarati dal fornitore. Le domande locali passano tutte; quelle per il modello **non sono ancora state provate** (mancano le chiavi). La prova ha trovato un errore: "quanto mi manca dal primo" riceveva i distacchi davanti e dietro, ora c'è la risposta locale `conversation.gap_leader`.

**Da fare**

1. Comandi a voce e "ripeti": servono modifiche all'area 3 (vedi Richieste).
2. Passo 10: prova vera con simulatore, chiavi di Filippo e microfono alla distanza di gioco; misurare il tempo tra rilascio e primo suono (obiettivo 1 s locale, 3 s modello); README su cosa va ai servizi esterni (audio della domanda a Groq, testo e riassunto al modello).

**Dubbi aperti**

- Limiti gratuiti (ricerca del 15/11, solo fonti non ufficiali): Gemini Flash-Lite circa 15 al minuto e 500 al giorno, Flash circa 20 al giorno; Groq Whisper 20 al minuto e 2000 al giorno; Groq testo discordante. Da confermare con le intestazioni di Groq, salvate in `llm_usage.json`, e dalla pagina di Google.
- Modelli predefiniti per Groq e Gemini (Flash-Lite): da scegliere con Filippo.
- Con la trascrizione solo via API, **senza internet le domande a voce non funzionano del tutto**, anche quelle con risposta locale. Il criterio "senza internet le risposte locali funzionano" va cambiato, e `docs/PLAN.md` (riconoscimento vocale "locale oppure API") va aggiornato: in attesa dell'ok di Filippo.
- `sample_race_state` riempie `fuel_remaining_laps` come giri di benzina, mentre nei dati veri è il margine (già segnalato dalle aree 2 e 5). Le risposte locali lo trattano come margine.

**Richieste ad altre aree**

- Area 3: la radio scarta un messaggio del bus con lo stesso testo di uno detto da meno di `repeat_window_s` (60 s). Una risposta uguale a una domanda ripetuta verrebbe persa. Serve un'eccezione per le risposte (per esempio non applicarla a `source` `llm` e alle risposte), oppure un modo per passare una `dedupe_key`.
- Area 3: un modo per chiedere alla radio da un'altra area "ripeti l'ultimo messaggio", "silenzio" e "parla di meno / di più" (per esempio un argomento del bus `radio.control`). Oggi esistono solo coi tasti, e la loquacità solo da configurazione.
