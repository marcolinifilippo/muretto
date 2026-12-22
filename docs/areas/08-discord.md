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

- Nessuna: deciso Python con `discord.py` (2/12/2026, esito della prova tecnica nel Registro).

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

**Fatto** (ramo `area/08-discord-2`, worktree `../muretto-discord2`; il vecchio `area/08-discord` è scartato):
- Implementazione in `src/muretto/discord/`: `output.py` (`DiscordOutput`: segue l'utente, esce con lui,
  riconnessione con attese crescenti, ripiego sull'uscita locale con un solo avviso nel log e un
  avviso quando torna), `backend.py` (l'unico file che importa `discord.py`), `dave.py` (la
  correzione DAVE, solo per `discord.py` 2.7), `audio.py` (PCM a 48 kHz stereo, con cache),
  `config.py` (`[discord]`: `token`, `guild_id`, `user_id`), `probe.py` (diagnostica a mano).
- Cablaggio, tre modifiche minime nell'area 3: `AudioConfig` accetta `output = "discord"`,
  `radio/__init__.py` costruisce l'uscita Discord con ripiego, `RadioModule` chiama `start()` e
  `close()` dell'uscita se li ha.
- Extra `discord = ["discord.py[voice]>=2.7,<2.8"]`; nessun intent privilegiato. Config esempio con
  il campo vuoto, `docs/guida-discord.md`, `docs/SOURCES.md`.
- Verifica: `uv run pytest tests/discord tests/radio` (31 test con un client finto, senza Discord) e
  la suite intera (1574 test) più `ruff check` e `ruff format --check`. A mano su Discord vero:
  `uv run --extra discord --extra radio python -m muretto.discord.probe --skip-local`.
- Un problema di setup (chiavi mancanti, libreria o Opus assenti) non ferma la radio: errore chiaro
  nel log e uscita locale.

**Da fare**:
1. Provare `muretto run` con `output = "discord"` in una gara vera (o una registrazione) dalla
   Xbox: l'amico con il bot silenziato non deve sentirlo. Il "Fatto quando" della scheda si chiude
   solo dopo.
2. Aggiornare `config.toml` di Filippo: le chiavi del vecchio ramo (`bot_token`, `channel_id`) ora
   sono `token`, `guild_id`, `user_id` (le vecchie sono rifiutate con un errore che elenca quelle valide).
3. Segnalare a `discord.py` il difetto delle transizioni DAVE (issue su GitHub, a nome di Filippo);
   quando lo correggono, togliere `dave.py` e il limite `<2.8`.
4. La parte `backend.py` non ha test automatici (servirebbe Discord): se si rompe, la prova a mano
   dice dove.

**Dubbi aperti**: nessuno. Il ritardo percepito fino alle cuffie della Xbox non è misurabile dal Mac:
lato invio il bot aggiunge circa 20-25 ms (uscita locale: circa 258 ms).

**Richieste ad altre aree**: nessuna. Area 3: segnalate le tre modifiche sopra, da rivedere.

- **Correzione del 4/12/2026 (ramo `fix/domande-3-12`)**: "voice encryption not ready after 10 s" in 2 avvii su 4, poi tutta la sessione sulla voce del Mac. Ora `DiscordOutput._check_ready` controlla a ogni giro del `watch` la connessione che non diventa pronta: dopo `rejoin_s` (15 s, poi il doppio fino a 60 s) esce e rientra nel canale, e intanto parla l'uscita locale. Quando la cifratura è pronta scrive nel log "Discord: voice encryption is ready, the engineer speaks there again" e i messaggi tornano su Discord. Provato con il bot finto; **non provato con Discord vero**: se il rientro non basta (la causa nel protocollo DAVE non è nota) il log dirà "joining again (try N)" a ogni giro.

### Correzioni del 5 dicembre 2026 (ramo `fix/discord-bip-mappa`, una PR con le aree 11 e 13)

**Causa trovata.** Nella prova a tempo di Shanghai la cifratura non diventava mai pronta (8 rientri in 10 minuti). Con la traccia dei messaggi DAVE (probe, `--debug`): il bot entra, riceve *external sender*, *proposals* e il **commit con transition id 0**, e la sessione `davey` resta `active`, epoch 1, due membri nel gruppo, **`ready=False`**. Per la transizione 0 il server non manda né `prepare_transition` né `execute_transition` (è la prima, vale subito), quindi `_execute_transition` di discord.py, dove stava la nostra toppa, non viene mai chiamato. Il 3/12 riusciva in 2 avvii su 4: probabilmente quando il server mandava una transizione diversa da 0 (non l'ho potuto verificare, ora il caso 0 è coperto). Correzione (`discord/dave.py`): dopo un commit o un welcome con id 0 su una sessione non pronta si chiamano `prepare_transition(0, versione)` ed `execute_transition(0)`. Provata dal vivo 4 volte su 4 (probe e `DiscordOutput`): pronta in 0,05 s; prima mai. Versioni: discord.py 2.7.1 e davey 0.2.0 sono le ultime su PyPI al 5/12, non c'è niente da aggiornare. Log DAVE: a livello debug ogni messaggio MLS con lo stato (`describe`: versione, stato, epoch, pronta, membri del gruppo e del canale); a livello info la prima transizione applicata; nei warning di "non pronta" lo stato compare sempre.

**Comportamento**
- Una frase o un bip che non può uscire su Discord ora va **subito** sull'uscita locale (via `_wait_ready_quietly`, che aspettava fino a 3 s a suono).
- Al massimo **2 nuovi tentativi** (`max_rejoins`), poi il bot lascia il canale, resta sul Mac/PC per tutta la sessione e la radio lo dice una volta (`system.discord_off_mac` / `_pc`). Non rientra nemmeno se esci e rientri nel canale.
- `DiscordOutput.retry()` (pulsante "Riprova Discord" del pannello, riga `discord retry` sullo stdin del launcher) azzera i tentativi. `status()` = `{mode: discord|local, state: ready|connecting|gave_up|not_in_channel, rejoins}`, scritto nel file di stato del pannello e mostrato nella scheda Stato ("Uscita della voce").
- `last_played_on` dice dove è uscito l'ultimo suono (`discord` / `local`).
- Verifica: `uv run pytest tests/discord tests/radio tests/aids tests/panel`; a mano `uv run --extra discord --extra radio python -m muretto.discord.probe --debug --skip-local` con te nel canale.
- **Non provato**: Windows; la guida a lungo (sessioni di ore); il caso "non pronto" dal vivo (con la correzione non si presenta: è coperto dai test).


## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**: corretto un test che dipendeva dalla velocità della macchina (collegamento fallito e ritentato): la CI di `main` su macOS è fallita una volta per questo. Il codice non è cambiato.
