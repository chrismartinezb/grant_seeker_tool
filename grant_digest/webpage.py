"""Read the text of a web page that isn't one of the official portals."""

import html
import ipaddress
import re
import socket
from urllib.parse import urljoin, urlsplit

import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; grant_seeker_tool)",
    "Accept-Language": "es,en;q=0.8",
}
TIMEOUT = 30
MAX_BYTES = 5_000_000
MAX_REDIRECTS = 5
HIDDEN = re.compile(r"<(script|style|noscript|svg|template)\b.*?</\1\s*>|<!--.*?-->", re.I | re.S)
LINE_END = re.compile(r"</(?:p|li|div|h\d|tr|section|article)>|<br\s*/?>", re.I)
TAG = re.compile(r"<[^>]+>")


class Unreadable(ValueError):
    """A page can't or mustn't be read."""


def host(link: str) -> str:
    """Return the host of a link without "www.", or ""."""
    try:
        return (urlsplit(link).hostname or "").removeprefix("www.")
    except ValueError:  # not a link, such as a slip in a file that people edit
        return ""


def _allow(link: str) -> None:
    """Raise Unreadable unless the link is a public https address.

    Links can come from a web search, so they must not reach the
    machine's own network.
    """
    parts = urlsplit(link)
    if parts.scheme != "https" or not parts.hostname or parts.port not in (None, 443):
        raise Unreadable("not a public https link")
    try:
        found = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Unreadable("unknown address") from None
    if not all(ipaddress.ip_address(address[4][0]).is_global for address in found):
        raise Unreadable("not a public address")


def text_of(page: str) -> str:
    """Return the visible text of an HTML page, one line per block."""
    page = LINE_END.sub("\n", HIDDEN.sub(" ", page))
    lines = (" ".join(line.split()) for line in html.unescape(TAG.sub(" ", page)).splitlines())
    return "\n".join(line for line in lines if line)


def fetch(link: str) -> str:
    """Download a page and return its visible text.

    Each redirect is checked before it is followed. Raise
    RequestException or Unreadable if there is no text to return.
    """
    for _ in range(MAX_REDIRECTS + 1):
        _allow(link)
        with requests.get(
            link, headers=HEADERS, timeout=TIMEOUT, stream=True, allow_redirects=False
        ) as response:
            if response.is_redirect:
                link = urljoin(link, response.headers["location"])
                continue
            response.raise_for_status()
            kind = response.headers.get("content-type", "")
            if "html" not in kind:
                raise Unreadable("not a web page")
            content = bytearray()
            for chunk in response.iter_content(65_536):
                content += chunk
                if len(content) > MAX_BYTES:
                    raise Unreadable("too long")
            # Without a charset, requests assumes one that breaks Spanish accents.
            charset = response.encoding if "charset" in kind.lower() else "utf-8"
        try:
            text = text_of(content.decode(charset or "utf-8", "replace"))
        except LookupError:
            text = text_of(content.decode("utf-8", "replace"))
        if not text:
            raise Unreadable("no text")
        return text
    raise Unreadable("too many redirects")
