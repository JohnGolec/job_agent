import io
import socket

import pytest

import safe_fetch
from safe_fetch import FetchBlocked, SafeFetcher, allowed_domains_for, check_url, registrable_domain

ALLOWED = ["greenhouse.io", "quillfeather.example"]
BLOCKED = ["linkedin.com", "indeed.com"]

DNS = {
    "boards.greenhouse.io": "104.18.1.1",
    "careers.quillfeather.example": "93.184.216.34",
    "evil.quillfeather.example": "169.254.169.254",   # cloud metadata
    "intranet.quillfeather.example": "10.0.0.5",
    "local.quillfeather.example": "127.0.0.1",
    "v6.quillfeather.example": "::1",
}


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    def getaddrinfo(host, *a, **kw):
        if host not in DNS:
            raise socket.gaierror("unknown")
        return [(None, None, None, "", (DNS[host], 0))]
    monkeypatch.setattr(safe_fetch.socket, "getaddrinfo", getaddrinfo)


def test_public_allowlisted_url_passes():
    assert check_url("https://boards.greenhouse.io/acme/jobs/1", ALLOWED, BLOCKED) == "boards.greenhouse.io"
    assert check_url("https://careers.quillfeather.example/jobs", ALLOWED, BLOCKED)


@pytest.mark.parametrize("url, why", [
    ("file:///etc/passwd", "scheme"),
    ("ftp://boards.greenhouse.io/x", "scheme"),
    ("https://user:pw@boards.greenhouse.io/x", "credentials"),
    ("https://boards.greenhouse.io:8080/x", "port 8080"),
    ("https://www.linkedin.com/jobs/view/1", "terms forbid"),
    ("https://example.org/careers", "not on the allowlist"),
    ("https://greenhouse.io.attacker.example/x", "not on the allowlist"),
    ("http://169.254.169.254/latest/meta-data/", "not on the allowlist"),
    ("https://evil.quillfeather.example/", "non-public"),
    ("https://intranet.quillfeather.example/", "non-public"),
    ("https://local.quillfeather.example/", "non-public"),
    ("https://v6.quillfeather.example/", "non-public"),
])
def test_blocked_urls(url, why):
    with pytest.raises(FetchBlocked, match=why):
        check_url(url, ALLOWED, BLOCKED)


def test_ip_literal_on_allowlist_is_still_refused():
    with pytest.raises(FetchBlocked, match="IP-address"):
        check_url("http://10.0.0.5/", ["10.0.0.5"], [])


def test_allowed_domains_include_the_company_site_but_never_a_blocked_board():
    cfg = {"fetch_allowed_domains": ["greenhouse.io"], "fetch_blocked_domains": BLOCKED}
    assert allowed_domains_for("https://careers.quillfeather.example/x", cfg) == ["greenhouse.io", "quillfeather.example"]
    assert allowed_domains_for("linkedin.com/company/acme", cfg) == ["greenhouse.io"]
    assert allowed_domains_for(None, cfg) == ["greenhouse.io"]
    assert registrable_domain("jobs.acme.co.uk") == "acme.co.uk"


class _Raw(io.BytesIO):
    def read(self, n=-1, decode_content=True):  # mirrors urllib3: read(n, decode_content)
        return super().read(n)


class FakeResp:
    def __init__(self, status=200, body=b"", location=None):
        self.status_code, self.encoding = status, "utf-8"
        self.headers = {"location": location} if location else {}
        self.is_redirect = location is not None
        self.raw = _Raw(body)

    def close(self):
        pass


class FakeSession:
    def __init__(self, routes):
        self.routes, self.headers, self.seen = routes, {}, []

    def get(self, url, **kw):
        assert kw["allow_redirects"] is False
        self.seen.append(url)
        return self.routes.get(url, FakeResp(404))


def fetcher(routes):
    return SafeFetcher(ALLOWED, BLOCKED, session=FakeSession(routes))


def test_fetch_ok_and_sends_honest_user_agent():
    f = fetcher({"https://careers.quillfeather.example/jobs": FakeResp(200, b"<p>AppSec</p>")})
    page = f.fetch("https://careers.quillfeather.example/jobs")
    assert page.status == 200 and "AppSec" in page.text
    assert f.session.headers["User-Agent"].startswith("job-agent/")


def test_redirect_to_metadata_address_is_blocked():
    f = fetcher({"https://careers.quillfeather.example/go": FakeResp(302, location="https://evil.quillfeather.example/")})
    with pytest.raises(FetchBlocked, match="non-public"):
        f.fetch("https://careers.quillfeather.example/go")
    assert "https://evil.quillfeather.example/" not in f.session.seen


def test_redirect_off_the_allowlist_is_blocked():
    f = fetcher({"https://careers.quillfeather.example/go": FakeResp(301, location="https://www.linkedin.com/jobs/1")})
    with pytest.raises(FetchBlocked, match="terms forbid"):
        f.fetch("https://careers.quillfeather.example/go")


def test_robots_txt_is_respected():
    robots = FakeResp(200, b"User-agent: job-agent\nDisallow: /private\n")
    f = fetcher({"https://careers.quillfeather.example/robots.txt": robots,
                 "https://careers.quillfeather.example/ok": FakeResp(200, b"fine")})
    with pytest.raises(FetchBlocked, match="robots"):
        f.fetch("https://careers.quillfeather.example/private/jobs")
    assert f.fetch("https://careers.quillfeather.example/ok").text == "fine"


def test_robots_server_error_means_disallowed():
    f = fetcher({"https://careers.quillfeather.example/robots.txt": FakeResp(503)})
    with pytest.raises(FetchBlocked, match="robots"):
        f.fetch("https://careers.quillfeather.example/jobs")


def test_response_size_is_capped():
    big = b"a" * (safe_fetch.MAX_BYTES + 5000)
    f = fetcher({"https://careers.quillfeather.example/big": FakeResp(200, big)})
    assert len(f.fetch("https://careers.quillfeather.example/big").text) == safe_fetch.MAX_BYTES
