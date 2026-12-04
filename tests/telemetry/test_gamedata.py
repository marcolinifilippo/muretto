import pytest

from muretto.telemetry import gamedata


@pytest.mark.parametrize(
    ("value", "part", "one_shot"),
    [
        (1, None, None),  # practice
        (5, 1, False),
        (6, 2, False),
        (7, 3, False),
        (8, None, False),  # short qualifying: no parts
        (9, None, True),  # one-shot qualifying
        (10, 1, False),
        (12, 3, False),
        (13, None, False),
        (14, None, True),
        (15, None, None),  # race
        (18, None, None),  # time trial
    ],
)
def test_the_part_of_qualifying_and_the_one_lap_kind(value, part, one_shot):
    assert gamedata.qualifying_part(value) == part
    assert gamedata.one_shot_qualifying(value) == one_shot
