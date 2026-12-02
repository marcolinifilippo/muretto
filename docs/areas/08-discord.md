# Area 8 — Uscita Discord (facoltativa)

**Obiettivo**: Filippo sente l'ingegnere nelle cuffie collegate al controller Xbox, attraverso la chiamata Discord, senza che l'amico lo senta.

**Dipende da**: aree 0 e 3. Serve solo a Filippo: l'amico ha le cuffie sul PC.

## Come funziona

- L'ingegnere entra nel canale vocale come bot e **parla soltanto**. Il microfono resta quello del Mac (area 4).
- Su Discord l'audio di un bot lo sentono tutti i presenti. La riservatezza si ottiene così: l'amico silenzia il bot dal proprio Discord, una volta sola.
- Le domande di Filippo l'amico le sente comunque, perché il microfono delle cuffie è aperto nella chiamata. Riservate sono solo le risposte.
- Serve un server Discord, anche privato: i bot non entrano nelle chiamate dirette.

## Primo passo: prova tecnica

Prima di costruire qualsiasi cosa, mezza giornata al massimo per rispondere a una domanda: **un bot riesce a entrare in un canale vocale e a riprodurre un file audio oggi?**

Dal marzo 2026 Discord accetta in chiamata solo programmi che supportano la sua cifratura (protocollo DAVE). Va verificato quale libreria la regge:

1. una libreria Python con supporto alla cifratura, se esiste ed è mantenuta;
2. altrimenti un piccolo programma Node di appoggio con `@discordjs/voice` e `@snazzah/davey`, che riceve l'audio da muretto in locale.

Esito da scrivere nel Registro: funziona o no, con quale libreria, con quanto ritardo. Se non funziona l'area si chiude qui e resta l'uscita locale.

## Cosa costruire, se la prova riesce

- Implementazione `discord` di `AudioOutput`, selezionabile da configurazione al posto di `local`.
- Configurazione: token del bot, server, canale. In alternativa "entra nel canale dove si trova questo utente".
- Entrata e uscita automatiche a inizio e fine sessione, riconnessione se cade.
- Ripiego sull'uscita locale se Discord non è raggiungibile, con un avviso.
- Misura del ritardo aggiunto rispetto all'uscita locale.
- Guida in `docs/guida-discord.md`: creare l'applicazione bot, invitarla nel server con i soli permessi di connettersi e parlare, incollare il token, far silenziare il bot all'amico.

## Fuori dallo scopo

Ascolto delle voci attraverso Discord: non è una funzione documentata ufficialmente per i bot. Comandi testuali del bot. Un bot condiviso tra i due piloti.

## Fatto quando

- Filippo, in chiamata dalla Xbox, sente l'ingegnere in cuffia durante una gara.
- L'amico, con il bot silenziato, non lo sente.
- Passare da `discord` a `local` è una riga di configurazione.
- Il token non compare in nessun file tracciato da git.

## Decisioni aperte

- Python o programma Node di appoggio (esito della prova tecnica).

## Registro

**Decisioni di Filippo (2/12/2026)**: solo per lui (Xbox + Mac); extra opzionale `discord` in
pyproject, la guida Windows non cambia. Python con `discord.py >= 2.7` (DAVE via `davey`), niente
Node. Il bot parla soltanto. `AudioOutput` `discord` selezionabile in `[audio] output`; `[discord]`
con `token`, `guild_id`, `user_id`: il bot entra nel canale dove si trova `user_id`, lo segue,
esce quando esce lui, si riconnette; se Discord non risponde ripiega su `local` con un avviso nel
log. Audio PCM 48 kHz stereo verso `discord.PCMAudio`, niente ffmpeg; Opus con `brew install opus`
(errore chiaro se manca). Il token solo in `config.toml`, mai nei log.

**Esito della prova tecnica (2/12/2026): funziona.** Filippo ha sentito il bot in cuffia dalla
Xbox con `uv run --extra discord --extra radio python -m muretto.discord.probe --dave-fix`.
- Libreria: `discord.py 2.7.1` + `davey 0.2.0` + `pynacl`, libopus da brew. Python, niente Node.
- Senza correzione non si sente: `discord.py` 2.7.1 non chiama `prepare_transition` e
  `execute_transition` di `davey`, la sessione DAVE resta `ready=False` e i frame partono in chiaro
  (Discord li scarta, l'anello "sta parlando" si accende lo stesso). Il bot è in canale, l'handshake
  MLS arriva in fondo, ma non c'è cifratura.
- Correzione provata (`patch_dave_transitions` in `probe.py`): avvolgere il metodo privato
  `VoiceConnectionState._execute_transition` e chiamare le due funzioni di `davey`. Fragile: tocca
  un metodo privato. Va isolata, con un limite di versione e un controllo.
- Tempi misurati lato Mac: connessione vocale 0,5-1,1 s; da `play()` al primo frame 1-3 ms;
  sovraccarico del bot ~20-25 ms sulla durata della frase (uscita locale: ~258 ms); giro del
  websocket vocale 20-60 ms. Il ritardo percepito fino alle cuffie della Xbox non è misurabile dal Mac.
- Nota: la sessione DAVE impiega un po' a nascere dopo l'entrata nel canale: prima di parlare
  si aspetta `can_encrypt`.

**Fatto**: ramo `area/08-discord-2` (worktree `../muretto-discord2`, da `main` 5c95008; il vecchio
`area/08-discord` è scartato). Extra `discord` in pyproject, script `src/muretto/discord/probe.py`.

**Da fare**: implementazione `discord` di `AudioOutput` (con la correzione DAVE isolata e `discord.py`
bloccato a una versione provata), `[discord]` in config e `config.example.toml` (token vuoto),
ripiego su `local`, test con client finto, `docs/guida-discord.md`. Segnalare il difetto a
`discord.py` (issue su GitHub), se non già noto.

**Dubbi aperti**: come tenere la correzione DAVE (vedi sopra).

**Richieste ad altre aree**: nessuna.
