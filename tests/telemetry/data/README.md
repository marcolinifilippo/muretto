# Telemetry test data

`silverstone_quali_race.murec.gz` is a real session recorded on 14 November 2026
from F1 25 (game version 1.26) on an Xbox, with `muretto record`, then thinned with
`make_sample.py` from 131040 packets to 8870.

What is in it, as seen in the game:

- Grand Prix mode, offline, Silverstone, 20 cars, the player drives Leclerc's
  Ferrari (car index 19).
- The last seconds of a short practice, then a short qualifying (light cloud),
  then the first seven laps of a 13-lap race (clear sky).
- Qualifying: the player sets the best lap, 1:29.905.
- Race: start from pole on softs, pit stop at the end of lap 5 for mediums, two
  more laps. The recording stops at the start of lap 8, with the player seventh
  and climbing while the cars ahead make their stops.
- No UDP Action button is pressed and no safety car comes out.

Driver names are the game's AI drivers. There is nothing personal in the file.
