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

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
