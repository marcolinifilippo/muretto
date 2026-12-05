"""The ``muretto coach`` commands: the lap library from the terminal. Output is ASCII.

muretto coach extract RECORDING     save the laps of a recorded session
muretto coach laps [TRACK]          list the saved laps
muretto coach reference [show [TRACK]]   show the reference laps
muretto coach reference set LAP     make a lap the reference of its track
muretto coach reference set --ghost RECORDING   the fastest time trial ghost lap in a recording
muretto coach reference accept|decline [TRACK]  answer a faster ghost lap the coach proposed
muretto coach reference clear TRACK
muretto coach export LAP [-o FILE]  copy a lap out, to give it to someone
muretto coach import FILE           take in someone else's lap
muretto coach review RECORDING      the mistakes of each of your laps, costliest first
muretto coach compare LAP [--with LAP|ideal|best]   one lap, corner by corner
muretto coach tyres RECORDING       what each of your laps did to the tyres
muretto coach energy RECORDING      where the battery went in each of your laps
muretto coach setup RECORDING       brake bias and differential: advice and the effect of changes
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from muretto.coach.config import SAVE_OTHER_CARS, CoachConfig
from muretto.coach.fit import mend, unfit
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
    choose.add_argument("lap", nargs="?", help="a lap file, or the start of its name")
    choose.add_argument(
        "--ghost",
        type=Path,
        metavar="RECORDING",
        help="instead of a lap: the fastest time trial ghost lap in a recording",
    )
    choose.set_defaults(func=cmd_reference_set)
    accept = actions.add_parser("accept", help="Take the faster ghost lap that was proposed")
    accept.add_argument(
        "track", nargs="?", default=None, help="track folder (default: the only one)"
    )
    accept.set_defaults(func=cmd_reference_accept)
    decline = actions.add_parser("decline", help="Keep the current reference, drop the proposal")
    decline.add_argument(
        "track", nargs="?", default=None, help="track folder (default: the only one)"
    )
    decline.set_defaults(func=cmd_reference_decline)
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

    review = commands.add_parser("review", help="Where each of your laps in a recording lost time")
    review.add_argument("recording", type=Path, help="a .murec or .murec.gz file")
    review.add_argument("--with", dest="against", default=None, help=WITH_HELP)
    review.add_argument("--top", type=int, default=3, help="mistakes shown per lap (default: 3)")
    review.add_argument(
        "--corners",
        action="store_true",
        help="the loss of each corner on its own, instead of the mistakes behind them",
    )
    review.set_defaults(func=cmd_review)

    compare = commands.add_parser("compare", help="One saved lap against its reference")
    compare.add_argument("lap", help="a lap file, or the start of its name")
    compare.add_argument("--with", dest="against", default=None, help=WITH_HELP)
    compare.set_defaults(func=cmd_compare)

    tyres = commands.add_parser(
        "tyres", help="What each of your laps in a recording did to the tyres"
    )
    tyres.add_argument("recording", type=Path, help="a .murec or .murec.gz file")
    tyres.add_argument("--top", type=int, default=3, help="corners shown per lap (default: 3)")
    tyres.set_defaults(func=cmd_tyres)

    energy = commands.add_parser(
        "energy", help="Where the battery went in each of your laps in a recording"
    )
    energy.add_argument("recording", type=Path, help="a .murec or .murec.gz file")
    energy.add_argument("--top", type=int, default=3, help="corners shown per lap (default: 3)")
    energy.set_defaults(func=cmd_energy)

    corners = commands.add_parser("corners", help="The corner map of a track, as the coach uses it")
    corners.add_argument("track", help="track folder, as in 'muretto coach laps'")
    corners.add_argument(
        "--fresh",
        action="store_true",
        help="show what the map would be if made now, without saving it or reading the saved one",
    )
    corners.set_defaults(func=cmd_corners)

    setup = commands.add_parser(
        "setup", help="Brake bias and differential: lockups and wheelspin lap by lap"
    )
    setup.add_argument("recording", type=Path, help="a .murec or .murec.gz file")
    setup.set_defaults(func=cmd_setup)


WITH_HELP = (
    "what to compare with: a saved lap, 'session' (in each corner the best clean pass "
    "of the other cars: teammate first, then cars of similar pace), 'fastest', 'ideal', "
    "'best', or 'progressive' (halfway between your best and the reference or the fastest "
    "lap). Default: the track's reference, else 'session', else your ideal, else your best"
)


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
    from muretto.coach.ghost import is_ghost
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
            if path is not None and (trace.context.is_player or is_ghost(trace)):
                ghost = "" if trace.context.is_player else " [time trial ghost]"
                print(f"  {_describe(trace.context, trace.complete)}{ghost}  -> {path.name}")
    except RecordingError as exc:
        return _fail(str(exc))
    print(f"{seen} laps in the recording, {len(keeper.kept)} kept in {library.root}")
    return EXIT_OK


def cmd_corners(args: argparse.Namespace) -> int:
    from muretto.coach.reference import clean
    from muretto.coach.trackmap import fresh_map, map_path, read_map, stable_map

    try:
        _, library = _open(args)
    except ConfigError as exc:
        return _fail(str(exc))
    laps = [trace for _, trace in library.laps(args.track)]
    usable = [lap for lap in laps if clean(lap)]
    if not usable:
        return _fail(f"no clean lap of {args.track!r} in {library.root}")
    lap = min(usable, key=lambda t: t.time_s[-1] or 1e9)
    if args.fresh:
        stored = fresh_map(library, lap, laps)
        if stored is None:
            return _fail("no lap to make a map from")
        heading = "not saved"
    else:
        stable_map(library, lap, laps)
        stored = read_map(map_path(library, args.track))
        if stored is None:
            return _fail("the map could not be saved")
        heading = "saved"
    source = stored.source
    print(
        f"{args.track} ({heading}): {len(stored.corners.corners)} corners of "
        f"{stored.corners.track_length_m:.0f} m, from the {source.kind} lap "
        f"{source.lap_number} of car {source.car_index} ({source.lap})"
    )
    for corner in stored.corners.corners:
        print(
            f"  {corner.label:>6}  {corner.apex_m:7.0f} m  {corner.min_speed_kph:5.0f} km/h"
            f"  braking from {corner.entry_m:.0f} m"
        )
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
    proposals = library.proposals()
    if args.track:
        proposals = {k: v for k, v in proposals.items() if k == args.track}
    if not references:
        print("No reference lap chosen. Use 'muretto coach reference set LAP'.")
    for track, path in sorted(references.items()):
        print(f"{track}: {path.name}")
    for track, path in sorted(proposals.items()):
        print(
            f"{track}: proposed {path.name} (a faster ghost lap): "
            f"'muretto coach reference accept {track}' to take it"
        )
    return EXIT_OK


def cmd_reference_set(args: argparse.Namespace) -> int:
    if (args.lap is None) == (args.ghost is None):
        return _fail("give a lap, or --ghost RECORDING, not both and not neither")
    try:
        config, library = _open(args)
        if args.ghost is not None:
            path = _fastest_ghost(library, config, args.ghost)
        else:
            path = library.find(args.lap)
        track = library.set_reference(path)
    except (ConfigError, LookupError, LapFileError, RecordingError, OSError) as exc:
        return _fail(str(exc))
    print(f"Reference for {track}: {path.name}")
    return EXIT_OK


def _fastest_ghost(library: LapLibrary, config: CoachConfig, recording: Path) -> Path:
    """Save the ghost laps of a recording and return the fastest usable one."""
    from muretto.coach.ghost import is_ghost
    from muretto.coach.module import LapKeeper
    from muretto.coach.reference import full_data
    from muretto.telemetry.laps import traces_from_recording

    if not recording.is_file():
        raise LookupError(f"{recording}: no such file")
    keeper = LapKeeper(library, "all")
    best: tuple[int, Path] | None = None
    for trace in traces_from_recording(recording):
        if not is_ghost(trace) or not full_data(trace):
            continue
        path = keeper.keep(trace)
        lap_ms = trace.context.lap_time_ms
        if path is not None and lap_ms is not None and (best is None or lap_ms < best[0]):
            best = (lap_ms, path)
    if best is None:
        raise LookupError(f"{recording}: no complete ghost lap in it (is it a time trial?)")
    return best[1]


def _only_track(library: LapLibrary, track: str | None) -> str:
    waiting = sorted(library.proposals())
    if track is None:
        if len(waiting) != 1:
            raise LookupError(
                "no ghost lap is waiting"
                if not waiting
                else f"say which track: {', '.join(waiting)}"
            )
        return waiting[0]
    return track


def cmd_reference_accept(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
        track = _only_track(library, args.track)
        path = library.accept(track)
    except (ConfigError, LookupError, LapFileError) as exc:
        return _fail(str(exc))
    if path is None:
        return _fail(f"no ghost lap is waiting for {track}")
    print(f"Reference for {track}: {path.name}")
    return EXIT_OK


def cmd_reference_decline(args: argparse.Namespace) -> int:
    try:
        _, library = _open(args)
        track = _only_track(library, args.track)
    except (ConfigError, LookupError) as exc:
        return _fail(str(exc))
    if not library.decline(track):
        return _fail(f"no ghost lap is waiting for {track}")
    print(f"Proposal for {track} dropped; the reference stays as it is")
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


def _reference_choice(library: LapLibrary, against: str | None, track: str):
    """(order, chosen lap) for the reference choice, from --with."""
    from muretto.coach.reference import BEST, CHOSEN, FASTEST, IDEAL, ORDER, PROGRESSIVE, SESSION

    if against == PROGRESSIVE:
        path = library.reference(track)
        return (PROGRESSIVE, CHOSEN, FASTEST), library.load(path) if path else None
    if against is None:
        path = library.reference(track)
        return ORDER, library.load(path) if path else None
    if against in (SESSION, FASTEST, IDEAL, BEST):
        return (against,), None
    return (CHOSEN,), library.load(library.find(against))


def cmd_review(args: argparse.Namespace) -> int:
    from muretto.coach.analysis import review
    from muretto.coach.library import track_folder
    from muretto.coach.rootcause import mistakes
    from muretto.coach.trackmap import stable_map
    from muretto.telemetry.laps import traces_from_recording

    try:
        _, library = _open(args)
        if not args.recording.is_file():
            return _fail(f"{args.recording}: no such file")
        traces = [mend(t) for t in traces_from_recording(args.recording)]
    except (ConfigError, RecordingError) as exc:
        return _fail(str(exc))
    mine = [t for t in traces if t.context.is_player]
    if not mine:
        return _fail("no lap of yours in this recording")
    track = track_folder(mine[0].context)
    try:
        order, chosen = _reference_choice(library, args.against, track)
    except (LookupError, LapFileError) as exc:
        return _fail(str(exc))
    saved = [trace for _, trace in library.laps(track)]
    corners = stable_map(library, mine[0], [*traces, *saved], store=False)
    name = mine[0].context.track_name or track
    print(f"{name}: turns {', '.join(c.label for c in corners.corners)}")
    for lap in mine:
        others = [t for t in traces if not t.context.is_player]
        result = review(
            lap,
            mine,
            others,
            corners=corners,
            chosen=chosen,
            order=order,
            by_session=args.against is None,
        )
        context = lap.context
        head = f"{_session(context)} lap {context.lap:>2} {_lap_time(context.lap_time_ms)}"
        if context.valid is False:
            head += " (invalid)"
        if result is None:
            reason = unfit(lap)
            why = reason.text() if reason else "nothing to compare with"
            print(f"{head}  ({why})")
            continue
        print(f"{head}  {_against(result)}")
        if args.corners:
            for item in result.items(0.0)[: args.top]:
                print(f"    {_item_line(item)}")
            continue
        for mistake in mistakes(result)[: args.top]:
            print(f"    {_mistake_line(mistake)}")
    return EXIT_OK


def cmd_compare(args: argparse.Namespace) -> int:
    from muretto.coach.analysis import review

    try:
        _, library = _open(args)
        path = library.find(args.lap)
        lap = library.load(path)
        track = path.parent.name
        order, chosen = _reference_choice(library, args.against, track)
    except (ConfigError, LookupError, LapFileError) as exc:
        return _fail(str(exc))
    laps = library.laps(track)
    own = [t for entry, t in laps if entry.origin == "recorded" and t.context.is_player]
    others = [trace for _, trace in laps]
    result = review(lap, own, others, chosen=chosen, order=order, by_session=args.against is None)
    if result is None:
        return _fail("nothing to compare this lap with (a lap through the pits, or no other lap)")
    print(f"{_describe(lap.context, lap.complete)}  {_against(result)}")
    from muretto.coach.compare import LIFT, Loss

    for corner in result.corners:
        if corner.time_delta_s is None:
            print(f"  turn {corner.corner.label:<6}  no data")
            continue
        own = Loss(corner.corner.label, corner.own_delta_s or 0.0, corner.causes, corner)
        print(f"  {_item_line(own)}")
        if corner.lift is not None:
            label = corner.lift.label or f"{corner.corner.label}b"
            lift = Loss(label, corner.lift.loss_s, (LIFT,), corner, is_lift=True)
            print(f"  {_item_line(lift)}")
    return EXIT_OK


WHEEL_SHORT = {"front_left": "FL", "front_right": "FR", "rear_left": "RL", "rear_right": "RR"}


def cmd_tyres(args: argparse.Namespace) -> int:
    """Per lap: wear and sideways work of each tyre, the corners that cost the
    hardest-worked tyre most, and the lockups and wheelspin. No reference needed."""
    from muretto.coach.library import track_folder
    from muretto.coach.summary import MIN_EVENT_M
    from muretto.coach.trackmap import stable_map
    from muretto.coach.tyres import WHEELS, lap_work, tyre_measures
    from muretto.telemetry.laps import traces_from_recording

    try:
        _, library = _open(args)
        if not args.recording.is_file():
            return _fail(f"{args.recording}: no such file")
        traces = [mend(t) for t in traces_from_recording(args.recording)]
    except (ConfigError, RecordingError) as exc:
        return _fail(str(exc))
    mine = [t for t in traces if t.context.is_player]
    if not mine:
        return _fail("no lap of yours in this recording")
    track = track_folder(mine[0].context)
    saved = [trace for _, trace in library.laps(track)]
    corners = stable_map(library, mine[0], [*traces, *saved], store=False)
    name = mine[0].context.track_name or track
    print(f"{name}: turns {', '.join(c.label for c in corners.corners)}")
    print("Work: sideways sliding work of each tyre in kJ, what wears it. FL FR RL RR.")
    for lap in mine:
        context = lap.context
        head = f"{_session(context)} lap {context.lap:>2} {_lap_time(context.lap_time_ms)}"
        if context.compound_visual is not None:
            head += f" {context.compound_visual.value}"
            if context.tyre_age_laps is not None:
                age = context.tyre_age_laps
                head += f" ({age} lap{'' if age == 1 else 's'} old)"
        notes = [
            n for n, on in (("pit lane", context.pit_lane), ("partial", not lap.complete)) if on
        ]
        if notes:
            head += f" ({', '.join(notes)})"
        measures = tyre_measures(lap, corners)
        if measures is None:
            print(f"{head}  (no wheel data)")
            continue
        print(head)
        start, end = context.tyre_wear_start_pct, context.tyre_wear_end_pct
        # Across a pit stop the end is the new set's; in a time trial nothing wears.
        if start is not None and end is not None and end.max > 0 and not context.pit_lane:
            wear = " ".join(f"{getattr(end, n) - getattr(start, n):+.0f}" for n in WHEELS)
            print(f"    wear  {wear} points")
        total = lap_work(measures)
        if total is not None:
            print(f"    work  {' '.join(f'{getattr(total, n):.0f}' for n in WHEELS)}")
            wheel = max(WHEELS, key=lambda n: getattr(total, n))
            ranked = sorted(measures, key=lambda c: c.wheel(wheel).work_kj or 0.0, reverse=True)
            for corner in ranked[: args.top]:
                one = corner.wheel(wheel)
                share = (one.work_kj or 0.0) / getattr(total, wheel) * 100
                line = (
                    f"    turn {corner.corner.label:<6} {WHEEL_SHORT[wheel]} {one.work_kj:.0f} kJ"
                )
                line += f" ({share:.0f}%)"
                if one.slide_m:
                    line += f", sliding {one.slide_m:.0f} m"
                if one.temp_peak_c is not None:
                    line += f", up to {one.temp_peak_c:.0f} C"
                print(line)
        for corner in measures:
            for name in WHEELS:
                one = corner.wheel(name)
                for what, metres, peak in (
                    ("locks", one.lock_m, one.lock_peak),
                    ("spins", one.spin_m, one.spin_peak),
                ):
                    if metres is not None and metres >= MIN_EVENT_M:
                        print(f"    turn {corner.corner.label:<6} {WHEEL_SHORT[name]} {what} "
                              f"{metres:.0f} m (slip {peak:+.2f})")  # fmt: skip
    return EXIT_OK


def cmd_setup(args: argparse.Namespace) -> int:
    """Per lap of the player: the settings at its start, metres of locked front and rear
    wheels and of rear wheelspin, then the advice and the effect of a change as the
    session went on. No reference needed."""
    from muretto.coach import setup
    from muretto.coach.reference import clean
    from muretto.coach.summary import setup_findings, setup_lines
    from muretto.coach.trackmap import stable_map
    from muretto.telemetry.laps import traces_from_recording

    try:
        _, library = _open(args)
        if not args.recording.is_file():
            return _fail(f"{args.recording}: no such file")
        traces = [mend(t) for t in traces_from_recording(args.recording)]
    except (ConfigError, RecordingError) as exc:
        return _fail(str(exc))
    mine = [t for t in traces if t.context.is_player]
    if not mine:
        return _fail("no lap of yours in this recording")
    corners = stable_map(library, mine[0], traces, store=False)
    print(
        f"{mine[0].context.track_name or '?'}: turns {', '.join(c.label for c in corners.corners)}"
    )
    session = None
    seen = []
    told: set[str] = set()
    for lap in mine:
        context = lap.context
        if context.session_uid != session:
            session, seen = context.session_uid, []
        seen.append(lap)
        bias, diff = setup.settings_of(lap)
        head = f"{_session(context)} lap {context.lap:>2} {_lap_time(context.lap_time_ms)}"
        head += (
            f"  bias {bias if bias is not None else '?'}  diff {diff if diff is not None else '?'}"
        )
        if context.setup_changed:
            head += "  (a setting changed during the lap)"
        figures = setup.figures(lap, corners)
        if figures is None:
            print(f"{head}  (no wheel data)")
            continue
        print(
            f"{head}  front lock {figures.front_lock_m:.0f} m, rear lock "
            f"{figures.rear_lock_m:.0f} m, rear spin {figures.rear_spin_m:.0f} m"
        )
        if not clean(lap):
            continue
        for line in setup_lines(setup_findings(setup.report(seen, corners))):
            if line not in told:  # said once, as on the radio
                told.add(line)
                print(f"    ! {line}")
    return EXIT_OK


def cmd_energy(args: argparse.Namespace) -> int:
    """Per lap: energy spent and recovered, the battery, where the allowance ran out,
    the corners that used most, and what the rules found. No reference needed."""
    from muretto.coach.energy import energy_map, issues
    from muretto.coach.library import track_folder
    from muretto.coach.reference import clean
    from muretto.coach.summary import ISSUE_TEXT
    from muretto.coach.trackmap import stable_map
    from muretto.core.types import SessionType
    from muretto.telemetry.laps import traces_from_recording

    try:
        _, library = _open(args)
        if not args.recording.is_file():
            return _fail(f"{args.recording}: no such file")
        traces = [mend(t) for t in traces_from_recording(args.recording)]
    except (ConfigError, RecordingError) as exc:
        return _fail(str(exc))
    mine = [t for t in traces if t.context.is_player]
    if not mine:
        return _fail("no lap of yours in this recording")
    track = track_folder(mine[0].context)
    saved = [trace for _, trace in library.laps(track)]
    corners = stable_map(library, mine[0], [*traces, *saved], store=False)
    name = mine[0].context.track_name or track
    print(f"{name}: turns {', '.join(c.label for c in corners.corners)}")
    balances: list[float] = []
    session = None
    for lap in mine:
        context = lap.context
        if context.session_uid != session:
            session, balances = context.session_uid, []
        head = f"{_session(context)} lap {context.lap:>2} {_lap_time(context.lap_time_ms)}"
        if context.pit_lane:
            head += " (pit lane)"
        elif not lap.complete:
            head += " (partial)"
        energy = energy_map(lap, corners)
        if energy is None:
            print(f"{head}  (no battery data)")
            continue
        if not energy.simulated:
            print(f"{head}  (the game does not simulate the energy here)")
            continue
        print(head)
        line = []
        if energy.deployed_mj is not None:
            line.append(f"spent {energy.deployed_mj:.2f} MJ")
        if energy.harvested_mj is not None:
            line.append(f"recovered {energy.harvested_mj:.2f} MJ")
        if energy.battery_start_pct is not None and energy.battery_end_pct is not None:
            line.append(f"battery {energy.battery_start_pct:.0f}% -> {energy.battery_end_pct:.0f}%")
        print(f"    {', '.join(line)}")
        if energy.limit_reached_at_m is not None:
            print(f"    the 4 MJ allowance ran out at {energy.limit_reached_at_m:.0f} m")
        spending = sorted(energy.corners, key=lambda c: c.deployed_mj or 0.0, reverse=True)
        for corner in spending[: args.top]:
            text = f"    turn {corner.corner.label:<6} spent {corner.deployed_mj or 0.0:.2f} MJ"
            text += f", recovered {corner.harvested_mj or 0.0:.2f} MJ"
            overtake = corner.mode_m.get("overtake", 0.0)
            if overtake:
                text += f", overtake mode {overtake:.0f} m"
            print(text)
        flying = context.session_type in (SessionType.QUALIFYING, SessionType.TIME_TRIAL)
        for issue in issues(energy, flying=flying, balances=tuple(balances)):
            where = f"turn {issue.corner:<6} " if issue.corner else ""
            print(f"    ! {where}{ISSUE_TEXT[issue.kind].format(**issue.data)}")
        if clean(lap) and energy.balance_pct is not None:
            balances.append(energy.balance_pct)
        else:
            balances = []  # the trend counts laps in a row
    return EXIT_OK


CAUSE_TEXT = {
    "brakes_early": "brakes early",
    "overshoots": "brakes late, arrives too fast",
    "slow_apex": "slow in the middle",
    "late_throttle": "late on the throttle",
    "slow_exit": "slow exit",
    "line": "different line",
    "brakes_soft": "brakes softer",
    "lift": "lifts where the reference is flat out",
    "lockup": "locks a wheel under braking",
    "less_energy": "less electric energy out",
}
REFERENCE_TEXT = {
    "chosen": "the reference",
    "fastest": "the fastest lap",
    "session": "the best of the other cars, corner by corner",
    "progressive": "halfway to",
    "ideal": "your ideal lap",
    "best": "your best lap",
}


def _against(result) -> str:
    reference = result.reference
    kind = REFERENCE_TEXT.get(reference.kind, "the lap given")
    if reference.kind in ("chosen", "fastest", "progressive", "best", "lap"):
        kind += f" ({_describe(reference.laps[0].context, True)})"
    delta = "" if result.lap_delta_s is None else f" {result.lap_delta_s:+.3f} s"
    unlike = f"; differs in {', '.join(result.differences)}" if result.differences else ""
    return f"vs {kind}{delta}{unlike}"


def _mistake_line(mistake) -> str:
    """One mistake: where it started, what it cost until the lap was back on pace."""
    cause = CAUSE_TEXT.get(mistake.cause, "-") if mistake.cause else "-"
    detail = [f"{mistake.start_m:.0f}-{mistake.end_m:.0f} m"]
    if mistake.min_speed_kph is not None:
        detail.append(f"min {mistake.min_speed_kph:+.0f} km/h")
    if mistake.exit_speed_kph is not None:
        detail.append(f"exit {mistake.exit_speed_kph:+.0f} km/h")
    if len(mistake.corners) > 1:
        detail.append("carried through " + ", ".join(mistake.corners[1:]))
    return f"turn {mistake.corner:<6}{mistake.cost_s:+7.3f} s  {cause:<34} ({', '.join(detail)})"


def _item_line(item) -> str:
    """One corner, or one lift, with its time and what explains it."""
    result = item.result
    causes = ", ".join(CAUSE_TEXT[c] for c in item.causes) or "-"
    detail = []
    if item.is_lift and result.lift is not None:
        lift = result.lift
        detail.append(f"off throttle {lift.length_m:.0f} m from {lift.start_m:.0f} m")
    else:
        lap, ref = result.lap, result.reference
        if lap.brake_point_m is not None and ref.brake_point_m is not None:
            detail.append(f"brake {lap.brake_point_m - ref.brake_point_m:+.0f} m")
        pressure = (lap.brake_peak or 0.0) - (ref.brake_peak or 0.0)
        if lap.brake_peak is not None and ref.brake_peak is not None and abs(pressure) >= 0.05:
            detail.append(f"pressure {pressure * 100:+.0f}%")
        if lap.min_speed_kph is not None and ref.min_speed_kph is not None:
            detail.append(f"min {lap.min_speed_kph - ref.min_speed_kph:+.0f} km/h")
        if lap.throttle_on_m is not None and ref.throttle_on_m is not None:
            detail.append(f"throttle {lap.throttle_on_m - ref.throttle_on_m:+.0f} m")
    return f"turn {item.label:<6}{item.loss_s:+7.3f} s  {causes:<34} ({', '.join(detail)})"


def _session(context) -> str:
    return context.session_type.value if context.session_type else "?"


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
