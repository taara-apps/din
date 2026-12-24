# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Talking to a CalDAV server (RFC 4791): finding an account's calendars, and reading and
writing the events and tasks in one. Everything here waits for the network, so it's only
used on the sync thread (accounts.py), with a Server of its own per sync.

The password goes only to the server the person typed (or another of the same site: iCloud
moves accounts to p42-caldav.icloud.com), and only over https."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from xml.sax.saxutils import escape

import gi

gi.require_version("Soup", "3.0")
from gi.repository import Gio, GLib, Soup

TIMEOUT_S = 30
MAX_ANSWER = 64_000_000  # bytes
CHUNK = 65536
MAX_REDIRECTS = 5
AT_ONCE = 50  # events asked for in one request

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
    body: bytes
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


def may_send(home: str, url: str) -> bool:
    """May the password for home be sent to url?"""
    a, b = urlsplit(home), urlsplit(url)
    if not (_safe(url) and a.hostname and b.hostname):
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
    props: dict[str, ET.Element]  # only those it gave


def _status(text: str | None) -> int:
    match = re.search(r"\s(\d{3})(\s|$)", text or "")
    return int(match[1]) if match else 0


def read_multistatus(body: bytes) -> list[Entry]:
    """Raises DavError if any of it can't be read: half an answer must never look like
    a short one."""
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise DavError(SERVER, "The answer has a document type")
    try:
        root = ET.fromstring(body)
    except (ET.ParseError, ValueError, LookupError, RecursionError) as e:
        raise DavError(SERVER, f"The answer isn't readable: {e}") from e
    if root.tag != f"{D}multistatus":
        raise DavError(SERVER, f"Not a list: {root.tag[:60]}")
    entries = []
    for response in root.iter(f"{D}response"):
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


class Server:
    """One account's server, for one thread."""

    def __init__(
        self, address: str, user: str, password: str, agent: str, stop: Gio.Cancellable | None = None
    ):
        self.address = address
        self._user, self._password = user, password
        self._stop = stop
        self._session = Soup.Session(user_agent=agent, timeout=TIMEOUT_S, idle_timeout=TIMEOUT_S)

    # Requests.

    def _authenticate(self, message: Soup.Message, auth: Soup.Auth, retrying: bool) -> bool:
        if retrying or auth.is_for_proxy() or not may_send(self.address, message.get_uri().to_string()):
            return False
        auth.authenticate(self._user, self._password)
        return True

    def _send(self, method: str, url: str, body: str | None, headers: dict[str, str]) -> Answer:
        """One request. Redirects are followed here, so that the password can't be sent
        somewhere else."""
        for _n in range(MAX_REDIRECTS):
            if not may_send(self.address, url):
                raise DavError(INSECURE, f"{self.address} leads to {url}")
            message = Soup.Message.new(method, url)
            if message is None:
                raise DavError(ADDRESS, url)
            message.add_flags(Soup.MessageFlags.NO_REDIRECT)
            message.connect("authenticate", self._authenticate)
            for name, value in headers.items():
                message.get_request_headers().replace(name, value)
            if body is not None:
                kind = "text/calendar; charset=utf-8" if method == "PUT" else "application/xml; charset=utf-8"
                data = GLib.Bytes.new(body.encode())
                message.set_request_body_from_bytes(kind, data)
                # Sent again after "sign in first": the body has to be given again too.
                message.connect("restarted", lambda m, k=kind, d=data: m.set_request_body_from_bytes(k, d))
            try:
                stream = self._session.send(message, self._stop)
                data = self._read(stream)
            except GLib.Error as e:
                raise self._failure(e) from e
            status = int(message.get_status())
            answer = message.get_response_headers()
            if status in (301, 302, 307, 308) and (to := answer.get_one("Location")):
                url = urljoin(url, to)
                continue
            if status == 401:
                raise DavError(PASSWORD, url)
            return Answer(status, answer.get_one("ETag"), data, url)
        raise DavError(SERVER, "Too many redirects")

    def _read(self, stream: Gio.InputStream) -> bytes:
        chunks, size = [], 0
        try:
            while data := stream.read_bytes(CHUNK, self._stop).get_data():
                size += len(data)
                if size > MAX_ANSWER:
                    raise DavError(SERVER, "The answer is too big")
                chunks.append(data)
        finally:
            stream.close(None)
        return b"".join(chunks)

    @staticmethod
    def _failure(e: GLib.Error) -> DavError:
        if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
            return DavError(STOPPED)
        if e.domain == GLib.quark_to_string(Gio.tls_error_quark()):
            return DavError(CERTIFICATE, e.message)
        return DavError(OFFLINE, e.message)

    def _list(self, method: str, url: str, body: str, depth: int) -> tuple[list[Entry], str]:
        """A request answered by a list, and the address it was at in the end."""
        body = f'<?xml version="1.0" encoding="utf-8"?>\n{body}'
        answer = self._send(method, url, body, {"Depth": str(depth)})
        if answer.status in (404, 405, 410, 501):
            raise DavError(ADDRESS, f"{url} answered {answer.status}")
        if answer.status != 207:
            raise DavError(SERVER, f"{url} answered {answer.status}")
        return read_multistatus(answer.body), answer.url

    def _props(self, url: str, depth: int, *names: str) -> tuple[list[Entry], str]:
        wanted = "".join(f"<{name}/>" for name in names)
        return self._list(
            "PROPFIND", url, f"<D:propfind {SPACES}><D:prop>{wanted}</D:prop></D:propfind>", depth
        )

    # The account.

    def find(self) -> Found:
        """The account's calendars and task lists, from the address the person typed."""
        base = self.address.rstrip("/")
        root = urljoin(self.address, "/")
        starts = [self.address, f"{base}/remote.php/dav/", f"{root}.well-known/caldav", root]
        for start in dict.fromkeys(starts):
            try:
                entries, at = self._props(
                    start, 0, "D:current-user-principal", "D:resourcetype", "C:calendar-home-set"
                )
            except DavError as e:
                if e.kind in (ADDRESS, SERVER):  # an ordinary web page answers anything
                    continue
                raise
            for entry in entries[:1]:
                principal = _href(entry, f"{D}current-user-principal")
                homes = [_href(entry, f"{C}calendar-home-set")]
                email = ""
                if principal:
                    homes, email = self._principal(urljoin(at, principal))
                calendars = [c for home in homes if home for c in self._calendars(urljoin(at, home))]
                if not calendars and (principal is None or _calendar(entry, at)):
                    calendars = self._calendars(at)  # the address of the calendars themselves
                if calendars or any(homes):
                    unique = {key(c.url): c for c in calendars}
                    return Found(list(unique.values()), email)
        raise DavError(ADDRESS, self.address)

    def _principal(self, url: str) -> tuple[list[str], str]:
        entries, at = self._props(url, 0, "C:calendar-home-set", "C:calendar-user-address-set")
        homes, email = [], ""
        for entry in entries[:1]:
            if (home := entry.props.get(f"{C}calendar-home-set")) is not None:
                homes = [urljoin(at, h.text.strip()) for h in home.findall(f"{D}href") if h.text]
            if (known := entry.props.get(f"{C}calendar-user-address-set")) is not None:
                hrefs = [
                    h
                    for h in known.findall(f"{D}href")
                    if (h.text or "").strip().lower().startswith("mailto:")
                ]
                hrefs.sort(key=lambda h: h.get("preferred") != "1")
                email = hrefs[0].text.strip()[len("mailto:") :] if hrefs else ""
        return homes, email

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
            entries, at = self._list("REPORT", url, query, 1)
            for entry in entries:
                text, etag = _text(entry, f"{C}calendar-data"), _text(entry, f"{D}getetag")
                if entry.status == 200 and text and etag and key(entry.href) in asked:
                    yield urljoin(at, entry.href), etag, text

    def put(self, href: str, text: str, etag: str | None) -> Answer:
        """Store an event: a new one (etag None), or in place of the version etag."""
        only = {"If-Match": etag} if etag else {"If-None-Match": "*"}
        return self._send("PUT", href, text, only)

    def delete(self, href: str, etag: str) -> Answer:
        return self._send("DELETE", href, None, {"If-Match": etag})
