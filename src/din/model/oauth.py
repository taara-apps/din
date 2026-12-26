# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Signing in on the service's own page in the browser (OAuth 2.0 for desktop apps,
RFC 8252 with PKCE): Din never sees the password. The browser hands a code to a tiny
server that only this computer can reach, for this one sign-in; Din trades it for a key
that's kept in the password store, and with that gets passes that last about an hour.
Everything here waits, so it's for the sync threads."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from gi.repository import Gio

from .caldav import OFFLINE, PASSWORD, SERVER, STOPPED, DavError, requests
from .certificates import trusted_certificates

WAIT_S = 600  # for the person to finish in the browser
TIMEOUT_S = 30
MARGIN_S = 120  # a pass is replaced this long before it ends


@dataclass(frozen=True)
class Provider:
    authorize: str
    token: str
    scope: str
    address: str  # of the person's calendars, with {user}
    client: str  # who Din is there. "": not registered, so the service isn't offered
    # Google gives desktop apps a "secret" too, and says itself that it isn't one.
    secret: str = ""


@dataclass(frozen=True)
class Pass:
    access: str
    ends: float  # by now()
    key: str  # what gets the next pass
    user: str = ""  # the person's address, after signing in


# Filled in once Din is registered with Google (docs: README, "Google accounts").
GOOGLE_CLIENT, GOOGLE_SECRET = "", ""


def google() -> Provider:
    client, _colon, secret = os.environ.get("DIN_GOOGLE_CLIENT", "").partition(":")  # to try one out
    return Provider(
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
        "openid email https://www.googleapis.com/auth/calendar",
        "https://apidata.googleusercontent.com/caldav/v2/{user}/user",
        client or GOOGLE_CLIENT,
        secret or GOOGLE_SECRET,
    )


PROVIDERS: dict[str, Callable[[], Provider]] = {"google": google}


def provider(service: str) -> Provider | None:
    """None: this service has a password."""
    make = PROVIDERS.get(service)
    return make() if make else None


def now() -> float:
    """Seconds, also those the computer slept (time.monotonic() leaves them out)."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class _Listener(HTTPServer):
    def __init__(self, state: str, words: tuple[str, str]):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.timeout = 0.3
        self.state, self.words = state, words
        self.answer: dict[str, str] | None = None

    def handle_error(self, _request, _address) -> None:
        pass  # someone hung up: the next one may be the browser


class _Handler(BaseHTTPRequestHandler):
    timeout = 5  # a connection that says nothing can't hold up the real one

    def do_GET(self) -> None:
        query = {name: values[0] for name, values in parse_qs(urlsplit(self.path).query).items()}
        # Any page or app here can call this address: only the answer to our own question counts.
        ours = hmac.compare_digest(query.get("state", "").encode(), self.server.state.encode())
        if not ours or not ("code" in query or "error" in query):
            self.send_error(404)
            return
        self.server.answer = query
        title, text = self.server.words
        page = (
            '<!doctype html><meta charset="utf-8"><meta name="color-scheme" content="light dark">'
            f"<title>{escape(title)}</title>"
            '<body style="font: 1.1em system-ui; text-align: center; margin-top: 20vh">'
            f"<h1>{escape(title)}</h1><p>{escape(text)}</p>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, *_args) -> None:
        pass  # the address has the code in it


def sign_in(
    at: Provider,
    open_page: Callable[[str], None],
    words: tuple[str, str],
    agent: str,
    stop: Gio.Cancellable,
    hint: str = "",
) -> Pass:
    """Ask in the browser. open_page gets the address to show there; words are the title and
    text of the page that says it's done; hint is who should sign in. Raises DavError."""
    proof, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    digest = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode()
    with _Listener(state, words) as listener:
        back = f"http://127.0.0.1:{listener.server_port}"
        asked = {
            "client_id": at.client,
            "redirect_uri": back,
            "response_type": "code",
            "scope": at.scope,
            "state": state,
            "code_challenge": digest,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",  # without it, Google gives a lasting key only the first time
        }
        open_page(f"{at.authorize}?{urlencode(asked | ({'login_hint': hint} if hint else {}))}")
        until = time.monotonic() + WAIT_S
        while listener.answer is None:
            if stop.is_cancelled():
                raise DavError(STOPPED)
            if time.monotonic() > until:
                raise DavError(PASSWORD, "Nobody signed in")
            listener.handle_request()
        answer = listener.answer
    if "code" not in answer:
        raise DavError(PASSWORD, f"Not allowed: {answer['error'][:80]}")
    got = _ask(
        at,
        agent,
        grant_type="authorization_code",
        code=answer["code"],
        code_verifier=proof,
        redirect_uri=back,
    )
    granted = got.get("scope")
    if isinstance(granted, str) and not set(_calendar_scopes(at.scope)) <= set(granted.split()):
        raise DavError(PASSWORD, "The calendars weren't allowed")  # its box can be left unticked
    new = _pass(got, "", _email(got.get("id_token")))
    if not new.key or not new.user:
        raise DavError(SERVER, "Signed in, but without a lasting key or an address")
    return new


def renew(at: Provider, key: str, agent: str) -> Pass:
    """A new pass. DavError PASSWORD: the person has to sign in again."""
    return _pass(_ask(at, agent, grant_type="refresh_token", refresh_token=key), key)


def address(at: Provider, user: str) -> str:
    return at.address.format(user=quote(user, safe="@"))


def _calendar_scopes(scope: str) -> list[str]:
    return [s for s in scope.split() if s.startswith("https://")]


def _pass(got: dict, key: str, user: str = "") -> Pass:
    access, lasts, fresh = got.get("access_token"), got.get("expires_in"), got.get("refresh_token")
    if not isinstance(access, str) or not access:
        raise DavError(SERVER, "No pass in the answer")
    lasts = lasts if isinstance(lasts, (int, float)) else 0
    return Pass(access, now() + lasts - MARGIN_S, fresh if isinstance(fresh, str) else key, user)


def _email(token: object) -> str:
    """From the answer's identity part. It came straight from the service over https, so
    its signature needn't be checked (OpenID Connect Core, 3.1.3.7)."""
    try:
        part = token.split(".")[1]
        email = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["email"]
        return email if isinstance(email, str) and "@" in email else ""
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, binascii.Error):
        return ""


def _ask(at: Provider, agent: str, **what: str) -> dict:
    who = {"client_id": at.client} | ({"client_secret": at.secret} if at.secret else {})
    try:
        answer = requests.post(
            at.token,
            data=who | what,
            headers={"User-Agent": agent, "Accept": "application/json"},
            timeout=TIMEOUT_S,
            verify=trusted_certificates(),
            allow_redirects=False,
        )
        got = answer.json()
    except requests.exceptions.JSONDecodeError as e:
        raise DavError(SERVER, "The answer isn't readable") from e
    except requests.exceptions.RequestException as e:
        raise DavError(OFFLINE, type(e).__name__) from e  # its text can have the key in it
    if not isinstance(got, dict):
        raise DavError(SERVER, "The answer isn't readable")
    if answer.status_code != 200:
        error = str(got.get("error"))[:80]
        raise DavError(PASSWORD if error == "invalid_grant" else SERVER, f"No pass: {error}")
    return got
