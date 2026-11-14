import pytest

from muretto.core.types import GameEventType, SafetyCarStatus
from muretto.telemetry import packets as p
from muretto.telemetry.events import EventTranslator

HEADER = p.Header(2025, 25, 1, 26, 1, p.PacketId.EVENT, 42, 1.0, 1, 1, 19, 255)


def event(code: str, detail=None) -> p.PacketEvent:
    return p.PacketEvent(HEADER, code, detail)


def buttons(*actions: int, other: int = 0) -> p.PacketEvent:
    status = other
    for action in actions:
        status |= p.BUTTON_UDP_ACTION_1 << (action - 1)
    return event("BUTN", p.Buttons(status))


def translate_all(datagrams):
    parser, translator = p.Parser(), EventTranslator()
    start = None
    out = []
    for data in datagrams:
        packet = parser.parse(data)
        if isinstance(packet, p.PacketEvent):
            start = start if start is not None else packet.header.session_time_s
            out.extend(translator.translate(packet, float(len(out))))
    return out


# -------------------------------------------------------------------- real data


def test_real_udp_action_presses(button_datagrams):
    """See data/README.md: six presses of action 1, one of action 2."""
    events = translate_all(button_datagrams)
    assert all(e.type is GameEventType.UDP_ACTION for e in events)
    assert [(e.data["action"], e.data["pressed"]) for e in events] == [
        (1, True),
        (1, False),
        (1, True),
        (1, False),
        (1, True),
        (1, False),
        (1, True),
        (1, False),
        (2, True),
        (2, False),
        (1, True),
        (1, False),
        (1, True),
        (1, False),
    ]


def test_other_controller_buttons_are_not_actions(button_datagrams):
    parser = p.Parser()
    statuses = [
        packet.detail.status
        for data in button_datagrams
        if isinstance(packet := parser.parse(data), p.PacketEvent) and packet.code == "BUTN"
    ]
    assert len(statuses) > 150
    plain = [status for status in statuses if not p.udp_actions(status)]
    assert len({status for status in plain}) > 10  # many different buttons in play
    assert all(status < p.BUTTON_UDP_ACTION_1 for status in plain)


def test_real_race_events(sample_datagrams):
    events = translate_all(sample_datagrams)
    kinds = [e.type for e in events]
    assert kinds.count(GameEventType.SESSION_STARTED) == 2
    assert kinds.count(GameEventType.SESSION_ENDED) == 1
    assert kinds.count(GameEventType.LIGHTS_OUT) == 1
    assert kinds.count(GameEventType.DRS_ENABLED) == 1
    assert kinds.count(GameEventType.COLLISION) == 3
    assert kinds.count(GameEventType.OVERTAKE) == 289
    assert GameEventType.UDP_ACTION not in kinds  # nobody pressed one in that session
    assert kinds.index(GameEventType.LIGHTS_OUT) < kinds.index(GameEventType.DRS_ENABLED)

    fastest = [e for e in events if e.type is GameEventType.FASTEST_LAP]
    assert [(e.car_index, e.data["lap_time_ms"]) for e in fastest] == [
        (6, 90459),
        (19, 89905),  # the player's qualifying lap
        (15, 94432),
        (15, 91534),
    ]
    first_contact = next(e for e in events if e.type is GameEventType.COLLISION)
    assert (first_contact.car_index, first_contact.data) == (15, {"other_car_index": 19})
    penalty = next(e for e in events if e.type is GameEventType.PENALTY_ISSUED)
    assert penalty.car_index == 3
    assert penalty.data == {
        "penalty": "retired",  # the game's way of recording Tsunoda's retirement
        "penalty_code": 16,
        "infringement_code": 41,
        "other_car_index": None,
        "time_s": None,
        "lap": 7,
        "places_gained": None,
    }
    retired = [e.car_index for e in events if e.type is GameEventType.RETIREMENT]
    assert retired == [19, 19, 3]  # the player leaving two sessions, then Tsunoda
    overtake = next(e for e in events if e.type is GameEventType.OVERTAKE)
    assert overtake.car_index is not None and overtake.data["overtaken_car_index"] is not None


# ------------------------------------------------------------- made-up packets


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        ("SSTA", GameEventType.SESSION_STARTED),
        ("SEND", GameEventType.SESSION_ENDED),
        ("LGOT", GameEventType.LIGHTS_OUT),
        ("CHQF", GameEventType.CHEQUERED_FLAG),
        ("RDFL", GameEventType.RED_FLAG),
        ("DRSE", GameEventType.DRS_ENABLED),
    ],
)
def test_events_without_data(code, kind):
    (result,) = EventTranslator().translate(event(code), 12.5)
    assert (result.type, result.timestamp, result.car_index, result.data) == (kind, 12.5, None, {})


def test_safety_car():
    translator = EventTranslator()
    (deployed,) = translator.translate(event("SCAR", p.SafetyCar(1, 0)), 1.0)
    assert deployed.type is GameEventType.SAFETY_CAR
    assert deployed.data == {"status": SafetyCarStatus.FULL, "phase": "deployed"}
    (virtual,) = translator.translate(event("SCAR", p.SafetyCar(2, 2)), 2.0)
    assert virtual.data == {"status": SafetyCarStatus.VIRTUAL, "phase": "returned"}
    (odd,) = translator.translate(event("SCAR", p.SafetyCar(9, 9)), 3.0)
    assert odd.data == {"status": None, "phase": None}  # unknown codes are not guessed


def test_drs_disabled_and_time_penalty():
    translator = EventTranslator()
    (drs,) = translator.translate(event("DRSD", p.DrsDisabled(2)), 1.0)
    assert (drs.type, drs.data) == (GameEventType.DRS_DISABLED, {"reason_code": 2})
    (penalty,) = translator.translate(event("PENA", p.Penalty(4, 7, 19, 3, 5, 9, 255)), 1.0)
    assert penalty.car_index == 19
    assert penalty.data["penalty"] == "time_penalty"
    assert penalty.data["other_car_index"] == 3
    assert penalty.data["time_s"] == 5
    assert penalty.data["places_gained"] is None


def test_events_with_no_game_event():
    translator = EventTranslator()
    assert translator.translate(event("SPTP", p.SpeedTrap(1, 300.0, 0, 0, 1, 300.0)), 1.0) == []
    assert translator.translate(event("STLG", p.StartLights(3)), 1.0) == []
    assert translator.translate(event("FLBK", p.Flashback(10, 1.0)), 1.0) == []
    assert translator.translate(event("ZZZZ"), 1.0) == []


def test_buttons_report_only_changes():
    translator = EventTranslator()

    def step(*actions, other=0):
        return [
            (e.data["action"], e.data["pressed"])
            for e in translator.translate(buttons(*actions, other=other), 1.0)
        ]

    assert step(other=0x1004) == []  # throttle and a face button
    assert step(1, other=0x1000) == [(1, True)]
    assert step(1, other=0x1010) == []  # still held, another button changed
    assert translator.held_actions == {1}
    assert step(1, 12) == [(12, True)]
    assert step(2, 12) == [(1, False), (2, True)]  # releases come first
    assert step() == [(2, False), (12, False)]
    assert translator.held_actions == frozenset()


def test_release_all():
    translator = EventTranslator()
    translator.translate(buttons(1, 3), 1.0)
    released = translator.release_all(9.0)
    assert [(e.data["action"], e.data["pressed"], e.timestamp) for e in released] == [
        (1, False, 9.0),
        (3, False, 9.0),
    ]
    assert translator.release_all(10.0) == []
