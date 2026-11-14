# Telemetry test data

Both files are real sessions recorded with `muretto record` from F1 25 on an Xbox
and thinned with `make_sample.py`. Driver names are the game's AI drivers: there
is nothing personal in them.

## silverstone_quali_race.murec.gz

Recorded on 14 November 2026, game version 1.26, thinned from 131040 packets to 8870.

What is in it, as seen in the game:

- Grand Prix mode, offline, Silverstone, 20 cars, the player drives Leclerc's
  Ferrari (car index 19).
- The last seconds of a short practice, then a short qualifying (light cloud),
  then the first seven laps of a 13-lap race (clear sky).
- Qualifying: the player laps in 1:29.905 and ends second behind Norris (1:29.535).
- Race: start from second on softs, pit stop at the end of lap 5 for mediums,
  rejoining last (nobody else has stopped yet), then two more laps. The recording
  stops at the start of lap 8, with the player climbing from tenth to fifth while
  the cars ahead make their stops (seventh in the last packet of this sample).
- No UDP Action button is pressed and no safety car comes out.

## udp_actions.murec.gz

Recorded on 14 November 2026, one minute of practice at Spa, thinned from 6914
packets to 550 (every button packet is kept). UDP Action 1 is assigned to "right
stick up" and UDP Action 2 to "right stick left". The player presses, with the
times in seconds from the start of the file:

| Action | Pressed | Released | |
|---|---|---|---|
| 1 | 24.22 | 24.40 | short |
| 1 | 25.80 | 25.86 | short |
| 1 | 33.15 | 33.31 | short |
| 1 | 35.41 | 38.89 | held, the "talk to the engineer" gesture |
| 2 | 41.36 | 43.27 | |
| 1 | 53.91 | 54.06 | short |
| 1 | 54.66 | 57.99 | held |

Throttle, brake, gear shifts and the other controller buttons are pressed all the
time in between: none of them is a UDP Action.
