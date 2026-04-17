"""Config loading and persistence under XDG_CONFIG_HOME.

The workspace URL and a small bit of metadata live in `$XDG_CONFIG_HOME/slacker/config.json`.
The `xoxc` token and `xoxd` cookie are secrets, so by default they're stored in the
OS keyring (macOS Keychain, Windows Credential Manager, Linux Secret Service). If no
keyring backend is available — or the user explicitly opts out via `insecure_storage` —
the tokens are stored alongside the rest of the config in the JSON file.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

import keyring
from keyring.errors import KeyringError, NoKeyringError
from xdg_base_dirs import xdg_config_home

if TYPE_CHECKING:
    from pathlib import Path

CONFIG_FILENAME = "config.json"
KEYRING_SERVICE = "slacker"
_XOXC_SUFFIX = ":xoxc"
_XOXD_SUFFIX = ":xoxd"


def config_dir() -> Path:
    """Return the directory where slacker stores its config."""
    return xdg_config_home() / "slacker"


def config_path() -> Path:
    """Return the path to the slacker config file."""
    return config_dir() / CONFIG_FILENAME


@dataclass(frozen=True)
class Config:
    """Persisted Slack credentials and workspace URL."""

    workspace_url: str
    xoxc_token: str
    xoxd_cookie: str
    insecure_storage: bool = False

    @classmethod
    def load(cls) -> Config:
        """Load the config from disk + keyring."""
        path = config_path()
        if not path.exists():
            msg = f"No config at {path}. Run `slacker auth parse-curl` first."
            raise FileNotFoundError(msg)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            msg = f"Invalid config at {path}: {e}"
            raise ValueError(msg) from e

        workspace_url = _require_str(data, "workspace_url", path).rstrip("/")
        insecure = bool(data.get("insecure_storage", False))

        if insecure:
            xoxc = _require_str(data, "xoxc_token", path)
            xoxd = _require_str(data, "xoxd_cookie", path)
        else:
            xoxc, xoxd = _load_from_keyring(workspace_url, path)

        return cls(
            workspace_url=workspace_url,
            xoxc_token=xoxc,
            xoxd_cookie=xoxd,
            insecure_storage=insecure,
        )

    def save(self) -> Path:
        """Write the config to disk with 0600 perms and return the path."""
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)

        workspace_url = self.workspace_url.rstrip("/")

        data: dict[str, object] = {
            "workspace_url": workspace_url,
            "insecure_storage": self.insecure_storage,
        }

        if self.insecure_storage:
            data["xoxc_token"] = self.xoxc_token
            data["xoxd_cookie"] = self.xoxd_cookie
            _delete_from_keyring(workspace_url)
        else:
            _save_to_keyring(workspace_url, self.xoxc_token, self.xoxd_cookie)

        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
        return path


def _require_str(data: dict[str, object], key: str, path: Path) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        msg = f"Invalid config at {path}: missing or empty field {key!r}"
        raise ValueError(msg)
    return value


def _load_from_keyring(workspace_url: str, path: Path) -> tuple[str, str]:
    try:
        xoxc = keyring.get_password(KEYRING_SERVICE, workspace_url + _XOXC_SUFFIX)
        xoxd = keyring.get_password(KEYRING_SERVICE, workspace_url + _XOXD_SUFFIX)
    except NoKeyringError as e:
        msg = (
            f"No OS keyring backend is available ({e}). "
            "Re-run `slacker auth parse-curl --insecure-storage` to store tokens "
            f"in {path} instead."
        )
        raise ValueError(msg) from e
    except KeyringError as e:
        msg = f"Failed to read tokens from keyring: {e}"
        raise ValueError(msg) from e

    if not xoxc or not xoxd:
        msg = (
            f"Config at {path} references keyring storage, but no tokens were found "
            f"for {workspace_url!r}. Re-run `slacker auth parse-curl`."
        )
        raise ValueError(msg)
    return xoxc, xoxd


def _save_to_keyring(workspace_url: str, xoxc: str, xoxd: str) -> None:
    try:
        keyring.set_password(KEYRING_SERVICE, workspace_url + _XOXC_SUFFIX, xoxc)
        keyring.set_password(KEYRING_SERVICE, workspace_url + _XOXD_SUFFIX, xoxd)
    except NoKeyringError as e:
        msg = (
            f"No OS keyring backend is available ({e}). "
            "Re-run `slacker auth parse-curl --insecure-storage` to store tokens "
            "in the config file instead."
        )
        raise ValueError(msg) from e
    except KeyringError as e:
        msg = f"Failed to write tokens to keyring: {e}"
        raise ValueError(msg) from e


def _delete_from_keyring(workspace_url: str) -> None:
    # Nothing to clean up on errors, or backend unavailable. Either way, don't block saving.
    for suffix in (_XOXC_SUFFIX, _XOXD_SUFFIX):
        with contextlib.suppress(KeyringError):
            keyring.delete_password(KEYRING_SERVICE, workspace_url + suffix)
