# muretto

A virtual race engineer for the F1 25 game: it reads the game's UDP telemetry, keeps track of the race, and talks to the driver over the radio. You can also ask it questions by voice.

**Status:** foundations only. The shared types, event bus, configuration, phrase catalog and the `muretto` command are in place; telemetry, strategy and voice are not written yet, so there is nothing to race with.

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
| `muretto run` | Starts the engineer with every module that exists |
| `muretto record` | Saves the game's raw telemetry to a file in `recordings/` |
| `muretto sim` | Simulated race (not available yet) |
| `muretto replay FILE` | Sends a recorded session again over UDP, as if the game were running |

## Recording a session

In F1 25 open Settings > Telemetry Settings and set: UDP Telemetry **On**, UDP Broadcast Mode **Off**, UDP IP Address the address of the computer running muretto (`127.0.0.1` if the game runs on the same PC), UDP Port **20777**, UDP Send Rate **20Hz**, UDP Format **2025**.

To find the computer's address: `ipconfig getifaddr en0` on macOS, `ipconfig` on Windows (the IPv4 address).

```
uv run muretto record
```

Drive, then press Ctrl+C. The first time, the system firewall may ask whether to allow incoming connections: allow them. The command prints how many packets of each kind arrived and where the file was saved.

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
