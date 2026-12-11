# Muretto su Mac con la Xbox — guida

Per chi gioca su Xbox e fa girare Muretto su un Mac collegato alla stessa rete (Wi-Fi o cavo).

## 1. Cosa serve

- Mac con macOS recente, con [uv](https://docs.astral.sh/uv/) installato (installa da solo Python 3.12).
- Xbox e Mac sulla **stessa rete**.
- Cuffie con microfono: se sono collegate alla Xbox, il microfono che Muretto usa è quello del Mac (o un auricolare collegato al Mac); l'uscita audio è il dispositivo del Mac.
- Chiavi gratuite di Groq (e, facoltativa, Gemini): vedi `guida-windows.md`, punto 3.

## 2. Installazione

```bash
git clone https://github.com/marcolinifilippo/muretto.git
cd muretto
uv sync --all-extras
uv run muretto setup
```

`muretto setup` è la stessa configurazione guidata di Windows: nome, chiavi, cuffie, microfono. Per la telemetria sulla Xbox usa `--skip-telemetry` (il test sul Mac vale solo con la Xbox accesa) oppure falla quando la console sta già inviando.

## 3. L'indirizzo IP del Mac

La Xbox deve sapere a quale indirizzo mandare i dati.

1. Impostazioni di Sistema > **Wi-Fi** > **Dettagli** accanto alla rete > copia l'**Indirizzo IP** (ad esempio `192.168.1.23`). Con il cavo: **Ethernet** > Dettagli.
2. Meglio dare al Mac un indirizzo fisso (nel router, "prenotazione DHCP"), altrimenti può cambiare e la telemetria sparisce.

## 4. Telemetria sulla Xbox

In F1 25: **Impostazioni > Impostazioni di telemetria**.

| Voce | Valore |
|---|---|
| UDP Telemetry | On |
| UDP Broadcast Mode | Off |
| UDP IP Address | l'indirizzo del Mac (punto 3) |
| UDP Port | 20777 |
| UDP Send Rate | 20Hz (con Wi-Fi debole abbassa a 10Hz) |
| UDP Format | 2025 |

Tasto "parla": **Impostazioni > Comandi > UDP Action 1** su un tasto che non usi in gara.

## 5. Firewall del Mac

La prima volta che Muretto ascolta, macOS chiede se consentire le connessioni in arrivo: scegli **Consenti**. Se non è comparso o hai detto No: Impostazioni di Sistema > **Rete > Firewall > Opzioni** e consenti `python` (o disattiva il firewall per la prova).

## 6. Uso

```bash
uv run muretto run
```

In alternativa apri il **pannello** (una pagina nel browser da cui avvii e fermi l'ingegnere, cambi le impostazioni, gestisci i giri e leggi i report):

```bash
uv sync --all-extras
uv run muretto panel --start
```

Avvia la sessione sulla Xbox: dopo qualche secondo senti l'ingegnere. Se non arriva nulla, controlla IP, porta, formato e che Mac e Xbox siano sulla stessa rete (non una rete "ospiti"). I problemi sono gli stessi della guida Windows, punto 8.

Se dimentichi Muretto acceso, si spegne da solo dopo un'ora senza telemetria dal gioco (cinque minuti prima ricevi una notifica del Mac, e il Mac in stop conta come tempo passato). Il tempo si cambia con `idle_shutdown_min` nella sezione `[system]` di `config.toml` (0 = mai), o dal pannello.

## 7. Aggiornare

```bash
git pull
uv sync --all-extras
```

`config.toml` non è nel repository, quindi non viene toccato.
