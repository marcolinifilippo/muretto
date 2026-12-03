"""``muretto ask eval`` must not spend the game's key by mistake, and runs a short set."""

import argparse
import io

import pytest

from muretto.conversation import command, evals

CONFIG = """
[llm]
chain = ["groq"]

[llm.groq]
model = "m"
api_key = "game-key"
"""


@pytest.fixture
def args(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text(CONFIG)
    return argparse.Namespace(
        config=config, question=["eval"], provider=None, model=None, reasoning_effort=None,
        pause=0.0, no_tools=False, match=[], all=False, use_game_key=False,
    )  # fmt: skip


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    calls = []

    def run_case(case, client, lang, tools=True):
        calls.append((case.question, [p.api_key for p in client.providers_objects]))
        return evals.Result(case, True, "ok", provider="groq")

    monkeypatch.setattr(evals, "run_case", run_case)
    monkeypatch.setattr(
        "muretto.conversation.llm.ChainClient.providers_objects",
        property(lambda self: self._providers),
        raising=False,
    )
    for name in ("GROQ", "GEMINI", "OLLAMA"):
        monkeypatch.delenv(command.EVAL_KEY_ENV.format(name=name), raising=False)
    return calls


def test_the_game_key_is_not_used_without_a_yes(args, no_network, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(""))  # not a terminal
    assert command.cmd_ask(args) == command.EXIT_FAILED
    assert no_network == []
    assert "MURETTO_EVAL_GROQ_KEY" in capsys.readouterr().err


def test_an_answer_of_no_stops_the_eval(args, no_network, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert command.cmd_ask(args) == command.EXIT_FAILED
    assert no_network == []


def test_a_yes_or_the_flag_uses_the_game_key_on_the_short_run(args, no_network):
    args.use_game_key = True
    assert command.cmd_ask(args) == command.EXIT_OK
    asked = [q for q, _ in no_network]
    smoke = [c.question for c in evals.load_cases("it") if c.smoke]
    assert asked == smoke and 5 <= len(asked) <= 12
    assert {key for _, keys in no_network for key in keys} == {"game-key"}


def test_the_eval_key_of_the_environment_replaces_the_game_key(args, no_network, monkeypatch):
    monkeypatch.setenv("MURETTO_EVAL_GROQ_KEY", "eval-key")
    assert command.cmd_ask(args) == command.EXIT_OK  # no question, no flag
    assert {key for _, keys in no_network for key in keys} == {"eval-key"}


def test_all_runs_every_case(args, no_network):
    args.use_game_key = args.all = True
    command.cmd_ask(args)
    assert len(no_network) == len(evals.load_cases("it"))
