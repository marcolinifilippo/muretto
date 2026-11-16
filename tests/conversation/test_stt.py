import io
import json
import urllib.error
import wave

import pytest

from muretto.conversation.stt import GroqWhisper, STTError, clip_to_wav
from muretto.core.interfaces import AudioClip

CLIP = AudioClip(b"\x01\x00" * 1600, 16000)


class FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    def __init__(self, body=b'{"text": " Quanto manca? "}', error=None):
        self.body, self.error = body, error
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        if self.error:
            raise self.error
        return FakeResponse(self.body)


def test_wav_header():
    with wave.open(io.BytesIO(clip_to_wav(CLIP))) as wav:
        assert wav.getframerate() == 16000 and wav.getnframes() == 1600


def test_groq_sends_audio_and_language():
    opener = FakeOpener()
    stt = GroqWhisper("k", opener=opener)
    assert stt.transcribe(CLIP, "it") == "Quanto manca?"
    request = opener.requests[0]
    assert request.get_header("Authorization") == "Bearer k"
    assert b'name="language"\r\n\r\nit' in request.data
    assert b"RIFF" in request.data


def test_groq_key_not_in_repr():
    assert "secret" not in repr(GroqWhisper("secret"))


def test_groq_needs_key():
    with pytest.raises(STTError):
        GroqWhisper("")


@pytest.mark.parametrize(
    "opener",
    [
        FakeOpener(error=urllib.error.HTTPError("u", 429, "limit", {}, None)),
        FakeOpener(error=urllib.error.URLError("offline")),
        FakeOpener(body=b"not json"),
        FakeOpener(body=json.dumps({"nope": 1}).encode()),
    ],
)
def test_groq_errors(opener):
    with pytest.raises(STTError):
        GroqWhisper("k", opener=opener).transcribe(CLIP, "it")


def test_empty_audio_gives_empty_text_without_calls():
    opener = FakeOpener()
    assert GroqWhisper("k", opener=opener).transcribe(AudioClip(b"", 16000), "it") == ""
    assert opener.requests == []


def test_hint_and_forced_language_are_sent_and_quality_is_read():
    body = json.dumps(
        {
            "text": "Quanto manca?",
            "segments": [
                {"no_speech_prob": 0.02, "avg_logprob": -0.3},
                {"no_speech_prob": 0.1, "avg_logprob": -1.2},
            ],
        }
    ).encode()
    opener = FakeOpener(body=body)
    stt = GroqWhisper("k", opener=opener)
    stt.set_hint("Piloti: Verstappen, Piastri.")
    assert stt.transcribe(CLIP, "it") == "Quanto manca?"
    data = opener.requests[0].data
    assert b'name="prompt"\r\n\r\nPiloti: Verstappen, Piastri.' in data
    assert b'name="language"\r\n\r\nit' in data
    assert stt.last_quality.no_speech_prob == 0.1
    assert stt.last_quality.avg_logprob == -1.2
