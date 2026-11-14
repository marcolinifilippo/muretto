"""When the radio may talk.

Two rules:

- Never while the driver holds the talk button. The game only sends button
  changes, so a lost release packet would block the radio forever: a press older
  than ``ptt_max_s`` is treated as released.
- Messages below CRITICAL wait for a quiet stretch: throttle open, steering
  straight, no braking, held for ``quiet_hold_s``. In the pit lane, standing
  still, or when the driving inputs are unknown or stale (game paused, replay
  without them) the moment counts as quiet, so the radio never goes mute for
  lack of data.

Pure logic with an injected clock; times are Unix seconds.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from muretto.core.types import CarState, PitStatus, Priority, RaceState

from .config import RadioConfig

STANDING_STILL_KPH = 5.0


class TalkGate:
    def __init__(self, config: RadioConfig, clock: Callable[[], float] = time.time) -> None:
        self._config = config
        self._clock = clock
        self._ptt_since: float | None = None
        self._last_state_at: float | None = None
        self._quiet_since: float | None = None  # start of the current calm stretch

    # --- inputs -----------------------------------------------------------

    def on_state(self, state: RaceState) -> None:
        now = self._clock()
        self._last_state_at = now
        if not self._is_calm(state.player):
            self._quiet_since = None
        elif self._quiet_since is None:
            self._quiet_since = now

    def on_ptt_pressed(self) -> None:
        self._ptt_since = self._clock()

    def on_ptt_released(self) -> None:
        self._ptt_since = None

    # --- decisions --------------------------------------------------------

    @property
    def driver_talking(self) -> bool:
        if self._ptt_since is None:
            return False
        if self._clock() - self._ptt_since >= self._config.ptt_max_s:
            self._ptt_since = None  # the release packet was probably lost
            return False
        return True

    def is_quiet(self) -> bool:
        now = self._clock()
        if self._last_state_at is None or now - self._last_state_at >= self._config.state_stale_s:
            return True
        if self._quiet_since is None:
            return False
        return now - self._quiet_since >= self._config.quiet_hold_s

    def can_speak(self, priority: Priority) -> bool:
        if self.driver_talking:
            return False
        return priority is Priority.CRITICAL or self.is_quiet()

    # --- helpers ----------------------------------------------------------

    def _is_calm(self, player: CarState) -> bool:
        if player.pit_status in (PitStatus.PITTING, PitStatus.IN_PIT_AREA):
            return True
        if player.speed_kph is not None and player.speed_kph < STANDING_STILL_KPH:
            return True
        if player.throttle is None or player.steer is None:
            return True  # unknown inputs: do not keep the radio silent
        config = self._config
        braking = player.brake is not None and player.brake > config.quiet_brake_max
        return (
            player.throttle >= config.quiet_throttle_min
            and abs(player.steer) <= config.quiet_steer_max
            and not braking
        )
