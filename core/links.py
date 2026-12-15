"""Links inside a PDF (session 19): where they are on the page and what they open (Qt-free).

Read with MuPDF's own link list and resolve_link(), not page.get_links(): that one gives named targets in other
coordinates and wrong ones for missing values on rotated pages. Only http(s) and mailto links lead out of the
document; links that start a program or open another file are never followed.
"""
from __future__ import annotations

import math
from typing import NamedTuple
from urllib.parse import urlsplit

from core.ai import clean_url

PAGE, GONE, WEB, BLOCKED = "page", "gone", "web", "blocked"      # kinds of Target


class Link(NamedTuple):
    rect: tuple[float, float, float, float]     # on the source page as displayed (its own /Rotate applied)
    uri: str                                    # as MuPDF gives it ("#page=2&...", "https://...", "file:...")
    external: bool


class Target(NamedTuple):
    kind: str
    page: int = -1                              # PAGE: current page number
    point: tuple[float, float] | None = None    # PAGE: display point to show at the top, None = top of the page
    address: str = ""                           # WEB: what to open


def list_links(page) -> list[Link]:
    out, link = [], page.first_link
    while link:
        if link.uri:
            out.append(Link(tuple(link.rect), link.uri, bool(link.is_external)))
        link = link.next
    return out


def resolve(doc, uri: str) -> tuple[int, tuple[float, float] | None]:
    """Internal link -> (source page or -1, displayed point or None)."""
    try:
        no, x, y = doc.resolve_link(uri)
        no = int(no)
    except Exception:            # unknown name, broken target
        return -1, None
    if not 0 <= no < doc.page_count:
        return -1, None
    if not math.isfinite(y):
        return no, None
    return no, (x if math.isfinite(x) else 0.0, y)


def web_address(uri: str) -> str:
    """The http(s) or mailto address of an external link, "" if it is anything else (never opened)."""
    uri = uri.strip()
    if uri.lower().startswith("file://www."):    # MuPDF's reading of a link written without "https://"
        uri = "https://" + uri[7:]
    if any(ord(c) < 32 or ord(c) == 127 for c in uri):
        return ""
    uri = uri.replace(" ", "%20").replace("\\", "%5C")      # browsers read "\" as "/": the host could differ
    low = uri.lower()
    if low.startswith("mailto:"):
        return uri if "@" in uri else ""
    return clean_url(uri) if low.startswith(("http://", "https://")) else ""


def host(address: str) -> str:
    """The site an address really leads to ("https://bank.com@evil.com" -> evil.com); "" for mailto."""
    return urlsplit(address).hostname or ""
