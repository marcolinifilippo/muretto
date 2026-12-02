# Coach test data

## silverstone_laps.murec.gz

Cut with `make_sample.py` from the real session recorded on 14 November 2026
(Xbox, game version 1.26, format 2025), the same one the telemetry sample comes
from: see `tests/telemetry/data/README.md` for the session itself. Driver names are
the game's AI drivers: there is nothing personal in them.

Unlike the telemetry sample, nothing is thinned: inside each window every packet of
the types muretto reads is kept, at the game's own rate (about 19 per second for
Motion, MotionEx, LapData, CarTelemetry and CarStatus, 2 per second for CarSetups).
12679 packets, 3.5 MB.

Two windows, in seconds from the start of the full recording:

| Window | Session | What is in it |
|---|---|---|
| 60 to 160.5 | Qualifying (one shot, light cloud) | Three complete flying laps: Leclerc, the player, car 19, 1:29.905; Tsunoda, car 3, 1:32.087; Hulkenberg, car 18, 1:31.387. The player's out-lap is counted by the game as lap 1 with a negative lap distance, and the flying lap keeps the same lap number once the distance turns positive at the line. |
| 380 to 392 | Race (clear) | The end of lap 2 and the start of lap 3 for the player. No packet arrived for 3.9 seconds around the line (Wi-Fi), then the queued packets arrived in a burst within a few milliseconds: about 220 m of the lap are missing, and only the game's session clock and frame number say when each packet was sent. |

Both windows start in the middle of a session, with no session start event: the
first packet of each is a LapData, and the Session packet (twice a second) comes
just after. A consumer that needs the session must wait for it.

No time trial, no flashback and no pit stop are in this file: those cases are built
in the tests from encoded packets.

## spa/

Four laps of the player, saved as lap files (see `docs/formats/mulap.md`), from a
time trial at Spa recorded on 16 November 2026 (Xbox, format 2025, Ferrari, dry).
The driver name is replaced with "Player"; nothing else is changed. About 40 kB each.

| File | Lap time (game) | What is in it |
|---|---|---|
| `spa_lap1.mulap` | 1:47.025 | A good lap. |
| `spa_lap2.mulap` | 1:46.594 | A good lap. |
| `spa_lap4.mulap` | 1:45.829 | The best lap. |
| `spa_lap5.mulap` | 1:48.538 | Two mistakes made on purpose: braking early for La Source (turn 1) and lifting through Eau Rouge (turn 2), then a messy rest of the lap. |

Lap 3 is left out: the game cancelled it. Written from the recording with
`write_lap` after building the traces with `traces_from_recording`.

## monaco_time_trial.murec.gz

Time trial at Monaco, 1 December 2026, cut from `recordings/20261201-193705.murec.gz`
with `make_timetrial_sample.py` (135 s, 1.3 MB). It holds the end of lap 3, which the
driver restarted twice (at 2855 m and at 270 m), and the start of lap 4.

A restart in a time trial keeps the lap number. The lap timer goes to zero, the car
is put on a run-up of 543 m before the line (lap distance 2780 to 3323, timer still
zero) and the lap begins again at the line. The lap is 74.158 s, 665 points. Before
the fix in `telemetry/laps.py` the run-up was kept and the lap itself dropped.

## melbourne/

Three laps of Melbourne (2 December 2026), as `.mulap` files: two recorded (1056 points,
the game's track length of 5276 m) and one imported from F1Laps (1053 points, 5260 m).
They are not on the same grid; `test_regrid.py` uses them.
