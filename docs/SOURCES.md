# Fonti e licenze

Da dove possiamo prendere codice, da dove solo idee. Muretto esce con licenza MIT: ogni cosa copiata deve essere compatibile.

Regola pratica: **prima di copiare un file, controlla qui**. Se la fonte non c'è, aggiungila con la licenza verificata. Ogni file copiato o adattato va elencato in `THIRD_PARTY_NOTICES.md` con autore, licenza e testo della licenza.

"Verificato" significa: licenza letta nella repo il 14 novembre 2026. Il resto va ricontrollato al momento dell'uso.

## Codice riusabile (licenze permissive)

| Fonte | Licenza | Cosa prendere |
|---|---|---|
| [Pits n' Giggles](https://github.com/ashwin-nat/pits-n-giggles) | MIT (verificato tramite la nota in engenheiro) | Le classi dei pacchetti UDP di F1 25. Prendere dalla repo originale, non dalla copia |
| [engenheiro](https://github.com/yohanfv/engenheiro) | MIT (verificato) | Simulatore di sessione (`simulador.py`), modello di strategia a soste (`estrategia.py`), gestione dei tasti UDP Action, idee per le frasi radio. Codice e commenti sono in portoghese |
| [agentic-race-engineer](https://github.com/trikialaa/agentic-race-engineer) | MIT (verificato) | Struttura della catena vocale, contesto di gara allegato a ogni domanda, impianto di valutazione delle risposte |
| [TracingInsights 2025](https://github.com/TracingInsights/2025) | Apache-2.0 (verificato il 15 novembre 2026) | Dati per pista: tempo perso ai box, posizione delle curve. Citare la fonte e segnalare le modifiche. I tempi ai box sono in `strategy/pitloss.py`, presi attraverso engenheiro; i numeri delle curve in `coach/data/corners.json` (le 24 piste del gioco, dal 5/12/2026), presi direttamente da `<GP>/Race/corners.json` |
| [f1-circuits](https://github.com/bacinger/f1-circuits) (bacinger) | MIT (verificato il 5 dicembre 2026: `LICENSE.md` nella repo) | Il tracciato di ogni pista in GeoJSON. Usato per la minimappa: convertito una volta da `tools/build_outlines.py` in `coach/data/outlines/<pista>.json`. La repo dice che i dati iniziali vengono da una mappa pubblica di Google My Maps e che le altitudini vengono da pagine di Formula 1 e Wikipedia: l'MIT è la licenza dei suoi file, non una garanzia sull'origine dei dati, e lo teniamo scritto qui |

## Solo idee, niente codice

| Fonte | Motivo | Idee utili |
|---|---|---|
| [apexmind-f1-coach](https://github.com/cagriefe/apexmind-f1-coach) | AGPL-3.0: copiarne il codice obbligherebbe muretto alla stessa licenza | Coaching sul proprio giro migliore, misura della latenza audio |
| [Live-race-engineer](https://github.com/akshat240401/Live-race-engineer) | Nessuna licenza: tutti i diritti riservati | Regole deterministiche con tempi di attesa, dashboard via WebSocket |
| [AiMotor](https://aimotor.eu/) | Prodotto commerciale | Consigli a voce durante la guida, analisi dei giri a fine sessione. Non usare nome, logo o contenuti |

Riscrivere un'idea va bene. Tradurre un file riga per riga no.

## Documentazione ufficiale

- [Specifica UDP di F1 25](https://forums.ea.com/blog/f1-games-game-info-hub-en/ea-sports%E2%84%A2-f1%C2%AE25-udp-specification/12187347) pubblicata da EA: riferimento per i pacchetti. Non va copiata nella repo.

## Librerie candidate

| Libreria | Licenza | Nota |
|---|---|---|
| Kokoro (sintesi vocale) | Apache-2.0, ma per l'italiano richiede `phonemizer-fork` (GPL-3.0+) ed espeak-ng (GPL-3.0) | Scartata dall'area 3 il 14/11/2026 per le dipendenze GPL |
| Piper (sintesi vocale) | GPL-3.0-or-later nella versione mantenuta (`piper-tts` 1.9.2, verificato il 22 dicembre 2026) | **Non importarla come libreria** in un progetto MIT. Usata dall'area 3 come programma esterno facoltativo, scaricato dal pannello su richiesta |
| Voci Piper `paola` (it) e `joe` (en) | Registrazioni CC0 (schede dei modelli in `rhasspy/piper-voices`, verificate il 22 dicembre 2026) | Scaricate solo su richiesta. Le altre voci italiane (`riccardo`) e diverse inglesi hanno licenze non chiare o limitate: non offerte |
| Voci di sistema (macOS, Windows) | del sistema operativo | Scelte dall'area 3: `say` e SAPI, chiamati come programmi esterni |
| edge-tts | da verificare | Gratis ma richiede internet e usa un servizio non pensato per questo |
| faster-whisper (riconoscimento vocale) | MIT, **escluso** | Importa sempre PyAV, che carica FFmpeg collegato a x264 e x265 (GPL). Comunque la trascrizione locale è stata tolta: si usa Groq Whisper via API (Filippo, 15/11/2026) |
| sounddevice (audio) | MIT (verificata il 15/11/2026, 0.5.6; dipende da cffi MIT-0 e pycparser BSD-3-Clause; include PortAudio, licenza in stile MIT) | Ingresso e uscita audio multipiattaforma |
| discord.py 2.7 + davey (area 8) | MIT (verificate il 2/12/2026: discord.py 2.7.1, davey 0.2.0; dipendenze pynacl Apache-2.0, aiohttp) | Scelte il 2/12/2026 al posto di @discordjs/voice: la cifratura DAVE regge, ma discord.py 2.7.1 non segnala le transizioni a davey, correzione in `muretto/discord/dave.py` (codice nostro, niente copie). libopus (BSD-3-Clause) è una libreria di sistema, installata con `brew install opus` |

I modelli vocali hanno licenze proprie: si scaricano con uno script, non si caricano nella repo.

## Marchi

Muretto è un progetto amatoriale non ufficiale, non affiliato a EA SPORTS, Codemasters o Formula 1. Niente loghi. La frase va nel README.
