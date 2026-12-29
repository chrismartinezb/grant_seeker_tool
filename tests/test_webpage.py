import socket

import pytest
import requests

from grant_digest import webpage


class Response:
    encoding = "ISO-8859-1"  # what requests assumes when the page doesn't say

    def __init__(self, body=b"", location="", kind="text/html"):
        self.body, self.is_redirect = body, bool(location)
        self.headers = {"content-type": kind, "location": location}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield self.body


@pytest.fixture
def web(monkeypatch):
    """Fake pages by link, and a fake address for each host."""
    pages, addresses = {}, {}

    def lookup(name, port, **_):
        return [(0, 0, 0, "", (addresses.get(name, "93.184.216.34"), port))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(requests, "get", lambda link, **_: pages[link])
    return pages, addresses


def test_only_the_visible_text_is_kept_with_its_accents(web):
    web[0]["https://a.org/"] = Response(
        "<style>x{}</style><script>var a='<p>no</p>'</script><!-- no --><p>Convocatoria&nbsp;ártica</p><p>Abierta</p>".encode()
    )
    assert webpage.fetch("https://a.org/") == "Convocatoria ártica\nAbierta"


@pytest.mark.parametrize(
    "link", ["http://a.org/", "file:///etc/passwd", "https://a.org:8080/", "https://inside.org/", "nonsense"]
)
def test_only_public_https_pages_are_read(web, link):
    web[1]["inside.org"] = "169.254.169.254"
    with pytest.raises(webpage.Unreadable):
        webpage.fetch(link)


def test_a_redirect_is_followed_but_checked_too(web):
    pages, addresses = web
    pages["https://a.org/"] = Response(location="/new")
    pages["https://a.org/new"] = Response(b"<p>hi</p>")
    assert webpage.fetch("https://a.org/") == "hi"
    addresses["inside.org"] = "10.0.0.1"
    pages["https://a.org/"] = Response(location="https://inside.org/")
    with pytest.raises(webpage.Unreadable):
        webpage.fetch("https://a.org/")


@pytest.mark.parametrize("response", [Response(b"%PDF", kind="application/pdf"), Response(b"<p> </p>")])
def test_a_page_without_text_is_unreadable(web, response):
    web[0]["https://a.org/"] = response
    with pytest.raises(webpage.Unreadable):
        webpage.fetch("https://a.org/")


def test_a_broken_link_has_no_host():
    assert webpage.host("https://www.a.org/x") == "a.org"
    assert webpage.host("https://[oops") == ""
