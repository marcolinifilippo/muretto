# Area 10 — Pannello di gestione

**Obiettivo**: una pagina web locale da cui si avvia e si ferma muretto, si guarda cosa sta succedendo e si cambia la configurazione senza aprire `config.toml`. Per Filippo (Mac) e per l'amico (Windows).

È una decisione di Filippo del 2 dicembre 2026. Non sostituisce `muretto run`: lo avvia come processo figlio.

**Dipende da**: aree 0, 5 (diventa la scheda "In pista"), 7 (installer e guida), 9 (riferimenti e giri), 6 (report). Usa le funzioni esistenti, non le duplica.

## Cosa costruire

- Comando `muretto panel`: server `aiohttp` sempre acceso, in una pagina sola con schede. Avvia, ferma e riavvia `muretto run` come processo figlio e ne mostra lo stato. Il pannello sopravvive ai riavvii di `run`.
- Interfaccia in italiano, scura, comoda anche sul telefono. Solo Python standard più `aiohttp`, `tomlkit` e `segno` (extra `panel`). Nessuna compilazione per chi installa.
- Ascolta su `127.0.0.1`. In Impostazioni c'è l'opzione "accesso dalla rete di casa": solo con PIN, con indirizzo e QR code. **Mai esposto senza PIN**: senza PIN il pannello resta su `127.0.0.1` anche se l'opzione è accesa.
- Chiavi e token (Groq, Gemini, Discord, PIN) **non vanno mai al browser**: la pagina vede solo "impostata / non impostata" e può sostituirle. Mai nei log.

### 1. Stato

- Pulsanti avvia, ferma, riavvia; stato di `run` (spento, in avvio, acceso da quando).
- Riceve telemetria sì/no, con l'ultimo pacchetto. Se la porta 20777 è occupata da un altro programma, il nome del programma quando il sistema lo permette (`lsof` su macOS, `netstat` e `tasklist` su Windows).
- Errori recenti e ultime righe del log.
- Pulsante "Controlla": esegue `muretto doctor` e ne mostra l'esito.

### 2. Impostazioni

- Tutto `config.toml`, un modulo per sezione, con la spiegazione di ogni campo presa dai commenti di `config.example.toml` (la fonte è una sola).
- Salvataggio con `tomlkit` (i commenti restano), validazione con i caricatori di config esistenti prima di scrivere, copia di backup (`config.toml.bak`), avviso se serve riavviare `run`.
- Elenco dei dispositivi audio come in `muretto audio` e pulsante "prova voce".
- Accesso dalla rete di casa: PIN, indirizzo e QR code.

### 3. Riferimenti e giri

Pista per pista: riferimento attuale (fonte, pilota, tempo, aiuti), proposte del fantasma da accettare o rifiutare, giri salvati, imposta o togli il riferimento, importa ed esporta lo zip dei giri (per passarli all'amico). Usa `coach/commands.py` e `LapLibrary`.

### 4. Sessioni e report

Elenco sessioni, apri `report.html`, domande fatte e risposte, consumo token di oggi (`sessions/llm_usage.json`) rispetto ai limiti di Groq.

### Windows

`Avvia Muretto.cmd` lancia il pannello e apre il browser. `install.ps1` installa l'extra `panel`. `docs/guida-windows.md`: la chiave Groq ora si mette dal pannello.

## Fuori dallo scopo

App nativa. Accesso da fuori casa. Più utenti. Modificare la gara dal pannello.

## Come funziona

- **Processo figlio**: `muretto.panel.launcher` esegue `muretto run`. Il pannello gli scrive `stop` sullo stdin per fermarlo con calma (funziona anche su Windows, dove non ci sono segnali comodi); se il pannello muore, lo stdin si chiude e anche `run` si ferma. Dopo 10 secondi senza risposta, `kill`.
- **Telemetria**: il modulo `panel` (area runtime, `create_module`) non fa niente se non c'è la variabile `MURETTO_PANEL_STATUS`; con la variabile scrive ogni secondo un piccolo JSON (ultimo `state.updated`, sessione, pista). Il pannello lo legge. La porta UDP resta di `run`.
- **Sicurezza del server**: controllo dell'intestazione `Host` (contro il DNS rebinding), le richieste che modificano qualcosa devono avere l'intestazione `X-Muretto` e, se c'è `Origin`, deve essere quella del pannello. Da rete: cookie di sessione dopo il PIN, confronto a tempo costante, blocco temporaneo dopo troppi errori. Da `127.0.0.1` il PIN non serve.
- **Impostazioni**: lo schema dei moduli nasce da `config.example.toml` (tipo dal valore, spiegazione dai commenti sopra la chiave) più una piccola tabella per le scelte chiuse (`verbosity`, `language`...) e per i dispositivi audio.
- Configurazione `[panel]`: `host` fisso a `127.0.0.1` salvo `lan_access = true` con `pin_secret` impostato (il nome finisce in `secret` perché il log lo oscuri senza toccare il core), `port` (8780), `open_browser`.
- Un `core:` minimo: `app.py` aggiunge `panel` a `RUNTIME_AREAS` e `CLI_AREAS`.

## Fatto quando

- Dal browser si avvia e si ferma `run`, e lo stato dice la verità, anche con la porta 20777 occupata.
- Dalle Impostazioni si cambia un valore, si salva, i commenti del file restano, e un valore sbagliato non viene scritto.
- Nessuna chiave compare in una risposta del server, in una pagina o in un log (test).
- Da un telefono sulla rete di casa si entra solo col PIN.
- Test su macOS e Windows in CI, senza Xbox, microfono o internet.
- Windows: doppio clic su `Avvia Muretto.cmd` e si apre il pannello.

## Decisioni aperte

- Riavvio del pannello dopo aver cambiato porta o accesso dalla rete: oggi serve chiuderlo e riaprirlo.

## Registro

**Fatto** (2 dicembre 2026, ramo `area/10-pannello`): tutte e quattro le sezioni, la scheda "In pista", Discord nelle Impostazioni e la parte Windows. Le sezioni 1 e 2 le ha già provate Filippo.

- `uv sync --all-extras` (attenzione: `uv sync --extra panel` da solo **toglie** gli altri extra e la radio smette di partire), poi `uv run muretto panel` (apre `http://localhost:8780`; `--no-browser`, `--start` per avviare subito `run`).
- **Stato**: avvia, ferma, riavvia; telemetria sì/no con l'ultimo pacchetto e sessione/pista; porta 20777 occupata con il nome del programma (`lsof` su Mac; `netstat` e `tasklist` su Windows, provati solo sugli esempi di testo); errori recenti; ultime righe del log; "Controlla" esegue `muretto doctor`.
- **Impostazioni**: 16 moduli, uno per sezione di `config.toml` (anche `llm.groq`, `llm.gemini`, `discord`), con le spiegazioni dei commenti di `config.example.toml`. tomlkit conserva i commenti, si scrivono solo i valori cambiati, validazione con gli stessi caricatori di `run`, backup `config.toml.bak`, avviso se serve riavviare `run` o il pannello. Elenco dispositivi audio e "Prova voce". Gli ID Discord viaggiano come testo (superano 2^53, il browser li arrotonderebbe). Indirizzo e QR code per la rete di casa in fondo.
- **Giri**: per pista il riferimento attuale (fonte: tuo, fantasma, importato, altra auto; pilota; tempo; aiuti), le proposte del fantasma da accettare o rifiutare, tutti i giri con imposta, esporta e cancella (il riferimento non si cancella), togli il riferimento, esporta lo zip (tutto o una pista), importa uno zip o un singolo `.mulap`. La logica è in `LapLibrary` (`set_reference`, `accept`, `decline`, `clear_reference`, `export`, `import_lap`), la stessa che usano i comandi `muretto coach`: `coach/commands.py` ne è solo il guscio, quindi il pannello chiama la libreria e non duplica nulla. Lo zip e il nome dei giri non diventano mai percorsi (nessun zip-slip), ogni giro importato è controllato prima di essere tenuto.
- **Sessioni**: elenco (`report.library`), "Apri il report" (servito con `Content-Security-Policy: sandbox allow-scripts`, non può raggiungere il pannello), "Crea il report" se manca, domande e risposte, consumo di oggi per fornitore (`sessions/llm_usage.json`) contro il limite di `daily_requests` o quello che Groq comunica.
- **In pista**: la dashboard dell'area 5 in un riquadro. Il pannello serve la pagina e fa da proxy a `/ws` e `/api/state`: così il PIN copre anche la dashboard e `[dashboard] host` può restare `127.0.0.1`. Se la dashboard è spenta un pulsante la accende (serve riavviare `run`).
- **Sicurezza**: ascolta su `127.0.0.1`; con `lan_access` e `pin_secret` anche sulla rete, con il PIN (blocco 60 s dopo 5 errori). Controlli su `Host`, `Origin`, intestazione `X-Muretto`. Nessuna chiave né PIN nelle risposte (test), né nel log.
- **Processo figlio**: `run` si ferma con "stop" sullo stdin (0,2 s, codice 0, anche se SIGINT è ignorato), e se il pannello muore si ferma anche lui.
- **Windows**: `Avvia Muretto.cmd` lancia `muretto panel --start` (il pannello si apre nel browser e l'ingegnere parte), `windows/common.ps1` installa anche l'extra `panel`, `docs/guida-windows.md` aggiornata (chiave Groq dal pannello, schede, telefono con PIN). README e `docs/guida-mac.md` con una riga.
- Un `core:` minimo: `app.py` (vedi CONTRACTS).
- **Prove**: `uv run pytest` (tutto), `uv run ruff check .`, `uv run ruff format --check .`. Nel browser del Mac: stato con `muretto sim`, impostazioni, "In pista" con la dashboard vera, giri estratti da una registrazione di Silverstone, creazione e apertura di un report. **Non provato**: Windows (script, `netstat`, il doppio clic), telefono sulla rete, audio vero, Discord dal pannello, importazione di uno zip arrivato da un altro computer.

**Spegnimento automatico** (11 dicembre 2026, ramo `feat/spegnimento-auto`): se `muretto run` esce con codice 75 (nessuna telemetria per `[system] idle_shutdown_min` minuti, vedi area 0) il pannello si chiude con lui, stampa il motivo ed esce con 75, così non resta nessun processo acceso. `RunManager` ha `on_idle_shutdown` e `idle_reason`; `Avvia Muretto.cmd` riconosce il 75 e mostra il motivo prima di `pause`. Se lo ferma l'utente dal pannello, il pannello resta aperto. Il campo compare da solo nella sezione Sistema (viene da `config.example.toml`). **Non provato su Windows.**

**Da fare**:

1. Filippo prova le schede nuove (Giri, Sessioni, In pista).
2. A PR aperta: guardare la CI su macOS e Windows.
3. Prova su Windows con l'amico.

**Dubbi aperti**:

- Le spiegazioni dei campi sono in inglese (vengono dai commenti di `config.example.toml`). Tradurle nel file di esempio, o tenere un file di traduzioni nel pannello?
- Dopo aver cambiato porta o accesso dalla rete il pannello va chiuso e riaperto a mano.
- "Riceve telemetria" si basa su `state.updated`: non distingue pacchetti persi da una partita in pausa.
- Le domande fatte non sono nelle sessioni registrate: il pannello le legge dal log (`Driver asked:`) e le abbina alle risposte per orario. Se il log ruota più di 3 volte le domande vecchie spariscono. Soluzione pulita: che il recorder (area 6) scriva anche le domande; richiesta sotto.
- Il PIN viaggia in chiaro sulla rete di casa (HTTP). Accettabile in casa; HTTPS è fuori scopo.
- I percorsi relativi di `[coach]`, `[report]`, `[logging]` valgono dalla cartella da cui parte `muretto panel`: va lanciato dalla stessa cartella di sempre (`Avvia Muretto.cmd` lo fa).

**Richieste ad altre aree**:

- Area 6 (report): registrare nella sessione anche le domande del pilota (oggi solo le risposte, in `radio.jsonl` con `source` `llm`), così il pannello non deve leggere il log.

## Aggiornamento del 22 dicembre 2026 (preparazione della 1.2.0)

**Fatto**: nella sezione voce una scheda "Radio" mostra il livello in uso (e il silenzio).
