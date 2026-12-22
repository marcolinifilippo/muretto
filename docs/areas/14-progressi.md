# Area 14 — Progressi del pilota

**Obiettivo**: dire al pilota se sta migliorando, su quali curve lavorare e quali errori ripete, usando solo quello che muretto ha già salvato (`laps/` e le sessioni registrate).

Richiesta di Filippo del 22 dicembre 2026, da fare in autonomia. Ramo `area/14-progressi`. Niente release: esce con la prossima.

**Dipende da**: aree 3 (radio), 4 (strumenti), 6 (formato delle sessioni), 9 (libreria dei giri, mappa delle curve, regole delle cause), 10 (pannello), 12 (briefing e resoconto).

## Cosa fa

1. **Storico per pista**: miglior giro, giro tipico (mediana dei giri puliti), costanza, distacco dal riferimento; separati per prova a tempo, qualifica, gara e prove libere, e per asciutto/bagnato, mescola e aiuti.
2. **Errori ricorrenti**: per pista (curve, causa) e in generale (abitudini), con la tendenza.
3. **Scheda "Progressi"** nel pannello.
4. **Voce**: strumento `progress`, una frase nel briefing e una nel resoconto.

## Regole

- **Indice**: `<cartella delle sessioni>/progress.json`, derivato e ricostruibile (`muretto progress --rebuild`). Si aggiorna all'avvio, a fine sessione (in un thread, dopo qualche secondo) e quando si apre la scheda. Giri, sessioni e registrazioni si leggono soltanto.
- **Condizioni simili**: ogni confronto è dentro lo stesso gruppo pista, tipo di sessione, asciutto o bagnato, mescola, aiuti.
- **Giro pulito**: valido, senza box, senza safety car, in gara non il primo, non oltre il 107% del migliore della sessione.
- **Riferimento**: in prova a tempo il riferimento scelto per la pista (se stessa mescola e meteo); nelle altre sessioni il miglior giro di qualunque auto con la stessa mescola.
- **Perdita in una curva**: tempo nel tratto meno il miglior passaggio pulito dello stesso gruppo (almeno 3 passaggi). Sono esclusi i passaggi con un'auto a meno di 1 s. La causa usa le stesse regole del coach.
- **Errore**: una curva persa di almeno 0,10 s. In una sessione "compare" se riguarda almeno un quarto dei passaggi. È **ricorrente** se compare in almeno 3 sessioni, o nel 40% dei passaggi puliti (con almeno 5 passaggi).
- **Tendenza**: solo con almeno 3 sessioni dello stesso tipo; si confronta la prima metà con la seconda. Altrimenti "dati insufficienti".
- **Abitudine**: stessa causa nella stessa classe di curva (lenta sotto 110 km/h, veloce da 240) su almeno 3 piste e 3 sessioni.

## Confini

Il codice sta in `src/muretto/progress/`. Agganci minimi in altre aree, ognuno in un commit col suo prefisso: `engineer:` (briefing e resoconto), `panel:` (scheda e rotte), `conversation:` (schemi più corti, casi di eval), `coach:` (funzione delle cause resa pubblica), `sim:` (il modulo nel `replay --check`), `app.py`.

## Registro
