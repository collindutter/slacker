"""Shared pytest fixtures."""

from __future__ import annotations

from typing import TYPE_CHECKING

import keyring
import pytest
from keyring.backend import KeyringBackend

if TYPE_CHECKING:
    from pathlib import Path


class _InMemoryKeyring(KeyringBackend):
    """Tiny in-memory backend so tests never touch the real OS keyring."""

    priority = 1000  # type: ignore[assignment]

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def delete_password(self, service: str, username: str) -> None:
        self._store.pop((service, username), None)


@pytest.fixture
def xdg_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect XDG_CONFIG_HOME to a tmp dir so tests never touch the real config."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    # Re-import matters for callers that already imported slacker.config; the
    # module reads the env var each call, so no reload is required.
    return tmp_path


@pytest.fixture(autouse=True)
def fake_keyring() -> _InMemoryKeyring:
    """Swap in an isolated in-memory keyring for every test."""
    backend = _InMemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)
    try:
        yield backend
    finally:
        keyring.set_keyring(previous)
