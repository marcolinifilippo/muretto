"""``muretto setup``: the guided first-run configuration (messages in Italian)."""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from muretto.core.config import ConfigError, load_config, resolve_path
from muretto.setup import configfile
from muretto.setup.devices import AudioTools, Device
from muretto.setup.keys import (
    KeyCheckError,
    ModelChoice,
    choose_gemini,
    choose_groq,
    list_models,
)
from muretto.setup.probe import ProbeResult, probe_telemetry

EXIT_OK = 0
EXIT_FAILED = 1


def register(subparsers: argparse._SubParsersAction) -> None:
    setup = subparsers.add_parser("setup", help="Guided first-run configuration")
    setup.add_argument(
        "--skip-telemetry", action="store_true", help="do not wait for the game's telemetry"
    )
    setup.set_defaults(func=cmd_setup)


def cmd_setup(args: argparse.Namespace) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # old Windows consoles must not crash on an accent
            stream.reconfigure(errors="replace")
    from muretto.setup.devices import RealAudio

    try:
        wizard = Wizard(
            target=resolve_path(args.config),
            audio=RealAudio(),
            ask=input,
            ask_secret=getpass.getpass,
            say=print,
            check_telemetry=not args.skip_telemetry,
        )
        return wizard.run()
    except (KeyboardInterrupt, EOFError):
        print(
            "\nInterrotto. Quello che avevi gia' confermato e' salvato: rilancia 'muretto setup'."
        )
        return EXIT_FAILED


@dataclass
class Wizard:
    """The steps are separate methods so tests can drive them with fake input and devices."""

    target: Path
    audio: AudioTools
    ask: Callable[[str], str]
    ask_secret: Callable[[str], str]
    say: Callable[[str], None]
    check_telemetry: bool = True
    opener: object = None  # for tests: replaces urllib's urlopen
    probe: Callable[..., ProbeResult] = probe_telemetry
    telemetry_wait_s: float = 90.0
    edits: dict[tuple[str, str], configfile.Value] = field(default_factory=dict)

    # ------------------------------------------------------------------ flow

    def run(self) -> int:
        try:
            config = load_config(self.target)
        except ConfigError as exc:
            self.say(f"Il file di configurazione ha un errore: {exc}")
            return EXIT_FAILED
        self.say("\n=== Configurazione di Muretto ===")
        self.say("Rispondi alle domande. Premi Invio per tenere il valore tra parentesi.\n")
        self.step_name(config.driver.name)
        self.step_groq()
        self.step_gemini()
        self.step_output(config.driver.name, config.driver.language)
        self.step_input(config.driver.name)
        self.save()
        if self.check_telemetry:
            self.step_telemetry(config.telemetry.host, config.telemetry.port)
        self.say("\nFatto. Per avviare l'ingegnere usa 'Avvia Muretto' (o 'muretto run').")
        return EXIT_OK

    def save(self) -> None:
        text = configfile.apply(configfile.base_text(self.target), self.edits)
        configfile.write(self.target, text)
        self.say(f"(Impostazioni salvate in {self.target})")

    # ----------------------------------------------------------------- steps

    def step_name(self, current: str) -> None:
        self.say("1/5  Come ti chiama l'ingegnere?")
        default = "" if current == "Driver" else current
        name = self.ask(f"Nome del pilota [{default}]: ").strip() or default
        if name:
            self.edits["driver", "name"] = name

    def step_groq(self) -> None:
        self.say("\n2/5  Chiave di Groq (serve per le domande a voce)")
        self.say("     La guida spiega come averla gratis. Non vedrai nulla mentre la incolli:")
        self.say("     e' normale. Incolla e premi Invio. Invio da solo per saltare.")
        found = self._key("groq", choose_groq)
        if found is not None:
            key, choice = found
            self.edits["llm.groq", "api_key"] = key
            if choice.model:
                self.edits["llm.groq", "model"] = choice.model
                self.edits["llm.groq", "reasoning_effort"] = choice.reasoning_effort
                self.edits["llm.groq", "fallback_model"] = choice.fallback_model
                self.edits["llm.groq", "fallback_reasoning_effort"] = (
                    choice.fallback_reasoning_effort
                )
            else:
                self.say("     Attenzione: nessuno dei modelli previsti e' disponibile. Le")
                self.say("     domande a voce non funzioneranno finche' non si sceglie un modello.")

    def step_gemini(self) -> None:
        self.say("\n     Chiave di Gemini (facoltativa, e' la riserva). Invio per saltare.")
        found = self._key("gemini", choose_gemini)
        if found is not None:
            key, choice = found
            if choice.model:
                self.edits["llm.gemini", "api_key"] = key
                self.edits["llm.gemini", "model"] = choice.model
            else:
                self.say("     Nessun modello Flash-Lite disponibile: Gemini non verra' usato.")

    def _key(
        self, provider: str, choose: Callable[[list[str]], ModelChoice]
    ) -> tuple[str, ModelChoice] | None:
        for attempt in range(3):
            key = self.ask_secret("     Chiave: ").strip()
            if not key:
                self.say("     Saltata.")
                return None
            try:
                ids = list_models(provider, key, self.opener)
            except KeyCheckError as exc:
                self.say(f"     Non funziona: {exc}.")
                if not exc.rejected:
                    self.say("     Controlla la connessione. Vuoi tenerla lo stesso? (s/n)")
                    if self.ask("     > ").strip().lower().startswith("s"):
                        return key, ModelChoice()
                if attempt < 2:
                    self.say("     Riprova (o Invio per saltare).")
                continue
            choice = choose(ids)
            self.say("     Chiave valida." + (f" Modello: {choice.model}." if choice.model else ""))
            return key, choice
        return None

    def step_output(self, name: str, lang: str) -> None:
        self.say("\n3/5  Cuffie (dove senti l'ingegnere)")
        device = self._pick(self.audio.outputs(), "uscita audio")
        while True:
            self.say("     Ora l'ingegnere dira' una frase di prova...")
            try:
                self.audio.speak(device, self._check_phrase(name, lang), lang)
            except Exception as exc:  # audio errors vary by system
                self.say(f"     Non riesco a riprodurre: {exc}")
            if self._yes("     L'hai sentito bene nelle cuffie? (s/n) "):
                break
            device = self._pick(self.audio.outputs(), "uscita audio")
        self.edits["audio", "output_device"] = device

    def step_input(self, name: str) -> None:
        self.say("\n4/5  Microfono")
        output = str(self.edits.get(("audio", "output_device"), ""))
        device = self._pick(self.audio.inputs(), "microfono")
        while True:
            self.say("     Parla per 3 secondi: poi riascolti quello che hai detto.")
            try:
                peak = self.audio.echo(device, output, 3.0)
            except Exception as exc:
                self.say(f"     Non riesco a registrare: {exc}")
                peak = None
            else:
                if peak is None:
                    self.say("     Non ho sentito nulla.")
                elif peak < -30:
                    self.say("     Voce molto bassa: avvicinati o scegli un altro microfono.")
            if self._yes("     Ti sei sentito bene? (s/n) "):
                break
            device = self._pick(self.audio.inputs(), "microfono")
        self.edits["conversation", "input_device"] = device

    def step_telemetry(self, host: str, port: int) -> None:
        self.say("\n5/5  Prova della telemetria")
        self.say("     Nel gioco: Impostazioni > Telemetria: UDP attivo, IP 127.0.0.1,")
        self.say(
            f"     porta {port}, formato 2025. Poi avvia una sessione (basta una prova libera)."
        )
        self.say(f"     Aspetto fino a {self.telemetry_wait_s:.0f} secondi. Ctrl+C per saltare.")
        try:
            result = self.probe(host, port, self.telemetry_wait_s)
        except KeyboardInterrupt:
            self.say("\n     Prova saltata.")
            return
        if result.port_busy:
            self.say(f"     La porta {port} e' gia' occupata: muretto e' gia' aperto?")
        elif result.ok:
            self.say(f"     Telemetria ricevuta da {result.sender}. Tutto a posto.")
        elif result.packets:
            self.say("     Arrivano dati ma non sono di F1 25: controlla 'Formato' = 2025.")
        else:
            self.say("     Nessun dato ricevuto. Controlla IP, porta e che UDP sia attivo.")

    # --------------------------------------------------------------- helpers

    def _check_phrase(self, name: str, lang: str) -> str:
        from muretto.core.catalog import Catalog

        driver = str(self.edits.get(("driver", "name"), name))
        return Catalog.load().render("system.radio_check", {"driver": driver}, lang)

    def _yes(self, prompt: str) -> bool:
        return self.ask(prompt).strip().lower().startswith(("s", "y"))

    def _pick(self, devices: list[Device], what: str) -> str:
        """Choose from a numbered list. Returns "" for the system default."""
        if not devices:
            self.say(f"     Nessun dispositivo di tipo {what}: uso quello di sistema.")
            return ""
        for number, device in enumerate(devices, 1):
            mark = "  (predefinito)" if device.is_default else ""
            self.say(f"     {number}) {device.name}{mark}")
        default = next((i for i, d in enumerate(devices, 1) if d.is_default), 1)
        while True:
            answer = self.ask(f"     Numero [{default}]: ").strip() or str(default)
            if answer.isdigit() and 1 <= int(answer) <= len(devices):
                return devices[int(answer) - 1].name
            self.say("     Scrivi uno dei numeri della lista.")
