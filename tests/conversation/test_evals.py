import pytest

from muretto.conversation import evals
from muretto.conversation.llm import Chunk, LLMError
from muretto.core.catalog import Catalog


@pytest.fixture(scope="module")
def catalog():
    return Catalog.load()


class FakeClient:
    def __init__(self, text="", error=None):
        self.text, self.error = text, error
        self.providers = ["groq"]
        self.last_provider = "groq"

    last_tools = ()

    def stream(self, messages, max_tokens, tools=None, run_tool=None):
        if self.error:
            raise self.error
        yield Chunk(self.text, "groq")


def test_every_local_case_passes_offline(catalog):
    cases = [c for c in evals.load_cases("it") if c.local]
    assert len(cases) >= 8
    for case in cases:
        result = evals.run_case(case, catalog, None, "it")
        assert result.ok, (case.question, result.detail)


def test_model_cases_are_skipped_without_providers(catalog):
    cases = [c for c in evals.load_cases("it") if not c.local]
    assert cases
    for case in cases:
        result = evals.run_case(case, catalog, None, "it")
        assert result.ok is None, (case.question, result.detail)


def test_model_answer_checks(catalog):
    case = evals.Case(question="Come va la gara?", contains=[["15", "quindici"]])
    good = evals.run_case(case, catalog, FakeClient("Mancano 15 giri."), "it")
    assert good.ok and good.provider == "groq"
    bad = evals.run_case(case, catalog, FakeClient("Mancano 14 giri. Spingi. Dai."), "it")
    assert not bad.ok
    assert "missing" in bad.detail and "sentences" in bad.detail


def test_decimals_are_not_sentence_ends():
    assert evals.count_sentences("Russell è a 1.8 davanti. Spingi.") == 2


def test_model_error_fails(catalog):
    case = evals.Case(question="Come va la gara?")
    result = evals.run_case(case, catalog, FakeClient(error=LLMError("down")), "it")
    assert result.ok is False and "down" in result.detail


def test_routing_error_is_reported(catalog):
    case = evals.Case(question="benzina?", contains=[["x"]])
    result = evals.run_case(case, catalog, FakeClient("x"), "it")
    assert result.ok is False and "locally" in result.detail


def test_unknown_scenario():
    with pytest.raises(ValueError):
        evals.scenario("mars")


def test_the_coach_scenario_gives_the_coach_tools_a_lap():
    from muretto.coach import tools as coach_tools

    try:
        assert evals.scenario("coach") is not None
        result = evals.default_registry().call("coach_lap_losses", {}, evals.scenario("coach"))
        assert result["costliest"][0]["corner"] == "1"
        cases = [c for c in evals.load_cases("it") if c.scenario == "coach"]
        assert len(cases) == 3 and all(c.local is None for c in cases)
    finally:
        coach_tools.latest.comparison = None
