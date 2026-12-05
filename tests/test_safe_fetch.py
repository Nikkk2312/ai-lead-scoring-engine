"""
Fetching addresses that come from a lead list.

A lead list is outside input, and on the public demo anyone can upload one.
Its domains decide which hosts the server calls, so a fetch must never reach
the server's own network. Security regression: the private-host check ran
once on the domain, but the fetch then followed redirects on its own and
looked the name up a second time, so a public site could send the server to
a private address.

No test here uses the internet. Lookups and pages are canned, and the tests
that need real sockets talk to a small server on this computer only.
"""
import gzip
import http.server
import socket
import threading

import pytest
import requests

import enrichment
import integrations
from enrichment import BlockedHost

PUBLIC = "93.184.216.34"
PUBLIC_2 = "151.101.1.69"
PUBLIC_V6 = "2606:4700:4700::1111"
SITE = "good-site.nosuchtld"            # a made-up name: nothing here is ever looked up for real
CAREERS_PAGE = (b"<html><body><h1>Join us</h1>"
                b"<a href='/jobs/1'>Senior Engineer</a><a href='/jobs/2'>Product Designer</a>"
                b"<a href='/jobs/3'>Sales Manager</a></body></html>")


class FakeNet:
    """Canned name lookups and canned pages. Records every lookup and every connection."""

    def __init__(self):
        self.dns = {SITE: [PUBLIC], "www." + SITE: [PUBLIC_2]}
        self.pages = {}
        self.lookups = []
        self.connections = []

    def resolve(self, host, port):
        self.lookups.append(host)
        answer = self.dns.get(host)
        if answer is None:
            raise socket.gaierror("no such host")
        if answer and isinstance(answer[0], list):          # a different answer on each lookup
            turn = self.lookups.count(host) - 1
            return answer[min(turn, len(answer) - 1)]
        return answer

    def request(self, scheme, host, port, address, target, timeout, headers):
        self.connections.append({"scheme": scheme, "host": host, "port": port, "address": address, "target": target})
        return self.pages.get((host, target), (404, {"Content-Type": "text/html"}, b"not found"))

    def page(self, host, target, status=200, body=b"<html><body>hello</body></html>", location=None):
        headers = {"Content-Type": "text/html; charset=utf-8"}
        if location:
            headers["Location"] = location
        self.pages[(host, target)] = (status, headers, body)


@pytest.fixture()
def net(monkeypatch):
    fake = FakeNet()
    monkeypatch.setattr(enrichment, "ALLOW_PRIVATE_HOSTS", False)
    monkeypatch.setattr(enrichment, "_resolve", fake.resolve)
    monkeypatch.setattr(enrichment, "_pinned_request", fake.request)
    monkeypatch.setattr(enrichment, "_rate_limit", lambda: None)
    return fake


# ----- which addresses count as public -----

@pytest.mark.parametrize("address", [
    "127.0.0.1", "127.8.8.8", "10.0.0.5", "172.16.3.4", "192.168.1.1",          # loopback and private
    "169.254.10.10", "0.0.0.0", "224.0.0.1", "240.0.0.1", "255.255.255.255",    # link-local, unspecified, multicast, reserved
    "100.64.0.1", "198.18.0.1", "192.0.2.10",                                   # shared, benchmark and documentation ranges
    "169.254.169.254", "169.254.170.2", "100.100.100.200", "192.0.0.192",       # cloud metadata addresses
    "::1", "::", "fe80::1", "fc00::1", "fd12:3456:789a::1", "ff02::1", "2001:db8::1", "fd00:ec2::254",
    "fec0::1",                                                                  # the old site-local range
    "::ffff:127.0.0.1", "::ffff:10.0.0.5", "::ffff:169.254.169.254",            # IPv4 carried inside IPv6
    "64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "2002:a9fe:a9fe::1",
    "not-an-address",
])
def test_addresses_that_are_not_public_are_refused(address):
    assert enrichment.address_problem(address) is not None


@pytest.mark.parametrize("address", [PUBLIC, PUBLIC_2, "8.8.8.8", "1.1.1.1", PUBLIC_V6, "2001:4860:4860::8888"])
def test_public_addresses_are_allowed(address):
    assert enrichment.address_problem(address) is None


def test_metadata_addresses_get_their_own_reason():
    assert "metadata" in enrichment.address_problem("169.254.169.254")
    assert "metadata" in enrichment.address_problem("::ffff:169.254.169.254")


@pytest.mark.parametrize("answer", [
    [PUBLIC, "10.0.0.5"], ["10.0.0.5", PUBLIC], [PUBLIC, "::1"], [PUBLIC_V6, "fe80::1"], [PUBLIC, "169.254.169.254"],
])
def test_a_name_with_one_private_address_among_public_ones_is_refused(net, answer):
    """Every address a name resolves to is checked, IPv4 and IPv6, not only the first."""
    net.dns["mixed.nosuchtld"] = answer
    with pytest.raises(BlockedHost):
        enrichment.checked_addresses("mixed.nosuchtld")
    assert enrichment.check_public_host("mixed.nosuchtld") is not None
    with pytest.raises(BlockedHost):
        enrichment.safe_get("https://mixed.nosuchtld/")
    assert net.connections == []


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "localhost", "", "169.254.169.254", "::1", "[::1]",
                                  "2130706433", "no-such-name.nosuchtld"])
def test_hosts_that_are_not_public_names_are_refused(net, host):
    assert enrichment.check_public_host(host) is not None
    with pytest.raises(BlockedHost):
        enrichment.checked_addresses(host)


def test_a_public_name_passes_the_check(net):
    net.dns["both.nosuchtld"] = [PUBLIC, PUBLIC_V6]
    assert enrichment.check_public_host(SITE) is None
    assert enrichment.checked_addresses("both.nosuchtld") == [PUBLIC, PUBLIC_V6]


# ----- redirects -----

BAD_REDIRECTS = [
    "http://internal.nosuchtld/admin",              # a name that resolves to a private address
    "https://internal.nosuchtld/",
    "http://169.254.169.254/latest/meta-data/",     # cloud metadata, by address
    "http://127.0.0.1:8080/",
    "http://10.0.0.5/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "//169.254.169.254/latest/",                    # no scheme given: still an address
    "https://localhost/",
    "http://2130706433/",                           # 127.0.0.1 written as one number
    "http://0x7f.0.0.1/",
    "http://someone:secret@" + SITE + "/",          # a user name in the address
    "file:///etc/passwd",
    "ftp://" + SITE + "/file",
    "gopher://" + SITE + "/",
    "javascript:alert(1)",
    "data:text/html,hello",
]


@pytest.mark.parametrize("location", BAD_REDIRECTS)
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_to_a_private_or_odd_address_is_refused(net, location, status):
    """The first hop is public. The page then points somewhere the server must not go."""
    net.dns["internal.nosuchtld"] = ["10.0.0.5"]
    net.page(SITE, "/", status=status, body=b"", location=location)
    with pytest.raises(BlockedHost):
        enrichment.safe_get("https://" + SITE)
    assert len(net.connections) == 1                    # only the public first hop was ever contacted
    assert net.connections[0]["address"] == PUBLIC


def test_a_redirect_two_hops_later_is_refused_as_well(net):
    net.dns["internal.nosuchtld"] = ["192.168.1.1"]
    net.page(SITE, "/", status=301, location="https://www." + SITE + "/")
    net.page("www." + SITE, "/", status=302, location="http://internal.nosuchtld/")
    with pytest.raises(BlockedHost) as refused:
        enrichment.safe_get("https://" + SITE)
    assert "private network" in str(refused.value)
    assert [c["address"] for c in net.connections] == [PUBLIC, PUBLIC_2]


def test_a_normal_redirect_is_still_followed(net):
    net.page(SITE, "/", status=301, location="https://www." + SITE + "/home?lang=en")
    net.page("www." + SITE, "/home?lang=en", body=b"<html><body>Welcome</body></html>")
    response = enrichment.safe_get("https://" + SITE)
    assert response.status_code == 200
    assert "Welcome" in response.text
    assert response.url == "https://www." + SITE + "/home?lang=en"
    assert [(c["host"], c["address"], c["target"]) for c in net.connections] == [
        (SITE, PUBLIC, "/"), ("www." + SITE, PUBLIC_2, "/home?lang=en")]


def test_a_redirect_to_a_path_on_the_same_site_is_followed(net):
    net.page(SITE, "/", status=302, location="/en/")
    net.page(SITE, "/en/", body=b"<html><body>English</body></html>")
    assert "English" in enrichment.safe_get("https://" + SITE).text
    assert [c["target"] for c in net.connections] == ["/", "/en/"]


def test_three_redirects_are_followed_and_a_fourth_is_not(net):
    for step in range(3):
        net.page(SITE, f"/{step}", status=302, location=f"/{step + 1}")
    net.page(SITE, "/3", body=b"<html><body>the end</body></html>")
    assert "the end" in enrichment.safe_get(f"https://{SITE}/0").text
    assert len(net.connections) == 4

    net.connections.clear()
    net.page(SITE, "/3", status=302, location="/4")
    net.page(SITE, "/4", body=b"<html><body>too far</body></html>")
    with pytest.raises(BlockedHost) as refused:
        enrichment.safe_get(f"https://{SITE}/0")
    assert "Too many redirects" in str(refused.value)
    assert len(net.connections) == enrichment.MAX_REDIRECTS + 1
    assert enrichment.MAX_REDIRECTS == 3


def test_a_redirect_loop_ends(net):
    net.page(SITE, "/", status=302, location="/")
    with pytest.raises(BlockedHost):
        enrichment.safe_get("https://" + SITE)
    assert len(net.connections) == 4


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://" + SITE + "/", "gopher://" + SITE, SITE,
                                 "https://someone@" + SITE + "/", "https://" + PUBLIC + "/", "https:///nohost"])
def test_only_plain_http_and_https_names_are_fetched(net, url):
    with pytest.raises(BlockedHost):
        enrichment.safe_get(url)
    assert net.connections == []


@pytest.mark.parametrize("url", ["https://[not-an-address", "https://[::1"])
def test_an_address_that_cannot_be_read_is_refused(net, url):
    """A broken address is a refusal like any other, not an error the callers do not expect."""
    with pytest.raises(BlockedHost):
        enrichment.safe_get(url)
    assert net.connections == []


def test_a_redirect_that_cannot_be_read_is_refused(net, db):
    """A site that answers with a broken Location must not make its lead fail with an error."""
    net.page(SITE, "/", status=302, location="http://[not-an-address")
    net.page(SITE, "/careers", status=302, location="http://[not-an-address")
    with pytest.raises(BlockedHost):
        enrichment.safe_get("https://" + SITE)
    assert len(net.connections) == 1
    assert "Not a valid web address" in enrichment.fetch_website(SITE)["error"]
    assert enrichment.scrape_careers(SITE)["jobs_count"] == 0


# ----- a second lookup cannot change the target -----

def test_the_connection_goes_to_the_address_that_was_checked(net):
    """
    The name gives a public address the first time and a private one after that.
    One fetch looks the name up once, checks that answer and connects to it.
    """
    net.dns["rebind.nosuchtld"] = [[PUBLIC], ["127.0.0.1"]]
    net.page("rebind.nosuchtld", "/")
    response = enrichment.safe_get("https://rebind.nosuchtld/")
    assert response.status_code == 200
    assert net.lookups == ["rebind.nosuchtld"]                  # looked up once, not once to check and once to connect
    assert [c["address"] for c in net.connections] == [PUBLIC]

    with pytest.raises(BlockedHost):                            # the next fetch sees the private answer and stops
        enrichment.safe_get("https://rebind.nosuchtld/")
    assert len(net.connections) == 1


def test_each_hop_of_a_redirect_is_looked_up_once_and_pinned(net):
    net.dns["www." + SITE] = [[PUBLIC_2], ["10.0.0.5"]]
    net.page(SITE, "/", status=301, location="https://www." + SITE + "/")
    net.page("www." + SITE, "/")
    assert enrichment.safe_get("https://" + SITE).status_code == 200
    assert net.lookups == [SITE, "www." + SITE]
    assert [c["address"] for c in net.connections] == [PUBLIC, PUBLIC_2]


def test_private_hosts_can_still_be_allowed_on_purpose(net, monkeypatch):
    """ALLOW_PRIVATE_HOSTS is the documented switch for scoring sites on your own network."""
    monkeypatch.setattr(enrichment, "ALLOW_PRIVATE_HOSTS", True)
    net.dns["intranet.nosuchtld"] = ["10.0.0.5"]
    net.page("intranet.nosuchtld", "/")
    assert enrichment.check_public_host("intranet.nosuchtld") is None
    assert enrichment.safe_get("http://intranet.nosuchtld/").status_code == 200
    assert net.connections[0]["address"] == "10.0.0.5"


# ----- the website fetch and the careers scrape use this path -----

def test_website_fetch_reports_a_refused_redirect_and_does_not_keep_it(net, db):
    net.page(SITE, "/", status=302, location="http://169.254.169.254/latest/meta-data/")
    result = enrichment.fetch_website(SITE)
    assert result["html"] is None and result["status"] is None
    assert "not a company domain" in result["error"]
    assert len(net.connections) == 1
    again = enrichment.fetch_website(SITE)                      # a refusal is not cached as a page
    assert again["from_cache"] is False and again["html"] is None


def test_website_fetch_refuses_a_private_site_without_connecting(net, db):
    net.dns["inside.nosuchtld"] = ["192.168.1.1"]
    result = enrichment.fetch_website("inside.nosuchtld")
    assert result["html"] is None
    assert "private network" in result["error"]
    assert net.connections == []


def test_website_fetch_still_reads_a_normal_site(net, db):
    net.page(SITE, "/", status=301, location="https://www." + SITE + "/")
    net.page("www." + SITE, "/", body="<html><body>Café tools for teams</body></html>".encode("utf-8"))
    result = enrichment.fetch_website(SITE)
    assert result["status"] == 200 and result["error"] is None
    assert "Café tools for teams" in result["html"]
    assert enrichment.fetch_website(SITE)["from_cache"] is True


def test_careers_scrape_stops_at_a_refused_redirect(net):
    net.page(SITE, "/careers", status=302, location="http://169.254.169.254/latest/meta-data/")
    net.page(SITE, "/jobs", body=CAREERS_PAGE)
    result = enrichment.scrape_careers(SITE)
    assert result["jobs_count"] == 0 and result["signal"] == "none"
    assert [c["target"] for c in net.connections] == ["/careers"]       # it did not carry on to the other paths


def test_careers_scrape_never_connects_to_a_private_site(net):
    net.dns["inside.nosuchtld"] = ["10.0.0.5"]
    result = enrichment.scrape_careers("inside.nosuchtld")
    assert result["jobs_count"] == 0
    assert net.connections == []


def test_careers_scrape_still_reads_a_normal_site(net):
    net.page(SITE, "/jobs", status=301, location="https://www." + SITE + "/jobs")
    net.page("www." + SITE, "/jobs", body=CAREERS_PAGE)
    result = enrichment.scrape_careers(SITE)
    assert result["jobs_count"] >= 3
    assert result["signal"] != "none"
    assert [c["target"] for c in net.connections] == ["/careers", "/jobs", "/jobs"]


def test_sample_domains_make_no_lookups_at_all(net, db):
    assert enrichment.fetch_website("brightloop.example")["html"] is None
    assert enrichment.scrape_careers("brightloop.example")["jobs_count"] == 0
    assert net.lookups == [] and net.connections == []


def test_every_fetch_of_a_lead_address_goes_through_the_checked_path():
    """Nothing in the enrichment code may call requests.get on a lead's own address."""
    import inspect
    for function in (enrichment.fetch_website, enrichment.scrape_careers, enrichment._fetch_with_retry):
        source = inspect.getsource(function)
        assert "requests.get" not in source and "allow_redirects" not in source, function.__name__
    assert "safe_get(" in inspect.getsource(enrichment._fetch_with_retry)


# ----- the real connection code, against a small server on this computer -----

class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get("Host")))
        if self.path in ("/start", "/start-accent"):
            self.send_response(302)
            # The second one is how some sites send a path with an accented letter: raw UTF-8 bytes.
            self.send_header("Location", "/landed" if self.path == "/start" else b"/caf\xc3\xa9/".decode("latin-1"))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/big":
            body = b"x" * 400_000
        elif self.path == "/gz":
            body = gzip.compress(b"<html><body>" + b"squeezed " * 2000 + b"</body></html>")
        else:
            body = b"<html><body>landed</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if self.path == "/gz":
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass                    # the reader stopped at the size cap and closed the connection


@pytest.fixture()
def local_server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.seen = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def test_the_request_goes_to_the_given_address_under_the_given_name(local_server):
    """The name below does not exist. The request still arrives, because the connection uses the address."""
    port = local_server.server_address[1]
    status, headers, body = enrichment._pinned_request(
        "http", "name-that-does-not-exist.nosuchtld", port, "127.0.0.1", "/page?x=1", 5, enrichment.REQUEST_HEADERS)
    assert status == 200 and b"landed" in body
    assert local_server.seen == [("/page?x=1", f"name-that-does-not-exist.nosuchtld:{port}")]


def test_the_connection_code_never_follows_a_redirect_itself(local_server):
    port = local_server.server_address[1]
    status, headers, body = enrichment._pinned_request("http", "x.nosuchtld", port, "127.0.0.1", "/start", 5, {})
    assert status == 302 and body == b""
    assert {k.lower(): v for k, v in headers.items()}["location"] == "/landed"
    assert [path for path, _ in local_server.seen] == ["/start"]


def test_a_response_is_cut_at_the_size_cap(local_server, monkeypatch):
    monkeypatch.setattr(enrichment, "MAX_RESPONSE_BYTES", 50_000)
    port = local_server.server_address[1]
    status, _, body = enrichment._pinned_request("http", "x.nosuchtld", port, "127.0.0.1", "/big", 5, {})
    assert status == 200
    assert len(body) == 50_000
    assert enrichment.MAX_RESPONSE_BYTES == 50_000


def test_a_compressed_page_is_read_and_the_cap_counts_the_real_size(local_server, monkeypatch):
    port = local_server.server_address[1]
    _, _, body = enrichment._pinned_request("http", "x.nosuchtld", port, "127.0.0.1", "/gz", 5, {})
    assert body.startswith(b"<html><body>squeezed") and len(body) > 18_000
    monkeypatch.setattr(enrichment, "MAX_RESPONSE_BYTES", 5_000)
    _, _, body = enrichment._pinned_request("http", "x.nosuchtld", port, "127.0.0.1", "/gz", 5, {})
    assert len(body) == 5_000


def test_real_sockets_from_start_to_end(local_server, monkeypatch):
    """With private hosts allowed on purpose, a redirect is followed by hand over real sockets."""
    port = local_server.server_address[1]
    monkeypatch.setattr(enrichment, "ALLOW_PRIVATE_HOSTS", True)
    response = enrichment.safe_get(f"http://127.0.0.1:{port}/start", timeout=5)
    assert response.status_code == 200 and "landed" in response.text
    assert response.url == f"http://127.0.0.1:{port}/landed"
    assert [path for path, _ in local_server.seen] == ["/start", "/landed"]

    local_server.seen.clear()
    monkeypatch.setattr(enrichment, "ALLOW_PRIVATE_HOSTS", False)
    with pytest.raises(BlockedHost):
        enrichment.safe_get(f"http://127.0.0.1:{port}/start", timeout=5)
    assert local_server.seen == []                          # the default: this computer is never contacted


def test_a_redirect_to_a_path_with_an_accented_letter_is_followed(local_server, monkeypatch):
    """Header text arrives as Latin-1. A Location sent as UTF-8 must reach the page the site meant."""
    port = local_server.server_address[1]
    monkeypatch.setattr(enrichment, "ALLOW_PRIVATE_HOSTS", True)
    response = enrichment.safe_get(f"http://127.0.0.1:{port}/start-accent", timeout=5)
    assert response.status_code == 200
    assert [path for path, _ in local_server.seen] == ["/start-accent", "/caf%C3%A9/"]


def test_a_site_that_cannot_be_reached_is_an_ordinary_failure(monkeypatch):
    """A refused connection is a network error (tried again later), not a blocked host."""
    monkeypatch.setattr(enrichment, "ALLOW_PRIVATE_HOSTS", True)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
    with pytest.raises(requests.RequestException):
        enrichment.safe_get(f"http://127.0.0.1:{free_port}/", timeout=3)


# ----- the webhook export -----

class _Posted:
    def __init__(self, status_code):
        self.status_code = status_code


def test_webhook_export_does_not_follow_redirects(monkeypatch):
    calls = []

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return _Posted(302 if "moved" in url else 200)

    monkeypatch.setattr(integrations.requests, "post", fake_post)
    leads = [{"company_name": "Brightloop", "domain": "brightloop.example", "total_score": 81, "tier": "Hot"}]

    sent = integrations.export_to_webhook(leads, "https://hooks.nosuchtld/catch/1")
    assert sent == {"status": "sent", "http_status": 200}
    assert calls[0][1]["allow_redirects"] is False

    moved = integrations.export_to_webhook(leads, "https://hooks.nosuchtld/moved")
    assert moved["status"] == "error" and "redirect" in moved["error"]

    for bad in ("file:///etc/passwd", "ftp://hooks.nosuchtld/x", "hooks.nosuchtld/catch"):
        assert integrations.export_to_webhook(leads, bad)["status"] == "error"
    assert len(calls) == 2
    assert integrations.export_to_webhook(leads, "")["status"] == "skipped"
