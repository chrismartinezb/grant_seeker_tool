"""Test the downloading of web pages."""

import socket

import pytest
import requests

from grant_digest import webpage


class Response:
    """A fake streamed HTTP response."""

    encoding = "ISO-8859-1"  # what requests assumes when the page doesn't say

    def __init__(self, body=b"", location="", kind="text/html"):
        """Set the body, redirect target and content type."""
        self.body, self.is_redirect = body, bool(location)
        self.headers = {"content-type": kind, "location": location}

    def __enter__(self):
        """Return the response itself."""
        return self

    def __exit__(self, *_):
        """Do nothing on leaving the block."""

    def raise_for_status(self):
        """Accept every response as successful."""

    def iter_content(self, size):
        """Yield the whole body as one chunk."""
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
    """Check the text taken from a page."""
    web[0]["https://a.org/"] = Response(
        "<style>x{}</style><script>var a='<p>no</p>'</script><!-- no --><p>Convocatoria&nbsp;ártica</p><p>Abierta</p>".encode()
    )
    assert webpage.fetch("https://a.org/") == "Convocatoria ártica\nAbierta"


@pytest.mark.parametrize(
    "link", ["http://a.org/", "file:///etc/passwd", "https://a.org:8080/", "https://inside.org/", "nonsense"]
)
def test_only_public_https_pages_are_read(web, link):
    """Check that other links are refused."""
    web[1]["inside.org"] = "169.254.169.254"
    with pytest.raises(webpage.Unreadable):
        webpage.fetch(link)


def test_a_redirect_is_followed_but_checked_too(web):
    """Check redirects to public and private addresses."""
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
    """Check a PDF and an empty page."""
    web[0]["https://a.org/"] = response
    with pytest.raises(webpage.Unreadable):
        webpage.fetch("https://a.org/")


def test_a_broken_link_has_no_host():
    """Check the host of good and broken links."""
    assert webpage.host("https://www.a.org/x") == "a.org"
    assert webpage.host("https://[oops") == ""
