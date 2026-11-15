from muretto.conversation.beeps import start_beep, stop_beep


def test_beeps_are_short_and_distinct():
    up, down = start_beep(), stop_beep()
    assert 0.1 < up.duration_s < 0.3
    assert up.pcm != down.pcm
    assert len(up.pcm) % 2 == 0
