"""Entry point the panel uses to run ``muretto run`` as a child process.

    python -m muretto.panel.launcher CONFIG

Reads standard input: the line ``reload`` makes ``run`` read the ``[aids]`` settings
again; ``calibrate on`` and ``calibrate off`` start and end the braking beep calibration;
``landmarks on`` and ``landmarks off`` start and end marking the braking boards;
``voice reload`` changes the engineer's voice and speed; ``beep test`` plays a countdown of
three beeps now; ``discord retry`` tries Discord again;
the line ``stop``, or the end of the input (the panel is gone), interrupts ``run`` as
Ctrl+C would, so it stops cleanly and writes its report. This works the same on macOS
and Windows, where there is no gentle signal to send.
"""

from __future__ import annotations

import _thread
import signal
import sys
import threading


def _watch_stdin() -> None:
    for line in sys.stdin:
        command = line.strip()
        if command == "stop":
            break
        if command == "reload":
            from muretto.aids.module import request_reload

            request_reload()
        elif command == "voice reload":
            from muretto.radio.module import request_voice_reload

            request_voice_reload()
        elif command in ("calibrate on", "calibrate off"):
            from muretto.aids.module import request_calibration

            request_calibration(command.endswith("on"))
        elif command in ("landmarks on", "landmarks off"):
            from muretto.aids.module import request_landmarks

            request_landmarks(command.endswith("on"))
        elif command == "beep test":
            from muretto.aids.module import request_test_beeps

            request_test_beeps()
        elif command == "discord retry":
            from muretto.discord.output import active_output

            output = active_output()
            if output is not None:
                output.retry()
    _thread.interrupt_main()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    from muretto import cli

    # A process started in the background of a shell inherits an ignored SIGINT, and then
    # the interrupt below would do nothing. Make sure it is delivered.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    threading.Thread(target=_watch_stdin, daemon=True, name="panel-stop").start()
    command = ["--config", args[0], "run"] if args else ["run"]
    try:
        return cli.main(command)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
