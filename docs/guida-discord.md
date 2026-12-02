# Muretto in cuffia attraverso Discord — guida

Per chi gioca su Xbox, è in chiamata Discord dalla console e vuole sentire l'ingegnere nelle cuffie della Xbox invece che negli altoparlanti del Mac. È facoltativa e vale solo per **Mac** (la guida Windows non cambia).

## Come funziona

- Muretto entra nel canale vocale come **bot** e **parla soltanto**. Il microfono resta quello del Mac.
- Il bot entra nel canale dove ti trovi, ti segue se cambi canale, esce quando esci tu.
- Se Discord non risponde, l'ingegnere parla dal Mac e il log lo dice. Torna su Discord da solo appena possibile.
- Su Discord l'audio di un bot lo sentono **tutti** i presenti. Chi non deve sentirlo silenzia il bot sul proprio Discord (punto 7). Le tue domande le sente comunque chi è in chiamata, perché il microfono delle cuffie è aperto: riservate sono solo le risposte.
- Serve un server Discord, anche privato e con due soli membri: i bot non entrano nelle chiamate dirette.

## 1. Il server

Se non ne hai uno: Discord > **+** (Aggiungi un server) > **Crea il mio** > **Per me e i miei amici**. Crea un canale vocale (ad esempio "F1") e invita l'amico.

## 2. Creare il bot

1. Vai su <https://discord.com/developers/applications> e accedi.
2. **New Application**, dai un nome (ad esempio "Muretto").
3. Menu **Bot**. Non serve attivare nessun "Privileged Gateway Intent".
4. **Reset Token** > **Copy**. Il token è la password del bot: lo incolli solo in `config.toml` (punto 5), mai in chat, mai nel codice. Se finisce dove non deve, torna qui e rifai **Reset Token**.

## 3. Invitare il bot nel server

Nel menu **OAuth2** > **URL Generator** scegli lo scope `bot` e questi tre permessi, **e nient'altro**:

- View Channels
- Connect
- Speak

Oppure usa questo indirizzo, mettendo al posto di `ID_APPLICAZIONE` il numero che trovi in **General Information** > **Application ID**:

```text
https://discord.com/oauth2/authorize?client_id=ID_APPLICAZIONE&scope=bot&permissions=3146752
```

Aprilo, scegli il tuo server, **Autorizza**.

## 4. Gli ID (Modalità sviluppatore)

Discord > **Impostazioni utente** > **Avanzate** > attiva **Modalità sviluppatore**. Poi:

- tasto destro sull'**icona del server** > **Copia ID del server**: è `guild_id`;
- tasto destro sul **tuo nome** > **Copia ID utente**: è `user_id`.

## 5. Configurare Muretto

In `config.toml`:

```toml
[audio]
output = "discord"

[discord]
token = "il-token-del-punto-2"
guild_id = 123456789012345678
user_id = 123456789012345678
```

Gli ID sono numeri, senza virgolette. `config.toml` è escluso da git. Per tornare agli altoparlanti basta rimettere `output = "local"`.

## 6. Installare la libreria e Opus

```bash
brew install opus
uv sync --extra discord
```

`opus` è la libreria che comprime la voce per Discord. Se manca, nel log compare un errore che lo dice, e l'ingegnere parla dal Mac.

## 7. L'amico silenzia il bot

Una volta sola, sul **suo** Discord: nel canale vocale, tasto destro sul bot > **Silenzia**. Vale solo per lui. Tu non devi silenziarlo, e il bot non deve essere silenziato dal server.

## 8. Provare

Entra nel canale vocale e lancia:

```bash
uv run --extra discord --extra radio python -m muretto.discord.probe --skip-local
```

Il bot entra, dice una frase e esce. Il programma stampa i passi e i tempi; se qualcosa non va, l'ultima riga dice dove si ferma. Poi `uv run muretto run` come sempre: la radio parla nel canale.

## Se qualcosa non va

| Sintomo | Cosa fare |
|---|---|
| Il programma non parte: `unknown key 'bot_token'` o simile | Le chiavi sono `token`, `guild_id`, `user_id` |
| `Discord refused the token` | Token sbagliato o azzerato: rifai il punto 2 |
| `the bot is not in the server` | Invito non fatto (punto 3) o `guild_id` sbagliato |
| `the Opus library (libopus) was not found` | `brew install opus` |
| Il bot entra ma non si sente | Lancia la prova del punto 8: la riga `DAVE after ...` deve avere `ready=True`. Controlla che nessuno (né tu) abbia silenziato il bot |
| Il bot non entra | Devi essere già in un canale vocale **di quel server**. Controlla `user_id` e i permessi View Channels e Connect sul canale |
| Nel log: `Discord not available ... speaking on the local output` | Discord non è raggiungibile adesso: parla il Mac, riprova da solo |

Nota tecnica: dal 2026 Discord cifra le chiamate (protocollo DAVE) e scarta l'audio non cifrato. La libreria `discord.py` 2.7.1 non porta a termine da sola il passaggio alla cifratura, quindi Muretto ci aggiunge una piccola correzione (`src/muretto/discord/dave.py`), valida solo per `discord.py` 2.7: per questo la versione è bloccata. Con un'altra versione il log avvisa e la correzione non viene applicata.
