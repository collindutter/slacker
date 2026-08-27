# slacker

Let your agent be a slacker: read Slack threads and run Slack searches using
browser-extracted tokens (`xoxc` + `xoxd`).

`slacker` is a small CLI that talks to the Slack Web API using the same
credentials your browser uses, so it can read anything you can read,
including private channels and DMs, without creating a Slack app.

> **Read-only by design:** `slacker` does not expose any write operations
> (no sending messages, reactions, edits, deletes, or other mutations),
> and it never will. The CLI is strictly for reading threads, downloading
> files, and running searches.

## Install

```sh
uv tool install .
```

Or from a checkout during development:

```sh
uv sync
uv run slacker --help
```

## Grab credentials from Slack's web app

Slack's web client authenticates requests with a user token (`xoxc-…`) and a
session cookie (`xoxd-…`). The easiest way to capture both is to copy any Slack
API request as a cURL from your browser's DevTools:

1. Open your workspace at [https://app.slack.com](https://app.slack.com) in
   Chrome or Firefox and sign in.
2. Open DevTools:
   - macOS: `Cmd+Opt+I`
   - Linux/Windows: `Ctrl+Shift+I`
3. Switch to the **Network** tab and click around Slack (open a channel, a DM,
   anything) so requests start flowing.
4. Filter the request list for `api/` and pick any request to
   `*.slack.com/api/...` (e.g. `conversations.list`, `client.counts`, etc.).
5. Right-click the request:
   - Chrome/Edge: **Copy → Copy as cURL**
   - Firefox: **Copy Value → Copy as cURL**
6. With the cURL on your clipboard, run:

   ```sh
   slacker auth parse-curl
   ```

   `slacker` pulls `xoxc-…`, `xoxd-…`, and the workspace URL out of the cURL.
   The workspace URL (plus a bit of metadata) goes in
   `$XDG_CONFIG_HOME/slacker/config.json` with `0600` perms; the tokens are
   stored in your OS keyring (macOS Keychain, Windows Credential Manager,
   or Linux Secret Service).

Other ways to feed in the cURL:

```sh
pbpaste | slacker auth parse-curl --source stdin      # explicit stdin
slacker auth parse-curl --file slack.curl             # from a file
```

### Headless environments / no keyring

If you're on a headless Linux box or inside a container where no Secret
Service backend is available, pass `--insecure-storage` to stash tokens
in the config file alongside the workspace URL:

```sh
slacker auth parse-curl --insecure-storage
```

This mirrors `gh auth login --insecure-storage`. The file is still
written with `0600`, but plaintext on disk is plaintext on disk.

Verify it worked:

```sh
slacker auth show     # prints workspace + redacted tokens
slacker auth test     # calls auth.test against Slack
```

> **Security note:** these credentials are tied to your Slack session. Treat
> them like a password. Anyone with them can act as you in Slack until you
> log out (which rotates the cookie). Don't commit them, paste them in
> screenshots, or share them.

## Usage

Fetch a thread by permalink:

```sh
slacker read-thread --url "https://myteam.slack.com/archives/C0123456789/p1700000000123456?thread_ts=1700000000.123456"
```

Or by channel ID and thread timestamp:

```sh
slacker read-thread --channel C0123456789 --ts 1700000000.123456
```

Search messages:

```sh
slacker search-messages 'from:@someone in:#general "quarterly plan"'
```

Download files attached to messages. Targets can be file IDs, file permalinks,
or `files.slack.com` URLs (`read-thread` reports IDs in both output formats):

```sh
slacker download-file F0123456789 --dir ~/Downloads
slacker download-file "https://myteam.slack.com/files/U0123456789/F0123456789/clip.mp4"
slacker download-file F0123456789 F9876543210 --dir ./attachments
slacker download-file F0123456789 --name clip.mp4 --force
```

Install the Claude Code skill so agents know how to use `slacker`:

```sh
slacker skill install
```

## Refreshing credentials

When your Slack session expires you'll see `auth.test` fail with
`not_authed` or `invalid_auth`. Repeat the Copy-as-cURL steps above to
re-run `slacker auth parse-curl`.
