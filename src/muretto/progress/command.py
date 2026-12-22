"""``muretto progress``: build the history index and print what it says."""

from __future__ import annotations

import argparse
from pathlib import Path

from muretto.core.catalog import Catalog
from muretto.core.config import load_config


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser(
        "progress", help="History of my laps: times and recurring errors"
    )
    parser.add_argument("track", nargs="?", help="track folder, as in laps/ (e.g. spa)")
    parser.add_argument("--rebuild", action="store_true", help="read every file again")
    parser.add_argument("--config", type=Path, default=None)
    parser.set_defaults(func=run)


def run(args: argparse.Namespace) -> int:
    from muretto.progress import index
    from muretto.progress.view import Progress

    config = load_config(getattr(args, "config", None))
    progress = Progress(index.refresh(index.sources_from(config), rebuild=args.rebuild))
    fixes = Catalog.load().terms(config.driver.language, "fix")
    tracks = progress.tracks()
    if not tracks:
        print("No saved laps yet.")
        return 0
    if args.track and args.track not in {row["track"] for row in tracks}:
        print(f"Nothing saved for {args.track!r}. Tracks: {', '.join(t['track'] for t in tracks)}")
        return 1
    for row in tracks:
        if args.track and row["track"] != args.track:
            continue
        found = progress.track(row["track"])
        print(f"{row['name']}: {row['sessions']} sessions")
        if args.track:
            for line in found["conditions"]:
                best = [f"{p['best_ms'] / 1000:.3f}" for p in line["sessions"]]
                print(
                    f"  {line['kind']}, {'wet' if line['wet'] else 'dry'}, {line['compound']}: "
                    f"best of each session {', '.join(best)} ({line['trend']})"
                )
        for error in found["errors"]:
            print(
                f"  corner {error['corner']}: {fixes.get(error['cause'] or '', 'no clear cause')}, "
                f"{error['loss_s']:.3f} s on average, {error['share']:.0%} of {error['laps']} "
                f"passes, trend {error['trend']}"
            )
    if not args.track:
        print("Habits:")
        for habit in progress.habits():
            print(
                f"  {habit['speed']} corners: {fixes[habit['cause']]}, {habit['share']:.0%} of "
                f"passes on {habit['tracks']} tracks, trend {habit['trend']}"
            )
    return 0
