import logging

import pytest

from muretto.core.log import REDACTED, setup_logging


@pytest.fixture
def clean_root_logger():
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield
    for handler in [h for h in root.handlers if h not in before]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


def test_secrets_never_reach_the_log_file(tmp_path, clean_root_logger):
    log_file = setup_logging("INFO", tmp_path, secrets={"gsk-fake-123"})
    logger = logging.getLogger("muretto.test")

    logger.info("calling with key %s", "gsk-fake-123")
    try:
        raise RuntimeError("401 for gsk-fake-123")
    except RuntimeError:
        logger.exception("request failed")
    logging.shutdown()

    assert log_file is not None
    text = log_file.read_text(encoding="utf-8")
    assert "gsk-fake-123" not in text
    assert text.count(REDACTED) >= 2
    assert "request failed" in text


def test_calling_setup_twice_does_not_duplicate_lines(tmp_path, clean_root_logger):
    setup_logging("INFO", tmp_path)
    log_file = setup_logging("INFO", tmp_path)
    logging.getLogger("muretto.test").info("only once")
    logging.shutdown()

    assert log_file is not None
    assert log_file.read_text(encoding="utf-8").count("only once") == 1


def test_no_directory_means_no_file(clean_root_logger):
    assert setup_logging("INFO", None) is None
