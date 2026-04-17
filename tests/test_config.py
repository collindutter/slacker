from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from slacker.config import KEYRING_SERVICE, Config, config_dir, config_path

if TYPE_CHECKING:
    from pathlib import Path


def test_config_path_uses_xdg(xdg_home: Path) -> None:
    assert config_dir() == xdg_home / "slacker"
    assert config_path() == xdg_home / "slacker" / "config.json"


@pytest.mark.usefixtures("xdg_home")
def test_save_and_load_keyring_roundtrip(fake_keyring) -> None:
    cfg = Config(
        workspace_url="https://myteam.slack.com/",
        xoxc_token="xoxc-123",
        xoxd_cookie='xoxd-contains"quote-and\\backslash',
    )
    path = cfg.save()

    assert path == config_path()
    assert path.exists()
    assert (path.stat().st_mode & 0o777) == 0o600

    # Tokens live in the keyring, not on disk.
    on_disk = path.read_text(encoding="utf-8")
    assert "xoxc-123" not in on_disk
    assert "xoxd-contains" not in on_disk
    assert fake_keyring.get_password(KEYRING_SERVICE, "https://myteam.slack.com:xoxc")

    loaded = Config.load()
    assert loaded.workspace_url == "https://myteam.slack.com"
    assert loaded.xoxc_token == "xoxc-123"
    assert loaded.xoxd_cookie == 'xoxd-contains"quote-and\\backslash'
    assert loaded.insecure_storage is False


@pytest.mark.usefixtures("xdg_home")
def test_save_and_load_insecure_roundtrip(fake_keyring) -> None:
    cfg = Config(
        workspace_url="https://myteam.slack.com",
        xoxc_token="xoxc-plain",
        xoxd_cookie="xoxd-plain",
        insecure_storage=True,
    )
    cfg.save()

    on_disk = config_path().read_text(encoding="utf-8")
    assert "xoxc-plain" in on_disk
    assert "xoxd-plain" in on_disk
    assert fake_keyring.get_password(KEYRING_SERVICE, "https://myteam.slack.com:xoxc") is None

    loaded = Config.load()
    assert loaded.insecure_storage is True
    assert loaded.xoxc_token == "xoxc-plain"
    assert loaded.xoxd_cookie == "xoxd-plain"


@pytest.mark.usefixtures("xdg_home")
def test_save_insecure_clears_previous_keyring_entries(fake_keyring) -> None:
    Config(
        workspace_url="https://myteam.slack.com",
        xoxc_token="xoxc-first",
        xoxd_cookie="xoxd-first",
    ).save()
    assert fake_keyring.get_password(KEYRING_SERVICE, "https://myteam.slack.com:xoxc")

    Config(
        workspace_url="https://myteam.slack.com",
        xoxc_token="xoxc-second",
        xoxd_cookie="xoxd-second",
        insecure_storage=True,
    ).save()

    assert fake_keyring.get_password(KEYRING_SERVICE, "https://myteam.slack.com:xoxc") is None


@pytest.mark.usefixtures("xdg_home")
def test_load_missing_raises() -> None:
    with pytest.raises(FileNotFoundError):
        Config.load()


@pytest.mark.usefixtures("xdg_home")
def test_load_invalid_json_raises() -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not valid json")
    with pytest.raises(ValueError, match="Invalid config"):
        Config.load()


@pytest.mark.usefixtures("xdg_home")
def test_load_missing_workspace_field_raises() -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"insecure_storage": false}')
    with pytest.raises(ValueError, match="workspace_url"):
        Config.load()


@pytest.mark.usefixtures("xdg_home")
def test_load_keyring_missing_tokens_raises() -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '{"workspace_url": "https://myteam.slack.com", "insecure_storage": false}',
    )
    with pytest.raises(ValueError, match="no tokens were found"):
        Config.load()
