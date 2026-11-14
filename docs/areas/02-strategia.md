# Area 2 — Strategia

**Obiettivo**: capire cosa sta succedendo in gara e produrre gli avvisi giusti al momento giusto, senza audio e senza modello linguistico.

**Dipende da**: aree 0 e 1. Può procedere in parallelo con l'area 3.

## Cosa costruire

Un motore di regole che ascolta `state.updated` e `game.event` e pubblica `EngineerEvent`. Ogni regola è una funzione pura e provabile, con priorità, tempo di attesa tra due avvisi uguali e chiave anti-ripetizione.

Famiglie di regole per la prima versione:

- **Inizio e fine**: riepilogo alla partenza (gomme, meteo previsto, piano soste), ultimi giri, bandiera a scacchi.
- **Distacchi**: auto davanti o dietro entro un secondo, tendenza su più giri (si avvicina, si allontana), sorpassi subiti e fatti.
- **Gomme**: soglie di usura, vita stimata della mescola, temperature fuori finestra, foratura.
- **Carburante**: giri di margine, consiglio di risparmiare quando il margine è negativo.
- **Meteo**: cambio previsto entro pochi minuti, inizio pioggia, momento di passare tra slick, intermedie e full wet.
- **Safety car, virtual safety car, bandiera rossa**: ingresso, occasione di sosta economica, rientro.
- **Soste**: confronto tra una e due soste con il degrado misurato in gara, apertura della finestra, rischio di undercut quando un rivale vicino si ferma, traffico previsto all'uscita dai box.
- **Penalità e bandiere**: penalità ricevute, avvisi per i limiti di pista, penalità da scontare.
- **Danni**: ala, fondo, motore, con indicazione se conviene fermarsi.
- **Passo**: a fine giro, confronto con il proprio riferimento e settore in cui si è perso di più. Leggero: è l'unico riscontro sulla guida della prima versione.

Inoltre:

- **Catalogo delle frasi in italiano** per ogni tipo di evento, con più varianti. Struttura pronta per l'inglese.
- **Limite di rumore**: tetto al numero di avvisi non critici per giro.
- **Qualifica e prove libere**: solo l'essenziale (tempi, traffico, meteo). La gara è il centro.

## Fuori dallo scopo

Decidere quando parlare e con che voce (area 3). Consigli sull'assetto. Coaching curva per curva. Funzioni della carriera.

## Da riusare

- Modello a soste di engenheiro (MIT): perdita di tempo per punto di usura, tempo ai box per pista.
- Dati per pista di TracingInsights (Apache-2.0), da citare.
- Idee per le frasi da engenheiro e dal gioco stesso. Le frasi vanno riscritte, non tradotte in blocco.

## Fatto quando

- Ogni regola ha test con stati costruiti a mano, compresi i casi con dati mancanti.
- Una gara simulata con seme fisso produce una cronologia di eventi sensata, salvata come riferimento per i test.
- Nessuna raffica di avvisi: il limite per giro è rispettato anche con safety car e pioggia insieme.
- Tutte le frasi italiane esistono e i segnaposto corrispondono ai dati degli eventi.

## Decisioni aperte

- Soglie di usura e margini: partire dai valori di engenheiro e tararli sulle gare vere.
- Quanto fidarsi della previsione meteo del gioco.

## Registro

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
