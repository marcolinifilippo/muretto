"""The ``muretto coach`` commands: the lap library from the terminal. Output is ASCII.

muretto coach extract RECORDING     save the laps of a recorded session
muretto coach laps [TRACK]          list the saved laps
muretto coach reference [show [TRACK]]   show the reference laps
muretto coach reference set LAP     make a lap the reference of its track
muretto coach reference clear TRACK
muretto coach export LAP [-o FILE]  copy a lap out, to give it to someone
muretto coach import FILE           take in someone else's lap
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from muretto.coach.config import SAVE_OTHER_CARS, CoachConfig
from muretto.coach.lapfile import SUFFIX, LapFileError
from muretto.coach.library import LapEntry, LapLibrary
from muretto.core.config import ConfigError, load_config
from muretto.telemetry.recording import RecordingError

EXIT_OK = 0
EXIT_FAILED = 1


def register(subparsers: argparse._SubParsersAction) -> None:
    coach = subparsers.add_parser("coach", help="Saved laps and references for the coach")
    commands = coach.add_subparsers(dest="coach_command", metavar="command")
    coach.set_defaults(func=lambda _args: _usage(coach))

    extract = commands.add_parser("extract", help="Save the laps of a recorded session")
    extract.add_argument("recording", type=Path, help="a .murec or .murec.gz file")
    extract.add_argument(
        "--other-cars",
        choices=SAVE_OTHER_CARS,
        default=None,
        help="laps of the other cars to keep (default: save_other_cars in the config)",
    )
    extract.set_defaults(func=cmd_extract)

    laps = commands.add_parser("laps", help="List the saved laps")
    laps.add_argument("track", nargs="?", default=None, help="only this track folder")
    laps.set_defaults(func=cmd_laps)

    reference = commands.add_parser("reference", help="Show or choose the reference laps")
    actions = reference.add_subparsers(dest="reference_command", metavar="action")
    reference.set_defaults(func=cmd_reference_show, track=None)
    show = actions.add_parser("show", help="Show the reference laps")
    show.add_argument("track", nargs="?", default=None, help="only this track folder")
    show.set_defaults(func=cmd_reference_show)
    choose = actions.add_parser("set", help="Make a lap the reference of its track")
    choose.add_argument("lap", help="a lap file, or the start of its name")
    choose.set_defaults(func=cmd_reference_set)
    clear = actions.add_parser("clear", help="Remove the reference of a track")
    clear.add_argument("track", help="track folder, as shown by 'muretto coach laps'")
    clear.set_defaults(func=cmd_reference_clear)

    export = commands.add_parser("export", help="Copy a lap out of the library")
    export.add_argument("lap", help="a lap file, or the start of its name")
    export.add_argument(
        "-o", "--output", type=Path, default=Path("."), help="file or folder (default: here)"
    )
    export.set_defaults(func=cmd_export)

    import_ = commands.add_parser("import", help="Take in a lap file from someone else")
    import_.add_argument("file", type=Path, help=f"a {SUFFIX} file")
    import_.set_defaults(func=cmd_import)


def _usage(parser: argparse.ArgumentParser) -> int:
    parser.print_help()
    return 2


def _open(args: argparse.Namespace) -> tuple[CoachConfig, LapLibrary]:
    config = load_config(args.config).section("coach", CoachConfig)
    return config, LapLibrary(Path(config.library_directory), max_mb=config.max_library_mb)


def _fail(message: str) -> int:
    print(f"Error: {message}", file=sys.stderr)
    return EXIT_FAILED


# --------------------------------------------------------------------- commands


def cmd_extract(args: argparse.Namespace) -> int:
    from muretto.coach.module import LapKeeper
    from muretto.telemetry.laps import traces_from_recording

    try:
        config, library = _open(args)
    except ConfigError as exc:
        return _fail(str(exc))
    if not args.recording.is_file():
        return _fail(f"{args.recording}: no such file")
    keeper = LapKeeper(library, args.other_cars or config.save_other_cars)
    seen = 0
    try:
        for trace in traces_from_recording(args.recording):
            seen += 1
            path = keeper.keep(trace)
            if path is not None and trace.context.is_player:
                print(f"  {_describe(trace.context, trace.complete)}  -> {path.name}")
    except RecordingError as exc:
        return _fail(str(exc))
    print(f"{seen} laps in the recording, {len(keeper.kept)} kept in {library.root}")
    return EXIT_OK


def cmd_laps(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
    except ConfigError as exc:
        return _fail(str(exc))
    entries = library.entries(args.track)
    if not entries:
        where = f" for {args.track}" if args.track else ""
        print(f"No saved laps{where} in {library.root}")
        return EXIT_OK
    references = set(library.references().values())
    # Sessions in the order they were saved, laps in order within a session.
    first_saved: dict[tuple[str, int | None], float] = {}
    for entry in entries:  # oldest first
        first_saved.setdefault((entry.track, entry.context.session_uid), entry.saved_at)
    track = None
    for entry in sorted(
        entries,
        key=lambda e: (
            e.track,
            first_saved[(e.track, e.context.session_uid)],
            e.context.car_index,
            e.context.lap,
        ),
    ):
        if entry.track != track:
            track = entry.track
            print(f"{track}:")
        mark = "R" if entry.path in references else " "
        print(f" {mark} {_row(entry)}")
    total = sum(entry.size_bytes for entry in entries)
    print(f"{len(entries)} laps, {total / 1_000_000:.1f} MB. R = reference")
    return EXIT_OK


def cmd_reference_show(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
    except ConfigError as exc:
        return _fail(str(exc))
    references = library.references()
    if args.track:
        references = {k: v for k, v in references.items() if k == args.track}
    if not references:
        print("No reference lap chosen. Use 'muretto coach reference set LAP'.")
        return EXIT_OK
    for track, path in sorted(references.items()):
        print(f"{track}: {path.name}")
    return EXIT_OK


def cmd_reference_set(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
        path = library.find(args.lap)
        track = library.set_reference(path)
    except (ConfigError, LookupError, LapFileError) as exc:
        return _fail(str(exc))
    print(f"Reference for {track}: {path.name}")
    return EXIT_OK


def cmd_reference_clear(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
    except ConfigError as exc:
        return _fail(str(exc))
    if not library.clear_reference(args.track):
        return _fail(f"{args.track} has no reference lap")
    print(f"No reference for {args.track} any more")
    return EXIT_OK


def cmd_export(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
        path = library.find(args.lap)
        written = library.export(path, args.output)
    except (ConfigError, LookupError, LapFileError, OSError) as exc:
        return _fail(str(exc))
    print(f"Lap written to {written}")
    return EXIT_OK


def cmd_import(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
        path = library.import_lap(args.file)
        trace = library.load(path)
    except (ConfigError, LapFileError, OSError) as exc:
        return _fail(str(exc))
    print(f"Imported {_describe(trace.context, trace.complete)} as {path.parent.name}/{path.name}")
    print("To compare with it: muretto coach reference set " + path.name)
    return EXIT_OK


# ----------------------------------------------------------------------- output


def _lap_time(milliseconds: int | None) -> str:
    if not milliseconds:
        return "-:--.---"
    minutes, rest = divmod(milliseconds, 60_000)
    return f"{minutes}:{rest / 1000:06.3f}"


def _describe(context, complete: bool) -> str:
    driver = context.driver_name or f"car {context.car_index}"
    return f"{driver} lap {context.lap} {_lap_time(context.lap_time_ms)}" + (
        "" if complete else " (partial)"
    )


def _row(entry: LapEntry) -> str:
    context = entry.context
    notes = []
    if not entry.complete:
        notes.append("partial")
    if context.valid is False:
        notes.append("invalid")
    if context.pit_lane:
        notes.append("pit")
    if entry.origin == "imported":
        notes.append("imported")
    session = context.session_type.value if context.session_type else "?"
    compound = context.compound_visual.value if context.compound_visual else "?"
    driver = (context.driver_name or f"car {context.car_index}")[:12]
    return (
        f"{_lap_time(context.lap_time_ms)}  {driver:<12} lap {context.lap:>2}  "
        f"{session:<10} {compound:<12} {entry.path.name}"
        + (f"  [{', '.join(notes)}]" if notes else "")
    )
