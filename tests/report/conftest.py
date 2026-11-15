import webbrowser

import pytest


@pytest.fixture(autouse=True)
def opened_urls(monkeypatch) -> list[str]:
    """Reports open in the browser by default: a test must never start a real one."""
    urls: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url, *args, **kwargs: urls.append(url) or True)
    return urls
