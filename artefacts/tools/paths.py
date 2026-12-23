"""Where things are, for the artefact tools. Everything is found from this file's own place:

  <install>/artefacts/tools/paths.py     this file   (<install> is usually ~/treadmill)
  <install>/site/<book>/pNNN.html        the book's pages, as `treadmill add` made them
  <install>/.treadmill/                  the reader's data folder: scenes/, people/, extras/, works/, modern/
  <install>/artefacts-work/<book>/       your work on a book (made by newbook.py; an update never touches it)
  <install>/artefacts-work/.venv/        the Python with Playwright, numpy and shapely (made by setup.sh)

Overrides (environment): TREADMILL_DIR = the install folder; TREADMILL_ARTEFACTS_WORK = the work folder.
The tools run INSIDE a book's work folder: the folder's name is the book id."""
import importlib.util
import os
import re
import sys

TOOLS = os.path.dirname(os.path.realpath(__file__))
ARTEFACTS = os.path.dirname(TOOLS)
INSTALL = os.path.realpath(os.environ.get("TREADMILL_DIR") or os.path.dirname(ARTEFACTS))
STATE = os.path.join(INSTALL, ".treadmill")
SITE = os.path.join(INSTALL, "site")
WORK = os.path.realpath(os.environ.get("TREADMILL_ARTEFACTS_WORK") or os.path.join(INSTALL, "artefacts-work"))
VENV_PY = os.path.join(WORK, ".venv", "bin", "python")
BOOK_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def module(name):
    """One of the reader's own modules (scenes, words, people, extras), loaded from the install by path."""
    path = os.path.join(INSTALL, name + ".py")
    if not os.path.isfile(path):
        sys.exit("cannot find the reader at %s (set TREADMILL_DIR to the install folder)" % INSTALL)
    spec = importlib.util.spec_from_file_location("treadmill_" + name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def book_here():
    """(book id, work folder) for the current folder, which must be <work>/<book>."""
    here = os.path.realpath(os.getcwd())
    book = os.path.basename(here)
    if os.environ.get("TREADMILL_BOOK"):
        book = os.environ["TREADMILL_BOOK"]
    if not BOOK_ID.fullmatch(book) or not os.path.isfile(os.path.join(SITE, book, "book.json")):
        sys.exit("run this inside a book's work folder, %s/<book-id> (made by newbook.py); %r is not a book in %s"
                 % (WORK, book, SITE))
    return book, here


def page_width(book):
    """Digits in the page file names (p001.html: 3; books over 999 pages: 4)."""
    for name in os.listdir(os.path.join(SITE, book)):
        m = re.fullmatch(r"p(\d{3,5})\.html", name)
        if m:
            return len(m.group(1))
    return 3


def page_file(book, n, ver):
    """The page n of a book as the reader serves it: "o" the original (a whole HTML page, see inner()),
    "m" the modern-English fragment, if the book has one."""
    name = "p%0*d.html" % (page_width(book), n)
    if ver == "m":
        return os.path.join(STATE, "modern", book, name)
    return os.path.join(SITE, book, name)


def inner(src):
    """The inside of <div id="text"> of a reading page (the words the reader numbers)."""
    i = src.find('<div id="text">')
    if i < 0:
        return src
    i += 15
    depth = 1
    for m in re.finditer(r"<div\b|</div>", src[i:]):
        depth += 1 if m.group(0) != "</div>" else -1
        if depth == 0:
            return src[i:i + m.start()]
    return src[i:]


def fragment(book, n, ver):
    """The text HTML of page n in version ver, or None when there is no such page."""
    path = page_file(book, n, ver)
    if not os.path.exists(path):
        return None
    with open(path, encoding="ascii", errors="replace") as f:
        src = f.read()
    return src if ver == "m" else inner(src)


def pages(book):
    """The page numbers of a book."""
    out = []
    for name in os.listdir(os.path.join(SITE, book)):
        m = re.fullmatch(r"p(\d{3,5})\.html", name)
        if m:
            out.append(int(m.group(1)))
    return sorted(out)


def write_json(path, data, **kw):
    import json
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, **kw)
    os.replace(tmp, path)
