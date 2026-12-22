# Muretto — piano di progetto

Ingegnere di pista virtuale per F1 25: ascolta la telemetria del gioco, tiene sotto controllo la gara e parla al pilota via radio. Si può anche fargli domande a voce.

Stato del piano: **bozza v1 del 14 novembre 2026**, decisa in chat con Filippo. Le decisioni qui sotto valgono finché non vengono cambiate in questo file.

## 1. Cosa vogliamo ottenere

- Durante una gara l'ingegnere avvisa da solo su strategia, gomme, carburante, distacchi, meteo, safety car e penalità.
- Tenendo premuto un tasto del controller gli si fa una domanda a voce e lui risponde, in italiano.
- Una dashboard live e un report a fine sessione completano la voce.
- Funziona per due persone, ognuna con la propria copia in locale: Filippo (Xbox + Mac) e un amico (gioco e programma sullo stesso PC Windows).
- Costo zero. Progetto pubblico su GitHub con licenza MIT, non in vendita.

- Un coach di guida dice, con dati misurati curva per curva, dove si perde tempo, dove si consumano le gomme e l'energia, e quali regolazioni dal volante provare (area 9, decisione di Filippo del 16 novembre 2026). Vale anche per prove libere e prove a tempo.

Fuori dalla prima versione: consigli sull'assetto da box, funzioni specifiche della carriera, server condiviso tra i due piloti, confronto live tra i due.

## 2. Decisioni prese

| Tema | Decisione |
|---|---|
| Nome | `muretto` |
| Uso | Ognuno lancia la sua copia in locale, nessun server condiviso |
| Focus | La gara (carriera contro IA, online, carriera in coppia: per noi sono la stessa cosa) |
| Comandi | Controller; il "parla con l'ingegnere" è una UDP Action del gioco assegnata a un tasto |
| Modello linguistico | API gratuite: Groq principale, Gemini di riserva, cambio automatico. Ollama resta possibile da configurazione |
| Riconoscimento vocale | Solo via API (Groq Whisper). Whisper locale scartato il 15/11/2026: rallenterebbe il PC dell'amico mentre gioca. Senza internet non si fanno domande, gli avvisi automatici continuano |
| Sintesi vocale | Locale. Motore da scegliere con una prova comparativa (vedi area 3) |
| Microfono | Quello del computer su cui gira muretto, scelto da configurazione |
| Uscita audio | A moduli: prima il dispositivo locale, poi (facoltativo) un bot Discord |
| Lingua dell'ingegnere | Italiano subito, inglese predisposto |
| Lingua del codice | Inglese per codice, commenti, commit e README. Italiano per i documenti di piano e le guide |
| Linguaggio | Python 3.12, gestito con `uv` |
| Licenza | MIT, con crediti alle fonti in `THIRD_PARTY_NOTICES.md` |
| Configurazione | Dataclass semplici e `tomllib`, niente pydantic. `core` non ha dipendenze di esecuzione |
| Catalogo frasi | TOML, una cartella per lingua con un file per area (dettagli in `docs/CONTRACTS.md`, sezione 6) |
| Comando | `argparse`. Le aree si collegano con `create_module` e `register_cli` (CONTRACTS, sezione 11) |
| Ordine | Prima il Mac di Filippo, poi Windows e la guida per l'amico |
| Coach di guida | Obiettivo principale dal 16/11/2026 (area 9). `telemetry` costruisce a ogni giro un `LapTrace` per auto su una griglia di 5 m e lo pubblica su `lap.completed`; il coach tiene i giri in `laps/` (file `.mulap`) e li confronta. Al modello arriva solo un riassunto di poche righe. Solo Python standard, niente `numpy` |
| Pannello | Dal 2/12/2026 (area 10): pagina web locale, comando `muretto panel`, server `aiohttp` sempre acceso che avvia e ferma `muretto run` come processo figlio. Ascolta su `127.0.0.1`; dalla rete di casa solo con PIN. Chiavi e token mai inviati al browser. Interfaccia in italiano. La dashboard dell'area 5 diventa la scheda "In pista". Su Windows `Avvia Muretto.cmd` lancia il pannello |
| Riferimento del coach | Dal 3/12/2026 (1.1.0): il riferimento scelto (fantasma accettato, giro importato) vale **solo in prova a tempo**. In qualifica, sprint e gara si confronta solo con le altre auto della sessione più veloci in quella curva (`session_reference`); se nessuna lo è, nessun consiglio e nessun "Ti confronto con". In prova libera valgono i giri propri, non il riferimento scelto. `muretto coach review --with` resta libero |
| Domande al modello | Dal 3/12/2026: ogni domanda chiama almeno uno strumento (`tool_choice=required` al primo giro) e dopo gli strumenti la risposta non li rimanda (un solo giro di strumenti: la quota Groq è 8.000 token al minuto). Per i modelli che ragionano (gpt-oss) `max_tokens` ha 600 token in più per il ragionamento |
| Eval | `muretto ask eval` gira di default su poche domande (`smoke`), 20 s una dall'altra, con la chiave `MURETTO_EVAL_GROQ_KEY`; la chiave del gioco in `config.toml` solo dopo conferma o con `--use-game-key` |
| Aiuti | Dal 3/12/2026 (1.2.0, area 11): consigli del coach, bip di frenata, riferimenti ai cartelli, consigli ERS, avvisi di strategia e distacchi sono "aiuti" accesi/spenti e regolati dal pannello per prova a tempo, qualifica e gara (`[aids]`). Bip di frenata: suoni generati, mai voce, con anticipo per il ritardo dell'uscita e precedenza sulla voce. Cartelli: calibrazione del pilota con una UDP Action (non la 2, che è "ripeti"). ERS: dati degli altri e piano energetico, solo dove il gioco simula l'energia. Si lavora a fasi A-D con stop e prova dal vivo a fine fase |
| Ingegnere di gara | Dal 4/12/2026 (area 12), da un confronto con AiMotor, PITWALL ONE e T1: (1) inoltro della telemetria (`[telemetry] forward`), per usare altri programmi insieme a muretto; (2) briefing a inizio sessione e resoconto a fine sessione, a voce e nel report; (3) ingegnere di qualifica (taglio Q1/Q2, aria pulita nel giro di lancio, batteria e tempo che resta); (4) radar undercut/overcut, con il guadagno misurato dai giri dopo la sosta. Ogni messaggio nuovo è un aiuto nella tabella dell'area 11 (`briefing`, `debrief`, `quali`, `undercut`) con la sua priorità; bip e `CRITICAL` vengono prima. Il radar non cambia il piano soste da solo. Si fanno 1 e 2, prova dal vivo, poi 3 e 4. Nessuna release finché Filippo non ha provato |
| Mappa delle curve | Dal 5/12/2026 (area 13), dopo Shanghai: **una mappa per pista**, calcolata una volta dal riferimento (o dal miglior giro del pilota) e salvata in `laps/<pista>/corners.json`; si ricalcola solo se cambia il riferimento, e lo dice nel log. Numeri ufficiali di TracingInsights su tutte le 24 piste (tracciati al contrario: ordine 1, 2, 3). Ogni curva ha la sua forma (direzione, marcia, tipo, cosa c'è prima) e gli strumenti la danno sempre uguale; il modello non descrive mai una curva che lo strumento non descrive. Poi la minimappa dal vivo nel pannello |
| Progressi del pilota | Dal 22/12/2026 (area 14): storico per pista, errori ricorrenti e abitudini, scheda "Progressi", strumento `progress`, una frase nel briefing e nel resoconto. Indice derivato in `sessions/progress.json`; si confrontano solo condizioni simili (tipo di sessione, asciutto/bagnato, mescola, aiuti); errore ricorrente = 3 sessioni o 40% dei giri puliti; nessuna tendenza con meno di 3 sessioni. Regole in `docs/areas/14-progressi.md` |
| Versione | 1.1.0 (pannello, Discord solo Mac, correzioni di coach e domande). L'aggiornamento da 1.0.2 passa dallo script vecchio, che non conosce l'extra `panel`: `Avvia Muretto.cmd` allinea le librerie a ogni avvio |

## 3. Le due postazioni

**Filippo**: gioca su Xbox, cuffie con microfono collegate al controller, in chiamata Discord dalla Xbox. Muretto gira sul Mac, sulla stessa rete della console. La Xbox manda la telemetria all'indirizzo IP del Mac. Il microfono è quello del Mac. Per sentire l'ingegnere: dispositivo audio del Mac (opzione A) oppure bot Discord che parla nel canale (opzione B, area 8).

**L'amico**: gioca su PC Windows, con cuffie e Discord sullo stesso PC. Muretto gira lì accanto al gioco, che manda la telemetria a `127.0.0.1`. Microfono e cuffie sono quelli del PC, quindi a lui basta l'opzione A. Il programma deve pesare poco mentre il gioco è in esecuzione.

## 4. Architettura

```
F1 25 ──UDP 20777──▶ telemetry ──▶ RaceState ──▶ strategy ──▶ EngineerEvent
                         │             │                          │
                         │             ├──▶ dashboard             ▼
                         │             ├──▶ report              radio ──▶ sintesi ──▶ uscita audio
                         │             ▼                          ▲        vocale     (locale | discord)
                         └─ tasto ─▶ conversation ────────────────┘
                                     (microfono → testo → modello)
```

- **telemetry** riceve e interpreta i pacchetti e mantiene `RaceState`, la fotografia aggiornata della gara.
- **strategy** applica regole deterministiche a `RaceState` e produce `EngineerEvent` (fatti, non frasi).
- **radio** trasforma gli eventi in frasi, decide cosa dire e quando, e le pronuncia.
- **conversation** gestisce tasto, microfono, trascrizione e modello linguistico. La risposta passa dalla radio.
- **dashboard** e **report** leggono soltanto.

Principio guida: **i calcoli li fanno le regole, il modello linguistico serve solo per le domande libere**. Se internet cade, gli avvisi automatici continuano.

I moduli comunicano attraverso un bus di eventi interno e i tipi definiti in `docs/CONTRACTS.md`.

## 5. Macroaree

Ogni macroarea è una chat di Claude Code, con la sua scheda in `docs/areas/`.

| # | Area | Scheda | Dipende da |
|---|---|---|---|
| 0 | Fondamenta | `00-fondamenta.md` | niente |
| 1 | Telemetria e simulatore | `01-telemetria.md` | 0 |
| 2 | Strategia | `02-strategia.md` | 0, 1 |
| 3 | Radio | `03-radio.md` | 0 |
| 4 | Conversazione | `04-conversazione.md` | 0, 1, 3 |
| 5 | Dashboard | `05-dashboard.md` | 0, 1 |
| 6 | Report | `06-report.md` | 0, 1 |
| 7 | Windows e guide | `07-windows-e-guide.md` | tutte le precedenti |
| 8 | Uscita Discord (facoltativa) | `08-discord.md` | 0, 3 |
| 9 | Coach di guida | `09-coach.md` | 0, 1, 3, 4, 6 |
| 10 | Pannello di gestione | `10-pannello.md` | 0, 5, 6, 7, 9 |
| 11 | Aiuti alla guida | `11-aiuti.md` | 0, 1, 2, 3, 4, 8, 9, 10 |
| 12 | Ingegnere di gara | `12-ingegnere.md` | 0, 1, 2, 3, 4, 6, 9, 10, 11 |
| 13 | Curve e minimappa | `13-mappa.md` | 0, 1, 3, 4, 5, 6, 9, 10, 12 |
| 14 | Progressi del pilota | `14-progressi.md` | 3, 4, 6, 9, 10, 12 |

### Ordine di lavoro

1. **Area 0**, da sola. È il collo di bottiglia: finché non è chiusa nessun'altra chat parte.
2. **Area 1**.
3. **Aree 2 e 3** in parallelo.
4. **Area 4**.
5. **Aree 5 e 6** in parallelo.
6. **Area 7**.
7. **Area 8**, quando si vuole dopo l'area 3. Inizia con una prova tecnica.
8. **Area 9**, a fasi (dalla A alla F, ognuna utile da sola): parte dopo le aree 1, 3, 4 e 6.
9. **Area 10**: prima stato e impostazioni (Filippo le prova), poi riferimenti e giri, sessioni e report.
10. **Area 11** (1.2.0), a fasi con prova dal vivo a fine di ciascuna: A personalizzare gli aiuti dal pannello, B bip di frenata, C riferimenti ai cartelli, D ERS.
11. **Area 12**, in parallelo all'area 11 (ramo `area/12-ingegnere`, worktree a parte): una funzione alla volta, un commit ciascuna. Prima inoltro della telemetria e briefing/resoconto, prova dal vivo di Filippo, poi ingegnere di qualifica e radar undercut. Le righe nuove della tabella degli aiuti si allineano con l'area 11.
12. **Area 13**, dopo la 12 (ramo `area/13-mappa`): una mappa delle curve stabile per pista, numeri ufficiali su tutte le piste, curve dette a parole (decisione di Filippo del 5 dicembre 2026, dopo Shanghai). Punti 1-3, prova a tempo a Shanghai, poi la minimappa dal vivo nel pannello.
13. **Area 14** (ramo `area/14-progressi`): progressi del pilota, costruita in autonomia; esce con la release successiva alla 1.2.0.

### Traguardi

- **T1 — "Vedo la gara"** (aree 0 e 1): una gara simulata aggiorna `RaceState`. Prima prova con la Xbox vera.
- **T2 — "L'ingegnere parla"** (aree 2 e 3): gara simulata raccontata a voce, poi una gara vera.
- **T3 — "Gli parlo"** (area 4): domanda a voce col tasto, risposta in meno di 3 secondi.
- **T4 — "La vedo e la rileggo"** (aree 5 e 6).
- **T5 — "Anche lui"** (area 7): l'amico installa seguendo solo la guida.
- **T6 — "In cuffia"** (area 8, facoltativo).
- **T7 — "Dove perdo"** (area 9): a fine giro un consiglio sensato a voce, e risposte basate sui dati a "dove sto sbagliando", "dove consumo le gomme", "dove sbaglio con l'energia".

## 6. Come lavorare con le chat di Claude Code

- Una chat per area. La chat legge `CLAUDE.md`, questo piano, i contratti e la **sua** scheda.
- Ogni area lavora su un ramo `area/NN-nome` e si unisce a `main` quando i criteri "Fatto quando" della scheda sono soddisfatti.
- Per due aree in parallelo servono due cartelle di lavoro separate, altrimenti le chat si pestano i piedi. Si fa con `git worktree`, ad esempio `git worktree add ../muretto-radio area/03-radio`, e si apre la seconda chat in quella cartella.
- In fondo a ogni scheda c'è un **Registro**. La chat lo aggiorna a fine sessione: cosa è fatto, cosa manca, dubbi aperti. Una chat nuova, anche con un modello diverso, riparte da lì.
- Il codice in `src/muretto/core/` è condiviso. Lo modifica solo l'area 0, oppure un'altra area con un commit separato che inizia con `core:` e aggiorna `docs/CONTRACTS.md`.
- Le decisioni nuove che riguardano più aree si scrivono nella sezione 2 di questo file.

Prompt per aprire una chat (sostituire NN e il nome del file):

```
Lavori sull'area NN del progetto muretto. Leggi CLAUDE.md, docs/PLAN.md,
docs/CONTRACTS.md e docs/areas/NN-nome.md, compreso il Registro in fondo.
Poi proponimi un piano di lavoro a passi e aspetta il mio via prima di scrivere codice.
```

## 7. Rischi e come li teniamo sotto controllo

| Rischio | Contromisura |
|---|---|
| I piani gratuiti delle API cambiano o si esauriscono | Catena di riserva tra fornitori e un secondo modello Groq, regole che non dipendono dal modello (dal 2/12 non ci sono più risposte locali: ogni domanda passa dal modello) |
| Voce italiana poco naturale o lenta | Prova comparativa tra motori nell'area 3 prima di scegliere |
| Il microfono del Mac sente male a distanza | Provarlo subito nell'area 4. Riserva: auricolare con microfono collegato al Mac |
| Pacchetti persi sul Wi-Fi tra Xbox e Mac | Lo stato tollera buchi. Se serve, cavo di rete o frequenza di invio più bassa |
| Online i dati degli avversari possono essere limitati dall'opzione "Your Telemetry" | Le regole devono funzionare anche con dati mancanti |
| Il bot Discord non regge la cifratura obbligatoria delle chiamate | Prova tecnica prima di costruire. Se fallisce resta l'uscita locale |
| Il progetto si allarga troppo | La prima versione è solo gara. Il resto va in "Idee per dopo" |
| Peso sul PC dell'amico mentre gioca | Trascrizione via API e misure di consumo nell'area 7 |

## Release 1.2.0 (22 dicembre 2026)

Preparata in autonomia su richiesta di Filippo. Contiene la fase D degli aiuti (ERS) e le correzioni nate dalle gare del 16 e 17 dicembre: radio che si sente in gara, comandi radio solo su richiesta, soste con SC/VSC stimate, meteo rispetto al tempo che resta, risposte vuote del modello. Prima di ogni release conviene ora rilanciare `muretto replay --check` sulle registrazioni. Le scelte fatte senza chiedere sono nei Registri delle schede, sotto la stessa data.

## Release 1.2.1 (22 dicembre 2026)

Scelta della voce dal pannello con anteprima e velocità, voci OneCore su Windows, voci neurali Piper facoltative scaricate su richiesta (programma GPL separato, mai dentro muretto). Dettagli nel Registro dell'area 3.

## Release 1.3.0 (22 dicembre 2026)

I progressi del pilota (area 14): storico per pista, errori ricorrenti, scheda "Progressi", tre domande a voce, una frase nel briefing e nel resoconto. Non ancora provata dal vivo.

## Release 1.3.1 (22 dicembre 2026)

Correzione: la voce legge bene i numeri (tempi sul giro, distacchi, decimali, percentuali). I numeri diventano parole solo prima della sintesi (`radio/spoken.py`); il testo scritto non cambia. Versione alzata nella PR della correzione, senza ramo `release/`, perché era richiesta una sola PR.

## 8. Idee per dopo

- Confronto tra le sessioni dei due piloti scambiandosi i file.
- Ingegnere che conosce la strategia del compagno di squadra nella carriera in coppia.
- Personalità e nome dell'ingegnere, effetto radio più curato.
- Modello locale con Ollama come opzione documentata.
