import pytest

from warsim.ai import pictures


@pytest.fixture(autouse=True)
def no_drawing(monkeypatch):
    """Tests never start the image program, also where it is installed."""
    monkeypatch.setitem(pictures.DEFAULTS, "program", "imagegen/not-installed.exe")
