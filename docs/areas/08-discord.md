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

**Fatto**: niente ancora.

**Da fare**: prova tecnica.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
