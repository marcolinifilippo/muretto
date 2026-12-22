# Area 14 — Progressi del pilota

**Obiettivo**: dire al pilota se sta migliorando, su quali curve lavorare e quali errori ripete, usando solo quello che muretto ha già salvato (`laps/` e le sessioni registrate).

Richiesta di Filippo del 22 dicembre 2026, da fare in autonomia. Ramo `area/14-progressi`. Uscita con la 1.3.0.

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

### 22 dicembre 2026 (in autonomia)

**Fatto**

- Indice, storico per pista, errori ricorrenti, abitudini: `uv run muretto progress` e `uv run muretto progress <pista>`. Il primo calcolo su circa mille file di giri ha preso una dozzina di secondi, i successivi meno di un decimo.
- Scheda "Progressi" nel pannello (scelta della pista e delle condizioni, grafico, 3 curve, abitudini), provata nel browser a larghezza da telefono.
- Strumento `progress`, frase nel briefing e nel resoconto (al posto dell'elenco delle curve, quando c'è un errore ricorrente).
- Verificato su una copia dei dati veri: 5 valori ricalcolati leggendo i file grezzi, senza il codice di muretto, coincidono (l'unica differenza è un giro incompleto che muretto scarta).
- Regressione: sei registrazioni rigiocate con `muretto replay --check` prima e dopo, con le varianti delle frasi a seme fisso: cambia solo il briefing (e di un secondo l'orario di qualche frase successiva), nessun errore. In quelle registrazioni il resoconto non cambia perché nessuna gara ha abbastanza sessioni precedenti; la frase "migliorato / peggio" è provata dai test e su due piste vere con tre gare.
- Riallineato con `feat/voci` (unita prima): un solo conflitto, nei test del pannello.
- Test: `uv run pytest tests/progress` (nessun dato, una sola sessione, file rovinati, briefing e resoconto).

**Scelte fatte senza chiedere (le più prudenti)**

- Indice in `sessions/progress.json`, nessuna chiave di configurazione nuova. La mappa delle curve salvata si legge; se manca si calcola in memoria e non si scrive.
- "Compare in una sessione" = almeno un quarto dei passaggi di quella sessione; la quota del 40% vale solo da 5 passaggi in su. Un errore è la coppia curva e causa; se la curva perde spesso ma senza una causa prevalente, si dice "causa non chiara".
- I giri oltre il 107% del migliore della sessione non contano, neanche per gli errori: sono testacoda o giri lenti.
- I giri presenti solo nella sessione registrata (di solito l'ultimo di gara) valgono per i tempi, se non annullati dal gioco, non per le curve.
- Il DRS non conta come disturbo; un'auto a meno di 1 s e la safety car sì.
- La tendenza si calcola sul tipo di sessione che ha più sessioni, mai mescolando tipi diversi.
- Nel resoconto "migliorato" vale solo con almeno due sessioni precedenti dello stesso tipo.
- Schemi degli strumenti: il limite di 5500 caratteri era quasi pieno (22 liberi). Tolte la descrizione ripetuta di `who` (resta su `driver`) e "Driving" davanti a "coach".

**Da fare**

1. Provare dal vivo briefing, resoconto e le tre domande a voce.
2. Lanciare `muretto ask eval` con i tre casi nuovi (non fatto: serve la chiave di prova).

**Dubbi aperti**

- La quota del 40% fa diventare "ricorrente" anche un errore visto in una sola sessione lunga. È la regola chiesta; se dà fastidio, basta pretendere almeno 2 sessioni.
- Con poche sessioni dello stesso tipo molte tendenze restano "dati insufficienti".
- I giri vecchi cancellati dal limite di `laps/` o di `sessions/` escono anche dallo storico: l'indice non li conserva.

**Richieste ad altre aree**

- Area 11: `tests/aids/test_beeps.py::test_three_beeps_play_and_the_last_is_in_time_with_the_delay` è fallito due volte in locale a macchina carica e passa se rilanciato; la CI è verde.

**Release**: il 22 dicembre 2026 Filippo ha chiesto di pubblicarla subito, come 1.3.0.
