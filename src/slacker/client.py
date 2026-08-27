"""Thin Slack Web API client that authenticates with browser-extracted tokens."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self
from urllib.parse import quote

import httpx

if TYPE_CHECKING:
    from pathlib import Path
    from types import TracebackType

    from .config import Config

DEFAULT_USER_AGENT = "slacker/0.1.0 (+https://github.com/griptape-ai)"


class SlackError(RuntimeError):
    """Raised when Slack returns ok=false or an unexpected HTTP status."""


class SlackClient:
    """Client for the internal Slack Web API using xoxc/xoxd credentials."""

    def __init__(self, config: Config, *, timeout: float = 30.0) -> None:
        """Build a client bound to the given workspace config."""
        self._config = config
        self._http = httpx.Client(
            timeout=timeout,
            headers={
                # xoxd cookies commonly contain characters that must be URL-encoded
                # when used in a raw Cookie header.
                "Cookie": f"d={quote(config.xoxd_cookie, safe='')}",
                "Origin": "https://app.slack.com",
                "User-Agent": DEFAULT_USER_AGENT,
            },
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._http.close()

    def __enter__(self) -> Self:
        """Enter the context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Exit the context manager and close the underlying client."""
        self.close()

    def call(self, method: str, **params: Any) -> dict[str, Any]:  # noqa: ANN401
        """Invoke a Slack Web API method and return the parsed JSON body."""
        url = f"{self._config.workspace_url}/api/{method}"
        form = {"token": self._config.xoxc_token}
        for k, v in params.items():
            if v is None:
                continue
            form[k] = str(v).lower() if isinstance(v, bool) else str(v)

        resp = self._http.post(url, data=form)
        resp.raise_for_status()
        data = resp.json()
        if not data.get("ok"):
            msg = f"{method} failed: {data.get('error', 'unknown error')} ({data})"
            raise SlackError(msg)
        return data

    def download(self, url: str, dest: Path) -> int:
        """Stream a private Slack file to dest and return the byte count."""
        headers = {"Authorization": f"Bearer {self._config.xoxc_token}"}
        written = 0
        with self._http.stream("GET", url, headers=headers, follow_redirects=True) as resp:
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "")
            if content_type.startswith("text/html"):
                msg = (
                    f"{url} returned an HTML page instead of file bytes; "
                    "the credentials are probably expired or lack access."
                )
                raise SlackError(msg)
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes():
                    written += fh.write(chunk)
        return written
