"""The only way the verification agent can fetch a web page.

The agent chooses URLs, and it reads untrusted pages that may try to steer it, so
every request (and every redirect hop) must pass:

- scheme http/https, default port, no credentials in the URL
- host on the allowlist for this job: known applicant-tracking systems plus the
  company's own domain; job boards whose terms forbid automated access are blocked
  even if they'd otherwise match
- every IP the host resolves to is a public address (no localhost, private ranges,
  cloud metadata at 169.254.169.254, etc.)
- robots.txt allows our user agent

Responses are capped in size. Known gap: DNS is resolved for the check and again by
requests, so a host that changes its answer in between (DNS rebinding) could slip
through. Acceptable for a personal tool on a laptop; noted in the README.
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests

USER_AGENT = "job-agent/1.0 (personal job-search script)"
UA_TOKEN = "job-agent"  # noqa: S105 (the robots.txt user-agent token, not a secret)
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
_SECOND_LEVEL = {"co", "com", "org", "net", "gov", "ac", "edu"}  # e.g. example.co.uk


class FetchBlocked(Exception):
    pass


@dataclass
class Page:
    status: int
    url: str
    text: str


def registrable_domain(host: str) -> str:
    """Naive eTLD+1: 'careers.acme.com' -> 'acme.com', 'jobs.acme.co.uk' -> 'acme.co.uk'."""
    parts = host.lower().rstrip(".").split(".")
    if len(parts) >= 3 and parts[-2] in _SECOND_LEVEL and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _matches(host: str, domains: list[str]) -> str | None:
    host = host.lower().rstrip(".")
    for d in domains:
        d = d.lower().strip().lstrip(".")
        if d and (host == d or host.endswith("." + d)):
            return d
    return None


def allowed_domains_for(company_website: str | None, cfg: dict) -> list[str]:
    allowed = list(cfg.get("fetch_allowed_domains", []))
    if company_website:
        site = company_website if "//" in company_website else "//" + company_website
        host = urlsplit(site).hostname or ""
        if host and not _matches(host, cfg.get("fetch_blocked_domains", [])):
            allowed.append(registrable_domain(host))
    return allowed


def _check_ip(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise FetchBlocked(f"can't resolve {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise FetchBlocked(f"{host} resolves to a non-public address")


def check_url(url: str, allowed: list[str], blocked: list[str]) -> str:
    """Raise FetchBlocked unless url may be fetched; return the host."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise FetchBlocked(f"scheme '{parts.scheme}' not allowed")
    if parts.username or parts.password:
        raise FetchBlocked("credentials in URL not allowed")
    host = parts.hostname or ""
    if not host:
        raise FetchBlocked("no host in URL")
    try:
        port = parts.port
    except ValueError as e:
        raise FetchBlocked("invalid port") from e
    if port not in (None, 80, 443):
        raise FetchBlocked(f"port {port} not allowed")
    if _matches(host, blocked):
        raise FetchBlocked(f"{host} is a job board whose terms forbid automated access")
    if not _matches(host, allowed):
        raise FetchBlocked(f"{host} is not on the allowlist (ATS hosts and the company's own domain)")
    try:
        ipaddress.ip_address(host)
        raise FetchBlocked("IP-address URLs not allowed")
    except ValueError:
        pass
    _check_ip(host)
    return host


class SafeFetcher:
    def __init__(self, allowed: list[str], blocked: list[str], session: Any = None):
        self.allowed, self.blocked = allowed, blocked
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._robots: dict[str, RobotFileParser | None] = {}

    def _get(self, url: str) -> requests.Response:
        return self.session.get(url, timeout=20, allow_redirects=False, stream=True)

    def _robots_allow(self, url: str) -> bool:
        p = urlsplit(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self._robots:
            rp: RobotFileParser | None = None
            try:
                r = self._get(origin + "/robots.txt")
                if r.status_code < 500:  # a server error means assume disallowed (RFC 9309)
                    rp = RobotFileParser()
                    if r.status_code >= 400 or r.is_redirect:
                        rp.parse([])  # no robots.txt: everything allowed
                    else:
                        rp.parse(r.raw.read(500_000, decode_content=True).decode("utf-8", "replace").splitlines())
            except requests.RequestException:
                rp = None
            self._robots[origin] = rp
        rp = self._robots[origin]
        return rp is not None and rp.can_fetch(UA_TOKEN, url)

    def fetch(self, url: str) -> Page:
        for _ in range(MAX_REDIRECTS + 1):
            check_url(url, self.allowed, self.blocked)
            if not self._robots_allow(url):
                raise FetchBlocked("robots.txt disallows this page")
            r = self._get(url)
            if r.is_redirect:
                url = urljoin(url, r.headers.get("location", ""))
                r.close()
                continue
            body = r.raw.read(MAX_BYTES + 1, decode_content=True)
            r.close()
            if len(body) > MAX_BYTES:
                body = body[:MAX_BYTES]
            return Page(r.status_code, url, body.decode(r.encoding or "utf-8", "replace"))
        raise FetchBlocked("too many redirects")
