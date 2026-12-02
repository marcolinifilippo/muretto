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

**Fatto** (2 dicembre 2026, ramo `area/10-pannello`): sezioni 1 e 2, pronte da provare. Sezioni 3 e 4 e la scheda "In pista" non ci sono ancora.

- `uv sync --extra panel`, poi `uv run muretto panel` (apre `http://localhost:8780`; `--no-browser`, `--start` per avviare subito `run`).
- Stato: avvia, ferma, riavvia; telemetria sì/no con l'ultimo pacchetto e sessione/pista; porta 20777 occupata con il nome del programma (provato su Mac con `lsof`; la parte Windows con `netstat` e `tasklist` è provata solo sugli esempi di testo); errori recenti; ultime righe del log; "Controlla" esegue `muretto doctor`.
- Impostazioni: 15 moduli (uno per sezione di `config.toml`, anche `llm.groq` e `llm.gemini`), con le spiegazioni dei commenti di `config.example.toml` (in inglese, come nel file); tomlkit conserva i commenti; si scrivono solo i valori cambiati; validazione con gli stessi caricatori di `run` prima di toccare il disco; backup in `config.toml.bak`; dice se serve riavviare `run` o il pannello. Elenco dispositivi audio e "Prova voce". Se `config.toml` non esiste parte dal file di esempio.
- Sicurezza: ascolta su `127.0.0.1`; con `lan_access` e `pin_secret` ascolta sulla rete e chiede il PIN (blocco di 60 s dopo 5 errori); controllo di `Host`, `Origin` e intestazione `X-Muretto`; nessuna chiave né PIN nelle risposte (test), né nel log (il figlio oscura già i segreti, il pannello lo fa di nuovo sull'output). Indirizzo e QR code in fondo alle Impostazioni.
- `run` come processo figlio: si ferma scrivendo `stop` sullo stdin (provato: 0,2 s, codice 0, anche se il pannello è stato avviato in background con SIGINT ignorato). Se il pannello muore, `run` si ferma.
- Prove fatte: `uv run pytest` (1582 test), `uv run ruff check .`, `uv run ruff format --check .`; il pannello nel browser del Mac con `muretto sim` (stato "Riceve dal gioco", salvataggio di una impostazione, chiave mai nella pagina). **Non provato**: Windows, telefono sulla rete, audio vero ("Prova voce" solo con un finto nei test).
- Un `core:` minimo: `app.py` (vedi CONTRACTS).

**Da fare**:

1. **Filippo prova le sezioni 1 e 2.**
2. Sezione 3 (riferimenti e giri), poi sezione 4 (sessioni e report).
3. Scheda "In pista" con la dashboard dell'area 5.
4. Windows: `Avvia Muretto.cmd` lancia il pannello e apre il browser, `install.ps1` installa l'extra `panel` (oggi `common.ps1` ha `radio`, `conversation`, `dashboard`), `docs/guida-windows.md` (la chiave Groq dal pannello). CI su macOS e Windows: va guardata a PR aperta.
5. README: una riga su `muretto panel`.

**Dubbi aperti**:

- Le spiegazioni dei campi sono in inglese (vengono dai commenti di `config.example.toml`). Tradurle tutte nel file di esempio, o tenere un file di traduzioni nel pannello?
- Dopo aver cambiato porta o accesso dalla rete il pannello va chiuso e riaperto a mano (nessun riavvio da dentro).
- `muretto panel` non avvia `run` da solo (serve `--start`). Per l'amico su Windows conviene che `Avvia Muretto.cmd` lo faccia?
- "Riceve telemetria" si basa su `state.updated`: non distingue pacchetti persi da una partita in pausa.
- Il PIN viaggia in chiaro sulla rete di casa (HTTP). Accettabile in casa; HTTPS è fuori scopo.

**Richieste ad altre aree**: nessuna.
