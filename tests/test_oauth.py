# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Signing in in the browser, against a service of our own on this computer."""

import base64
import hashlib
import json
import socket
import threading
import urllib.error
import urllib.request
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from gi.repository import Gio

pytest.importorskip("caldav")

from din.model import oauth
from din.model.caldav import DavError

WORDS = ("Signed <in>", "Go back")
CALENDAR = "https://www.googleapis.com/auth/calendar"


class Service:
    """The token side of Google, as strict as the real one."""

    def __init__(self):
        self.challenge = self.back = ""
        self.asked, self.answer = [], None
        self.keys = {"key-1"}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                form = {
                    k: v[0]
                    for k, v in parse_qs(
                        self.rfile.read(int(self.headers["Content-Length"])).decode()
                    ).items()
                }
                outer.asked.append(form)
                status, body = outer.answer or outer.give(form)
                body = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()
        base = f"http://127.0.0.1:{self.httpd.server_port}"
        self.at = oauth.Provider(
            f"{base}/auth", f"{base}/token", f"openid email {CALENDAR}", base + "/dav/{user}/", "din", "s"
        )

    def give(self, form):
        if form["client_id"] != "din" or form["client_secret"] != "s":
            return 401, {"error": "invalid_client"}
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] not in self.keys:
                return 400, {"error": "invalid_grant"}
            return 200, {"access_token": "pass-2", "expires_in": 3600}
        digest = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest())
        if (form["code"], digest.rstrip(b"=").decode(), form["redirect_uri"]) != (
            "code",
            self.challenge,
            self.back,
        ):
            return 400, {"error": "invalid_grant"}
        return 200, {
            "access_token": "pass-1",
            "expires_in": 3600,
            "refresh_token": "key-1",
            "scope": f"openid {CALENDAR}",
            "id_token": identity("ana@example.org"),
        }

    def browser(self, change=lambda q: q, before=lambda back: None):
        """The person's browser: allows it, and goes back to Din."""

        def go(url):
            q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
            self.challenge, self.back, self.page = q["code_challenge"], q["redirect_uri"], q
            before(q["redirect_uri"])
            answer = change({"code": "code", "state": q["state"]})
            self.said = urllib.request.urlopen(f"{q['redirect_uri']}/?{urlencode(answer)}").read().decode()

        return lambda url: threading.Thread(target=go, args=(url,), daemon=True).start()


def identity(email):
    part = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).rstrip(b"=").decode()
    return f"x.{part}.y"


@pytest.fixture
def service():
    s = Service()
    yield s
    s.httpd.shutdown()
    s.httpd.server_close()


def sign_in(service, browser=None, stop=None, **options):
    return oauth.sign_in(
        service.at, browser or service.browser(), WORDS, "Din/test", stop or Gio.Cancellable(), **options
    )


def kind_of(call):
    with pytest.raises(DavError) as e:
        call()
    return e.value.kind


def test_signing_in(service):
    got = sign_in(service, hint="ana@example.org")
    assert (got.access, got.key, got.user) == ("pass-1", "key-1", "ana@example.org")
    assert service.page["code_challenge_method"] == "S256" and service.page["login_hint"] == "ana@example.org"
    assert service.page["redirect_uri"].startswith("http://127.0.0.1:")
    assert "Signed &lt;in&gt;" in service.said and "code" not in service.said.lower().replace("encode", "")
    assert oauth.address(service.at, "a na/..@example.org").endswith("/dav/a%20na%2F..@example.org/")


def test_only_the_answer_to_our_question_counts(service):
    refused = []

    def others(back):
        for query in ("code=evil", "code=evil&state=guess", "state=", "", "error=x&state=%C3%A9"):
            try:
                urllib.request.urlopen(f"{back}/?{query}")
            except urllib.error.HTTPError as e:
                refused.append(e.code)

    assert sign_in(service, service.browser(before=others)).key == "key-1"
    assert refused == [404] * 5 and service.asked[0]["code"] == "code"


def test_a_silent_connection_doesnt_hold_it_up(service, monkeypatch):
    monkeypatch.setattr(oauth._Handler, "timeout", 0.2)
    held = []

    def silent(back):
        held.append(socket.create_connection(("127.0.0.1", urlsplit(back).port)))

    assert sign_in(service, service.browser(before=silent)).key == "key-1"


def test_not_allowed(service):
    said_no = service.browser(lambda q: {"error": "access_denied", "state": q["state"]})
    assert kind_of(lambda: sign_in(service, said_no)) == "password"
    assert not service.asked


@pytest.mark.parametrize(
    "change, kind",
    [
        ({"scope": "openid email"}, "password"),  # the calendars' box wasn't ticked
        ({"refresh_token": None}, "server"),
        ({"id_token": "nonsense"}, "server"),
        ({"access_token": ["x"]}, "server"),
    ],
)
def test_half_an_answer(service, change, kind):
    whole = {
        "access_token": "p",
        "expires_in": 3600,
        "refresh_token": "k",
        "scope": f"openid {CALENDAR}",
        "id_token": identity("a@b.c"),
    }
    service.answer = (200, whole | change)
    assert kind_of(lambda: sign_in(service)) == kind


def test_stopping_and_giving_up(service, monkeypatch):
    stop = Gio.Cancellable()
    threading.Timer(0.1, stop.cancel).start()
    assert kind_of(lambda: sign_in(service, lambda _url: None, stop)) == "stopped"
    monkeypatch.setattr(oauth, "WAIT_S", 0)
    assert kind_of(lambda: sign_in(service, lambda _url: None)) == "password"


def test_renewing(service):
    got = oauth.renew(service.at, "key-1", "Din/test")
    assert (got.access, got.key) == ("pass-2", "key-1")
    service.answer = (200, {"access_token": "p", "expires_in": 3600, "refresh_token": "key-2"})
    assert oauth.renew(service.at, "key-1", "Din/test").key == "key-2"
    service.answer = None
    assert kind_of(lambda: oauth.renew(service.at, "taken back", "Din/test")) == "password"


@pytest.mark.parametrize("answer", [(500, b"<html>"), (200, b"[]"), (200, b"{}"), (503, {"error": "busy"})])
def test_a_service_in_trouble_doesnt_ask_to_sign_in_again(service, answer):
    service.answer = answer
    assert kind_of(lambda: oauth.renew(service.at, "key-1", "Din/test")) == "server"


def test_no_connection_and_nothing_secret_in_the_error(service):
    gone = replace(service.at, token="http://127.0.0.1:9/token")
    with pytest.raises(DavError) as e:
        oauth.renew(gone, "very-secret", "Din/test")
    assert e.value.kind == "offline" and "secret" not in str(e.value)


def test_not_offered_until_din_is_registered(monkeypatch):
    monkeypatch.delenv("DIN_GOOGLE_CLIENT", raising=False)
    assert oauth.google().client == oauth.GOOGLE_CLIENT
    monkeypatch.setenv("DIN_GOOGLE_CLIENT", "me.apps:hush")
    assert (oauth.google().client, oauth.google().secret) == ("me.apps", "hush")
