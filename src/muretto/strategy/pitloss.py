"""Time lost by a pit stop, per track.

The real-world values (green flag, safety car, virtual safety car) come from
engenheiro's ``mapas/curvas.json`` (MIT), which derives them from TracingInsights
2025 public data (Apache-2.0). Only these three numbers per track are kept, keyed
by the game's track id. See THIRD_PARTY_NOTICES.md.

In the game a stop is a little quicker than in real life: engenheiro uses 85% of
the real value, and so do we for a stop under green, which our recordings confirm
within a few seconds (6 tracks, about 170 stops).

Under a safety car the real-world saving does not happen in the game: in our
recordings a stop behind the safety car (Miami, 21 stops) still cost 0.88 of a green
one, and the one virtual safety car stop 0.73, against 0.63 and 0.72 in real life.
So the neutralised values are an ESTIMATE, on the careful side: a fixed share of the
green loss of the track.
"""

from __future__ import annotations

from muretto.core.types import SafetyCarStatus

# track id: (green, safety car, virtual safety car), seconds, real F1
REAL_PIT_LOSS_S: dict[int, tuple[float, float, float]] = {
    0: (20.81, 13.19, 15.05),  # Melbourne
    2: (23.09, 14.63, 16.70),  # Shanghai
    3: (23.96, 15.18, 17.33),  # Sakhir
    4: (23.17, 14.68, 16.76),  # Catalunya
    5: (18.94, 12.00, 13.70),  # Monaco
    6: (20.12, 12.75, 14.56),  # Montreal
    7: (20.93, 13.26, 15.14),  # Silverstone
    9: (21.16, 13.41, 15.31),  # Hungaroring
    10: (19.07, 12.08, 13.80),  # Spa
    11: (25.43, 16.11, 18.40),  # Monza
    12: (27.60, 17.49, 19.97),  # Singapore
    13: (22.80, 14.45, 16.49),  # Suzuka
    14: (22.72, 14.40, 16.44),  # Abu Dhabi
    15: (20.98, 13.29, 15.18),  # Texas
    16: (21.99, 13.93, 15.91),  # Brazil
    17: (21.26, 13.47, 15.38),  # Austria
    19: (22.89, 14.50, 16.56),  # Mexico
    20: (21.80, 13.81, 15.77),  # Baku
    26: (22.74, 14.41, 16.45),  # Zandvoort
    27: (28.01, 17.75, 20.26),  # Imola
    29: (21.16, 13.41, 15.31),  # Jeddah
    30: (20.27, 12.84, 14.66),  # Miami
    31: (23.14, 14.66, 16.74),  # Las Vegas
    32: (27.49, 17.42, 19.89),  # Losail
}
DEFAULT_REAL_PIT_LOSS_S = (21.5, 13.5, 14.5)  # a track not in the table
GAME_FACTOR = 0.85
# Share of the green loss a stop still costs, from our recordings (see above).
SAFETY_CAR_SHARE = 0.85
VIRTUAL_SAFETY_CAR_SHARE = 0.75


def pit_loss_s(track_id: int | None, safety_car: SafetyCarStatus | None = None) -> float:
    """Seconds a stop costs in the game, on this track, under this flag."""
    known = REAL_PIT_LOSS_S.get(track_id) if track_id is not None else None
    green = (known or DEFAULT_REAL_PIT_LOSS_S)[0] * GAME_FACTOR
    if safety_car is SafetyCarStatus.FULL:
        green *= SAFETY_CAR_SHARE
    elif safety_car is SafetyCarStatus.VIRTUAL:
        green *= VIRTUAL_SAFETY_CAR_SHARE
    return round(green, 2)
