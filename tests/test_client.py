from __future__ import annotations

from urllib.parse import parse_qs, quote

import httpx
import pytest

from slacker.client import SlackClient, SlackError
from slacker.config import Config


@pytest.fixture
def config() -> Config:
    return Config(
        workspace_url="https://myteam.slack.com",
        xoxc_token="xoxc-token",
        xoxd_cookie="xoxd-cookie/has/slashes",
    )


def _client_with_handler(config: Config, handler) -> SlackClient:
    client = SlackClient(config)
    client._http = httpx.Client(
        transport=httpx.MockTransport(handler),
        headers=client._http.headers,
    )
    return client


def test_call_shapes_request(config: Config):
    captured: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["url"] = str(req.url)
        captured["method"] = req.method
        captured["cookie"] = req.headers.get("cookie")
        captured["content_type"] = req.headers.get("content-type")
        captured["body"] = parse_qs(req.content.decode())
        return httpx.Response(200, json={"ok": True, "messages": []})

    with _client_with_handler(config, handler) as client:
        data = client.call("conversations.replies", channel="C1", ts="1.2", limit=50)

    assert data == {"ok": True, "messages": []}
    assert captured["method"] == "POST"
    assert captured["url"] == "https://myteam.slack.com/api/conversations.replies"
    assert captured["cookie"] == f"d={quote(config.xoxd_cookie, safe='')}"
    assert captured["content_type"].startswith("application/x-www-form-urlencoded")
    assert captured["body"] == {
        "token": ["xoxc-token"],
        "channel": ["C1"],
        "ts": ["1.2"],
        "limit": ["50"],
    }


def test_call_raises_on_ok_false(config: Config):
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "error": "not_authed"})

    with (
        _client_with_handler(config, handler) as client,
        pytest.raises(SlackError, match="not_authed"),
    ):
        client.call("auth.test")


def test_call_skips_none_and_stringifies_bools(config: Config):
    captured: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["body"] = parse_qs(req.content.decode())
        return httpx.Response(200, json={"ok": True})

    with _client_with_handler(config, handler) as client:
        client.call("x", maybe=None, flag=True, other=False)

    body = captured["body"]
    assert "maybe" not in body
    assert body["flag"] == ["true"]
    assert body["other"] == ["false"]


def test_download_streams_to_dest(config: Config, tmp_path):
    captured: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["method"] = req.method
        captured["authorization"] = req.headers.get("authorization")
        captured["cookie"] = req.headers.get("cookie")
        return httpx.Response(200, content=b"bytes", headers={"content-type": "image/png"})

    dest = tmp_path / "shot.png"
    with _client_with_handler(config, handler) as client:
        written = client.download("https://files.slack.com/files-pri/T1-F1/download/shot.png", dest)

    assert written == len(b"bytes")
    assert dest.read_bytes() == b"bytes"
    assert captured["method"] == "GET"
    assert captured["authorization"] == "Bearer xoxc-token"
    assert captured["cookie"] == f"d={quote(config.xoxd_cookie, safe='')}"


def test_download_rejects_html_response(config: Config, tmp_path):
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"<html>login</html>", headers={"content-type": "text/html; charset=utf-8"}
        )

    with (
        _client_with_handler(config, handler) as client,
        pytest.raises(SlackError, match="HTML page"),
    ):
        client.download("https://files.slack.com/files-pri/T1-F1/download/shot.png", tmp_path / "x")
