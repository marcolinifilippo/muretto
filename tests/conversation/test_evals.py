import pytest

from muretto.conversation import evals
from muretto.conversation.llm import Chunk, LLMError


class FakeClient:
    def __init__(self, text="", error=None, radio=()):
        self.text, self.error, self.radio = text, error, radio
        self.providers = ["groq"]
        self.last_provider = "groq"

    last_tools = ("driver",)
    last_tokens = 0
    last_cached_tokens = 0
    last_prompt_tokens = 0

    def stream(self, messages, max_tokens, tools=None, run_tool=None, require_tool=False):
        if self.error:
            raise self.error
        for command in self.radio:
            run_tool("radio_control", {"command": command})
        yield Chunk(self.text, "groq")


def test_cases_are_skipped_without_providers():
    cases = evals.load_cases("it")
    assert len(cases) > 60
    for case in cases:
        result = evals.run_case(case, None, "it")
        assert result.ok is None, (case.question, result.detail)


def test_model_answer_checks():
    case = evals.Case(question="Come va la gara?", contains=[["15", "quindici"]])
    good = evals.run_case(case, FakeClient("Mancano 15 giri."), "it")
    assert good.ok and good.provider == "groq"
    bad = evals.run_case(case, FakeClient("Mancano 14 giri. Spingi. Dai."), "it")
    assert not bad.ok
    assert "missing" in bad.detail and "sentences" in bad.detail


def test_decimals_are_not_sentence_ends():
    assert evals.count_sentences("Russell è a 1.8 davanti. Spingi.") == 2


def test_model_error_fails():
    case = evals.Case(question="Come va la gara?")
    result = evals.run_case(case, FakeClient(error=LLMError("down")), "it")
    assert result.ok is False and "down" in result.detail


def test_the_expected_tool_must_have_been_called():
    case = evals.Case(question="ERS?", tools=["energy"], contains=[["62"]])
    client = FakeClient("Hai il 62 per cento.")
    result = evals.run_case(case, client, "it")
    assert not result.ok and "energy" in result.detail
    client.last_tools = ("energy",)
    assert evals.run_case(case, client, "it").ok


def test_either_of_two_tools_will_do():
    case = evals.Case(question="Passo?", tools=["pace|driver"])
    client = FakeClient("Ok.")
    client.last_tools = ("driver",)
    assert evals.run_case(case, client, "it").ok


def test_a_radio_command_needs_the_command_and_no_chatter():
    case = evals.Case(question="Ripeti", radio="repeat")
    quiet = FakeClient("", radio=["repeat"])
    assert evals.run_case(case, quiet, "it").ok
    chatty = FakeClient("Certo, ripeto subito il messaggio di prima.", radio=["repeat"])
    assert not evals.run_case(case, chatty, "it").ok
    forgot = FakeClient("")
    assert "radio commands" in evals.run_case(case, forgot, "it").detail


def test_a_scenario_after_a_stop_has_a_plan_without_more_stops():
    state = evals.scenario("after_stop")
    result = evals.default_registry().call("compare_options", {"stops": 0}, state)
    assert result["plan"]["stops"] == [] and result["alternative"]["feasible"]


def test_unknown_scenario():
    with pytest.raises(ValueError):
        evals.scenario("mars")


def test_the_coach_scenario_gives_the_coach_tools_a_lap():
    from muretto.coach import tools as coach_tools

    try:
        assert evals.scenario("coach") is not None
        result = evals.default_registry().call("coach_lap_losses", {}, evals.scenario("coach"))
        assert result["mistake"]["corner"] == "1"
        cases = [c for c in evals.load_cases("it") if c.scenario == "coach"]
        assert len(cases) == 9
    finally:
        coach_tools.latest.comparison = None


def test_an_answer_without_any_tool_fails():
    client = FakeClient("Mancano 15 giri.")
    client.last_tools = ()
    result = evals.run_case(evals.Case(question="Come va la gara?"), client, "it")
    assert not result.ok and "without calling any tool" in result.detail
