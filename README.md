# muretto

A virtual race engineer for the F1 25 game: it reads the game's UDP telemetry, keeps track of the race, and talks to the driver over the radio. You can also ask it questions by voice.

**Status:** it follows the race and knows what to say, but has no voice yet. muretto reads the game's packets, follows the race (and can record, replay and simulate one), and its strategy rules decide what the engineer should tell you. Those calls are only logged for now: the radio is not written yet.

## Getting started

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 by itself if missing.

```
uv sync
uv run muretto doctor
```

`doctor` checks the environment, the configuration and that the telemetry UDP port is free.

To change the defaults, copy `config.example.toml` to `config.toml` and edit it. `config.toml` is ignored by git and is the only place for API keys.

## Windows (one PC for the game and muretto)

For a non-technical player there is a double-click path, no git and no terminal:

1. Download the release `.zip`, unblock it (Properties), extract it to a normal folder.
2. Double-click **Installa Muretto.cmd**: it installs `uv`, the libraries, checks for an Italian system voice, creates a desktop shortcut and starts `muretto setup`, a guided first-run setup (driver name, Groq and Gemini keys checked online, headphones and microphone with a listening test, a check that the game's telemetry reaches 127.0.0.1).
3. Play with the **Muretto** shortcut. **Aggiorna Muretto.cmd** updates from the latest GitHub release (or from a `.zip` dropped on it) and never touches `config.toml`, laps or sessions. **Configura Muretto.cmd** repeats the setup.

On Windows muretto lowers its own process priority (`[system] low_priority`), does no speech recognition locally and does not use the graphics card. The step-by-step guide, in Italian, is [docs/guida-windows.md](docs/guida-windows.md); for an Xbox and a Mac see [docs/guida-mac.md](docs/guida-mac.md).

## Commands

| Command | What it does |
|---|---|
| `muretto setup` | Guided first-run configuration (keys, audio devices, telemetry check) |
| `muretto doctor` | Checks environment, configuration, UDP port and phrase catalog |
| `muretto run` | Starts the engineer with every module that exists. For now it follows the race and logs what it sees and what the engineer would say |
| `muretto panel` | Opens the management page in the browser (needs `uv sync --extra panel`): start and stop the engineer, see what it receives, change every setting, manage reference laps, open reports. `--start` also starts the engineer |
| `muretto progress [TRACK]` | Your history from the saved laps: best and typical times session by session, the corners where you keep losing time, your habits on every track. `--rebuild` reads every file again |
| `muretto record` | Saves the game's raw telemetry to a file in `recordings/` |
| `muretto sim` | Sends a simulated race over UDP: safety car, rain, pit stops, button presses |
| `muretto replay FILE` | Sends a recorded session again over UDP, as if the game were running |
| `muretto mic devices` | Lists the microphones of this computer |
| `muretto mic test` | Records a few seconds and plays them back |
| `muretto ask QUESTION` | Asks the engineer a written question, on a sample race |
| `muretto ask eval` | Runs the test questions and checks the answers |
| `muretto coach laps` | Lists the saved laps, by track |
| `muretto coach corners TRACK` | The corner map of a track (official numbers, speed, how each corner is made); `--fresh` shows what a rebuilt map would be |
| `muretto coach extract FILE` | Saves the laps of a recorded session in the lap library |
| `muretto coach reference set LAP` | Makes a lap the one the coach compares you with on that track |
| `muretto coach reference set --ghost RECORDING` | Same, with the fastest time trial ghost lap of a recording |
| `muretto coach reference accept` / `decline` | Answers a faster ghost lap the coach proposed (it never replaces the reference by itself) |
| `muretto coach export LAP` / `import FILE` | Shares a lap with someone else as a single `.mulap` file |
| `muretto coach review FILE` | For each of your laps in a recording, the mistakes that cost the most time and why. `--with session`, `fastest`, `ideal`, `best`, `progressive` or a saved lap picks what to compare with |
| `muretto coach compare LAP` | One saved lap against its reference, corner by corner |
| `muretto coach tyres FILE` | For each of your laps in a recording, the wear and work of each tyre, the corners that cost the most tyre, lockups and wheelspin |
| `muretto coach setup FILE` | For each of your laps in a recording, the brake bias and differential it started with, the metres of locked front and rear wheels and of rear wheelspin, then the advice and the effect of a change (laps before and after, in numbers) |
| `muretto coach energy FILE` | For each of your laps in a recording, the energy spent and recovered, the corners that use most, and where it is used badly (empty battery, overtake mode off the throttle, energy left unspent) |

## Game settings

In F1 25 open Settings > Telemetry Settings:

| Setting | Value |
|---|---|
| UDP Telemetry | On |
| UDP Broadcast Mode | Off |
| UDP IP Address | The address of the computer running muretto, or `127.0.0.1` if the game runs on that same PC |
| UDP Port | 20777 |
| UDP Send Rate | 20Hz |
| UDP Format | 2025 |
| Your Telemetry | Public, if you want the other drivers' engineers to see your car data online |

To find the computer's address: `ipconfig getifaddr en0` on macOS, `ipconfig` on Windows (the IPv4 address).

To talk to the engineer you hold a controller button: in Settings > Controls assign **UDP Action 1** to a button you do not use while racing. The action number can be changed with `ptt_action` in `config.toml`.

The first time muretto listens, the system firewall may ask whether to allow incoming connections: allow them.

## Watching a race

```
uv run muretto run
```

Start a session in the game. Every few seconds muretto logs one line with lap, position, gaps, tyres, fuel and weather, plus a line for each event (safety car, penalties, contacts, your button). Without a console you can feed it a made-up race from a second terminal:

```
uv run muretto sim --speed 4
```

## What the engineer tells you

The strategy rules turn the race into calls, logged as `Engineer:` lines during `muretto run`. All the numbers come from rules, never from a language model. In a race:

- **Start and finish**: a briefing on the grid (slot, tyres, laps, forecast), five and three laps to go, the last lap, the result.
- **Gaps**: a car coming within a second ahead or behind, gaps closing or opening over three laps, overtakes made and lost.
- **Tyres**: wear at 40, 60 and 70 percent with how long they will last, a box call at the 75 percent limit, overheating.
- **Fuel**: short (with lift and coast), on target, or plenty to push, from the game's own margin.
- **Weather**: rain coming or stopping, rain starting or getting heavier, and when the cars on the other kind of tyre are a second a lap faster.
- **Safety car and red flag**: deployed, ending, green flag, and a box call when a stop is cheap.
- **Penalties and damage**: time penalties, warnings, drive-throughs and stop-and-gos to serve, wing, floor, engine and gearbox damage.
- **Pit stops**: the best plan (no, one or two stops, from the wear measured in the race and the track's pit loss), the window, the box call with where you will rejoin, traffic at the exit, rivals stopping just ahead or behind.
- **Pace**: personal bests, and laps clearly slower than your reference with the sector that cost the most.

In qualifying and practice: best laps with position and gap, deleted laps, traffic as a run begins, three minutes left, and the weather.

To keep the radio quiet enough, at most four non-critical calls are made per lap (critical ones always get through). Change it in `config.toml`:

```toml
[strategy]
max_events_per_lap = 4
low_priority_reserve = 2
```

## Asking the engineer

Hold the talk button (UDP Action 1, see Game settings), ask, let go. A short beep tells you the engineer is listening and another that it stopped. If the game loses the release of the button, listening stops by itself after 15 seconds.

- **Every question goes to a language model**, which has a short summary of the race and a set of tools to read the rest: any driver or team, laps and sectors, the fastest times, damage, weather, energy and ERS, the pit plan and the game's own strategy. The model asks the tool for any figure the summary does not have, and says so when even the tool has none. There are no keyword answers: the code calculates, the model only talks.
- **What you say is cleaned before it is used**: Whisper is told the language, the drivers of the session and the words of the sport (ERS, DRS, safety car...), names are matched to the drivers present, and a recording with no voice, a plain "thanks" or a cut-off sentence gets no model call (a cut-off sentence gets "say it again"). In qualifying the gaps come from the best laps, and you can ask for a team ("i piloti della Haas"). `[driver] name` and `teammate_name` set what the engineer calls you and the teammate the game names "Utente".
- **Radio commands** are a tool too: "ripeti" (repeat the last call), "silenzio radio" and "riattiva la radio", "parla di meno" and "parla di più". They work only when your words ask for them, and what you ask lasts until the session ends.
- **Your own decisions** ("mettiamo le dure", "mi fermo ora per l'undercut", "ho messo le medie, arriviamo in fondo?") are neither accepted nor rejected: the engineer gives the numbers of the alternative, as estimates of the race model: seconds lost against the plan, tyre wear at the flag, where you would rejoin, the gap to the car you would undercut. The model explains these numbers, it does not compute them.
- **The pit plan does not change its mind** for a lap or a second: it moves when it no longer works or another is clearly quicker, and then it says why. The engineer can also compare it with the pit window and the tyre sets the game itself suggests.

### Setting it up

It needs a free [Groq](https://console.groq.com) account: under API Keys create a key, then put it in `config.toml`:

```toml
[llm.groq]
model = "qwen/qwen3.8-27b"
api_key = "your key"
```

A second Groq model, `openai/gpt-oss-120b`, takes over by itself when the first one is slow or fails (set `fallback_model = ""` to turn it off, or name another). The same key is used to turn your voice into text. Free models and their limits change often: `muretto ask eval --provider groq --model NAME` compares them on the test questions and prints the limits Groq reports. With the free plan in November 2026, Groq allowed 1000 requests a day.

Check the microphone with `muretto mic devices` and `muretto mic test`, and pick one by name with `input_device` in `[conversation]`.

### What leaves your computer

Only for a question you ask with the button:

- **The audio of your question** goes to Groq, which turns it into text.
- **The text of the question** goes to the language model, with **a summary of the race** (session, your position, gaps, tyres, fuel, damage, the cars around you, the strategy plan), and the answers of the tools it asks for, the last few radio calls and your last few questions and answers.

Nothing else is sent: no raw telemetry, no recording, no audio when the button is not held. While `muretto run` is going the system shows the microphone as in use: it stays open so that it never has to be reopened in a race, but only the audio between pressing and releasing the button is kept. Your API keys stay in `config.toml`. Every question needs the transcription and the model, so **without internet you cannot ask questions**; the engineer says it cannot connect, and all the automatic radio calls keep working.

## Recording a session

```
uv run muretto record
```

Drive, then press Ctrl+C. The command prints how many packets of each kind arrived and where the file was saved.

`muretto record` and `muretto run` cannot run together: they listen on the same port. To keep a recording of a session you drive with the engineer, set `save_recording = true` under `[telemetry]` in `config.toml`: `muretto run` then also saves the raw packets in `recordings/`, and says where in its log.

## Replaying a session

With `muretto run` waiting in one terminal, send a recording from another:

```
uv run muretto replay recordings/20261114-192801.murec.gz --speed 4
```

`--speed 4` goes four times faster, `--start 300` skips the first five minutes. A small real session ships with the repository in `tests/telemetry/data/`.

## Saved laps

While `muretto run` is going, every lap you drive is saved in `laps/<track>/`,
together with the best clean lap of each other car in the session (complete,
valid, no pit lane). They are the material for the driving coach. A lap of yours
takes about 45 kB; the folder is kept under 200 MB, the oldest laps going first.
See `[coach]` in `config.example.toml`.

```
uv run muretto coach extract recordings/20261114-192801.murec.gz
uv run muretto coach laps
uv run muretto coach reference set 9a87dc82964a5ebc-car03-lap01
```

A lap is named after its session, car and lap; any unambiguous start of the name
will do. The reference of a track is never removed to make space.

To compare with a friend, they export one of their laps and send you the file:

```
uv run muretto coach export 6b9b390a35958ca5-car19-lap07 -o .
uv run muretto coach import 6b9b390a35958ca5-car19-lap07.mulap
```

The file format is described in `docs/formats/mulap.md`.

## Development

```
uv run pytest
uv run ruff check .
uv run ruff format .
```

Tests need no console, microphone or internet.

- Project plan (Italian): [docs/PLAN.md](docs/PLAN.md)
- Module contracts (Italian): [docs/CONTRACTS.md](docs/CONTRACTS.md)
- Sources and licenses (Italian): [docs/SOURCES.md](docs/SOURCES.md)

## License

MIT, see [LICENSE](LICENSE). Third-party code is credited in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

This is an unofficial fan project. It is not affiliated with or endorsed by EA SPORTS, Codemasters, or Formula 1.
