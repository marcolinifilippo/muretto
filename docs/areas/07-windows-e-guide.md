# Area 7 — Windows e guide

**Obiettivo**: l'amico di Filippo, che non è pratico, installa muretto sul suo PC Windows seguendo solo la guida e in meno di mezz'ora ha un ingegnere che parla.

**Dipende da**: tutte le aree precedenti, almeno fino alla 4.

## La postazione dell'amico

- Gioca a F1 25 direttamente sul PC, con cuffie e microfono collegati al PC e Discord sullo stesso PC.
- Muretto gira accanto al gioco. Telemetria verso `127.0.0.1`.
- Scheda video da circa 8 GB, impegnata dal gioco: muretto non deve usarla.
- Usa l'uscita audio locale. Non gli serve il bot Discord.

## Cosa costruire

- **Compatibilità Windows**: far passare test e avvio su Windows. Dispositivi audio, percorsi dei file, voce di riserva del sistema.
- **Configurazione leggera predefinita su Windows**: trascrizione via API, nessun uso della scheda video, priorità del processo più bassa di quella del gioco. Misurare il consumo di processore e memoria con il gioco in esecuzione e annotarlo.
- **Installazione semplice**. Valutare due strade e sceglierne una:
  1. uno script da doppio clic che installa il necessario, scarica le voci e crea un collegamento sul desktop;
  2. un programma unico già impacchettato.
- **Procedura guidata al primo avvio** (`muretto setup`): nome del pilota, incolla delle chiavi API con controllo che funzionino, scelta di microfono e cuffie con prova d'ascolto, verifica che la telemetria arrivi.
- **Avvio e aggiornamento** con un doppio clic.
- **Guida per l'amico**, in italiano, in `docs/guida-windows.md`, con immagini delle schermate:
  1. cosa serve prima di iniziare;
  2. installazione;
  3. creare le chiavi gratuite di Groq e Gemini;
  4. impostazioni di telemetria nel gioco;
  5. assegnare il tasto "parla" nei comandi del gioco;
  6. primo avvio e prova;
  7. uso in gara;
  8. problemi comuni e soluzioni;
  9. come aggiornare.
- **Guida per il Mac** in `docs/guida-mac.md`, con la parte Xbox: indirizzo IP del Mac, stessa rete, firewall.
- README in inglese completo per chi arriva da GitHub.

## Fuori dallo scopo

Supporto a Linux. Negozi di applicazioni. Aggiornamenti automatici in background.

## Fatto quando

- Su un Windows pulito, seguendo solo la guida, si arriva a sentire l'ingegnere in una gara di prova.
- La prova la fa l'amico, non Filippo, e gli intoppi incontrati finiscono nella guida.
- Il gioco non perde fluidità in modo percepibile con muretto in esecuzione.
- I controlli automatici su Windows passano.

## Decisioni aperte

- Script oppure programma impacchettato.
- Come distribuire gli aggiornamenti all'amico senza fargli usare git.

## Registro

Lavoro nel worktree `../muretto-windows`, ramo `area/07-windows` (da `origin/main`, 1/12/2026). Verifica: `uv sync --all-extras`, poi `uv run pytest tests/setup` e `uv run ruff check .`. Tutto il lavoro è stato fatto su un Mac: **nessuno script è stato eseguito su Windows**.

**Fatto**

- Decisione: **script da doppio clic**, non programma impacchettato (un `.exe` fa scattare gli antivirus, porta le librerie audio e va rifatto a ogni aggiornamento).
- `muretto setup` (`src/muretto/setup/`): nome, chiave Groq e Gemini controllate online con l'elenco dei modelli (sceglie da sola `qwen/qwen3.8-27b` con riserva `openai/gpt-oss-120b`, e un Flash-Lite per Gemini), cuffie e microfono con prova d'ascolto, prova della telemetria su `[telemetry] port` (riconosce il formato 2025 e la porta occupata). Scrive `config.toml` modificando il testo, così restano i commenti; rilanciato, tiene i valori esistenti. Test senza rete né audio: `tests/setup/`.
- `[system] idle_shutdown_min` (60, 0 = mai, 11 dicembre 2026): spegne `muretto run` senza telemetria; `SystemConfig` è qui, la logica è in `muretto/idle.py` (area 0). Notifica su Windows con un toast di PowerShell: non provata. `Avvia Muretto.cmd` mostra il motivo se il pannello si chiude per questo.
- `[system] low_priority` (vero): su Windows `muretto run` abbassa la priorità del processo (`setup/priority.py`). `muretto doctor` controlla anche chiave, modello e dispositivi audio.
- Script in radice e in `windows/`: `Installa Muretto.cmd` (installa `uv`, `uv sync --locked`, controlla la voce italiana, collegamento sul desktop, lancia `setup`), `Avvia Muretto.cmd`, `Configura Muretto.cmd`, `Aggiorna Muretto.cmd` (ultima release di GitHub, oppure `.zip` trascinato sopra; non tocca `config.toml`, `laps`, `sessions`, `recordings`, `logs`; copia di sicurezza in `.backup` e ritorno alla versione precedente se fallisce). Solo ASCII e fine riga CRLF (`.gitattributes`), controllati dai test.
- `docs/guida-windows.md` (9 punti della scheda, aggiornamento compreso), `docs/guida-mac.md`, sezione Windows nel README. Commit `core:` separato per `app.py`, `cli.py`, `config.example.toml` e `CONTRACTS.md` (sezione 11).

**Da fare**

1. Provare gli script su un Windows pulito (CI non li esegue) e correggere.
2. Misurare processore e memoria di Muretto con il gioco in esecuzione sul PC dell'amico e scrivere i numeri qui. Manca ancora un comando che li registri.
3. L'amico fa la prova seguendo solo la guida; gli intoppi vanno nella guida; poi inserire le immagini delle schermate (ora segnaposto).
4. Provare `WindowsSapi` (voce Cosimo/Elsa) e `sounddevice` su Windows: la scheda 3 lo dice non provato.
5. Pubblicare una release con etichetta (es. `v0.1.0`): senza, `Aggiorna Muretto` non trova nulla.
6. Il README in inglese è completo solo in parte: la riga **Status** in cima è superata (è di un'altra area).

**Dubbi aperti**

- **Il repository è privato** (`gh repo view`): senza login l'amico non scarica né release né zip, e `Aggiorna Muretto` fallisce. Serve renderlo pubblico (il piano lo prevede) oppure mandargli i `.zip` a mano (si trascinano sull'icona di aggiornamento).
- Gli aggiornamenti seguono le release, non `main` (`update.ps1 -Main` esiste solo per prove).
- Etichette dei siti di Groq e Gemini nella guida (API Keys, Create API key) scritte a memoria: da confrontare con le pagine vere.

**Richieste ad altre aree**: nessuna.
