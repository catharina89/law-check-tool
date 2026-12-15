# -*- coding: utf-8 -*-
import socket
import urllib.error
import urllib.request

import pytest

from conftest import AUTH_FAIL_XML, EMPTY_SEARCH_XML, HTML_ERROR, LAW_SEARCH_XML
from lawcheck.httpclient import ApiError, HttpClient, is_auth_failure, is_html_document


class FakeResp:
    def __init__(self, body, status=200, headers=None):
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status
        self.headers = headers or {"Content-Type": "application/xml;charset=utf-8"}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def make_client(**kwargs) -> HttpClient:
    params = {"timeout": 1, "retries": 3, "min_interval": 0.0, "use_disk_cache": False}
    params.update(kwargs)
    return HttpClient(**params)


def test_success_and_cache(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        return FakeResp(LAW_SEARCH_XML)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = make_client()
    first = client.get("https://example.test/api", {"OC": "x", "target": "law"})
    assert "LawSearch" in first.text
    assert first.from_cache is False
    second = client.get("https://example.test/api", {"OC": "x", "target": "law"})
    assert second.from_cache is True
    assert calls["n"] == 1
    assert client.stats.requests == 1
    assert client.stats.cache_hits == 1


def test_no_cache_flag(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        return FakeResp(LAW_SEARCH_XML)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = make_client()
    client.get("https://example.test/api", {"OC": "x"}, use_cache=False)
    client.get("https://example.test/api", {"OC": "x"}, use_cache=False)
    assert calls["n"] == 2


def test_retry_on_server_error(monkeypatch):
    attempts = {"n": 0}

    def fake_urlopen(req, timeout=None):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, None)
        return FakeResp(LAW_SEARCH_XML)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client = make_client()
    resp = client.get("https://example.test/api", {"OC": "x"})
    assert "LawSearch" in resp.text
    assert attempts["n"] == 3


def test_rate_limit_error(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 429, "too many", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client = make_client(retries=2)
    with pytest.raises(ApiError) as err:
        client.get("https://example.test/api", {"OC": "x"})
    assert err.value.kind == "rate"
    assert "429" in err.value.user_message


def test_auth_failure_not_retried(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        return FakeResp(AUTH_FAIL_XML)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = make_client()
    with pytest.raises(ApiError) as err:
        client.get("https://example.test/api", {"OC": "bad"})
    assert err.value.kind == "auth"
    assert calls["n"] == 1
    assert "LAW_API_OC" in err.value.user_message


def test_html_response_guard(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: FakeResp(HTML_ERROR))
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client = make_client(retries=1)
    with pytest.raises(ApiError) as err:
        client.get("https://example.test/api", {"OC": "x"})
    assert err.value.kind == "badresponse"


def test_html_allowed():
    assert is_html_document("<html><body>x</body></html>")
    assert not is_html_document(LAW_SEARCH_XML)
    assert is_auth_failure(AUTH_FAIL_XML)
    assert not is_auth_failure(LAW_SEARCH_XML)


def test_empty_body(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: FakeResp("   "))
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client = make_client(retries=1)
    with pytest.raises(ApiError) as err:
        client.get("https://example.test/api", {"OC": "x"})
    assert err.value.kind == "badresponse"


def test_timeout(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise socket.timeout()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client = make_client(retries=2)
    with pytest.raises(ApiError) as err:
        client.get("https://example.test/api", {"OC": "x"})
    assert err.value.kind == "timeout"


def test_network_error(monkeypatch):
    def fake_urlopen(req, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client = make_client(retries=2)
    with pytest.raises(ApiError) as err:
        client.get("https://example.test/api", {"OC": "x"})
    assert err.value.kind == "network"


def test_cache_clear(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: FakeResp(EMPTY_SEARCH_XML))
    client = make_client()
    client.get("https://example.test/api", {"OC": "x"})
    client.clear_cache()
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None: FakeResp(LAW_SEARCH_XML))
    resp = client.get("https://example.test/api", {"OC": "x"})
    assert resp.from_cache is False


def test_auth_failure_marker_detection():
    assert is_auth_failure(AUTH_FAIL_XML) is True
    assert is_auth_failure("<a>정상 응답</a>") is False
