from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from click.testing import CliRunner

from slacker import cli as cli_module
from slacker.cli import main
from slacker.client import SlackClient
from slacker.config import Config, config_path

SAMPLE_CURL = (
    "curl 'https://myteam.slack.com/api/conversations.replies' "
    "-H 'Cookie: d=xoxd-abc; other=foo' "
    "--data-raw 'token=xoxc-111&channel=C1&ts=1.2'"
)


def _install_client(monkeypatch, handler):
    original_init = SlackClient.__init__

    def patched_init(self, config, *, timeout=30.0):
        original_init(self, config, timeout=timeout)
        self._http = httpx.Client(
            transport=httpx.MockTransport(handler),
            headers=self._http.headers,
        )

    monkeypatch.setattr(SlackClient, "__init__", patched_init)


def _write_config() -> Config:
    cfg = Config(
        workspace_url="https://myteam.slack.com",
        xoxc_token="xoxc-111",
        xoxd_cookie="xoxd-abc",
    )
    cfg.save()
    return cfg


@pytest.mark.usefixtures("xdg_home")
def test_auth_parse_curl_from_stdin():
    runner = CliRunner()
    result = runner.invoke(main, ["auth", "parse-curl", "--source", "stdin"], input=SAMPLE_CURL)
    assert result.exit_code == 0, result.output
    assert "Saved config" in result.output
    loaded = Config.load()
    assert loaded.workspace_url == "https://myteam.slack.com"
    assert loaded.xoxc_token == "xoxc-111"
    assert loaded.xoxd_cookie == "xoxd-abc"


@pytest.mark.usefixtures("xdg_home")
def test_auth_parse_curl_from_clipboard(monkeypatch):
    monkeypatch.setattr(cli_module, "_read_clipboard", lambda: SAMPLE_CURL)
    runner = CliRunner()
    result = runner.invoke(main, ["auth", "parse-curl", "--source", "clipboard"])
    assert result.exit_code == 0, result.output
    assert config_path().exists()


@pytest.mark.usefixtures("xdg_home")
def test_auth_parse_curl_invalid():
    runner = CliRunner()
    result = runner.invoke(
        main,
        ["auth", "parse-curl", "--source", "stdin"],
        input="no slack here",
    )
    assert result.exit_code != 0
    assert "workspace URL" in result.output


@pytest.mark.usefixtures("xdg_home")
def test_auth_show_and_test(monkeypatch):
    _write_config()

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/api/auth.test"
        return httpx.Response(200, json={"ok": True, "user": "collin"})

    _install_client(monkeypatch, handler)

    runner = CliRunner()
    show = runner.invoke(main, ["auth", "show"])
    assert show.exit_code == 0, show.output
    assert "myteam.slack.com" in show.output

    tested = runner.invoke(main, ["auth", "test"])
    assert tested.exit_code == 0, tested.output
    assert json.loads(tested.output)["user"] == "collin"


@pytest.mark.usefixtures("xdg_home")
def test_read_thread_by_url_paginates(monkeypatch):
    _write_config()
    pages = [
        {
            "ok": True,
            "messages": [{"ts": "1.1", "user": "U1", "text": "first"}],
            "has_more": True,
            "response_metadata": {"next_cursor": "cursor-2"},
        },
        {
            "ok": True,
            "messages": [{"ts": "1.2", "user": "U2", "text": "second"}],
            "has_more": False,
        },
    ]
    calls: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = dict(pair.split("=", 1) for pair in req.content.decode().split("&"))
        calls.append(body)
        return httpx.Response(200, json=pages[len(calls) - 1])

    _install_client(monkeypatch, handler)

    runner = CliRunner()
    result = runner.invoke(
        main,
        [
            "read-thread",
            "--url",
            "https://myteam.slack.com/archives/C0ABCDEF12/p1700000000123456",
        ],
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert [m["text"] for m in payload["messages"]] == ["first", "second"]
    assert len(calls) == 2
    assert calls[0]["channel"] == "C0ABCDEF12"
    assert calls[0]["ts"] == "1700000000.123456"
    assert calls[1]["cursor"] == "cursor-2"


@pytest.mark.usefixtures("xdg_home")
def test_read_thread_requires_args():
    _write_config()
    runner = CliRunner()
    result = runner.invoke(main, ["read-thread"])
    assert result.exit_code != 0
    assert "--url" in result.output or "--channel" in result.output


def test_skill_install_writes_skill_md(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    runner = CliRunner()
    result = runner.invoke(main, ["skill", "install"])
    assert result.exit_code == 0, result.output
    skill_md = tmp_path / ".claude" / "skills" / "slacker" / "SKILL.md"
    assert skill_md.exists()
    body = skill_md.read_text()
    assert "name: slacker" in body
    assert "slacker read-thread" in body


def test_skill_install_refuses_to_overwrite_without_force(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    runner = CliRunner()
    first = runner.invoke(main, ["skill", "install"])
    assert first.exit_code == 0, first.output

    again = runner.invoke(main, ["skill", "install"])
    assert again.exit_code != 0
    assert "already exists" in again.output

    forced = runner.invoke(main, ["skill", "install", "--force"])
    assert forced.exit_code == 0, forced.output


@pytest.mark.usefixtures("xdg_home")
def test_search_messages_text_format(monkeypatch):
    _write_config()

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "ok": True,
                "messages": {
                    "matches": [
                        {
                            "ts": "1.1",
                            "user": "U1",
                            "channel": {"name": "general"},
                            "text": "hello world",
                        },
                    ],
                },
            },
        )

    _install_client(monkeypatch, handler)

    runner = CliRunner()
    result = runner.invoke(main, ["search-messages", "--format", "text", "hello"])
    assert result.exit_code == 0, result.output
    assert "#general" in result.output
    assert "hello world" in result.output
