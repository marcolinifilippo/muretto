"""``muretto sim``: a made-up race sent as real UDP packets."""

from __future__ import annotations

import argparse
import socket
import sys
import time
from collections.abc import Callable, Iterator

from muretto.sim.encode import Encoder
from muretto.sim.race import MIN_LAPS, SimEvent, SimRace

SEND_RATE_HZ = 20
MAX_SPEED = 50.0

_WEATHER = ("clear", "light cloud", "overcast", "light rain")

_NEWS = {
    "LGOT": "lights out",
    "CHQF": "chequered flag for the player",
    "SEND": "session ended",
    "DRSE": "DRS enabled",
    "DRSD": "DRS disabled",
}


def describe(event: SimEvent, race: SimRace) -> str | None:
    """A line for the terminal about an event worth telling, else None."""

    def name(index: int) -> str:
        return race.cars[index].name

    code, values = event.code, event.values
    if code in _NEWS:
        return _NEWS[code]
    if code == "COLL":
        return f"contact between {name(values[0])} and {name(values[1])}"
    if code == "RTMT":
        return f"{name(values[0])} retires"
    if code == "SCAR":
        phase = ("safety car deployed", "safety car in this lap", "safety car in", None)
        return phase[values[1]]
    if code == "PENA":
        return f"{values[4]} second penalty for {name(values[2])}"
    if code == "FTLP":
        return f"fastest lap for {name(values[0])}: {values[1]:.3f}"
    if code == "BUTN":
        held = [n + 1 for n in range(12) if values[0] & (0x00100000 << n)]
        return f"player holds UDP Action {held[0]}" if held else "player releases the button"
    return None


def frames(
    race: SimRace, speed: float = 1.0, rate_hz: int = SEND_RATE_HZ
) -> Iterator[tuple[list[bytes], list[SimEvent]]]:
    """The whole race, one send instant at a time: (datagrams, events)."""
    encoder = Encoder(race)
    step_s = speed / rate_hz
    while not race.finished:
        events = race.step(step_s)
        yield encoder.tick(events), events


def run(
    race: SimRace,
    send: Callable[[bytes], object],
    *,
    speed: float = 1.0,
    report: Callable[[str], None] = print,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Send the race at 20 packets-rounds per second. Returns the datagrams sent."""
    began = clock()
    sent = 0
    told_weather = race.weather
    told_lap = 0
    for number, (datagrams, events) in enumerate(frames(race, speed)):
        wait = number / SEND_RATE_HZ - (clock() - began)
        if wait > 0.001:
            sleep(wait)
        for data in datagrams:
            send(data)
        sent += len(datagrams)
        stamp = f"{int(race.time_s // 60):3d}:{int(race.time_s % 60):02d}"
        player = race.player
        if player.lap != told_lap and player.racing:
            told_lap = player.lap
            report(f"{stamp}  lap {player.lap}/{race.total_laps}, player P{player.position}")
        for event in events:
            line = describe(event, race)
            if line:
                report(f"{stamp}  {line}")
        if race.weather != told_weather:
            told_weather = race.weather
            report(f"{stamp}  weather: {_WEATHER[told_weather]}")
    return sent


def cmd_sim(args: argparse.Namespace) -> int:
    from muretto.core.config import ConfigError, load_config

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    if args.laps < MIN_LAPS:
        print(f"Error: --laps must be at least {MIN_LAPS}", file=sys.stderr)
        return 1
    if not 0 < args.speed <= MAX_SPEED:
        print(f"Error: --speed must be more than 0 and at most {MAX_SPEED:g}", file=sys.stderr)
        return 1
    port = args.port or config.telemetry.port
    race = SimRace(laps=args.laps, seed=args.seed)
    minutes = args.laps * 100 / 60 / args.speed
    print(
        f"Simulated race: {args.laps} laps of Silverstone to UDP {args.host}:{port} "
        f"at {args.speed:g}x (about {minutes:.0f} minutes)"
    )
    print("Start 'muretto run' in another terminal to receive it. Press Ctrl+C to stop.")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            target = (args.host, port)
            sent = run(race, lambda data: sock.sendto(data, target), speed=args.speed)
    except OSError as exc:
        print(f"Error: cannot send to {args.host}:{port} ({exc.strerror or exc})", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
    winner = min(race.cars, key=lambda car: car.position)
    print(f"Done: {sent} packets sent. {winner.name} wins, player P{race.player.position}.")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("sim", help="Send a simulated race over UDP")
    parser.add_argument(
        "--laps", type=int, default=12, help=f"race length, at least {MIN_LAPS} (default: 12)"
    )
    parser.add_argument(
        "--speed", type=float, default=1.0, help="4 is four times faster (default: 1)"
    )
    parser.add_argument("--seed", type=int, default=1, help="another number, another race")
    parser.add_argument(
        "--host", default="127.0.0.1", help="where muretto run is listening (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=None, help="UDP port (default: the one in the configuration)"
    )
    parser.set_defaults(func=cmd_sim)
