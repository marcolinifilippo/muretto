"""``muretto mic devices`` and ``muretto mic test``."""

from __future__ import annotations

import argparse
import sys
import time

from muretto.core.config import ConfigError, load_config

from .config import ConversationConfig
from .mic import LocalMic, MicError, list_input_devices

EXIT_OK = 0
EXIT_FAILED = 1
# The eval asks many questions in a row: it runs on a key of its own, from this variable
# (one per provider: MURETTO_EVAL_GROQ_KEY, MURETTO_EVAL_GEMINI_KEY), so it cannot use up the
# day's requests of the key the game uses. Without it, the key of config.toml, after a yes.
EVAL_KEY_ENV = "MURETTO_EVAL_{name}_KEY"
EVAL_PAUSE_S = 20.0


def register(subparsers: argparse._SubParsersAction) -> None:
    mic = subparsers.add_parser("mic", help="List and test microphones")
    commands = mic.add_subparsers(dest="mic_command", metavar="command", required=True)

    devices = commands.add_parser("devices", help="List the microphones of this computer")
    devices.set_defaults(func=cmd_devices)

    test = commands.add_parser("test", help="Record a few seconds and play them back")
    test.add_argument(
        "--device", default=None, help="microphone to use instead of the configured one"
    )
    test.add_argument("--seconds", type=float, default=4.0, help="how long to record (default 4)")
    test.set_defaults(func=cmd_test)

    ask = subparsers.add_parser(
        "ask", help="Ask the engineer a written question, or run the test questions"
    )
    ask.add_argument("question", nargs="+", help='the question, or "eval" for the test questions')
    ask.add_argument(
        "--provider", default=None, help="use only this provider (groq, gemini, ollama)"
    )
    ask.add_argument("--model", default=None, help="model name instead of the configured one")
    ask.add_argument(
        "--reasoning-effort", default=None, choices=("low", "medium", "high"),
        help="for reasoning models (gpt-oss): how much they think before answering",
    )  # fmt: skip
    ask.add_argument(
        "--pause", type=float, default=EVAL_PAUSE_S,
        help="eval: seconds to wait after each model question (Groq allows 8000 tokens a "
        f"minute; default {EVAL_PAUSE_S:.0f})",
    )  # fmt: skip
    ask.add_argument(
        "--all",
        action="store_true",
        help="eval: every case (82 questions, a good part of a day's free requests); "
        "the default is the short run of the cases marked smoke",
    )
    ask.add_argument(
        "--use-game-key",
        action="store_true",
        help=f"eval: use the key of config.toml, the one the game uses, without asking "
        f"(otherwise set {EVAL_KEY_ENV.format(name='GROQ')} for a key of its own)",
    )
    ask.add_argument(
        "--no-tools", action="store_true", help="eval: do not offer the tools to the model"
    )
    ask.add_argument(
        "--match", action="append", default=[],
        help="eval: only the cases whose question contains this text (repeat for several)",
    )  # fmt: skip
    ask.set_defaults(func=cmd_ask)


def cmd_devices(_: argparse.Namespace) -> int:
    try:
        devices = list_input_devices()
    except MicError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if not devices:
        print("No microphone found.")
        return EXIT_FAILED
    for device in devices:
        mark = "  (default)" if device.is_default else ""
        print(f"{device.index:3}  {device.name}{mark}")
    print('\nSet one in config.toml, section [conversation]: input_device = "<name>"')
    return EXIT_OK


def level_dbfs(pcm: bytes) -> float | None:
    """Peak level in dBFS, ``None`` for silence or no audio."""
    import math
    import struct

    count = len(pcm) // 2
    if not count:
        return None
    peak = max(abs(v) for v in struct.unpack(f"<{count}h", pcm[: count * 2]))
    return 20 * math.log10(peak / 32768) if peak else None


def cmd_test(args: argparse.Namespace) -> int:
    from muretto.radio.config import AudioConfig
    from muretto.radio.output import AudioDeviceError, LocalOutput

    try:
        config = load_config(args.config)
        conv = config.section("conversation", ConversationConfig)
        audio = config.section("audio", AudioConfig)
        mic = LocalMic(conv.input_device if args.device is None else args.device)
        output = LocalOutput(audio.output_device)
        print(f"Microphone: {mic.device_name}. Speak now for {args.seconds:.0f} seconds...")
        mic.start()
        time.sleep(args.seconds)
        clip = mic.stop()
        try:
            mic.close()
        except MicError as exc:  # a hung CoreAudio: the recording is still good
            print(f"Warning: {exc}", file=sys.stderr)
        peak = level_dbfs(clip.pcm)
        shown = "silence" if peak is None else f"{peak:.0f} dBFS"
        print(f"Recorded {clip.duration_s:.1f} s, peak {shown}. Playing it back...")
        if peak is not None and peak < -30:
            print("Very quiet: move closer or pick another microphone.")
        output.play(clip)
    except (ConfigError, MicError, AudioDeviceError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


def _eval_keys() -> dict[str, str]:
    """The eval keys set in the environment, by provider name."""
    import os

    from .config import DEFAULT_BASE_URLS

    found = {}
    for name in DEFAULT_BASE_URLS:
        value = os.environ.get(EVAL_KEY_ENV.format(name=name.upper()), "").strip()
        if value:
            found[name] = value
    return found


def _confirm_game_key(args, providers) -> bool:
    """The eval is about to use the key of config.toml: ask, unless told it is fine."""
    if args.use_game_key:
        return True
    names = ", ".join(sorted({p.name for p in providers if p.api_key}))
    if not names:
        return True  # no key to spend (a local model)
    variables = " or ".join(EVAL_KEY_ENV.format(name=n.upper()) for n in names.split(", "))
    print(
        f"The eval would use the key of config.toml for {names}: the one the game uses, "
        f"and its requests of the day are shared.\nSet {variables} to give it a key of its "
        "own, or pass --use-game-key.",
        file=sys.stderr,
    )
    if not sys.stdin.isatty():
        return False
    return input("Use the game's key anyway? [y/N] ").strip().lower() in (
        "y",
        "yes",
        "s",
        "si",
        "sì",
    )


def _client(config, provider, model, reasoning_effort=None, keys=None):
    import dataclasses

    from .config import LLMConfig, load_providers
    from .llm import ChainClient
    from .usage import UsageCounter

    llm = config.section("llm", LLMConfig)
    if provider:
        llm = dataclasses.replace(llm, chain=[provider])
    if model:  # before loading: a provider without a model would be skipped
        tables = {name: {**getattr(llm, name), "model": model} for name in llm.chain}
        llm = dataclasses.replace(llm, **tables)
    providers, skipped = load_providers(llm, config)
    if reasoning_effort:
        providers = [dataclasses.replace(p, reasoning_effort=reasoning_effort) for p in providers]
    usage_file = llm.usage_file
    if keys:  # the eval's own keys: spent on their own, counted apart
        providers = [dataclasses.replace(p, api_key=keys.get(p.name, p.api_key)) for p in providers]
        usage_file = f"{usage_file}.eval"
    for reason in skipped:
        print(f"Skipped {reason}")
    usage = UsageCounter(usage_file, {p.name: p.daily_requests for p in providers})
    return ChainClient(providers, llm.timeout_s, usage), usage


def cmd_ask(args: argparse.Namespace) -> int:
    from . import evals

    evaluating = args.question == ["eval"]
    keys = _eval_keys() if evaluating else {}
    try:
        config = load_config(args.config)
        lang = config.driver.language
        client, usage = _client(config, args.provider, args.model, args.reasoning_effort, keys)
    except (ConfigError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if evaluating:
        spent = [p for p in client._providers if p.name not in keys]
        if spent and not _confirm_game_key(args, spent):
            print("Eval not run.", file=sys.stderr)
            return EXIT_FAILED
    words = args.question
    if words != ["eval"]:
        case = evals.Case(question=" ".join(words))
        result = evals.run_case(case, client, lang)
        print(_describe(result))
        if result.ok is None or not result.answer:
            print(result.detail)
        return EXIT_OK if result.answer else EXIT_FAILED
    cases = evals.load_cases(lang)
    if not args.all and not args.match:
        cases = [c for c in cases if c.smoke]
        print(f"Short run: {len(cases)} questions, {args.pause:.0f} s apart (--all for every one)")
    if args.match:
        cases = [c for c in cases if any(m.casefold() in c.question.casefold() for m in args.match)]
    results = []
    for number, case in enumerate(cases):
        result = evals.run_case(case, client, lang, tools=not args.no_tools)
        results.append(result)
        if args.pause and result.provider is not None and number < len(cases) - 1:
            time.sleep(args.pause)
    for result in results:
        mark = {True: "PASS", False: "FAIL", None: "SKIP"}[result.ok]
        print(f"{mark}  {result.case.question}")
        print(f"      {_describe(result)}")
        if result.detail and result.ok is not True:
            print(f"      -> {result.detail}")
    passed = sum(r.ok is True for r in results)
    failed = sum(r.ok is False for r in results)
    skipped = sum(r.ok is None for r in results)
    timed = [r.seconds for r in results if r.provider is not None and r.seconds]
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    spent = [r.tokens for r in results if r.tokens]
    if spent:
        cached = sum(r.cached_tokens for r in results)
        print(
            f"Tokens per question: mean {sum(spent) // len(spent)}, max {max(spent)}; "
            f"{cached} prompt tokens served from the cache"
        )
    if timed:
        timed.sort()
        print(
            f"First piece of answer: median {timed[len(timed) // 2]:.2f} s, max {timed[-1]:.2f} s"
        )
    for name, entry in usage.today().items():
        limit = entry.get("reported_limit")
        left = entry.get("reported_remaining")
        reported = f", provider reports {left} of {limit} left" if limit is not None else ""
        print(f"{name} today: {entry['requests']} requests, {entry['tokens']} tokens{reported}")
    return EXIT_OK if failed == 0 else EXIT_FAILED


def _describe(result) -> str:
    where = result.provider or "-"
    timing = f", {result.seconds:.2f} s" if result.seconds else ""
    tools = f", tools: {' '.join(result.tools)}" if result.tools else ""
    tokens = f", {result.tokens} tokens" if result.tokens else ""
    if result.prompt_tokens:
        tokens += f" (prompt {result.prompt_tokens}, cached {result.cached_tokens})"
    return f"[{where}{timing}{tools}{tokens}] {result.answer or '(no answer)'}"
