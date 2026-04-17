from __future__ import annotations

import pytest

from slacker.curl_parser import parse_curl

FORM_CURL = (
    "curl 'https://myteam.slack.com/api/conversations.replies' "
    "-H 'Cookie: d=xoxd-abc%2Fdef123; other=foo' "
    "--data-raw 'token=xoxc-111-222-333&channel=C123&ts=1.2'"
)

JSON_CURL = (
    'curl "https://acme.enterprise.slack.com/api/search.messages" '
    '-H "cookie: foo=1; d=xoxd-raw-token; bar=2" '
    '--data-raw \'{"token":"xoxc-json-999","query":"hello"}\''
)

MULTIPART_CURL = (
    "curl 'https://ws.slack.com/api/files.upload' "
    "-H 'Cookie: d=xoxd-plain' "
    "--data-raw $'------WebKitFormBoundary\\r\\n"
    'Content-Disposition: form-data; name="token"\\r\\n\\r\\n'
    "xoxc-multi-42\\r\\n------WebKitFormBoundary--'"
)


def test_form_body():
    p = parse_curl(FORM_CURL)
    assert p.workspace_url == "https://myteam.slack.com"
    assert p.xoxc_token == "xoxc-111-222-333"
    assert p.xoxd_cookie == "xoxd-abc/def123"  # URL-decoded


def test_json_body_and_enterprise_subdomain():
    p = parse_curl(JSON_CURL)
    assert p.workspace_url == "https://acme.enterprise.slack.com"
    assert p.xoxc_token == "xoxc-json-999"
    assert p.xoxd_cookie == "xoxd-raw-token"


def test_multipart_body():
    p = parse_curl(MULTIPART_CURL)
    assert p.xoxc_token == "xoxc-multi-42"


def test_missing_workspace():
    with pytest.raises(ValueError, match="workspace URL"):
        parse_curl("no slack url here token=xoxc-x d=xoxd-y")


def test_missing_xoxd():
    with pytest.raises(ValueError, match="xoxd"):
        parse_curl("curl https://x.slack.com/api/x -H 'Cookie: foo=1' token=xoxc-x")


def test_missing_xoxc():
    with pytest.raises(ValueError, match="xoxc"):
        parse_curl("curl https://x.slack.com/api/x -H 'Cookie: d=xoxd-a'")
