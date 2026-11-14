"""A made-up race, simple but complete enough to exercise the whole engineer.

The model is deterministic: the same seed and the same steps give the same race.
It knows nothing about packets; ``encode.py`` turns it into what the game sends.

The script of the race (laps scale with the race length):
- lights out after five seconds;
- on lap 3 two cars touch, one retires and the safety car comes out; half the
  field, the player included, pits under it; it goes back in at the end of lap 5;
- one driver gets a five-second penalty on lap 6;
- the sky closes in and it starts to rain a little after half distance; everybody
  stops for intermediates over the next three laps;
- the player presses "talk to the engineer" on laps 2 and 9, and another button
  on lap 6;
- chequered flag, final classification, end of session.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

TRACK_ID = 7  # Silverstone
TRACK_LENGTH_M = 5890.0
PIT_SPEED_LIMIT_KPH = 80
MIN_LAPS = 8

# (visual id, actual id) as the game numbers them.
SOFT, MEDIUM, HARD, INTER = (16, 17), (17, 18), (18, 19), (7, 7)
_WEAR_PER_LAP = {SOFT: 9.0, MEDIUM: 6.0, HARD: 4.0, INTER: 5.0}

CLEAR, LIGHT_CLOUD, OVERCAST, LIGHT_RAIN = 0, 1, 2, 3

_BASE_LAP_S = 90.0
_SC_LAP_S = 150.0
_FUEL_PER_LAP_KG = 1.8
_PIT_ENTRY_BEFORE_LINE_M = 350.0
_PIT_BOX_AFTER_LINE_M = 90.0
_PIT_EXIT_AFTER_LINE_M = 420.0
_PIT_STOP_S = 2.6
_START_LIGHTS_S = 5.0

# name, team id, race number, pace offset in seconds per lap (lower is faster)
DRIVERS = [
    ("LECLERC", 1, 16, 0.25),  # the player
    ("NORRIS", 8, 4, 0.0),
    ("VERSTAPPEN", 2, 1, 0.05),
    ("PIASTRI", 8, 81, 0.1),
    ("RUSSELL", 0, 63, 0.3),
    ("HAMILTON", 1, 44, 0.35),
    ("ANTONELLI", 0, 12, 0.5),
    ("SAINZ", 3, 55, 0.6),
    ("ALBON", 3, 23, 0.65),
    ("ALONSO", 4, 14, 0.7),
    ("GASLY", 5, 10, 0.8),
    ("TSUNODA", 2, 22, 0.85),
    ("HADJAR", 6, 6, 0.9),
    ("LAWSON", 6, 30, 0.95),
    ("OCON", 7, 31, 1.0),
    ("BEARMAN", 7, 87, 1.05),
    ("HULKENBERG", 9, 27, 1.1),
    ("STROLL", 4, 18, 1.2),
    ("BORTOLETO", 9, 5, 1.25),
    ("COLAPINTO", 5, 43, 1.3),
]
PLAYER_INDEX = 0
_GRID_ORDER = [1, 2, 3, 4, 5, 0, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19]
_CRASHER, _CRASH_VICTIM, _PENALISED = 11, 13, 5


@dataclass(frozen=True, slots=True)
class SimEvent:
    """Something the game would announce with an event packet."""

    code: str  # the game's four letters
    values: tuple = ()  # the fields of the event detail, in the game's order


@dataclass(slots=True)
class LapTime:
    lap_ms: int
    sector1_ms: int
    sector2_ms: int

    @property
    def sector3_ms(self) -> int:
        return self.lap_ms - self.sector1_ms - self.sector2_ms


@dataclass(slots=True)
class SimStint:
    compound: tuple[int, int]
    start_lap: int
    end_lap: int | None = None  # the last lap completed on this set


@dataclass(slots=True)
class SimCar:
    index: int
    name: str
    team_id: int
    race_number: int
    pace_s: float
    grid: int  # 1 is pole
    total_m: float
    compound: tuple[int, int]
    fuel_kg: float
    lap: int = 1
    lap_started_s: float = _START_LIGHTS_S
    sector: int = 0
    sector1_ms: int = 0
    sector2_ms: int = 0
    last_lap_ms: int = 0
    tyre_age: int = 0
    wear_pct: float = 0.0
    speed_mps: float = 0.0
    position: int = 0
    gap_ahead_ms: int = 0
    gap_leader_ms: int = 0
    pit_state: str | None = None  # "in", "box", "out"
    pit_timer_s: float = 0.0
    pit_plan: dict[int, tuple[int, int]] = field(default_factory=dict)  # lap -> compound
    stops: int = 0
    penalties_s: int = 0
    wing_damage_pct: int = 0
    retired: bool = False
    finished: bool = False
    finish_time_s: float = 0.0
    laps: list[LapTime] = field(default_factory=list)
    stints: list[SimStint] = field(default_factory=list)

    @property
    def lap_distance_m(self) -> float:
        return self.total_m - (self.lap - 1) * TRACK_LENGTH_M

    @property
    def best_lap_ms(self) -> int:
        return min((lap.lap_ms for lap in self.laps), default=0)

    @property
    def racing(self) -> bool:
        return not self.retired and not self.finished


class SimRace:
    def __init__(self, laps: int = 12, seed: int = 1) -> None:
        if laps < MIN_LAPS:
            raise ValueError(f"the simulated race needs at least {MIN_LAPS} laps, got {laps}")
        self.total_laps = laps
        self.seed = seed
        self.time_s = 0.0
        self.session_uid = random.Random(seed).getrandbits(63) | 1
        self.safety_car = 0  # the game's status: 0 none, 1 full
        self.drs_enabled = False
        self.chequered = False
        self.finished = False
        self.buttons = 0  # the game's button bit flags
        self.fastest_lap_ms = 0
        self._lights = 0
        self._done: set[str] = set()
        self._sc_lap = 3
        self._sc_end_lap = 5
        self._rain_lap = laps // 2 + 1
        # The weather follows the clock, so the forecast can be right in advance.
        self.rain_starts_s = _START_LIGHTS_S + (self._rain_lap - 1) * 100.0
        self._end_deadline_s: float | None = None
        self._release_at: dict[int, float] = {}  # UDP Action -> when the thumb lifts
        self.cars = [
            SimCar(
                index=index,
                name=name,
                team_id=team,
                race_number=number,
                pace_s=_BASE_LAP_S + offset,
                grid=_GRID_ORDER.index(index) + 1,
                total_m=-8.0 * (_GRID_ORDER.index(index) + 1),
                compound=SOFT if _GRID_ORDER.index(index) < 10 and index else MEDIUM,
                fuel_kg=laps * _FUEL_PER_LAP_KG + 2.0,
            )
            for index, (name, team, number, offset) in enumerate(DRIVERS)
        ]
        for car in self.cars:
            car.stints.append(SimStint(car.compound, 1))
        self._rank()

    # ------------------------------------------------------------------ weather

    def weather_at(self, time_s: float) -> int:
        if time_s >= self.rain_starts_s:
            return LIGHT_RAIN
        if time_s >= self.rain_starts_s - 240:
            return OVERCAST
        return LIGHT_CLOUD

    def rain_pct_at(self, time_s: float) -> int:
        if time_s >= self.rain_starts_s:
            return 100
        build_up = 1 - min((self.rain_starts_s - time_s) / 900.0, 1.0)
        return round(15 + 75 * build_up)

    def track_temp_at(self, time_s: float) -> int:
        return 24 if time_s >= self.rain_starts_s else 32

    @property
    def weather(self) -> int:
        return self.weather_at(self.time_s)

    @property
    def raining(self) -> bool:
        return self.weather >= LIGHT_RAIN

    # --------------------------------------------------------------------- step

    @property
    def player(self) -> SimCar:
        return self.cars[PLAYER_INDEX]

    @property
    def leader(self) -> SimCar:
        return min(self.cars, key=lambda car: car.position)

    def step(self, dt: float) -> list[SimEvent]:
        """Advance the race by ``dt`` seconds. Returns what happened, in order."""
        events: list[SimEvent] = []
        if self.finished:
            return events
        if self._once("session start"):
            events.append(SimEvent("SSTA"))
        self.time_s += dt

        if self.time_s < _START_LIGHTS_S:
            lights = min(int(self.time_s), 5)
            if lights > self._lights:
                self._lights = lights
                events.append(SimEvent("STLG", (lights,)))
            return events
        if self._once("lights out"):
            if self._lights < 5:
                events.append(SimEvent("STLG", (5,)))
            events.append(SimEvent("LGOT"))

        order_before = [car.index for car in self._ranked()]
        self._script(events)
        self._move(dt, events)
        self._rank()
        if not self.safety_car:
            self._overtakes(order_before, events)
        self._buttons(events)
        self._finish(events)
        return events

    def _once(self, name: str) -> bool:
        if name in self._done:
            return False
        self._done.add(name)
        return True

    def _ranked(self) -> list[SimCar]:
        return sorted(self.cars, key=lambda car: car.position)

    # ------------------------------------------------------------------- script

    def _script(self, events: list[SimEvent]) -> None:
        leader = self.leader
        halfway = leader.lap_distance_m > TRACK_LENGTH_M / 2

        if leader.lap >= 2 and self._once("drs on"):
            self.drs_enabled = True
            events.append(SimEvent("DRSE"))

        if leader.lap == self._sc_lap and halfway and self._once("crash"):
            crasher, victim = self.cars[_CRASHER], self.cars[_CRASH_VICTIM]
            events.append(SimEvent("COLL", (crasher.index, victim.index)))
            crasher.retired = True
            crasher.speed_mps = 0.0
            victim.wing_damage_pct = 22
            events.append(SimEvent("RTMT", (crasher.index, 0)))
            self.safety_car = 1
            self.drs_enabled = False
            events.append(SimEvent("SCAR", (1, 0)))
            events.append(SimEvent("DRSD", (0,)))
            for car in self.cars:
                if car.racing and car.index % 2 == 0:
                    self._plan_stop(car, 0, HARD if car.compound == MEDIUM else MEDIUM)

        if self.safety_car and leader.lap == self._sc_end_lap and halfway and self._once("sc in"):
            events.append(SimEvent("SCAR", (1, 1)))
        if self.safety_car and leader.lap > self._sc_end_lap:
            self.safety_car = 0
            events.append(SimEvent("SCAR", (1, 2)))
            events.append(SimEvent("SCAR", (1, 3)))
        if not self.safety_car and leader.lap > self._sc_end_lap + 1 and self._once("drs back"):
            self.drs_enabled = True
            events.append(SimEvent("DRSE"))

        if leader.lap == 6 and self._once("penalty"):
            car = self.cars[_PENALISED]
            car.penalties_s += 5
            # penalty type 4 (time penalty), infringement 7, no other car, 5 seconds
            events.append(SimEvent("PENA", (4, 7, car.index, 255, 5, car.lap, 255)))

        if self.raining and self._once("rain stops"):
            for car in self.cars:
                if car.racing:
                    extra = 1 if car.index == PLAYER_INDEX else car.index % 3
                    self._plan_stop(car, extra, INTER)

    def _plan_stop(self, car: SimCar, laps_from_now: int, compound: tuple[int, int]) -> None:
        past_entry = car.lap_distance_m > TRACK_LENGTH_M - _PIT_ENTRY_BEFORE_LINE_M
        lap = car.lap + laps_from_now + (1 if past_entry or car.pit_state else 0)
        if lap < self.total_laps:  # nobody stops on the last lap
            car.pit_plan[lap] = compound

    # ----------------------------------------------------------------- movement

    def _lap_time_s(self, car: SimCar) -> float:
        noise = random.Random(self.seed * 1_000_003 + car.index * 1009 + car.lap).uniform(-0.4, 0.4)
        lap_time = car.pace_s + car.wear_pct * 0.03 + car.fuel_kg * 0.03 + noise
        if car.wing_damage_pct:
            lap_time += 0.8
        if self.raining:
            lap_time += 6.0 if car.compound == INTER else 15.0
        elif car.compound == INTER:
            lap_time += 5.0
        return lap_time

    def _move(self, dt: float, events: list[SimEvent]) -> None:
        ahead: SimCar | None = None
        for car in self._ranked():
            if not car.racing:
                car.speed_mps = 0.0
                continue
            self._pit(car, dt)
            if car.pit_state == "box":
                speed = 0.0
            elif car.pit_state:
                speed = PIT_SPEED_LIMIT_KPH / 3.6
            elif self.safety_car:
                gap = ahead.total_m - car.total_m if ahead else 0.0
                speed = TRACK_LENGTH_M / (_SC_LAP_S if gap < 25 else 120.0)
            else:
                speed = TRACK_LENGTH_M / self._lap_time_s(car)
            target = car.total_m + speed * dt
            if self.safety_car and ahead and not car.pit_state and not ahead.pit_state:
                target = min(target, ahead.total_m - 10.0)  # no overtaking
                target = max(target, car.total_m)
            self._advance(car, target, dt, events)
            car.speed_mps = speed
            if not car.pit_state:
                ahead = car

    def _advance(self, car: SimCar, target_m: float, dt: float, events: list[SimEvent]) -> None:
        moved = max(target_m - car.total_m, 0.0)
        fraction = moved / TRACK_LENGTH_M
        wear = 15.0 if car.compound == INTER and not self.raining else _WEAR_PER_LAP[car.compound]
        car.wear_pct = min(car.wear_pct + wear * fraction, 100.0)
        car.fuel_kg = max(car.fuel_kg - _FUEL_PER_LAP_KG * fraction, 0.0)
        before = car.lap_distance_m
        car.total_m = target_m
        after = car.lap_distance_m

        def crossed(mark_m: float) -> float | None:
            """The clock time at which the car passed ``mark_m``, if it did in this step."""
            if before < mark_m <= after and moved > 0:
                return self.time_s - dt * (after - mark_m) / moved
            return None

        def elapsed_ms(at_s: float) -> int:
            return round((at_s - car.lap_started_s) * 1000)

        if (at := crossed(TRACK_LENGTH_M / 3)) is not None:
            car.sector, car.sector1_ms = 1, elapsed_ms(at)
        if (at := crossed(TRACK_LENGTH_M * 2 / 3)) is not None:
            car.sector, car.sector2_ms = 2, elapsed_ms(at) - car.sector1_ms
        if (at := crossed(TRACK_LENGTH_M)) is not None:
            self._complete_lap(car, at, events)

    def _complete_lap(self, car: SimCar, at_s: float, events: list[SimEvent]) -> None:
        lap_ms = round((at_s - car.lap_started_s) * 1000)
        car.laps.append(LapTime(lap_ms, car.sector1_ms, car.sector2_ms))
        car.last_lap_ms = lap_ms
        if car.lap > 1 and (not self.fastest_lap_ms or lap_ms < self.fastest_lap_ms):
            self.fastest_lap_ms = lap_ms
            events.append(SimEvent("FTLP", (car.index, lap_ms / 1000)))
        if self.chequered or car.lap >= self.total_laps:
            if not self.chequered:
                self.chequered = True
                self._end_deadline_s = at_s + 120.0
                events.append(SimEvent("RCWN", (car.index,)))
            car.finished = True
            car.finish_time_s = at_s
            if car.index == PLAYER_INDEX:
                events.append(SimEvent("CHQF"))
            return
        car.lap += 1
        car.lap_started_s = at_s
        car.sector, car.sector1_ms, car.sector2_ms = 0, 0, 0
        car.tyre_age += 1

    def _pit(self, car: SimCar, dt: float) -> None:
        distance = car.lap_distance_m
        if car.pit_state is None:
            if car.lap in car.pit_plan and distance > TRACK_LENGTH_M - _PIT_ENTRY_BEFORE_LINE_M:
                car.pit_state = "in"
        elif car.pit_state == "in":
            # The box is after the line: the stop happens at the start of the next lap.
            planned = car.pit_plan.get(car.lap - 1)
            if planned is not None and distance >= _PIT_BOX_AFTER_LINE_M:
                car.pit_state, car.pit_timer_s = "box", _PIT_STOP_S
                car.stints[-1].end_lap = car.lap - 1
                car.compound, car.tyre_age, car.wear_pct = planned, 0, 0.0
                car.stints.append(SimStint(planned, car.lap))
                del car.pit_plan[car.lap - 1]
        elif car.pit_state == "box":
            car.pit_timer_s -= dt
            if car.pit_timer_s <= 0:
                car.pit_state = "out"
                car.stops += 1
        elif distance >= _PIT_EXIT_AFTER_LINE_M:
            car.pit_state = None

    # ----------------------------------------------------------------- the rest

    def _rank(self) -> None:
        finished = sorted((c for c in self.cars if c.finished), key=lambda c: c.finish_time_s)
        racing = sorted((c for c in self.cars if c.racing), key=lambda c: (-c.total_m, c.grid))
        retired = sorted((c for c in self.cars if c.retired), key=lambda c: -c.total_m)
        ordered = finished + racing + retired
        leader = ordered[0]
        for position, car in enumerate(ordered, start=1):
            car.position = position
            ahead = ordered[position - 2] if position > 1 else None
            pace = max(car.speed_mps, 30.0)
            if ahead is None or not car.racing:
                car.gap_ahead_ms = car.gap_leader_ms = 0
            else:
                car.gap_ahead_ms = round(max(ahead.total_m - car.total_m, 0.0) / pace * 1000)
                car.gap_leader_ms = round(max(leader.total_m - car.total_m, 0.0) / pace * 1000)

    def _overtakes(self, order_before: list[int], events: list[SimEvent]) -> None:
        before = {index: place for place, index in enumerate(order_before)}
        for car in self._ranked():
            for other in self.cars:
                if (
                    car.racing
                    and other.racing
                    and not car.pit_state
                    and not other.pit_state
                    and car.position < other.position
                    and before[car.index] > before[other.index]
                ):
                    events.append(SimEvent("OVTK", (car.index, other.index)))

    def _buttons(self, events: list[SimEvent]) -> None:
        """The player's thumb: (lap, fraction of the lap, UDP Action, seconds held)."""
        late = min(9, self.total_laps - 1)
        presses = [(2, 0.3, 1, 3.0), (6, 0.5, 2, 0.4), (late, 0.5, 1, 4.0)]
        player = self.player
        status = 0
        for lap, fraction, action, held_s in presses:
            start_m = ((lap - 1) + fraction) * TRACK_LENGTH_M
            name = f"press {lap} {action}"
            if player.total_m >= start_m and name not in self._done:
                self._done.add(name)
                self._release_at[action] = self.time_s + held_s
        for action, until in self._release_at.items():
            if self.time_s < until:
                status |= 0x00100000 << (action - 1)
        if status != self.buttons:
            self.buttons = status
            events.append(SimEvent("BUTN", (status,)))

    def _finish(self, events: list[SimEvent]) -> None:
        if not self.chequered:
            return
        everyone_home = all(not car.racing for car in self.cars)
        if everyone_home or (self._end_deadline_s and self.time_s >= self._end_deadline_s):
            for car in self.cars:
                if car.racing:  # still out there when the session closes
                    car.finished, car.finish_time_s = True, self.time_s + car.position
            self._rank()
            if self.buttons:
                self.buttons = 0
                events.append(SimEvent("BUTN", (0,)))
            events.append(SimEvent("SEND"))
            self.finished = True

    def speed_profile(self, car: SimCar) -> float:
        """Between about 0.65 and 1.35: how fast the car is compared to its average."""
        if car.pit_state or self.safety_car or car.speed_mps == 0:
            return 1.0
        return 1.0 + 0.35 * math.sin(2 * math.pi * 6 * car.lap_distance_m / TRACK_LENGTH_M)
