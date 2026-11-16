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
