# muretto

A virtual race engineer for the F1 25 game: it reads the game's UDP telemetry, keeps track of the race, and talks to the driver over the radio. You can also ask it questions by voice.

**Status:** it sees the race, it does not talk yet. Telemetry is in place: muretto reads the game's packets, follows the race and can record, replay and simulate one. Strategy and voice are not written yet.

## Getting started

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.12 by itself if missing.

```
uv sync
uv run muretto doctor
```

`doctor` checks the environment, the configuration and that the telemetry UDP port is free.

To change the defaults, copy `config.example.toml` to `config.toml` and edit it. `config.toml` is ignored by git and is the only place for API keys.

## Commands

| Command | What it does |
|---|---|
| `muretto doctor` | Checks environment, configuration, UDP port and phrase catalog |
| `muretto run` | Starts the engineer with every module that exists. For now it follows the race and logs what it sees |
| `muretto record` | Saves the game's raw telemetry to a file in `recordings/` |
| `muretto sim` | Sends a simulated race over UDP: safety car, rain, pit stops, button presses |
| `muretto replay FILE` | Sends a recorded session again over UDP, as if the game were running |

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

## Recording a session

```
uv run muretto record
```

Drive, then press Ctrl+C. The command prints how many packets of each kind arrived and where the file was saved.

## Replaying a session

With `muretto run` waiting in one terminal, send a recording from another:

```
uv run muretto replay recordings/20261114-192801.murec.gz --speed 4
```

`--speed 4` goes four times faster, `--start 300` skips the first five minutes. A small real session ships with the repository in `tests/telemetry/data/`.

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
