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

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
