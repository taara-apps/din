# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Talking to a CalDAV server (RFC 4791) with the caldav package: finding an account's
calendars, and reading and writing the events and tasks in one. Everything here waits for
the network, so it's only used on the sync thread, with a Server of its own per sync.

The password goes only to the server the person typed (or another of the same site: iCloud
moves accounts to p42-caldav.icloud.com), and only over https."""

from __future__ import annotations

import re
import time
from collections.abc import Collection, Iterable
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from xml.sax.saxutils import escape

import gi

gi.require_version("Soup", "3.0")
import caldav as dav
from caldav.lib import error as dav_error
from caldav.lib.http_sync import requests  # niquests, where that is installed
from gi.repository import Gio, GLib, Soup
from gi.repository import ICalGLib as I
from lxml import etree

from . import ical
from .certificates import trusted_certificates
from .freetimes import Span

TIMEOUT_S = 30
MAX_REDIRECTS = 5
MAX_ANSWER = 256_000_000  # bytes, unpacked; the biggest real ones are a few dozen events with files in them
MAX_WAIT_S = 900  # for one whole answer, however slowly it comes
AT_ONCE = 50  # events asked for in one request

# How much of an answer to wait for at a time: niquests can give what's there, requests can't.
AS_IT_COMES = -1 if requests.__name__ == "niquests" else 1024

D = "{DAV:}"
C = "{urn:ietf:params:xml:ns:caldav}"
CS = "{http://calendarserver.org/ns/}"
APPLE = "{http://apple.com/ns/ical/}"
SPACES = (
    'xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav" '
    'xmlns:CS="http://calendarserver.org/ns/" xmlns:A="http://apple.com/ns/ical/"'
)
COMPONENTS = {"events": "VEVENT", "tasks": "VTODO"}

# What went wrong, for the person to be told in plain words (see accounts.py).
PASSWORD, ADDRESS, OFFLINE, CERTIFICATE, INSECURE, SERVER, STOPPED = (
    "password",  # the server doesn't accept the name or password
    "address",  # there is no calendar server there
    "offline",  # it can't be reached
    "certificate",  # its certificate can't be trusted
    "insecure",  # it's not https
    "server",  # it answered with an error, or with something Din can't read
    "stopped",  # Din itself stopped the sync
)


class DavError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(detail or kind)
        self.kind = kind


@dataclass(frozen=True)
class Answer:
    status: int
    etag: str | None
    url: str


@dataclass(frozen=True)
class Remote:
    """A calendar or task list on the server."""

    url: str
    name: str
    color: str | None
    kinds: tuple[str, ...]  # "events", "tasks", or both
    readonly: bool


@dataclass(frozen=True)
class Found:
    calendars: list[Remote]
    email: str  # the person's own address there, for invitations


def full_address(typed: str) -> str:
    """The address as typed ("cloud.example.org"), made complete. Raises DavError."""
    typed = typed.strip()
    if "://" not in typed:
        typed = f"https://{typed}"
    try:
        parts = urlsplit(typed)
        host, _port = parts.hostname, parts.port
    except ValueError as e:
        raise DavError(ADDRESS, str(e)) from e
    if parts.scheme not in ("https", "http") or not host or re.search(r"[\s\\]", typed):
        raise DavError(ADDRESS, typed)
    netloc = parts.netloc.rpartition("@")[2]  # a name or password in the address isn't kept
    url = urlunsplit((parts.scheme, netloc, parts.path or "/", "", ""))
    if not _safe(url):
        raise DavError(INSECURE, url)
    return url


def _is_loopback(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1")


def _safe(url: str) -> bool:
    """https, or this computer itself."""
    parts = urlsplit(url)
    return parts.scheme == "https" or (parts.scheme == "http" and _is_loopback(parts.hostname or ""))


def _site(host: str) -> str:
    """example.org for cloud.example.org. (co.uk and the like aren't sites.)"""
    try:
        return Soup.tld_get_base_domain(host)
    except GLib.Error:  # an IP address, localhost, a name in the local network
        return host


def _host_and_port(parts) -> tuple[str, int]:
    host = parts.hostname or ""
    with suppress(UnicodeError):  # müller.example is the same as xn--mller-kva.example
        host = host.encode("idna").decode()
    return host, parts.port or {"https": 443, "http": 80}.get(parts.scheme, 0)


def may_send(home: str, url: str) -> bool:
    """May the password for home be sent to url?"""
    a, b = urlsplit(home), urlsplit(url)
    if not (_safe(url) and a.hostname and b.hostname):
        return False
    # Programs disagree about where some addresses lead ("https://one\\@two/"), so only those
    # that leave no doubt, and that lead to the same place for what does the sending.
    if re.search(r"[\\\x00-\x1f\x7f]", url) or "@" in b.netloc:
        return False
    try:
        sent = urlsplit(requests.Request("GET", url).prepare().url)
        if _host_and_port(sent) != _host_and_port(b):
            return False
    except (requests.exceptions.RequestException, ValueError):
        return False
    if a.hostname == b.hostname:
        return a.scheme == b.scheme or b.scheme == "https"
    return b.scheme == "https" and _site(a.hostname) == _site(b.hostname)


def key(href: str) -> str:
    """The same for every way of writing one address (%40 or @, with or without the host)."""
    return "/".join(quote(unquote(part), safe="") for part in urlsplit(href).path.split("/"))


# -- the answers ------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    href: str
    status: int  # of the whole entry: 200 unless the server says otherwise
    props: dict[str, etree._Element]  # only those it gave


def _status(text: str | None) -> int:
    match = re.search(r"\s(\d{3})(\s|$)", text or "")
    return int(match[1]) if match else 0


def _read(body: bytes, name: str) -> etree._Element:
    """An answer whose outermost element is called name. Raises DavError."""
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise DavError(SERVER, "The answer has a document type")
    try:
        parser = etree.XMLParser(
            resolve_entities=False, no_network=True, load_dtd=False, remove_comments=True, remove_pis=True
        )
        root = etree.fromstring(body, parser)
    except (etree.LxmlError, ValueError, LookupError) as e:
        raise DavError(SERVER, f"The answer isn't readable: {e}") from e
    if root.tag != name:
        raise DavError(SERVER, f"Not a list: {root.tag[:60]}")
    return root


def read_multistatus(body: bytes) -> list[Entry]:
    """Raises DavError if any of it can't be read: half an answer must never look like
    a short one."""
    entries = []
    for response in _read(body, f"{D}multistatus").iter(f"{D}response"):
        href = (response.findtext(f"{D}href") or "").strip()
        if not href:
            raise DavError(SERVER, "An entry without an address")
        whole = response.findtext(f"{D}status")
        props = {}
        for stat in response.iter(f"{D}propstat"):
            if _status(stat.findtext(f"{D}status")) == 200:
                for prop in stat.findall(f"{D}prop"):
                    props.update({p.tag: p for p in prop})
        entries.append(Entry(href, _status(whole) if whole is not None else 200, props))
    return entries


def read_busy(body: bytes) -> dict[str, list[Span]]:
    """Who is busy when (RFC 6638), by address in small letters. Those the server can't
    say it of are left out: nobody may look free because it isn't known."""
    out = {}
    for response in _read(body, f"{C}schedule-response").iter(f"{C}response"):
        who = ical.email_of(response.findtext(f"{C}recipient/{D}href")).casefold()
        text = (response.findtext(f"{C}calendar-data") or "").strip()
        if not (response.findtext(f"{C}request-status") or "").strip().startswith("2") or not (who and text):
            continue
        try:
            comp = ical.component_from(text)
        except ValueError:
            continue
        if comp is None or not comp.count_components(I.ComponentKind.VFREEBUSY_COMPONENT):
            continue
        with suppress(ValueError):
            out[who] = ical.busy_times(comp)[1]
    return out


def _text(entry: Entry, name: str) -> str:
    prop = entry.props.get(name)
    return (prop.text or "").strip() if prop is not None else ""


def _href(entry: Entry, name: str) -> str | None:
    prop = entry.props.get(name)
    return ((prop.findtext(f"{D}href") or "").strip() or None) if prop is not None else None


def _calendar(entry: Entry, url: str) -> Remote | None:
    kind = entry.props.get(f"{D}resourcetype")
    if kind is None or kind.find(f"{C}calendar") is None:
        return None
    comps = entry.props.get(f"{C}supported-calendar-component-set")
    names = {c.get("name", "").upper() for c in comps.iter(f"{C}comp")} if comps is not None else set()
    kinds = tuple(k for k, name in COMPONENTS.items() if name in names) if names else ("events",)
    if not kinds:
        return None  # journals, or free and busy times
    rights = entry.props.get(f"{D}current-user-privilege-set")
    can = (
        {p.tag for privilege in rights.iter(f"{D}privilege") for p in privilege}
        if rights is not None
        else None
    )
    write = {f"{D}all", f"{D}write", f"{D}write-content"}
    color = re.match(r"#[0-9a-fA-F]{6}", _text(entry, f"{APPLE}calendar-color"))
    name = _text(entry, f"{D}displayname") or unquote(urlsplit(url).path.rstrip("/").rpartition("/")[2])
    return Remote(
        url, name[:200], color[0].lower() if color else None, kinds, can is not None and not can & write
    )


# -- the server -------------------------------------------------------------------


class Client(dav.DAVClient):
    """The caldav package's client, which knows many servers' ways. Every request it makes
    goes through here, so the password is never sent where it doesn't belong."""

    def __init__(self, home: str, stop: Gio.Cancellable | None, **options):
        self._home, self._stop = home, stop
        super().__init__(home, enable_rfc6764=False, rate_limit_handle=False, **options)
        self._whole, self.session.request = self.session.request, self._bounded

    def _bounded(self, method, url, **options):
        """What the package asks with. Each address is checked here once more, as this is the last
        stop before the password goes out: nothing below may follow a redirect by itself. And an
        answer without an end doesn't fill the memory, or take forever."""
        if not may_send(self._home, str(url)):
            raise DavError(INSECURE, f"{self._home} leads to {url}")
        until = time.monotonic() + MAX_WAIT_S
        answer = self._whole(method, url, **{**options, "stream": True, "allow_redirects": False})
        parts, size = [], 0
        for part in answer.iter_content(AS_IT_COMES):
            size += len(part)
            stopped = self._stop is not None and self._stop.is_cancelled()
            if size > MAX_ANSWER or stopped or time.monotonic() > until:
                answer.close()
                raise DavError(STOPPED) if stopped else DavError(SERVER, "The answer is too long")
            parts.append(part)
        answer._content, answer._content_consumed = b"".join(parts), True  # as reading .content does
        return answer

    def request(self, url, method="GET", body="", headers=None, *rest):
        for _n in range(MAX_REDIRECTS):
            if self._stop is not None and self._stop.is_cancelled():
                raise DavError(STOPPED)
            url = urljoin(self._home, str(url))
            if not may_send(self._home, url):
                raise DavError(INSECURE, f"{self._home} leads to {url}")
            answer = super().request(url, method, body, headers, *rest)
            if self._stop is not None and self._stop.is_cancelled():
                raise DavError(STOPPED)
            # The package follows redirects on the same server; a site can also have
            # its calendars on another one (example.org -> cloud.example.org).
            to = answer.headers.get("Location")
            if answer.status not in (301, 302, 307, 308) or not to:
                answer.at = str(getattr(answer, "redirected_to", None) or url)
                return answer
            url = urljoin(url, to)
        raise DavError(SERVER, "Too many redirects")


class Server:
    """One account's server, for one thread."""

    def __init__(
        self,
        address: str,
        user: str,
        password: str,
        agent: str,
        stop: Gio.Cancellable | None = None,
        signed_in: bool = False,
    ):
        """signed_in: password is a pass from signing in in the browser (oauth.py)."""
        self.address = address
        self._client = Client(
            address,
            stop,
            username=user,
            password=password,
            timeout=TIMEOUT_S,
            ssl_verify_cert=trusted_certificates(),
            headers={"User-Agent": agent},
            **({"auth_type": "bearer"} if signed_in else {}),
        )

    def close(self) -> None:
        self._client.close()

    @contextmanager
    def _plainly(self):
        """The package's many errors, as one kind."""
        try:
            yield
        except dav_error.AuthorizationError as e:
            raise DavError(PASSWORD if e.status in (401, None) else SERVER, str(e)) from e
        except dav_error.NotFoundError as e:
            raise DavError(ADDRESS, str(e)) from e
        except requests.exceptions.SSLError as e:
            raise DavError(CERTIFICATE, str(e)) from e
        except requests.exceptions.RequestException as e:
            raise DavError(OFFLINE, str(e)) from e
        except (dav_error.DAVError, etree.LxmlError, AssertionError, ValueError) as e:
            raise DavError(SERVER, f"{type(e).__name__}: {e}") from e

    def _list(self, method: str, url: str, body: str, depth: int | None) -> tuple[list[Entry], str]:
        """A request answered by a list, and the address it was at in the end."""
        headers = {} if depth is None else {"Depth": str(depth)}
        with self._plainly():
            answer = self._client.request(
                url, method, f'<?xml version="1.0" encoding="utf-8"?>\n{body}', headers
            )
        if answer.status in (404, 405, 410, 501):
            raise DavError(ADDRESS, f"{url} answered {answer.status}")
        if answer.status != 207:
            raise DavError(SERVER, f"{url} answered {answer.status}")
        return read_multistatus(answer.raw.encode()), answer.at

    def _props(self, url: str, depth: int, *names: str) -> tuple[list[Entry], str]:
        wanted = "".join(f"<{name}/>" for name in names)
        return self._list(
            "PROPFIND", url, f"<D:propfind {SPACES}><D:prop>{wanted}</D:prop></D:propfind>", depth
        )

    # The account.

    def _doors(self) -> Iterable[tuple[str | None, str]]:
        """Where the account may begin, from the address the person typed: the address of
        the person there, if it says one, and the address that was asked."""
        base = self.address.rstrip("/")
        root = urljoin(self.address, "/")
        starts = [self.address, f"{base}/remote.php/dav/", f"{root}.well-known/caldav", root]
        for start in dict.fromkeys(starts):
            try:
                [entry, *_more], at = self._props(start, 0, "D:current-user-principal", "D:resourcetype")
            except (DavError, ValueError) as e:
                if isinstance(e, ValueError) or e.kind in (ADDRESS, SERVER):
                    continue  # an ordinary web page answers anything
                raise
            principal = _href(entry, f"{D}current-user-principal")
            yield urljoin(at, principal) if principal else None, at

    def find(self) -> Found:
        """The account's calendars and task lists, from the address the person typed."""
        for principal, at in self._doors():
            if principal is None:
                if calendars := self._calendars(at):  # the address of the calendars themselves
                    return Found(calendars, "")
                continue
            with self._plainly():
                person = dav.Principal(self._client, principal)
                homes = [str(person.calendar_home_set.url)]
                try:
                    addresses = person.calendar_user_address_set()
                except (dav_error.DAVError, AssertionError, ValueError):
                    addresses = []  # no invitations there
            mails = [a.strip()[7:] for a in addresses if a and a.strip().lower().startswith("mailto:")]
            calendars = {key(c.url): c for home in homes for c in self._calendars(urljoin(at, home))}
            return Found(list(calendars.values()), mails[0] if mails else "")
        raise DavError(ADDRESS, self.address)

    def busy_times(
        self, me: str, who: Collection[str], start: datetime, end: datetime, uid: str | None = None
    ) -> dict[str, list[Span]]:
        """When these people are busy, as far as the server knows and tells (read_busy)."""
        principal = next((person for person, _at in self._doors() if person), None)
        if principal is None:
            return {}
        [entry, *_more], at = self._props(principal, 0, "C:schedule-outbox-URL")
        outbox = _href(entry, f"{C}schedule-outbox-URL")
        if outbox is None:  # it doesn't do invitations
            return {}
        body = ical.busy_request(me, who, start, end, uid)
        with self._plainly():
            answer = self._client.request(
                urljoin(at, outbox), "POST", body, {"Content-Type": "text/calendar; charset=utf-8"}
            )
        if answer.status != 200:
            raise DavError(SERVER, f"{outbox} answered {answer.status}")
        return read_busy(answer.raw.encode())

    def _calendars(self, url: str) -> list[Remote]:
        entries, at = self._props(
            url,
            1,
            "D:resourcetype",
            "D:displayname",
            "A:calendar-color",
            "C:supported-calendar-component-set",
            "D:current-user-privilege-set",
        )
        found = [_calendar(entry, urljoin(at, entry.href)) for entry in entries]
        return [c for c in found if c is not None and may_send(self.address, c.url)]

    # One calendar.

    def marker(self, url: str) -> str:
        """Something that changes when the calendar does, or "" if the server has no such
        thing. Raises DavError if the calendar isn't there (any more)."""
        entries, _at = self._props(url, 0, "CS:getctag", "D:sync-token", "D:resourcetype")
        if not entries or entries[0].status != 200:
            raise DavError(ADDRESS, url)
        return _text(entries[0], f"{CS}getctag") or _text(entries[0], f"{D}sync-token")

    def etags(self, url: str, kind: str) -> dict[str, tuple[str, str]]:
        """Every event (or task) in the calendar: key -> (address, version)."""
        query = (
            f"<C:calendar-query {SPACES}><D:prop><D:getetag/></D:prop><C:filter>"
            f'<C:comp-filter name="VCALENDAR"><C:comp-filter name="{COMPONENTS[kind]}"/></C:comp-filter>'
            "</C:filter></C:calendar-query>"
        )
        entries, at = self._list("REPORT", url, query, 1)
        out = {}
        for entry in entries:
            if key(entry.href) == key(at):
                if entry.status != 200:  # 507: "there is more than this"
                    raise DavError(SERVER, f"Only part of the list ({entry.status})")
                continue
            etag = _text(entry, f"{D}getetag")
            if entry.status != 200 or not etag:
                raise DavError(SERVER, "An entry without a version")
            out[key(entry.href)] = (urljoin(at, entry.href), etag)
        return out

    def texts(self, url: str, hrefs: Collection[str]) -> Iterable[tuple[str, str, str]]:
        """(address, version, iCalendar text) of these; the ones that are gone are left out."""
        hrefs = list(hrefs)
        for n in range(0, len(hrefs), AT_ONCE):
            asked = {key(href) for href in hrefs[n : n + AT_ONCE]}
            wanted = "".join(f"<D:href>{escape(urlsplit(h).path)}</D:href>" for h in hrefs[n : n + AT_ONCE])
            query = (
                f"<C:calendar-multiget {SPACES}><D:prop><D:getetag/><C:calendar-data/></D:prop>"
                f"{wanted}</C:calendar-multiget>"
            )
            entries, at = self._list("REPORT", url, query, None)
            for entry in entries:
                text, etag = _text(entry, f"{C}calendar-data"), _text(entry, f"{D}getetag")
                if entry.status == 200 and text and etag and key(entry.href) in asked:
                    yield urljoin(at, entry.href), etag, text

    def put(self, href: str, text: str, etag: str | None) -> Answer:
        """Store an event: a new one (etag None), or in place of the version etag."""
        only = {"If-Match": etag} if etag else {"If-None-Match": "*"}
        return self._write("PUT", href, text, {"Content-Type": "text/calendar; charset=utf-8", **only})

    def delete(self, href: str, etag: str) -> Answer:
        return self._write("DELETE", href, "", {"If-Match": etag})

    def _write(self, method: str, href: str, text: str, headers: dict[str, str]) -> Answer:
        with self._plainly():
            try:
                answer = self._client.request(href, method, text, headers)
            except dav_error.AuthorizationError as e:
                if e.status == 403:  # this event isn't allowed, but the password is right
                    return Answer(403, None, href)
                raise
        return Answer(answer.status, answer.headers.get("ETag"), answer.at)
