"""Speech-to-text through Groq's Whisper API.

Local Whisper was tried and dropped (Filippo, 15/11/2026): it slows down a PC
that is also running the game. faster-whisper was also excluded because it
imports PyAV, whose wheels load FFmpeg linked to the GPL libraries x264 and x265.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import uuid
import wave
from typing import Any

from muretto.core.interfaces import AudioClip

GROQ_TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


class STTError(Exception):
    """Transcription failed: model missing, service unreachable, bad answer."""


def clip_to_wav(clip: AudioClip) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(clip.channels)
        out.setsampwidth(2)
        out.setframerate(clip.sample_rate_hz)
        out.writeframes(clip.pcm)
    return buffer.getvalue()


class GroqWhisper:
    """``SpeechToText`` through Groq's OpenAI-compatible transcription endpoint."""

    def __init__(
        self,
        api_key: str,
        model: str = "whisper-large-v3-turbo",
        url: str = GROQ_TRANSCRIBE_URL,
        timeout_s: float = 6.0,
        opener: Any = None,
    ) -> None:
        if not api_key:
            raise STTError("speech-to-text needs api_key in [llm.groq]")
        self._key = api_key
        self._model = model
        self._url = url
        self._timeout = timeout_s
        self._open = opener or urllib.request.urlopen

    def __repr__(self) -> str:  # never show the key
        return f"GroqWhisper(model={self._model!r})"

    def transcribe(self, audio: AudioClip, lang: str) -> str:
        if not audio.pcm:
            return ""
        boundary = uuid.uuid4().hex
        fields = {"model": self._model, "language": lang, "response_format": "json"}
        body = io.BytesIO()
        for name, value in fields.items():
            body.write(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n".encode()
            )
        body.write(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="question.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
        )
        body.write(clip_to_wav(audio))
        body.write(f"\r\n--{boundary}--\r\n".encode())
        request = urllib.request.Request(
            self._url,
            data=body.getvalue(),
            method="POST",
            headers={
                "Authorization": f"Bearer {self._key}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "User-Agent": "muretto",
            },
        )
        try:
            with self._open(request, timeout=self._timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise STTError(f"transcription service answered HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise STTError(f"transcription service unreachable: {exc}") from exc
        except ValueError as exc:
            raise STTError("transcription service sent an invalid answer") from exc
        text = payload.get("text") if isinstance(payload, dict) else None
        if not isinstance(text, str):
            raise STTError("transcription service sent no text")
        return text.strip()
