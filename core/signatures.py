"""Electronic signatures in a PDF (session 19): does the file hold one that saving would break? (Qt-free)

A signature covers exact byte ranges of the file (/ByteRange: everything but the hex string of the signature
itself). Saving writes the whole file anew, so it no longer fits. Nothing is verified here (no certificates, no
hashes): a signature counts when its byte ranges still fit the file, so one that an earlier save broke does not.
"""
from __future__ import annotations

import re


def has_signature(doc, path: str) -> bool:
    """True if a signature field of doc (PyMuPDF) is signed and its byte ranges fit the file at path.
    Empty signature fields don't count."""
    ranges = _byte_ranges(doc)
    if not ranges:
        return False
    try:
        with open(path, "rb") as f:
            return any(_fits(f, r) for r in ranges)
    except OSError:
        return True         # can't tell: better one warning too many


def _byte_ranges(doc) -> list[list[int]]:
    """/ByteRange of every signed field (the field tree of the form, not only the pages' widgets)."""
    out, seen = [], set()
    todo = _refs(doc, doc.pdf_catalog(), "AcroForm/Fields")
    while todo:
        xref = todo.pop()
        if xref in seen:
            continue
        seen.add(xref)
        kind, value = doc.xref_get_key(xref, "V/ByteRange")
        if kind == "array":
            out.append([int(n) for n in re.findall(r"-?\d+", value)])
        todo += _refs(doc, xref, "Kids")
    return out


def _refs(doc, xref: int, key: str) -> list[int]:
    kind, value = doc.xref_get_key(xref, key)
    if kind == "xref":                      # the array is an object of its own
        value = doc.xref_object(int(value.split()[0]), compressed=True)
    elif kind != "array":
        return []
    return [int(n) for n in re.findall(r"(\d+) \d+ R", value)]


def _fits(f, r: list[int]) -> bool:
    """The gap between the two ranges is exactly the signature's hex string: <...>."""
    if len(r) != 4 or r[0] != 0 or r[1] <= 0 or r[2] < r[1] + 2:
        return False
    f.seek(r[1])
    first = f.read(1)
    f.seek(r[2] - 1)
    return first == b"<" and f.read(1) == b">"
