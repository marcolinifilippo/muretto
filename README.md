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
| `muretto sim` | Simulated race (not available yet) |
| `muretto replay` | Replay of a recorded session (not available yet) |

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
