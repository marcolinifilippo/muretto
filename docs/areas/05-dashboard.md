# Area 5 — Dashboard

**Obiettivo**: una pagina web locale che mostra la gara in tempo reale, da tenere sul Mac o sul telefono accanto alla TV.

**Dipende da**: aree 0 e 1. Migliora con 2 e 3 (piano soste e registro radio). Può procedere in parallelo con l'area 6.

## Cosa costruire

- Piccolo server web dentro muretto, attivabile da configurazione, raggiungibile dal browser del computer e dai dispositivi sulla stessa rete.
- Aggiornamenti in tempo reale via WebSocket, almeno due al secondo.
- Una sola schermata, leggibile con un colpo d'occhio:
  - posizione, giro, distacco da chi è davanti e da chi è dietro, con tendenza;
  - gomme: mescola, età, usura delle quattro ruote, temperature;
  - carburante: giri di margine;
  - meteo attuale e previsione;
  - stato di safety car e bandiere;
  - piano soste suggerito;
  - classifica compatta con mescola ed età delle gomme degli altri;
  - registro degli ultimi messaggi dell'ingegnere, in testo;
  - stato dei collegamenti: telemetria, modello, audio.
- Tema scuro, caratteri grandi, adatta allo schermo del telefono.
- Sola lettura: nessun comando che modifica la gara o la configurazione.

## Fuori dallo scopo

Sovrimpressione sopra il gioco. Grafici storici (area 6). Accesso da fuori casa.

## Fatto quando

- Con il simulatore: la pagina si aggiorna per tutta la gara su Mac e su un telefono in Wi-Fi.
- Se muretto si riavvia, la pagina si ricollega da sola.
- Dati mancanti mostrati come trattino, non come zero.
- Nessun passaggio di compilazione obbligatorio per chi installa.

## Decisioni aperte

- Tecnologia della pagina: preferire qualcosa senza passaggio di compilazione.
- Se limitare l'accesso alla sola rete locale con una parola d'ordine semplice.

## Registro

**Fatto**: niente ancora.

**Da fare**: tutto.

**Dubbi aperti**: nessuno.

**Richieste ad altre aree**: nessuna.
