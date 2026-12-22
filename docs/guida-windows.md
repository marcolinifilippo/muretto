# Muretto su Windows — guida passo per passo

Questa guida è per chi gioca a F1 25 su un PC Windows e vuole l'ingegnere di pista sullo stesso PC. Non serve saper programmare: bastano circa 30 minuti.

> Le immagini segnate come *(immagine da aggiungere)* le inserisce chi fa la prima prova, con le schermate del proprio PC.

## 1. Cosa serve prima di iniziare

- Windows 10 o 11, a 64 bit.
- F1 25 installato, e le cuffie con microfono collegate al PC.
- Internet. Serve per installare e, in gara, per fare domande a voce: senza internet gli avvisi automatici continuano, le domande no.
- Circa 1 GB di spazio libero.
- Un account gratuito su Groq (spiegato al punto 3). Gemini è facoltativo.
- Una **voce italiana di Windows** (controllata durante l'installazione, vedi più sotto).

Muretto non usa la scheda video e non rallenta il gioco: gira con priorità bassa e trascrive la voce su internet.

## 2. Installazione

1. Scarica da GitHub l'ultima versione di Muretto (il file `.zip` "Source code" nella pagina **Releases**, oppure il file che ti manda Filippo).
2. Fai clic destro sul file `.zip` > **Proprietà**. In fondo, se vedi la casella **Annulla blocco** (o **Sblocca**), selezionala e premi OK.
3. Fai clic destro sul file > **Estrai tutto**. Scegli una cartella semplice, ad esempio `C:\Muretto` o dentro Documenti. **Non** metterla in una cartella protetta come `C:\Program Files`.
4. Apri la cartella estratta e fai doppio clic su **Installa Muretto**.
5. Windows può mostrare una finestra blu "Il PC è stato protetto". Premi **Maggiori informazioni** e poi **Esegui comunque**: lo script è quello della cartella, e lo puoi leggere in `windows\install.ps1`.
6. Aspetta. Lo script installa il programma che prepara Python, scarica le librerie (alcuni minuti), controlla la voce italiana e crea il collegamento **Muretto** sul desktop. Non servono i diritti di amministratore.
7. Alla fine parte la configurazione guidata (punto 6). Puoi anche rimandarla e rifarla quando vuoi con il collegamento **Configura Muretto** nella cartella.

*(immagine da aggiungere: la cartella con i quattro file .cmd)*

**Se lo script dice che manca la voce italiana**, aggiungila: Impostazioni > Ora e lingua > Lingua e area geografica > **Aggiungi una lingua** > Italiano, e lascia selezionata la casella della **sintesi vocale** (le altre puoi toglierle). Finita l'installazione riavvia il PC. Muretto usa "Microsoft Cosimo" se c'è, altrimenti la prima voce italiana trovata.

### Cambiare voce e aggiungerne altre

**Cambiare voce.** Apri il pannello, scheda **Impostazioni**, sezione **Radio**:

1. In `voice_it` scegli una delle voci italiane installate (`voice_en` serve solo se hai messo l'ingegnere in inglese).
2. Premi **Ascolta**: senti una frase da ingegnere sulle cuffie scelte. Funziona anche con Muretto spento.
3. Con `voice_rate` regoli la velocità: 1,00 è quella normale, verso destra parla più in fretta.
4. Premi **Salva**. La voce cambia subito, anche con Muretto acceso.

**Aggiungere voci di Windows** (gratis): Impostazioni di Windows > Ora e lingua > **Voce** (in Windows 10: Sintesi vocale) > **Gestisci voci** > **Aggiungi voci** > Italiano. Dopo l'installazione riavvia il PC, poi chiudi e riapri il pannello: le trovi nel menu. Non servono i diritti di amministratore per usarle; Windows può chiederli solo per scaricarle. Se una voce che vedi in Windows non compare nel menu, è di un tipo che Windows non fa usare ai programmi (per esempio le voci "naturali" dell'Assistente vocale).

**Voce neurale Piper** (facoltativa, gratis, senza internet una volta scaricata). Sotto il menu delle voci c'è il pulsante **Scarica Piper Paola** (italiano) o **Scarica Piper Joe** (inglese), con la dimensione: circa 130 MB. Serve internet solo per scaricarla. Finito lo scaricamento sceglila nel menu, prova **Ascolta** e salva.

- Il pannello misura quanto ci mette a preparare una frase: se scrive **Lenta**, su quel PC la radio può parlare in ritardo, ed è meglio una voce di Windows.
- Gira sullo stesso PC del gioco, a priorità bassa. Se il gioco scatta, torna alla voce di Windows.
- Se qualcosa va storto, Muretto usa da solo la voce di Windows e lo scrive nel log.
- Sta in `%LOCALAPPDATA%\muretto\piper`: per toglierla cancella quella cartella. Gli aggiornamenti di Muretto non la toccano.

Se la voce scelta non è più installata, Muretto usa quella predefinita e te lo dice nel pannello, sotto il menu.

## 3. Le chiavi gratuite di Groq e Gemini

Le chiavi sono come una password che dice al servizio che sei tu: ti servono per la voce.

**Groq** (obbligatoria per le domande a voce):
1. Vai su <https://console.groq.com> e registrati (anche con l'account Google).
2. Nel menu apri **API Keys** e premi **Create API Key**. Dai un nome, ad esempio "muretto".
3. Copia la chiave (comincia con `gsk_`). Si vede **una sola volta**: tienila negli appunti fino al punto 6.

**Gemini** (facoltativa, fa da riserva se Groq è lento):
1. Vai su <https://aistudio.google.com/apikey> e accedi con un account Google.
2. Premi **Create API key** e copiala.

Non dare mai le chiavi a nessuno e non scriverle in chat o in foto. Restano solo nel file `config.toml` del tuo PC.

**Dove si mettono**: la configurazione guidata (punto 6) te le chiede la prima volta. Dopo, o se le hai perse, si cambiano dal **pannello** di Muretto: scheda **Impostazioni**, sezione **Groq** (o **Gemini**), campo `api_key`. Il pannello non mostra mai la chiave già salvata: dice solo se è impostata, e puoi sostituirla o cancellarla.

## 4. Impostazioni di telemetria nel gioco

In F1 25 apri **Impostazioni > Impostazioni di telemetria** (Telemetry Settings) e metti:

| Voce | Valore |
|---|---|
| UDP Telemetry | **On** |
| UDP Broadcast Mode | Off |
| UDP IP Address | **127.0.0.1** |
| UDP Port | **20777** |
| UDP Send Rate | 20Hz |
| UDP Format | **2025** |
| Your Telemetry | Public (così funziona anche online) |

`127.0.0.1` vuol dire "questo stesso PC".

*(immagine da aggiungere: la schermata di telemetria del gioco)*

## 5. Il tasto "parla"

Per fare una domanda tieni premuto un tasto del controller (o del volante).

1. Nel gioco: **Impostazioni > Comandi** (Controls).
2. Cerca **UDP Action 1** e assegnalo a un tasto che non usi mentre guidi.
3. Facoltativi: **UDP Action 2** = ripeti l'ultimo messaggio, **UDP Action 4** = silenzio radio.

*(immagine da aggiungere: la schermata dei comandi con UDP Action 1)*

## 6. Primo avvio e prova

La configurazione guidata ti chiede, in ordine:

1. **Il tuo nome**: come ti chiama l'ingegnere.
2. **La chiave Groq**: incollala (clic destro nella finestra) e premi Invio. Non vedrai nulla mentre incolli, è normale. Muretto controlla subito che funzioni. Poi la chiave Gemini, se l'hai fatta.
3. **Le cuffie**: scegli il numero della lista (di solito quelle con il nome delle tue cuffie). L'ingegnere dirà una frase di prova: se la senti, rispondi `s`.
4. **Il microfono**: scegli quello delle cuffie, parla per 3 secondi e riascoltati. Se sei troppo basso avvicinati.
5. **La telemetria**: avvia il gioco e una sessione qualsiasi (basta una prova libera o una gara breve). Muretto aspetta fino a 90 secondi e dice se i dati arrivano.

Se un passo non funziona il programma ti dice cosa controllare: puoi ripetere tutto con **Configura Muretto** senza perdere le altre impostazioni.

**Prova in gara**: fai partire una sessione, poi apri **Muretto** dal desktop *prima* di entrare in pista (o anche dopo, ma prima del via). Dopo qualche secondo senti l'ingegnere. Tieni premuto il tasto "parla", chiedi "Come sono le gomme?" e lascialo.

## 7. Uso in gara

- Apri **Muretto** dal desktop. Si apre una finestra nera (lasciala aperta, puoi metterla in secondo piano) e il **pannello** nel browser, e l'ingegnere parte da solo. Poi avvia il gioco.
- Il **pannello** ha cinque schede: **Stato** (acceso o spento, arrivano i dati del gioco, errori, pulsante **Controlla**), **In pista** (la dashboard dal vivo), **Giri** (i riferimenti e i giri salvati, con importa ed esporta lo zip per passarli a un amico), **Sessioni** (report, domande fatte e quanto hai usato oggi dei limiti gratuiti) e **Impostazioni** (tutte le opzioni, con la spiegazione di ognuna e la prova della voce).
- Dal pannello puoi **fermare** e **riavviare** l'ingegnere senza chiudere la finestra nera. Dopo aver cambiato un'impostazione il pannello dice se serve riavviarlo.
- Dal telefono: **Impostazioni** > sezione **Pannello**, scrivi un PIN di 4-12 cifre in `pin_secret`, spunta `lan_access`, salva e chiudi e riapri Muretto. Sul telefono (stessa rete Wi-Fi) apri l'indirizzo che compare in fondo alle Impostazioni (c'è anche il codice QR) e scrivi il PIN. Senza PIN il pannello resta solo su questo PC.
- Se usi il gioco a schermo intero puoi non vedere la finestra: non importa, l'ingegnere parla nelle cuffie.
- **Domanda a voce**: tieni premuto UDP Action 1, parla, rilascia. Due bip: ascolta / ha finito.
- Frasi utili: "distacco da chi mi precede", "come stanno le gomme", "quanto carburante ho", "posso mettere le hard?", "ripeti", "silenzio radio", "parla di meno".
- **Per chiudere**: fai Ctrl+C nella finestra nera, oppure chiudila: l'ingegnere si ferma con il pannello. A fine sessione viene scritto da solo un resoconto.
- **Si spegne da solo**: se per un'ora non arriva telemetria dal gioco (anche se resti nei menu), Muretto si chiude e la finestra ti dice perché; cinque minuti prima compare un avviso. Per cambiare il tempo, o per non spegnerlo mai (0), apri **Impostazioni** > **Sistema** > `idle_shutdown_min`.
- Windows può chiedere se consentire Muretto nel firewall: scegli **Consenti** (solo "Reti private").

## 8. Problemi comuni

| Cosa succede | Cosa fare |
|---|---|
| "Maggiori informazioni" blu all'avvio dello script | Premi **Esegui comunque** (vedi punto 2). |
| L'installazione dice errore e si ferma | Controlla internet e rilancia **Installa Muretto**: riparte senza rifare tutto. Se si ripete, manda a Filippo il testo rosso. |
| Non si sente l'ingegnere | Apri **Configura Muretto** e scegli di nuovo le cuffie. Controlla il volume di Windows e che le cuffie siano l'uscita giusta. |
| Voce robotica o in inglese | Manca la voce italiana: vedi punto 2. |
| "Nessun dato ricevuto" nella prova | Nel gioco controlla IP `127.0.0.1`, porta `20777`, UDP **On**, formato **2025**. Prova a riavviare la sessione. |
| "La porta 20777 è già occupata" | Muretto è già aperto, oppure un'altra app di telemetria usa la porta: chiudila. Se la vuoi usare insieme a Muretto, vedi il punto 10. |
| Chiave rifiutata | Ricopiala dal sito senza spazi. Se l'hai persa crea una chiave nuova e mettila dal pannello (Impostazioni > Groq > `api_key`), oppure rifai **Configura Muretto**. |
| Il pannello dice "Porta 20777 occupata" | Il pannello scrive anche il nome del programma che la usa: chiudilo. Se è un altro Muretto, chiudi la finestra nera più vecchia. |
| Il pannello non si apre nel browser | Apri a mano l'indirizzo `http://localhost:8780`. |
| L'ingegnere dice "non riesco a collegarmi" | Non c'è internet. Gli avvisi automatici continuano, le domande no. |
| Non risponde alle domande | Controlla che il tasto sia assegnato a **UDP Action 1** e che il microfono sia quello giusto (**Configura Muretto**). |
| Il gioco va a scatti | Dovrebbe non succedere. Apri **Gestione attività** (Ctrl+Maiusc+Esc) e guarda se `python` usa molto processore; poi dillo a Filippo. |
| Si apre e si chiude subito | Apri **Avvia Muretto** e leggi l'ultimo messaggio prima di premere un tasto. |

Per un controllo completo scrivi `uv run muretto doctor` nella cartella di Muretto (tasto destro nella cartella > **Apri nel Terminale**).

## 9. Come aggiornare

Muretto cambia spesso: ogni tanto ci sono avvisi nuovi o correzioni. Aggiornare non cancella nulla di tuo: **impostazioni, chiavi (`config.toml`), giri salvati, sessioni e registri restano dove sono**.

**Con internet** (modo normale):
1. Chiudi Muretto e il gioco.
2. Fai doppio clic su **Aggiorna Muretto**.
3. Lo script scarica l'ultima versione pubblicata, la sostituisce, aggiorna le librerie e fa un controllo. In fondo scrive "Aggiornato: vecchia → nuova".

**Con un file `.zip` che ti manda Filippo**: trascina il file `.zip` **sopra** l'icona **Aggiorna Muretto** (senza estrarlo).

Se qualcosa va storto durante l'aggiornamento, lo script rimette la versione di prima e ti dice di mandare l'errore a Filippo. Una copia di sicurezza resta nella cartella `.backup`.

Dopo un aggiornamento non devi rifare la configurazione. Se nelle note di versione c'è scritto di rifarla, usa **Configura Muretto**.

**Disinstallare**: elimina la cartella di Muretto e il collegamento sul desktop. Se vuoi tenere i tuoi dati, copia prima `config.toml` e le cartelle `laps` e `sessions`.

## 10. Usare un'altra app di telemetria insieme a Muretto (AiMotor)

Il gioco può mandare la telemetria a **un solo** indirizzo e porta (la 20777), e due programmi non possono ascoltare la stessa porta: se avvii AiMotor e Muretto insieme, il secondo che parte dice che la porta è occupata. La soluzione è che **il gioco parli solo con Muretto, e Muretto ripeta ogni pacchetto all'altra app**, che ascolta su un'altra porta, la 20778.

1. Nel gioco lascia tutto com'è al punto 4: IP `127.0.0.1`, porta **20777**.
2. In **AiMotor** cambia la porta UDP da cui riceve i dati: metti **20778** (invece della 20777). Se non trovi dove, cerca nelle sue impostazioni la voce della porta di telemetria o UDP.
3. In Muretto apri il **pannello** > **Impostazioni** > sezione **Telemetria**, e nel campo **forward** scrivi:

   ```
   127.0.0.1:20778
   ```

   Si può mettere anche più di un indirizzo, separati da una virgola. Salva e riavvia Muretto.
   In alternativa scrivi nel file `config.toml`: `[telemetry]` e `forward = ["127.0.0.1:20778"]`.
4. Avvia Muretto e poi AiMotor (o il contrario: l'ordine non conta). Entra in una sessione: tutti e due devono vedere i dati.

Se AiMotor non è aperto non succede niente: Muretto continua senza accorgersene. L'inoltro non toglie nulla a Muretto: le sue voci e i suoi avvisi restano gli stessi. Se Muretto dice "L'inoltro non può essere uguale all'indirizzo su cui ascolto", hai messo `127.0.0.1:20777` per sbaglio: usa un'altra porta.
