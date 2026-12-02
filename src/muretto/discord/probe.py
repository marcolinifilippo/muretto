"""Technical probe for area 8: can a bot join a voice channel and speak, today?

Run it by hand (needs the ``discord`` extra and ``[discord]`` in config.toml)::

    uv run --extra discord --extra radio python -m muretto.discord.probe

It finds the voice channel where ``user_id`` is, joins it, says a test phrase and
leaves. Along the way it prints the timings that matter and, for comparison, plays the
same phrase on the local output. It never prints the token.

This file is a throwaway: it is replaced by the real implementation if the probe works.
"""

from __future__ import annotations

import argparse
import array
import asyncio
import ctypes.util
import io
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

PHRASE_IT = "Box box box. Questa è una prova della radio: mi senti in cuffia?"
FRAME_S = 0.020  # discord.py sends one 20 ms Opus frame at a time
OUT_RATE = 48_000


def to_discord_pcm(pcm: bytes, rate_hz: int, channels: int) -> bytes:
    """Signed 16-bit PCM at any rate, mono or stereo -> 48 kHz stereo (linear interpolation)."""
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % (2 * channels)])
    if sys.byteorder == "big":
        samples.byteswap()
    frames = len(samples) // channels
    if frames == 0:
        return b""
    left = samples[0::channels]
    right = samples[1::channels] if channels > 1 else left
    out_frames = int(frames * OUT_RATE / rate_hz)
    out = array.array("h", bytes(4 * out_frames))
    step = rate_hz / OUT_RATE
    for i in range(out_frames):
        pos = i * step
        j = int(pos)
        frac = pos - j
        k = min(j + 1, frames - 1)
        j = min(j, frames - 1)
        out[2 * i] = int(left[j] + (left[k] - left[j]) * frac)
        out[2 * i + 1] = int(right[j] + (right[k] - right[j]) * frac)
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def load_opus() -> str:
    """Make sure libopus is loaded. Returns a description, raises RuntimeError if missing."""
    import discord

    if discord.opus.is_loaded():
        return "libopus already loaded"
    candidates = [
        ctypes.util.find_library("opus"),
        "/opt/homebrew/lib/libopus.dylib",
        "/usr/local/lib/libopus.dylib",
        "opus.dll",
        "libopus-0.dll",
    ]
    for name in candidates:
        if not name:
            continue
        try:
            discord.opus.load_opus(name)
        except OSError:
            continue
        return f"libopus loaded from {name}"
    raise RuntimeError("libopus not found. On macOS install it with: brew install opus")


def read_settings(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        section = tomllib.load(handle).get("discord", {})
    token = section.get("token") or section.get("bot_token") or ""  # bot_token: old name
    missing = [
        key
        for key, value in (
            ("token", token),
            ("guild_id", section.get("guild_id")),
            ("user_id", section.get("user_id")),
        )
        if not value
    ]
    if missing:
        raise SystemExit(f"[discord] in {path} is missing: {', '.join(missing)}")
    return {
        "token": str(token),
        "guild_id": int(section["guild_id"]),
        "user_id": int(section["user_id"]),
    }


def patch_dave_transitions() -> None:
    """Experiment: discord.py 2.7.1 never tells davey about a transition.

    davey documents ``prepare_transition`` after a welcome/commit and ``execute_transition``
    when the server says so; without them the session may stay not ready.
    """
    from discord.voice_state import VoiceConnectionState

    original = VoiceConnectionState._execute_transition

    async def patched(self: Any, transition_id: int) -> None:
        version = self.dave_pending_transitions.get(transition_id)
        session = self.dave_session
        if session is not None and version is not None:
            session.prepare_transition(transition_id, version)
            executed = session.execute_transition(transition_id)
            print(f"davey execute_transition({transition_id}) -> {executed}")
        await original(self, transition_id)

    VoiceConnectionState._execute_transition = patched  # type: ignore[method-assign]


def synthesize(text: str) -> Any:
    from muretto.radio.speech import system_voice

    return system_voice({"it": "", "en": ""}).synthesize(text, "it")


def play_local(clip: Any) -> float:
    """Play on the local output; returns the seconds ``play`` took beyond the clip length."""
    from muretto.radio.output import LocalOutput

    output = LocalOutput("")
    started = time.perf_counter()
    output.play(clip)
    return time.perf_counter() - started - clip.duration_s


async def run(settings: dict[str, Any], clip: Any, skip_local: bool) -> int:
    import discord

    print(f"python {sys.version.split()[0]}, discord.py {discord.__version__}")
    try:
        import davey

        print(f"davey (DAVE) {getattr(davey, '__version__', 'installed')}")
    except ImportError:
        print("davey NOT installed: the channel will probably refuse the connection")
    print(load_opus())

    intents = discord.Intents.none()
    intents.guilds = True
    intents.voice_states = True  # not privileged: no portal switch needed
    client = discord.Client(intents=intents)
    ready = asyncio.Event()

    @client.event
    async def on_ready() -> None:
        ready.set()

    t0 = time.perf_counter()
    login = asyncio.create_task(client.start(settings["token"]))
    try:
        await asyncio.wait_for(ready.wait(), 30)
    except TimeoutError:
        print("FAIL: gateway did not become ready in 30 s")
        login.cancel()
        return 1
    print(f"gateway ready in {time.perf_counter() - t0:.2f} s as {client.user}")

    guild = client.get_guild(settings["guild_id"])
    if guild is None:
        print(f"FAIL: the bot is not in guild {settings['guild_id']} (invite it first)")
        await client.close()
        return 1
    channel = next((c for c in guild.voice_channels if settings["user_id"] in c.voice_states), None)
    if channel is None:
        print("FAIL: user_id is not in any voice channel of the guild. Join one and rerun.")
        await client.close()
        return 1
    print(f"found you in voice channel {channel.name!r}")
    perms = channel.permissions_for(guild.me)
    print(f"bot permissions here: connect={perms.connect} speak={perms.speak}")
    if not perms.speak:
        print("FAIL: the bot lacks the Speak permission on this channel")
        await client.close()
        return 1

    pcm = to_discord_pcm(clip.pcm, clip.sample_rate_hz, clip.channels)
    first_frame: list[float] = []

    class TimedPCM(discord.PCMAudio):
        def read(self) -> bytes:
            if not first_frame:
                first_frame.append(time.perf_counter())
            return super().read()

    code = 0
    voice = None
    try:
        t = time.perf_counter()
        voice = await channel.connect(timeout=30, reconnect=False)
        print(f"voice connected in {time.perf_counter() - t:.2f} s")
        # Until the DAVE (end-to-end encryption) session is ready discord.py sends the
        # frames unencrypted and Discord drops them: wait for it before speaking.
        connection = getattr(voice, "_connection", None)  # private, probe only
        t = time.perf_counter()
        while connection is not None and not connection.can_encrypt:
            if time.perf_counter() - t > 10:
                break
            await asyncio.sleep(0.05)
        if connection is not None:
            session = connection.dave_session
            print(
                f"DAVE after {time.perf_counter() - t:.2f} s: "
                f"protocol_version={connection.dave_protocol_version} "
                f"session={'yes' if session else 'no'} "
                f"ready={getattr(session, 'ready', None)} "
                f"status={getattr(session, 'status', None)} "
                f"epoch={getattr(session, 'epoch', None)} "
                f"can_encrypt={connection.can_encrypt} "
                f"mode={connection.mode}"
            )
            if session is not None:
                print(f"privacy code: {getattr(session, 'voice_privacy_code', None)!r}")
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        t_play = time.perf_counter()
        voice.play(TimedPCM(io.BytesIO(pcm)), after=lambda _e: loop.call_soon_threadsafe(done.set))
        await asyncio.wait_for(done.wait(), clip.duration_s + 10)
        t_end = time.perf_counter()
        print(f"play() -> first frame sent: {(first_frame[0] - t_play) * 1000:.0f} ms")
        print(
            f"clip {clip.duration_s:.2f} s, discord play took {t_end - t_play:.2f} s "
            f"(overhead {(t_end - t_play - clip.duration_s) * 1000:.0f} ms)"
        )
        latency = getattr(voice, "average_latency", None)
        if latency is not None:
            print(f"voice websocket round trip (average): {latency * 1000:.0f} ms")
    except Exception as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}")
        code = 1
    finally:
        if voice is not None:
            await voice.disconnect(force=True)
        await client.close()

    if code == 0 and not skip_local:
        input("\nNow the same phrase on the local output. Press Enter... ")
        print(f"local play overhead: {play_local(clip) * 1000:.0f} ms beyond the clip length")
    return code


def main() -> None:
    parser = argparse.ArgumentParser(description="Discord voice probe (area 8)")
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    parser.add_argument("--text", default=PHRASE_IT)
    parser.add_argument("--debug", action="store_true", help="log the DAVE handshake lines")
    parser.add_argument(
        "--dave-fix",
        action="store_true",
        help="experiment: also call davey's prepare/execute_transition (discord.py 2.7.1 does not)",
    )
    parser.add_argument("--skip-local", action="store_true", help="do not play locally after")
    args = parser.parse_args()
    if args.debug:
        import logging

        class DaveOnly(logging.Filter):
            """Pass only short DAVE/MLS lines: the gateway's debug log can carry the token."""

            KEYWORDS = ("dave", "mls", "epoch", "transition", "commit", "welcome", "proposal")

            def filter(self, record: logging.LogRecord) -> bool:
                text = record.getMessage()
                return (
                    len(text) < 300
                    and "token" not in text.lower()
                    and any(word in text.lower() for word in self.KEYWORDS)
                )

        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(name)s %(message)s"))
        handler.addFilter(DaveOnly())
        for name in ("discord.gateway", "discord.voice_state", "discord.voice_client"):
            logger = logging.getLogger(name)
            logger.addHandler(handler)
            logger.setLevel(logging.DEBUG)
            logger.propagate = False  # keep the unfiltered lines away from other handlers
    if args.dave_fix:
        patch_dave_transitions()
    settings = read_settings(args.config)
    raise SystemExit(asyncio.run(run(settings, synthesize(args.text), args.skip_local)))


if __name__ == "__main__":
    main()
