"""Tests for photofx.lib.update: the startup release check."""

from __future__ import annotations

import json

from photofx.lib import update

RELEASE = {"tag": "v9.9.9", "url": "https://example.com/rel"}


class FakeRoot:
    """Stands in for the Tk window: records what the thread schedules."""

    def __init__(self):
        self.scheduled = []

    def after(self, ms, fn, *args):
        self.scheduled.append((fn, args))


class TestParseVersion:
    def test_dotted_and_v_prefixed(self):
        assert update.parse_version("0.1.2") == (0, 1, 2)
        assert update.parse_version("v0.1.2") == (0, 1, 2)
        assert update.parse_version("V1.2") == (1, 2)

    def test_not_a_version(self):
        assert update.parse_version("latest") is None
        assert update.parse_version("v1.2-beta") is None
        assert update.parse_version("") is None


class TestIsNewer:
    def test_higher_tag_is_newer(self):
        assert update.is_newer("0.1.1", "v0.1.2")
        assert update.is_newer("0.1.9", "v0.2.0")

    def test_same_or_lower_is_not(self):
        assert not update.is_newer("0.1.1", "v0.1.1")
        assert not update.is_newer("0.2.0", "v0.1.9")

    def test_different_length_versions_compare(self):
        assert update.is_newer("1.0", "v1.0.1")

    def test_unparsable_tag_is_not_newer(self):
        assert not update.is_newer("0.1.1", "release-2026")


class TestLatestRelease:
    def _patch_urlopen(self, monkeypatch, response):
        class Fake:
            def __init__(self, response):
                self._response = response

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return self._response

        monkeypatch.setattr(update.urllib.request, "urlopen",
                            lambda req, timeout=None: Fake(response))

    def test_returns_tag_and_url(self, monkeypatch):
        payload = json.dumps({"tag_name": "v0.2.0",
                              "html_url": "https://github.com/x"}).encode()
        self._patch_urlopen(monkeypatch, payload)
        assert update.latest_release() == {"tag": "v0.2.0",
                                           "url": "https://github.com/x"}

    def test_network_failure_is_silent(self, monkeypatch):
        def boom(req, timeout=None):
            raise OSError("no network")
        monkeypatch.setattr(update.urllib.request, "urlopen", boom)
        assert update.latest_release() is None

    def test_missing_fields_is_none(self, monkeypatch):
        self._patch_urlopen(monkeypatch, json.dumps({}).encode())
        assert update.latest_release() is None


class TestCheck:
    def test_newer_release_schedules_the_prompt(self, monkeypatch):
        root = FakeRoot()
        monkeypatch.setattr(update, "latest_release", lambda: RELEASE)
        update._check(root, "0.1.0")
        assert len(root.scheduled) == 1
        assert root.scheduled[0][0] is update.prompt

    def test_not_newer_is_silent(self, monkeypatch):
        root = FakeRoot()
        monkeypatch.setattr(update, "latest_release", lambda: RELEASE)
        update._check(root, "9.9.9")
        assert root.scheduled == []

    def test_failed_check_is_silent(self, monkeypatch):
        root = FakeRoot()
        monkeypatch.setattr(update, "latest_release", lambda: None)
        update._check(root, "0.1.0")
        assert root.scheduled == []


class TestPrompt:
    def test_yes_opens_the_page(self, monkeypatch):
        opened = []
        monkeypatch.setattr(update.messagebox, "askyesno",
                            lambda *a, **kw: True)
        monkeypatch.setattr(update.webbrowser, "open", opened.append)
        assert update.prompt(None, RELEASE, "0.1.0") is True
        assert opened == [RELEASE["url"]]

    def test_no_does_not_open(self, monkeypatch):
        opened = []
        monkeypatch.setattr(update.messagebox, "askyesno",
                            lambda *a, **kw: False)
        monkeypatch.setattr(update.webbrowser, "open", opened.append)
        assert update.prompt(None, RELEASE, "0.1.0") is False
        assert opened == []
