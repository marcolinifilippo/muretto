"""Switch muretto off after a long time without telemetry (``[system] idle_shutdown_min``).

The count starts at the last UDP packet received, or at the start if none ever came; every
packet resets it, including the few the game sends from its menus. The clock keeps going
while the computer sleeps (see ``muretto.clock``), so on wake-up, if the limit has passed,
muretto stops at the next check. A few minutes before, one line in the log and a system
notification say it is coming: no voice on the radio.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from collections.abc import Callable

from muretto.clock import awake_clock

logger = logging.getLogger(__name__)

# Exit code of ``muretto run`` stopped by the idle shutdown: the panel recognises it.
EXIT_IDLE = 75
# The warning comes this long before the shutdown (less for very short limits, so that
# a limit of 2 minutes can be tried: half of it).
WARN_BEFORE_MIN = 5.0
CHECK_EVERY_S = 15.0

Notifier = Callable[[str, str], None]


def _span(seconds: float) -> str:
    """ "30 secondi", "1 minuto", "55 minuti": for the log and the notification."""
    if seconds < 90:
        return f"{max(1, round(seconds))} secondi"
    minutes = round(seconds / 60)
    return f"{minutes} minuto" if minutes == 1 else f"{minutes} minuti"


class IdleWatchdog:
    """Calls ``on_expire`` once, when no packet has come for ``minutes`` minutes."""

    def __init__(
        self,
        minutes: int,
        last_packet: Callable[[], float | None],
        on_expire: Callable[[], None],
        *,
        clock: Callable[[], float] = awake_clock,
        notifier: Notifier | None = None,
        check_every_s: float = CHECK_EVERY_S,
    ) -> None:
        self.minutes = minutes
        self.limit_s = minutes * 60.0
        self._last_packet = last_packet
        self.on_expire = on_expire
        self._clock = clock
        self._notifier = notifier if notifier is not None else notify
        self._check_every_s = check_every_s
        self._warn_s = min(WARN_BEFORE_MIN, minutes / 2) * 60.0
        self._started_at: float | None = None
        self._warned_ref: float | None = None  # the count the warning was given for
        self.expired = False

    @property
    def enabled(self) -> bool:
        return self.minutes > 0

    def _reference(self, now: float) -> float:
        """When the count started: the last packet, or the start when none came."""
        if self._started_at is None:
            self._started_at = now
        last = self._last_packet()
        return self._started_at if last is None else max(last, self._started_at)

    def idle_s(self) -> float:
        """Seconds since the last packet, or since the start when none came."""
        now = self._clock()
        return max(0.0, now - self._reference(now))

    def check(self) -> None:
        """One look at the clock: warn, or expire. Called every few seconds by ``run``."""
        if not self.enabled or self.expired:
            return
        now = self._clock()
        reference = self._reference(now)
        idle = max(0.0, now - reference)
        if idle >= self.limit_s:
            self.expired = True
            logger.warning("Nessuna telemetria da %s: muretto si spegne", _span(self.limit_s))
            self.on_expire()
        elif idle >= self.limit_s - self._warn_s and self._warned_ref != reference:
            self._warned_ref = reference  # once for each stretch of silence
            text = (
                f"Nessuna telemetria da {_span(idle)}: "
                f"tra {_span(self.limit_s - idle)} muretto si spegne da solo"
            )
            logger.warning(text)
            self._notify("Muretto", text)

    def _notify(self, title: str, text: str) -> None:
        try:
            self._notifier(title, text)
        except Exception as exc:  # a missing notification must never stop anything
            logger.debug("Notification not shown: %s", exc)

    async def run(self) -> None:
        self.idle_s()  # the start of the count
        while not self.expired:
            await asyncio.sleep(self._check_every_s)
            self.check()


# ------------------------------------------------------------------------ notification

_WINDOWS_TOAST = r"""
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
    [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$text = $xml.GetElementsByTagName('text')
[void]$text.Item(0).AppendChild($xml.CreateTextNode($env:MURETTO_NOTE_TITLE))
[void]$text.Item(1).AppendChild($xml.CreateTextNode($env:MURETTO_NOTE_TEXT))
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show(
    [Windows.UI.Notifications.ToastNotification]::new($xml))
"""  # noqa: E501

_MAC_SCRIPT = [
    "on run argv",
    "display notification (item 1 of argv) with title (item 2 of argv)",
    "end run",
]


def notify(title: str, text: str, platform: str = sys.platform) -> None:
    """Show a system notification. Best effort: it returns quietly if it cannot."""
    if platform == "darwin":
        command = ["osascript"]
        for line in _MAC_SCRIPT:
            command += ["-e", line]
        command += [text, title]  # as arguments: no quoting to get wrong
        _spawn(command)
    elif platform == "win32":
        _set_console_title(text)
        _spawn(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_TOAST],
            env={"MURETTO_NOTE_TITLE": title, "MURETTO_NOTE_TEXT": text},
        )


def _spawn(command: list[str], env: dict[str, str] | None = None) -> None:
    kwargs: dict = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={**os.environ, **(env or {})},
            **kwargs,
        )
    except OSError as exc:
        logger.debug("Cannot show the notification (%s)", exc)


def _set_console_title(text: str) -> None:
    """The window title of the console, if muretto has one: the least that is always seen."""
    try:
        import ctypes

        ctypes.windll.kernel32.SetConsoleTitleW(f"Muretto: {text}")
    except (AttributeError, OSError):
        pass
