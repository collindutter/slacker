"""Click-based CLI entry point."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

import click

from .client import SlackClient
from .config import Config, config_path
from .curl_parser import parse_curl

if TYPE_CHECKING:
    from collections.abc import Iterable


@click.group()
@click.version_option(package_name="slacker")
def main() -> None:
    """Slacker reads Slack threads and search for your agent using browser-extracted tokens."""


# ---------------------------------------------------------------------------
# auth
# ---------------------------------------------------------------------------


@main.group()
def auth() -> None:
    """Authentication commands."""


@auth.command("parse-curl")
@click.option(
    "--source",
    type=click.Choice(["auto", "clipboard", "stdin", "file"]),
    default="auto",
    show_default=True,
    help="Where to read the cURL from. 'auto' tries clipboard then stdin.",
)
@click.option(
    "--file",
    "file_path",
    type=click.Path(exists=True, dir_okay=False, readable=True),
    help="Read cURL from this file. Implies --source=file.",
)
@click.option(
    "--insecure-storage",
    is_flag=True,
    help=(
        "Store tokens in the plaintext config file instead of the OS keyring. "
        "Use this only on headless Linux/CI where no keyring backend is available."
    ),
)
def auth_parse_curl(source: str, file_path: str | None, *, insecure_storage: bool) -> None:
    """Extract workspace URL, xoxc token, and xoxd cookie from a Slack cURL.

    \b
    How to grab the cURL from Slack's web app:
      1. Open your workspace at https://app.slack.com in Chrome/Firefox.
      2. Open DevTools (Cmd+Opt+I on macOS, Ctrl+Shift+I elsewhere) and
         switch to the Network tab.
      3. Click around Slack so a request appears. Filter the list by "api/"
         and pick any request to `*.slack.com/api/...` (e.g. `conversations.list`).
      4. Right-click the request → Copy → "Copy as cURL"
         (on Firefox: "Copy Value" → "Copy as cURL").
      5. With the cURL on your clipboard, run:
             slacker auth parse-curl
         Or pipe it in:   pbpaste | slacker auth parse-curl --source stdin
         Or save to file: slacker auth parse-curl --file slack.curl

    The xoxc token and xoxd cookie are tied to your user session; treat
    them like a password. By default they're stored in the OS keyring
    (macOS Keychain / Windows Credential Manager / Linux Secret Service);
    the workspace URL and a tiny bit of metadata go in
    $XDG_CONFIG_HOME/slacker/config.json (0600). Pass --insecure-storage to
    keep the tokens in the config file instead.
    """  # noqa: D301
    if file_path:
        source = "file"

    raw = _read_curl(source, file_path)
    if not raw.strip():
        msg = "No cURL input found."
        raise click.ClickException(msg)

    try:
        parsed = parse_curl(raw)
    except ValueError as e:
        msg = f"{e}\n\nRun `slacker auth parse-curl --help` for tips on grabbing the right cURL."
        raise click.ClickException(msg) from e

    try:
        path = parsed.to_config(insecure_storage=insecure_storage).save()
    except ValueError as e:
        raise click.ClickException(str(e)) from e

    click.echo(f"Saved config to {path}")
    click.echo(f"  workspace_url = {parsed.workspace_url}")
    click.echo(f"  xoxc_token    = {_redact(parsed.xoxc_token)}")
    click.echo(f"  xoxd_cookie   = {_redact(parsed.xoxd_cookie)}")
    storage = "config file (insecure)" if insecure_storage else "OS keyring"
    click.echo(f"  tokens stored in {storage}")


@auth.command("show")
def auth_show() -> None:
    """Show the current config path and non-secret fields."""
    path = config_path()
    if not path.exists():
        msg = f"No config at {path}."
        raise click.ClickException(msg)
    cfg = _load_config_or_fail()
    storage = "config file (insecure)" if cfg.insecure_storage else "OS keyring"
    click.echo(f"path          = {path}")
    click.echo(f"workspace_url = {cfg.workspace_url}")
    click.echo(f"token storage = {storage}")
    click.echo(f"xoxc_token    = {_redact(cfg.xoxc_token)}")
    click.echo(f"xoxd_cookie   = {_redact(cfg.xoxd_cookie)}")


@auth.command("test")
def auth_test() -> None:
    """Verify credentials by calling auth.test."""
    cfg = _load_config_or_fail()
    with SlackClient(cfg) as client:
        data = client.call("auth.test")
    click.echo(json.dumps(data, indent=2))


# ---------------------------------------------------------------------------
# read-thread
# ---------------------------------------------------------------------------


_MESSAGE_URL_RE = re.compile(
    r"https://[\w.-]+\.slack\.com/archives/(?P<channel>[A-Z0-9]+)/p(?P<ts>\d+)"
    r"(?:\?[^#\s]*thread_ts=(?P<thread_ts>[\d.]+))?",
)


@main.command("read-thread")
@click.option("--channel", "-c", help="Channel ID, e.g. C0123456789.")
@click.option("--ts", "-t", help="Thread parent timestamp, e.g. 1700000000.000100.")
@click.option("--url", "-u", help="A Slack message permalink. Overrides --channel/--ts.")
@click.option("--limit", type=int, default=200, show_default=True)
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["json", "text"]),
    default="json",
    show_default=True,
)
def read_thread(
    channel: str | None,
    ts: str | None,
    url: str | None,
    limit: int,
    fmt: str,
) -> None:
    """Fetch all replies in a Slack thread."""
    if url:
        channel, ts = _parse_message_url(url)
    if not channel or not ts:
        msg = "Provide --url or both --channel and --ts."
        raise click.ClickException(msg)

    cfg = _load_config_or_fail()
    messages: list[dict[str, Any]] = []
    cursor: str | None = None
    with SlackClient(cfg) as client:
        while True:
            data = client.call(
                "conversations.replies",
                channel=channel,
                ts=ts,
                limit=limit,
                cursor=cursor,
            )
            messages.extend(data.get("messages", []))
            cursor = data.get("response_metadata", {}).get("next_cursor") or None
            if not cursor or not data.get("has_more"):
                break

    if fmt == "json":
        click.echo(json.dumps({"messages": messages}, indent=2))
    else:
        _print_thread_text(messages)


# ---------------------------------------------------------------------------
# search-messages
# ---------------------------------------------------------------------------


@main.command("search-messages")
@click.argument("query", nargs=-1, required=True)
@click.option("--count", type=int, default=20, show_default=True)
@click.option("--page", type=int, default=1, show_default=True)
@click.option(
    "--sort",
    type=click.Choice(["score", "timestamp"]),
    default="score",
    show_default=True,
)
@click.option(
    "--sort-dir",
    type=click.Choice(["asc", "desc"]),
    default="desc",
    show_default=True,
)
@click.option(
    "--format",
    "fmt",
    type=click.Choice(["json", "text"]),
    default="json",
    show_default=True,
)
def search_messages(  # noqa: PLR0913
    query: tuple[str, ...],
    count: int,
    page: int,
    sort: str,
    sort_dir: str,
    fmt: str,
) -> None:
    """Run a Slack message search. QUERY supports Slack search operators."""
    q = " ".join(query)
    cfg = _load_config_or_fail()
    with SlackClient(cfg) as client:
        data = client.call(
            "search.messages",
            query=q,
            count=count,
            page=page,
            sort=sort,
            sort_dir=sort_dir,
        )

    if fmt == "json":
        click.echo(json.dumps(data.get("messages", data), indent=2))
    else:
        matches = data.get("messages", {}).get("matches", [])
        for m in matches:
            ts = m.get("ts", "")
            user = m.get("username") or m.get("user", "")
            channel = m.get("channel", {}).get("name", "")
            text = (m.get("text") or "").replace("\n", " ")
            click.echo(f"[{ts}] #{channel} @{user}: {text}")


# ---------------------------------------------------------------------------
# download-file
# ---------------------------------------------------------------------------


_FILE_ID_RE = re.compile(r"^F[A-Z0-9]{6,}$")
_FILE_PERMALINK_RE = re.compile(
    r"https://[\w.-]+\.slack\.com/files/[^/]+/(?P<file_id>F[A-Z0-9]+)",
)
_PRIVATE_FILE_PREFIX = "https://files.slack.com/"


@main.command("download-file")
@click.argument("targets", nargs=-1, required=True)
@click.option(
    "--dir",
    "-d",
    "directory",
    type=click.Path(path_type=Path, file_okay=False),
    default=Path(),
    show_default="current directory",
    help="Directory to write downloads into. Created if missing.",
)
@click.option(
    "--name",
    help="Filename to write instead of the Slack filename. Single target only.",
)
@click.option("--force", is_flag=True, help="Overwrite existing files.")
def download_file(
    targets: tuple[str, ...],
    directory: Path,
    name: str | None,
    *,
    force: bool,
) -> None:
    """Download Slack files. TARGETS are file IDs, file permalinks, or files.slack.com URLs."""
    if name and len(targets) > 1:
        msg = "--name only works with a single target."
        raise click.ClickException(msg)

    directory.mkdir(parents=True, exist_ok=True)
    cfg = _load_config_or_fail()
    with SlackClient(cfg) as client:
        for target in targets:
            url, slack_name = _resolve_file_target(client, target)
            dest = directory / _safe_filename(name or slack_name)
            if dest.exists() and not force:
                msg = f"{dest} already exists. Re-run with --force to overwrite."
                raise click.ClickException(msg)
            written = client.download(url, dest)
            click.echo(f"{dest} ({written} bytes)")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _resolve_file_target(client: SlackClient, target: str) -> tuple[str, str]:
    """Return the download URL and filename for a file ID, permalink, or private URL."""
    if target.startswith(_PRIVATE_FILE_PREFIX):
        return target, _safe_filename(unquote(urlsplit(target).path.rsplit("/", 1)[-1]))

    permalink = _FILE_PERMALINK_RE.search(target)
    file_id = permalink.group("file_id") if permalink else target
    if not _FILE_ID_RE.match(file_id):
        msg = (
            f"Could not parse file target {target!r}. Expected a file ID (F0123456789), "
            "a https://<workspace>.slack.com/files/... permalink, or a "
            "https://files.slack.com/... URL."
        )
        raise click.ClickException(msg)

    info = client.call("files.info", file=file_id).get("file", {})
    url = info.get("url_private_download") or info.get("url_private")
    if not url:
        msg = f"File {file_id} has no downloadable URL (it may be an external or deleted file)."
        raise click.ClickException(msg)
    return url, _safe_filename(info.get("name") or file_id)


def _safe_filename(name: str) -> str:
    """Reduce a Slack-provided name to a single, non-traversing path component."""
    cleaned = Path(name.replace("\\", "/")).name.strip()
    return cleaned or "slack-download"


def _read_curl(source: str, file_path: str | None) -> str:
    if source == "file":
        if not file_path:
            msg = "--file is required when --source=file."
            raise click.ClickException(msg)
        return Path(file_path).read_text(encoding="utf-8")
    if source == "stdin":
        return sys.stdin.read()
    if source == "clipboard":
        return _read_clipboard()
    # auto
    if not sys.stdin.isatty():
        return sys.stdin.read()
    try:
        return _read_clipboard()
    except RuntimeError as e:
        msg = f"Could not read clipboard ({e}). Pipe the cURL via stdin or use --file."
        raise click.ClickException(msg) from e


def _read_clipboard() -> str:
    """Read the system clipboard. macOS via pbpaste; Linux tries xclip/wl-paste."""
    candidates = [
        ["pbpaste"],
        ["wl-paste"],
        ["xclip", "-selection", "clipboard", "-o"],
        ["xsel", "--clipboard", "--output"],
    ]
    for cmd in candidates:
        try:
            result = subprocess.run(  # noqa: S603
                cmd,
                check=True,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError:
            continue
        except subprocess.CalledProcessError as e:
            msg = f"{cmd[0]} failed: {e.stderr.strip() or e}"
            raise RuntimeError(msg) from e
        return result.stdout
    msg = "no clipboard tool found (tried pbpaste, wl-paste, xclip, xsel)"
    raise RuntimeError(msg)


def _parse_message_url(url: str) -> tuple[str, str]:
    m = _MESSAGE_URL_RE.search(url)
    if not m:
        msg = (
            "Could not parse Slack message URL. Expected "
            "https://<workspace>.slack.com/archives/<channel>/p<ts>."
        )
        raise click.ClickException(msg)
    channel = m.group("channel")
    thread_ts = m.group("thread_ts")
    if thread_ts:
        return channel, unquote(thread_ts)
    # p1700000000123456 -> 1700000000.123456
    raw_ts = m.group("ts")
    ts = f"{raw_ts[:-6]}.{raw_ts[-6:]}"
    return channel, ts


def _print_thread_text(messages: list[dict[str, Any]]) -> None:
    for msg in messages:
        user = msg.get("user") or msg.get("username") or "?"
        ts = msg.get("ts", "")
        text = msg.get("text") or ""
        click.echo(f"[{ts}] @{user}: {text}")
        _print_files_text(msg.get("files") or [])


def _print_files_text(files: Iterable[dict[str, Any]]) -> None:
    for f in files:
        file_id = f.get("id", "?")
        name = f.get("name") or f.get("title") or ""
        mimetype = f.get("mimetype") or f.get("filetype") or "?"
        size = f.get("size")
        details = mimetype if size is None else f"{mimetype}, {size} bytes"
        click.echo(f"    file {file_id}: {name} ({details})")


def _redact(value: str, keep: int = 6) -> str:
    if len(value) <= keep * 2:
        return "***"
    return f"{value[:keep]}…{value[-keep:]}"


def _load_config_or_fail() -> Config:
    try:
        return Config.load()
    except (FileNotFoundError, ValueError) as e:
        raise click.ClickException(str(e)) from e


# ---------------------------------------------------------------------------
# skill
# ---------------------------------------------------------------------------


SKILL_NAME = "slacker"
SKILL_TEMPLATE = Path(__file__).with_name("SKILL.md")


def _skill_path() -> Path:
    return Path.home() / ".claude" / "skills" / SKILL_NAME / "SKILL.md"


@main.group()
def skill() -> None:
    """Manage the Claude Code skill that teaches agents to use slacker."""


@skill.command("install")
@click.option("--force", is_flag=True, help="Overwrite an existing SKILL.md.")
def skill_install(*, force: bool) -> None:
    """Install the Claude Code skill that teaches agents to use slacker."""
    path = _skill_path()
    if path.exists() and not force:
        msg = f"{path} already exists. Re-run with --force to overwrite."
        raise click.ClickException(msg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SKILL_TEMPLATE.read_text(encoding="utf-8"))
    click.echo(f"Installed skill to {path}")


if __name__ == "__main__":
    main()
