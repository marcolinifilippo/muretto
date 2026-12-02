import pytest


@pytest.fixture(autouse=True)
def _forget_the_committed_pit_plan():
    """The pit plan the strategy area commits to lives for the process: start each test clean."""
    from muretto.strategy.planning import keeper

    keeper.reset()
    yield
    keeper.reset()
