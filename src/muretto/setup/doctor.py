"""Extra ``muretto doctor`` checks: keys, models and audio devices."""

from __future__ import annotations

from typing import Any


def check_setup(report: Any, config: Any) -> None:
    """``report`` is the doctor's ``Report``; each line says what to do when not fine."""
    llm = config.raw.get("llm", {})
    groq = llm.get("groq", {}) if isinstance(llm, dict) else {}
    if not groq.get("api_key"):
        report.warn("Groq key missing: voice questions are off (run 'muretto setup')")
    elif not groq.get("model"):
        report.warn("Groq model missing in [llm.groq]: voice questions are off")
    else:
        report.ok(f"Groq is configured ({groq['model']})")
    for label, lister in (("output", _outputs), ("microphone", _inputs)):
        try:
            count = lister()
        except Exception as exc:  # PortAudio missing, no sound system...
            report.warn(f"Audio {label}: cannot list devices ({exc})")
            continue
        if count:
            report.ok(f"Audio {label}: {count} device(s) found")
        else:
            report.warn(f"Audio {label}: none found")


def _outputs() -> int:
    from muretto.radio.output import list_output_devices

    return len(list_output_devices())


def _inputs() -> int:
    from muretto.conversation.mic import list_input_devices

    return len(list_input_devices())
