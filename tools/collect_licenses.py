"""Copy the license files of the bundled Python packages into the build's licenses folder.

Usage: python tools/collect_licenses.py <dist licenses folder>
Every file in a package's dist-info whose name looks like a license (LICENSE*, LICENCE*, COPYING*, NOTICE*)
is copied as "<label>-<path below dist-info>". THIRD_PARTY_NOTICES.txt refers to these names.
Qt/PySide6 are LGPL: their texts are licenses/LGPL-3.0.txt and GPL-3.0.txt (the wheels only carry a
reference to the commercial licence).
"""
import importlib.metadata as md
import os
import re
import shutil
import sys

PACKAGES = {
    "pymupdf": "PyMuPDF",
    "pdf2docx": "pdf2docx",
    "python-docx": "python-docx",
    "lxml": "lxml",
    "fonttools": "fontTools",
    "numpy": "numpy",
    "opencv-python-headless": "OpenCV",
    "fire": "fire",
    "termcolor": "termcolor",
    "typing-extensions": "typing_extensions",
    # certificate security (session 15)
    "pyhanko": "pyHanko",
    "pyhanko-certvalidator": "pyhanko-certvalidator",
    "cryptography": "cryptography",
    "cffi": "cffi",
    "pycparser": "pycparser",
    "asn1crypto": "asn1crypto",
    "aiohttp": "aiohttp",
    "aiohappyeyeballs": "aiohappyeyeballs",
    "aiosignal": "aiosignal",
    "attrs": "attrs",
    "frozenlist": "frozenlist",
    "multidict": "multidict",
    "propcache": "propcache",
    "yarl": "yarl",
    "idna": "idna",
    "certifi": "certifi",
    "tzlocal": "tzlocal",
    "tzdata": "tzdata",
    "uritools": "uritools",
}
LICENSE_NAME = re.compile(r"(licen[cs]e|copying|notice)", re.I)


def main(dest: str) -> int:
    os.makedirs(dest, exist_ok=True)
    missing = 0
    for dist, label in PACKAGES.items():
        try:
            files = md.files(dist) or []
        except md.PackageNotFoundError:
            print(f"WARNING: {dist} not installed")
            missing += 1
            continue
        found = False
        for f in files:
            parts = str(f).replace("\\", "/").split("/")
            if not parts[0].endswith(".dist-info") or not LICENSE_NAME.match(parts[-1]):
                continue
            # path below dist-info keeps nested files apart (numpy ships one per bundled library)
            name = "-".join(p for p in parts[1:] if p != "licenses")
            if os.path.splitext(name)[1] not in (".txt", ".md", ".rst"):
                name += ".txt"
            target = os.path.join(dest, f"{label}-{name}")
            shutil.copyfile(f.locate(), target)
            print("license:", os.path.basename(target))
            found = True
        if not found:
            print(f"WARNING: no license file in {dist}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
