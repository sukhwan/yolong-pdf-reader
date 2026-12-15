"""Ask AI (session 17): services, tasks and the prompt that the user pastes into an AI web site.

The app never talks to an AI itself: it builds a prompt, the UI copies it to the clipboard and opens the site in the
browser, and the user pastes it there with their own (free or paid) account. The prompt is written in the UI
language (the user checks it before sending) and asks for the answer in the chosen language.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from core.i18n import LANGUAGES, tr

SERVICES = (("ChatGPT", "https://chatgpt.com/"), ("Gemini", "https://gemini.google.com/app"),
            ("Claude", "https://claude.ai/new"), ("Copilot", "https://copilot.microsoft.com/"))

SUMMARY, ASK, TRANSLATE, EXPLAIN, POINTS = TASKS = ("summary", "ask", "translate", "explain", "points")

LONG = 30_000      # characters; above this the dialog warns (the sites' limits differ and change)


def clean_url(url: str) -> str:
    """A web address to open ("https://" added if it has no scheme), or "" if it is not one.
    Only http(s): the address comes from user input and is handed to Windows to open."""
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        ok = parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0   # .port: ValueError if bad
    except ValueError:
        return ""
    return url if ok and not any(c.isspace() for c in url) else ""


def clean_services(rows) -> list[tuple[str, str]]:
    """Valid (name, url) pairs of rows (settings may hold anything); the four defaults if none is left."""
    out = []
    for row in rows if isinstance(rows, (list, tuple)) else ():
        if isinstance(row, (list, tuple)) and len(row) == 2:
            name, url = str(row[0]).strip(), clean_url(str(row[1]))
            if name and url and name not in (n for n, _ in out):
                out.append((name, url))
    return out or list(SERVICES)


def join_pages(pages) -> str:
    """[(0-based page, text), ...] -> one text with a [p.N] line before each page; pages without text are left out."""
    return "\n\n".join(f"[p.{i + 1}]\n{text.strip()}" for i, text in pages if text.strip())


def build_prompt(task: str, lang: str, text: str = "", question: str = "", paged: bool = False,
                 attached: bool = False) -> str:
    """The text to paste, in the UI language (prompt.* strings); lang is the language of the answer.
    paged: text has [p.N] markers. attached: the user adds the file itself, so no text."""
    translate = task == TRANSLATE
    lines = [tr(f"prompt.{task}"),
             tr("prompt.to_lang" if translate else "prompt.lang", name=LANGUAGES.get(lang, LANGUAGES["en"]))]
    if paged:
        lines.append(tr("prompt.keep_pages" if translate else "prompt.paged"))
    elif attached and not translate:
        lines.append(tr("prompt.attached_pages"))
    lines.append(tr("prompt.attached" if attached else "prompt.text"))
    out = "\n".join(lines)
    if task == ASK:
        out += f"\n\n{tr('prompt.question')} {question.strip()}"
    if not attached:
        out += f"\n\n<document>\n{text.strip()}\n</document>"
    return out.replace("\0", "") + "\n"      # a NUL would end the clipboard text
