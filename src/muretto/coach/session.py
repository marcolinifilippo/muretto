"""The coach during a session: every lap of the player is compared as it ends.

It remembers, for the session in progress, the player's laps (for the ideal and
the best lap) and the clean laps of the other cars (to find the corners: the AI
gives about twenty per lap). At the start of a session it also takes from the
library the saved laps of the track and the reference chosen for it.

Not thread-safe: the module calls it from one worker, one lap at a time.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import replace

from muretto.coach.analysis import review, track_map
from muretto.coach.compare import LapComparison, Reference
from muretto.coach.corners import CornerMap
from muretto.coach.energy import energy_map
from muretto.coach.fit import Unfit, mend, unfit
from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.reference import ORDER, PROGRESSIVE, clean
from muretto.coach.regrid import GridError
from muretto.coach.setup import report as setup_report
from muretto.coach.stint import STINT, stint_reference
from muretto.coach.summary import summarize
from muretto.coach.trackmap import stable_map
from muretto.core.types import CoachSummary, LapTrace

logger = logging.getLogger(__name__)

MAX_OTHER_LAPS = 120  # clean laps of other cars kept to find the corners
MAX_SAVED_LAPS = 40  # laps of the track taken from the library at the start


class SessionCoach:
    def __init__(self, library: LapLibrary | None = None, *, progressive: bool = False) -> None:
        self.library = library
        self.order = (PROGRESSIVE, *ORDER) if progressive else ORDER
        self.session_uid: int | None = None
        self.own: list[LapTrace] = []
        self.others: deque[LapTrace] = deque(maxlen=MAX_OTHER_LAPS)
        self.saved: list[LapTrace] = []
        self.chosen: LapTrace | None = None
        self.last: CoachSummary | None = None
        self.last_comparison: LapComparison | None = None
        self.balances: list[float] = []  # battery balance of the clean laps, oldest first
        self.why: str | None = None  # why the last lap of the player was not compared
        self.dropped: dict[int, Unfit] = {}  # laps of the player not fit to compare with
        # One-shot qualifying: everyone drives one lap together, so a lap has nothing
        # to be compared with when it ends. The summary is made again as the other
        # cars finish theirs (``add``), and nothing is said on the radio.
        self.one_shot = False

    def add(self, trace: LapTrace) -> CoachSummary | None:
        """Take in a lap. For a lap of the player, the summary, if it can be compared.
        Holes of up to 50 m are filled first; ``why`` says why a lap was not compared."""
        trace = mend(trace)
        context = trace.context
        if context.session_uid != self.session_uid:
            self._start(trace)
        if not context.is_player:
            if clean(trace):
                self.others.append(trace)
                if self.one_shot and self.own:
                    return self._review_last()
            return None
        self.one_shot = bool(context.one_shot_qualifying)
        self.own = [lap for lap in self.own if lap.context.lap != context.lap]  # flashback
        self.own.append(trace)
        corners = self._corners(trace)
        others = [*self.others, *self.saved]
        # The battery trend counts every clean lap in a row, compared or not.
        before = tuple(self.balances)
        energy = energy_map(trace, corners)
        if clean(trace) and energy is not None and energy.balance_pct is not None:
            self.balances.append(energy.balance_pct)
        else:
            self.balances = []
        return self._review(trace, corners, others, before)

    def _corners(self, trace: LapTrace) -> CornerMap:
        """The one corner map of the track (made at the first clean lap, then kept)."""
        pool = [*self.own, *self.others, *self.saved]
        if self.library is None:
            return track_map(trace, pool)
        try:
            return stable_map(self.library, trace, pool)
        except (OSError, LapFileError) as exc:
            logger.warning("Corner map not read: %s", exc)
            return track_map(trace, pool)

    def _review_last(self) -> CoachSummary | None:
        """The player's last lap again, now that another car has finished a lap."""
        trace = self.own[-1]
        corners = self._corners(trace)
        return self._review(trace, corners, [*self.others, *self.saved], ())

    def _review(
        self,
        trace: LapTrace,
        corners: CornerMap,
        others: list[LapTrace],
        before: tuple[float, ...],
    ) -> CoachSummary | None:
        try:
            result = review(
                trace, self.own, others, corners=corners, chosen=self.chosen, order=self.order
            )
            self._note(trace, compared=result is not None)
            if result is None:
                return None
            result = self._with_stint(result, corners, others)
        except GridError as exc:
            # The reference cannot be put on the grid of this lap: this lap is skipped,
            # the coach goes on with the next one.
            self._note(trace, compared=False, problem=f"the reference does not fit: {exc}")
            return None
        result = replace(result, setup=setup_report(self.own, corners))
        self.last_comparison = result
        self.last = summarize(result, balances=before)
        return self.last

    def _with_stint(
        self, result: LapComparison, corners: CornerMap, others: list[LapTrace]
    ) -> LapComparison:
        """In a race, the lap also against the driver's best earlier lap on these tyres."""
        earlier = stint_reference(result.lap, self.own)
        if earlier is None:
            return result
        stint = review(
            result.lap,
            self.own,
            others,
            corners=corners,
            reference=Reference.of(earlier, corners, STINT),
        )
        return replace(result, stint=stint)

    def _note(self, trace: LapTrace, *, compared: bool, problem: str | None = None) -> None:
        """Keep the reason a lap is not fit, and say why the last one was not compared."""
        lap = trace.context.lap
        reason = unfit(trace)
        if reason is None:
            self.dropped.pop(lap, None)
        else:
            self.dropped[lap] = reason
        if compared:
            self.why = None
            return
        if reason is not None:
            self.why = f"lap {lap} cannot be used: {reason.text()}"
        elif problem is not None:
            self.why = f"lap {lap} not compared: {problem}"
        else:
            self.why = (
                f"lap {lap} is clean but no other car of the session was faster in any corner "
                "(in qualifying and race only other cars count; in a time trial, the chosen "
                "reference or the driver's own laps)"
            )
        earlier = [f"lap {n} ({r.text()})" for n, r in sorted(self.dropped.items()) if n != lap]
        if earlier:
            self.why += "; dropped before: " + ", ".join(earlier)

    def _start(self, trace: LapTrace) -> None:
        self.session_uid = trace.context.session_uid
        self.own, self.saved, self.chosen, self.last = [], [], None, None
        self.last_comparison = None
        self.balances = []
        self.why = None
        self.dropped = {}
        self.others.clear()
        if self.library is None:
            return
        track = track_folder(trace.context)
        try:
            laps = self.library.laps(track)
            reference = self.library.reference(track)
            self.chosen = self.library.load(reference) if reference else None
        except (OSError, LapFileError) as exc:
            logger.warning("Lap library not read for %s: %s", track, exc)
            return
        self.saved = [lap for _, lap in laps if clean(lap)][-MAX_SAVED_LAPS:]
        if self.chosen is not None:
            logger.info("Coach reference for %s: lap %d of %s", track, self.chosen.context.lap,
                        self.chosen.context.driver_name or "?")  # fmt: skip
