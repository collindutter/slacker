"""Extract workspace URL, xoxc token, and xoxd cookie from a pasted Slack cURL."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote

from .config import Config

_WORKSPACE_RE = re.compile(r"https?://([\w.-]+\.slack\.com)")
_XOXD_RE = re.compile(r"\bd=(xoxd-[^;\s\"']+)")
_XOXC_FORM_RE = re.compile(r'name="token"[^\n]*?\r?\n\r?\n(xoxc-[^\s"\'&\r\n]+)', re.DOTALL)
_XOXC_JSON_RE = re.compile(r'"token"\s*:\s*"(xoxc-[^"]+)"')
_XOXC_URLENC_RE = re.compile(r"[?&]token=(xoxc-[^&\s\"']+)")
_XOXC_ANY_RE = re.compile(r"(xoxc-[\w-]+)")


@dataclass(frozen=True)
class ParsedCurl:
    """Tokens and workspace URL extracted from a pasted Slack cURL."""

    workspace_url: str
    xoxc_token: str
    xoxd_cookie: str

    def to_config(self, *, insecure_storage: bool = False) -> Config:
        """Convert to a persistable `Config`."""
        return Config(
            workspace_url=self.workspace_url,
            xoxc_token=self.xoxc_token,
            xoxd_cookie=self.xoxd_cookie,
            insecure_storage=insecure_storage,
        )


def parse_curl(raw: str) -> ParsedCurl:
    """Parse a Slack cURL string and return the extracted credentials."""
    workspace_url = _extract_workspace(raw)
    xoxd = _extract_xoxd(raw)
    xoxc = _extract_xoxc(raw)
    return ParsedCurl(
        workspace_url=f"https://{workspace_url}",
        xoxc_token=xoxc,
        xoxd_cookie=xoxd,
    )


def _extract_workspace(raw: str) -> str:
    m = _WORKSPACE_RE.search(raw)
    if not m:
        msg = "Could not find a *.slack.com workspace URL in the cURL."
        raise ValueError(msg)
    return m.group(1)


def _extract_xoxd(raw: str) -> str:
    m = _XOXD_RE.search(raw)
    if not m:
        msg = "Could not find `d=xoxd-...` cookie in the cURL."
        raise ValueError(msg)
    return unquote(m.group(1))


def _extract_xoxc(raw: str) -> str:
    for pattern in (_XOXC_FORM_RE, _XOXC_JSON_RE, _XOXC_URLENC_RE, _XOXC_ANY_RE):
        m = pattern.search(raw)
        if m:
            return m.group(1)
    msg = "Could not find an xoxc- token in the cURL."
    raise ValueError(msg)
