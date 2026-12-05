"""Build the track outlines of the minimap from bacinger/f1-circuits (MIT).

Run it by hand, once (or when a track changes); the result is committed::

    uv run --with numpy python tools/build_outlines.py --laps ~/Developer/muretto/laps

For every track of the game it takes the GeoJSON of the circuit, works out where the lap
starts and which way it runs, and writes ``src/muretto/coach/data/outlines/<track>.json``:
``N`` points, point ``j`` being where the car is after ``j / N`` of the lap. At run time
the minimap puts a car on the outline from its lap distance alone (``distance / length``),
so the coordinates of the game never have to be lined up with the map.

How the start and the direction are found, and checked:

1. **With a recorded lap** (the ``laps/`` folder, not in git): the lap is a closed curve in
   the game's x, z. The GeoJSON curve is matched to it over every start, both directions
   and both mirrors (a circular cross-correlation of the two shapes); the best fit gives
   the start line and the direction. Then every point of the lap is matched to the nearest
   point of the GeoJSON line, which gives the small stretches and squeezes between the
   game's metres and the map's: that is the warp kept in the file.
2. **With the official corner numbers** (``coach/data/corners.json``, distance from the
   start line): the curvature of the outline must peak at each of them. This is the check
   that does not use the game at all, and it is what the report prints for every track.

A reversed layout (Silverstone, Austria, Zandvoort in the game) is the same drawing run the
other way from the same line.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
DATA = REPO / "src" / "muretto" / "coach" / "data"
RAW = "https://raw.githubusercontent.com/bacinger/f1-circuits/master/circuits/{id}.geojson"
POINTS = 400  # points in a file: one every 12-17 m
FORMAT = 1

# The game's tracks (``telemetry/gamedata.py::TRACKS``) and the circuit of the source.
CIRCUITS = {
    "melbourne": "au-1953",
    "shanghai": "cn-2004",
    "sakhir": "bh-2002",
    "catalunya": "es-1991",
    "monaco": "mc-1929",
    "montreal": "ca-1978",
    "silverstone": "gb-1948",
    "hungaroring": "hu-1986",
    "spa": "be-1925",
    "monza": "it-1922",
    "singapore": "sg-2008",
    "suzuka": "jp-1962",
    "abu-dhabi": "ae-2009",
    "texas": "us-2012",
    "brazil": "br-1940",
    "austria": "at-1969",
    "mexico": "mx-1962",
    "baku": "az-2016",
    "zandvoort": "nl-1948",
    "imola": "it-1953",
    "jeddah": "sa-2021",
    "miami": "us-2022",
    "las-vegas": "us-2023",
    "losail": "qa-2004",
}
# Folder name in corners.json ("tracks" key) for each track.
GAME_NAMES = {
    "abu-dhabi": "Abu Dhabi",
    "las-vegas": "Las Vegas",
}
# The reversed layouts: same drawing, run the other way from the same line.
REVERSED = {"silverstone": "silverstone-reverse", "austria": "austria-reverse",
            "zandvoort": "zandvoort-reverse"}  # fmt: skip


def fetch(circuit: str, cache: Path) -> dict:
    path = cache / f"{circuit}.geojson"
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(RAW.format(id=circuit), timeout=30) as response:
            path.write_bytes(response.read())
    return json.loads(path.read_text(encoding="utf-8"))


def project(coords: list[list[float]]) -> np.ndarray:
    """Longitude, latitude to metres: x east, y north (a flat map is exact enough here)."""
    lon = np.array([c[0] for c in coords])
    lat = np.array([c[1] for c in coords])
    lat0 = lat.mean()
    x = (lon - lon.mean()) * math.cos(math.radians(lat0)) * 111_320.0
    y = (lat - lat0) * 110_540.0
    return np.column_stack([x, y])


def resample_closed(points: np.ndarray, count: int) -> tuple[np.ndarray, float]:
    """``count`` points at equal steps along the closed curve, starting at its first point."""
    closed = np.vstack([points, points[:1]])
    seg = np.hypot(*np.diff(closed, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = cum[-1]
    s = np.linspace(0, total, count, endpoint=False)
    return np.column_stack(
        [np.interp(s, cum, closed[:, 0]), np.interp(s, cum, closed[:, 1])]
    ), total


def as_complex(points: np.ndarray) -> np.ndarray:
    return points[:, 0] + 1j * points[:, 1]


def best_shift(game: np.ndarray, source: np.ndarray) -> tuple[float, int, complex]:
    """The shift k that makes ``source[(i + k) % n]`` best match ``game[i]`` (a similarity
    transform in between). Returns (relative residual, k, transform ``c`` with
    source ~ c * game_centered + source_centre)."""
    a = as_complex(game)
    b = as_complex(source)
    a = a - a.mean()
    b = b - b.mean()
    # corr[k] = sum_i conj(a[i]) * b[(i + k) % n]
    corr = np.fft.ifft(np.fft.fft(b) * np.conj(np.fft.fft(a)))
    power_a, power_b = float(np.sum(np.abs(a) ** 2)), float(np.sum(np.abs(b) ** 2))
    residual = (power_b - np.abs(corr) ** 2 / power_a) / power_b
    k = int(np.argmin(residual))
    return float(residual[k]), k, complex(corr[k] / power_a)


def recorded_lap(recordings: Path, name: str) -> tuple[np.ndarray, np.ndarray, float, str] | None:
    """A lap with positions from the session recordings (``recordings/*.murec.gz``)."""
    sys.path.insert(0, str(REPO / "src"))
    from muretto.coach.fit import mend
    from muretto.telemetry.laps import traces_from_recording

    best = None
    for path in sorted(recordings.glob("*.murec.gz")):
        try:
            traces = list(traces_from_recording(path))
        except Exception:  # an old or foreign file: not for us
            continue
        for trace in traces:
            if (trace.context.track_name or "").lower().replace(" ", "-") != name or not trace.x_m:
                continue
            present = sum(1 for v in trace.x_m if v is not None) / len(trace.x_m)
            if present > 0.97 and trace.context.is_player and (best is None or present > best[0]):
                best = (present, f"{path.name} lap {trace.context.lap}", trace)
    if best is None:
        return None
    trace = mend(best[2])
    pts = [
        (d, x, z)
        for d, x, z in zip(trace.distance_m, trace.x_m, trace.z_m, strict=True)
        if x is not None
    ]
    d = np.array([p[0] for p in pts])
    xz = np.array([[p[1], p[2]] for p in pts])
    return d, xz, float(trace.distance_m[-1] + trace.step_m), best[1]


def game_lap(laps: Path, folder: str) -> tuple[np.ndarray, np.ndarray, float, str] | None:
    """(x, z) of one recorded lap with its lap distances, or None."""
    sys.path.insert(0, str(REPO / "src"))
    from muretto.coach.fit import mend
    from muretto.coach.library import LapLibrary

    library = LapLibrary(laps)
    best = None
    for entry, trace in library.laps(folder):
        if "imported" in entry.path.name or not trace.x_m:
            continue
        present = sum(1 for v in trace.x_m if v is not None) / len(trace.x_m)
        if present > 0.97 and (best is None or present > best[0]):
            best = (present, entry.path.name, trace)
    if best is None:
        return None
    trace = mend(best[2])
    pts = [
        (d, x, z)
        for d, x, z in zip(trace.distance_m, trace.x_m, trace.z_m, strict=True)
        if x is not None
    ]
    d = np.array([p[0] for p in pts])
    xz = np.array([[p[1], p[2]] for p in pts])
    return d, xz, float(trace.distance_m[-1] + trace.step_m), best[1]


def arclength(points: np.ndarray, closed: bool = True) -> np.ndarray:
    pts = np.vstack([points, points[:1]]) if closed else points
    seg = np.hypot(*np.diff(pts, axis=0).T)
    return np.concatenate([[0.0], np.cumsum(seg)])


def point_at(points: np.ndarray, cum: np.ndarray, s: np.ndarray) -> np.ndarray:
    closed = np.vstack([points, points[:1]])
    s = np.mod(s, cum[-1])
    return np.column_stack([np.interp(s, cum, closed[:, 0]), np.interp(s, cum, closed[:, 1])])


def align_with_lap(source: np.ndarray, lap_d: np.ndarray, lap_xz: np.ndarray, lap_len: float):
    """Where the lap starts on the source curve, which way it runs, and the warp.

    Returns (source curve in lap direction starting at the line, warp ``s(d)`` in metres
    along that curve for each lap distance, residuals in metres)."""
    dense, _ = resample_closed(source, 4000)
    n = 600
    game, _ = resample_closed(lap_xz, n)
    best = None
    for mirror in (1, -1):
        g = game * np.array([1, mirror])
        for direction in (1, -1):
            candidate = dense[::-1] if direction == -1 else dense
            coarse, _ = resample_closed(candidate, n)
            # Resampling a reversed curve starts at its first point: all the starts are tried.
            residual, k, c = best_shift(g, coarse)
            if best is None or residual < best[0]:
                best = (residual, mirror, direction, k, c)
    residual, mirror, direction, k, c = best
    curve = dense[::-1] if direction == -1 else dense
    curve = np.roll(curve, -round(k / n * len(curve)), axis=0)  # start at the line
    # Move the lap onto the source frame, then follow it with the nearest source points.
    a = as_complex(lap_xz * np.array([1, mirror]))
    centre_a = a.mean()
    b = as_complex(resample_closed(curve, n)[0])
    moved = c * (a - centre_a) + b.mean()
    moved_xy = np.column_stack([moved.real, moved.imag])
    cum = arclength(curve)
    total = cum[-1]
    # For each lap point, the nearest point of the curve among those near where the plain
    # proportion (d / length) says it should be: the lap may be a few percent longer.
    s_guess = lap_d / lap_len * total
    s_raw = np.zeros(len(lap_d))
    err = np.zeros(len(lap_d))
    window = 0.08 * total
    for i, (p, guess) in enumerate(zip(moved_xy, s_guess, strict=True)):
        offsets = np.linspace(-window, window, 400)
        probes = point_at(curve, cum, guess + offsets)
        j = int(np.argmin(np.hypot(*(probes - p).T)))
        s_raw[i] = guess + offsets[j]
        err[i] = float(np.hypot(*(probes[j] - p)))
    s = np.maximum.accumulate(s_raw)
    kernel = np.ones(11) / 11
    padded = np.concatenate([np.full(5, s[0]), s, np.full(5, s[-1])])
    s = np.maximum.accumulate(np.convolve(padded, kernel, mode="valid"))
    return curve, s, err, mirror, direction


def align_with_corners(source: np.ndarray, corners: list[tuple[str, int]], official_len: float):
    """Start and direction from the official corner distances alone (no lap of the game):
    the start is where, running from it, the curve bends most at each of the distances.
    Returns (curve in lap direction from the line, direction, score in degrees per corner)."""
    dense, _ = resample_closed(source, 4000)
    best = None
    for direction in (1, -1):
        curve = dense[::-1] if direction == -1 else dense
        total = arclength(curve)[-1]
        step = total / len(curve)
        nxt = np.roll(curve, -1, axis=0)
        heading = np.arctan2(nxt[:, 1] - curve[:, 1], nxt[:, 0] - curve[:, 0])
        reach = max(1, round(40 / step))
        turn = np.abs((np.roll(heading, -reach) - np.roll(heading, reach) + math.pi)
                      % (2 * math.pi) - math.pi)  # fmt: skip
        slack = round(25 / step)
        peak = np.max([np.roll(turn, k) for k in range(-slack, slack + 1)], axis=0)
        offsets = [round(d / official_len * total / step) for _, d in corners]
        score = np.zeros(len(curve))
        for off in offsets:
            score += np.roll(peak, -off)  # score[t] += peak[(t + off) % n]
        t = int(np.argmax(score))
        value = math.degrees(float(score[t])) / len(corners)
        if best is None or value > best[2]:
            best = (np.roll(curve, -t, axis=0), direction, value)
    return best


def start_gap(a: np.ndarray, b: np.ndarray) -> float:
    """How far apart (metres, along the curve) two lap starts of the same curve are."""
    cum = arclength(b)
    i = int(np.argmin(np.hypot(*(b - a[0]).T)))
    gap = cum[i]
    return float(min(gap, cum[-1] - gap))


def outline_from(curve: np.ndarray, lap_d: np.ndarray, s: np.ndarray, lap_len: float) -> np.ndarray:
    """``POINTS`` points of the curve, point j where the car is after j / POINTS of the lap."""
    cum = arclength(curve)
    fractions = np.arange(POINTS) / POINTS
    s_at = np.interp(fractions * lap_len, lap_d, s)
    return point_at(curve, cum, s_at)


def curvature_report(outline: np.ndarray, length_m: float, corners: list[tuple[str, int]],
                     official_len: float) -> tuple[int, int, list[tuple[str, float]]]:  # fmt: skip
    """How many official corners have a bend of at least 20 degrees within 70 m of their
    distance (the distance of the source is scaled to the length of the lap). Nothing of
    the game is used: only the outline and the numbers of the source."""
    step = length_m / POINTS
    nxt = np.roll(outline, -1, axis=0)
    heading = np.arctan2(nxt[:, 1] - outline[:, 1], nxt[:, 0] - outline[:, 0])
    reach = max(1, round(40 / step))
    ahead, behind = np.roll(heading, -reach), np.roll(heading, reach)
    turn = np.abs((ahead - behind + math.pi) % (2 * math.pi) - math.pi)  # wrapped difference
    found, total, detail = 0, 0, []
    for label, distance in corners:
        centre = distance / official_len * length_m
        lo, hi = int((centre - 70) / step), int((centre + 70) / step)
        peak = max(float(turn[i % POINTS]) for i in range(lo, hi + 1))
        total += 1
        found += peak >= math.radians(20)
        detail.append((label, math.degrees(peak)))
    return found, total, detail


def lap_length(laps: Path, folder: str) -> float | None:
    """The length of the lap in the game's metres, from any lap of the track (imported ones
    have no positions but they have the distance)."""
    sys.path.insert(0, str(REPO / "src"))
    from muretto.coach.library import LapLibrary

    for _entry, trace in LapLibrary(laps).laps(folder):
        return float(trace.distance_m[-1] + trace.step_m)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--laps", type=Path, required=True, help="the laps/ folder")
    parser.add_argument("--recordings", type=Path, help="the recordings/ folder")
    parser.add_argument("--cache", type=Path, default=Path(".cache-f1-circuits"))
    parser.add_argument("--only", nargs="*", help="track folders to build (default: all)")
    args = parser.parse_args()

    corners_file = json.loads((DATA / "corners.json").read_text(encoding="utf-8"))["tracks"]
    out_dir = DATA / "outlines"
    out_dir.mkdir(exist_ok=True)
    print(f"{'track':12} {'lap_m':>6} {'err50':>6} {'err95':>6} {'errmax':>6} {'corners':>8} "
          f"{'check_gap':>10}  how")  # fmt: skip
    failures = 0
    for folder, circuit in CIRCUITS.items():
        if args.only and folder not in args.only:
            continue
        feature = fetch(circuit, args.cache)["features"][0]
        source = project(feature["geometry"]["coordinates"])
        if np.allclose(source[0], source[-1]):
            source = source[:-1]
        name = GAME_NAMES.get(folder, folder.title())
        entry = corners_file.get(name) or corners_file.get(folder.title())
        official = [(c[0], c[1]) for c in entry["corners"]] if entry else []
        official_len = float(entry["length_m"]) if entry else 0.0
        recorded = game_lap(args.laps, folder)
        if recorded is None and args.recordings is not None:
            recorded = recorded_lap(args.recordings, folder)
        by_corners = align_with_corners(source, official, official_len) if official else None
        if recorded is not None:
            lap_d, lap_xz, lap_len, lap_name = recorded
            curve, s, err, mirror, direction = align_with_lap(source, lap_d, lap_xz, lap_len)
            how = f"lap {lap_name[:28]} mirror {mirror:+d} dir {direction:+d}"
            if by_corners is not None:
                gap = (
                    start_gap(curve, by_corners[0]) if by_corners[1] == direction else float("inf")
                )
                check = f"{gap:10.0f}"
            else:
                check = f"{'-':>10}"
        else:
            if by_corners is None:
                print(f"{folder:12} nothing to align with: not built")
                failures += 1
                continue
            lap_len = lap_length(args.laps, folder) or official_len
            lap_d = np.arange(0, lap_len, 5.0)
            curve = by_corners[0]
            s = lap_d / lap_len * arclength(curve)[-1]  # no lap to warp with: a straight scale
            err = np.full(1, float("nan"))
            lap_name = "official corner distances"
            how = f"corners only, dir {by_corners[1]:+d}, {by_corners[2]:.0f} deg per corner"
            check = f"{'-':>10}"
        outline = outline_from(curve, lap_d, s, lap_len)
        found, total, _ = curvature_report(outline, lap_len, official, official_len or lap_len)
        print(f"{folder:12} {lap_len:6.0f} {float(np.percentile(err, 50)):6.1f} "
              f"{float(np.percentile(err, 95)):6.1f} {float(np.nanmax(err)):6.1f} "
              f"{found:>3}/{total:<4} {check}  {how}")  # fmt: skip
        record = {
            "format": FORMAT,
            "track": name,
            "folder": folder,
            "source": f"bacinger/f1-circuits circuits/{circuit}.geojson (MIT)",
            "source_length_m": feature["properties"].get("length"),
            "game_length_m": round(lap_len),
            "aligned_with": lap_name,
            "points": [[round(float(x), 1), round(float(y), 1)] for x, y in outline],
        }
        (out_dir / f"{folder}.json").write_text(
            json.dumps(record, separators=(",", ":")) + "\n", encoding="utf-8"
        )
        if folder in REVERSED:
            # Same line, other way: the car is where the forward lap is at 1 - fraction.
            back = [outline[0]] + [outline[POINTS - j] for j in range(1, POINTS)]
            flipped = [[round(float(x), 1), round(float(y), 1)] for x, y in back]
            rev = dict(record, folder=REVERSED[folder], track=name + " (reverse)", points=flipped)
            (out_dir / f"{REVERSED[folder]}.json").write_text(
                json.dumps(rev, separators=(",", ":")) + "\n", encoding="utf-8"
            )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
