import io
import subprocess

import pytest

import sync


class FakeResp:
    def __init__(self, url="", body=b""):
        self._url = url
        self._body = body

    def geturl(self):
        return self._url

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_latest_tag_from_redirect(monkeypatch):
    # no GITHUB_TOKEN in the test env → the API path must not be needed at all
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(sync.urllib.request, "urlopen",
                        lambda req, timeout=0: FakeResp(
                            "https://github.com/dani-garcia/vaultwarden/releases/tag/1.38.0"))
    assert sync.latest_tag() == "1.38.0"


def test_latest_tag_falls_back_to_api(monkeypatch, capsys):
    def boom(req, timeout=0):
        raise OSError("redirect exploded")

    monkeypatch.setattr(sync.urllib.request, "urlopen", boom)
    monkeypatch.setattr(sync, "api_json", lambda url: {"tag_name": "9.9.9"})
    assert sync.latest_tag() == "9.9.9"
    assert "redirect exploded" in capsys.readouterr().out


def test_latest_tag_gives_up(monkeypatch):
    monkeypatch.setattr(sync.urllib.request, "urlopen",
                        lambda req, timeout=0: FakeResp("https://github.com/x/y/releases"))
    monkeypatch.setattr(sync, "api_json", lambda url: None)
    with pytest.raises(SystemExit, match="cannot resolve latest upstream release"):
        sync.latest_tag()


def test_ref_sha_prefers_peeled_tag(monkeypatch):
    out = ("c7eaee127f2b609ae20442a187f34c8a97375915\trefs/tags/1.37.5\n"
           "6ed6921cc2b0e03b4d74189574d2a5e71c512e97\trefs/tags/1.37.5^{}\n")

    class P:
        returncode = 0
        stdout = out

    monkeypatch.setattr(sync.subprocess, "run", lambda *a, **k: P())
    assert sync.ref_sha("1.37.5") == "6ed6921cc2b0e03b4d74189574d2a5e71c512e97"


def test_ref_sha_falls_back_to_api(monkeypatch):
    class P:
        returncode = 0
        stdout = ""

    monkeypatch.setattr(sync.subprocess, "run", lambda *a, **k: P())
    monkeypatch.setattr(sync, "api_json", lambda url: {"sha": "deadbeef"})
    assert sync.ref_sha("some-branch") == "deadbeef"


def test_api_json_sends_token(monkeypatch):
    seen = {}

    def fake(req, timeout=0):
        seen["auth"] = req.get_header("Authorization")
        seen["ua"] = req.get_header("User-agent")
        return FakeResp(body=b'{"ok": true}')

    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    monkeypatch.setattr(sync.urllib.request, "urlopen", fake)
    assert sync.api_json("https://api.github.com/x") == {"ok": True}
    assert seen["auth"] == "Bearer t0ken"
    assert seen["ua"].startswith("vaultwarden-zh-sync/")


def test_resolve_ref_empty_uses_latest(monkeypatch):
    monkeypatch.setattr(sync, "latest_tag", lambda: "1.38.0")
    monkeypatch.setattr(sync, "ref_sha", lambda ref: "abc123")
    assert sync.resolve_ref(None) == ("1.38.0", "abc123")
    assert sync.resolve_ref("1.37.5") == ("1.37.5", "abc123")
