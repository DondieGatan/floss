import httpx
import pytest

from app.email import send_email, is_configured


def test_not_configured_by_default_and_logs_instead_of_sending(app, caplog):
    assert is_configured() is False
    with caplog.at_level("INFO"):
        sent = send_email("alex@example.com", "Subject", "<p>Body</p>")
    assert sent is False
    assert "alex@example.com" in caplog.text


def test_sends_via_resend_when_configured(app, monkeypatch):
    app.config["RESEND_API_KEY"] = "test-key"
    assert is_configured() is True

    captured = {}

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def _fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _FakeResponse()

    monkeypatch.setattr(httpx, "post", _fake_post)

    sent = send_email("alex@example.com", "Subject", "<p>Body</p>")

    assert sent is True
    assert captured["url"] == "https://api.resend.com/emails"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["to"] == ["alex@example.com"]
    assert captured["json"]["subject"] == "Subject"
    assert captured["json"]["html"] == "<p>Body</p>"
    assert captured["json"]["from"] == app.config["EMAIL_FROM_ADDRESS"]


def test_returns_false_without_raising_when_resend_call_fails(app, monkeypatch):
    app.config["RESEND_API_KEY"] = "test-key"

    def _fake_post(*args, **kwargs):
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(httpx, "post", _fake_post)

    sent = send_email("alex@example.com", "Subject", "<p>Body</p>")

    assert sent is False


def test_sends_via_sendgrid_when_configured(app, monkeypatch):
    app.config["SENDGRID_API_KEY"] = "test-key"
    app.config["SENDGRID_FROM"] = "clinic@example.com"
    assert is_configured() is True

    captured = {}

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def _fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _FakeResponse()

    monkeypatch.setattr(httpx, "post", _fake_post)

    sent = send_email("alex@example.com", "Subject", "<p>Body</p>")

    assert sent is True
    assert captured["url"] == "https://api.sendgrid.com/v3/mail/send"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["personalizations"] == [{"to": [{"email": "alex@example.com"}]}]
    assert captured["json"]["from"] == {"email": "clinic@example.com"}
    assert captured["json"]["subject"] == "Subject"
    assert captured["json"]["content"] == [{"type": "text/html", "value": "<p>Body</p>"}]


def test_prefers_sendgrid_over_resend_when_both_configured(app, monkeypatch):
    app.config["SENDGRID_API_KEY"] = "sg-key"
    app.config["SENDGRID_FROM"] = "clinic@example.com"
    app.config["RESEND_API_KEY"] = "resend-key"

    captured = {}

    class _FakeResponse:
        def raise_for_status(self):
            pass

    def _fake_post(url, **kwargs):
        captured["url"] = url
        return _FakeResponse()

    monkeypatch.setattr(httpx, "post", _fake_post)

    sent = send_email("alex@example.com", "Subject", "<p>Body</p>")

    assert sent is True
    assert captured["url"] == "https://api.sendgrid.com/v3/mail/send"


def test_returns_false_without_raising_when_sendgrid_call_fails(app, monkeypatch):
    app.config["SENDGRID_API_KEY"] = "test-key"
    app.config["SENDGRID_FROM"] = "clinic@example.com"

    def _fake_post(*args, **kwargs):
        raise httpx.ConnectError("boom")

    monkeypatch.setattr(httpx, "post", _fake_post)

    sent = send_email("alex@example.com", "Subject", "<p>Body</p>")

    assert sent is False


def _status_error(status):
    request = httpx.Request("POST", "https://example.test")
    response = httpx.Response(status, request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


def test_falls_back_to_resend_when_sendgrid_rejects_the_key(app, monkeypatch):
    app.config["SENDGRID_API_KEY"] = "bad-key"
    app.config["SENDGRID_FROM"] = "clinic@example.com"
    app.config["RESEND_API_KEY"] = "resend-key"

    urls = []

    class _Ok:
        def raise_for_status(self):
            pass

    class _Unauthorized:
        def raise_for_status(self):
            raise _status_error(401)

    def _fake_post(url, **kwargs):
        urls.append(url)
        return _Unauthorized() if "sendgrid" in url else _Ok()

    monkeypatch.setattr(httpx, "post", _fake_post)

    sent = send_email("alex@example.com", "Subject", "<p>Body</p>")

    assert sent is True
    assert urls == ["https://api.sendgrid.com/v3/mail/send", "https://api.resend.com/emails"]


def test_returns_false_when_every_configured_provider_fails(app, monkeypatch):
    app.config["SENDGRID_API_KEY"] = "bad-key"
    app.config["SENDGRID_FROM"] = "clinic@example.com"
    app.config["RESEND_API_KEY"] = "also-bad"

    class _Unauthorized:
        def raise_for_status(self):
            raise _status_error(401)

    monkeypatch.setattr(httpx, "post", lambda url, **kwargs: _Unauthorized())

    assert send_email("alex@example.com", "Subject", "<p>Body</p>") is False
