"""Who is holding the telemetry UDP port, so the panel can say it in plain words."""

from __future__ import annotations

import socket
import subprocess
import sys
from collections.abc import Callable

Runner = Callable[[list[str]], str]


def port_free(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((host, port))
    except OSError:
        return False
    return True


def _run(command: list[str]) -> str:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout


def parse_lsof(output: str) -> str | None:
    """``lsof -F pc`` prints ``p<pid>`` then ``c<command>`` for each process."""
    for line in output.splitlines():
        if line.startswith("c") and len(line) > 1:
            return line[1:]
    return None


def parse_netstat_pid(output: str, port: int) -> int | None:
    """A line of ``netstat -ano -p UDP``: ``UDP 0.0.0.0:20777 *:* 4242``."""
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0].upper() == "UDP" and parts[1].endswith(f":{port}"):
            tail = parts[-1]
            if tail.isdigit():
                return int(tail)
    return None


def parse_tasklist(output: str) -> str | None:
    """``tasklist /FO CSV /NH``: ``"python.exe","4242","Console",...``."""
    for line in output.splitlines():
        if line.startswith('"'):
            return line.split('","')[0].strip('"')
    return None


def owner_name(port: int, platform: str | None = None, run: Runner = _run) -> str | None:
    """The name of the program using the UDP port, or None when it cannot be told."""
    platform = platform or sys.platform
    if platform == "win32":
        pid = parse_netstat_pid(run(["netstat", "-ano", "-p", "UDP"]), port)
        if pid is None:
            return None
        return parse_tasklist(run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]))
    return parse_lsof(run(["lsof", "-nP", f"-iUDP:{port}", "-F", "pc"]))
