"""Extra cards: the works a book quotes, its foods, its money, things and customs a modern reader can't picture.
A phrase of the text becomes tappable (like a name) and opens a short card; "More" opens the whole card, and a work
whose text you have can be opened at the passage ("Read it"). In the book's work folder:

  1. Write cards/cards.json (by hand, or the "cards" job of job.py). examples/cards.json shows two of Franklin's:
       {"cards": {"<id>": {"name": "Hasty pudding", "kind": "food",       food | money | custom | place | thing |
                                                                            book | poem | pamphlet | scripture | periodical
                           "about": "A few plain sentences.",
                           "facts": [["Cost", "about 1d"], ["Like today", "porridge"]],    the first 3 show on the card
                           "links": [{"t": "Where this comes from", "u": "https://...", "k": "text"}],
                           "src": "how we know",
                           "pic": "hasty-pudding.svg",               optional: a picture in cards/pics/
                           "read": {"url": "https://www.gutenberg.org/cache/epub/NNN/pgNNN.txt",
                                    "find": "a few words of the quoted passage", "licence": "Public domain"}}},
                                                                     optional, works only: the plain text to open
        "o": {"<page>": [["phrase as written on the page", "<card id>"], ...]},     the original pages
        "m": {"<page>": [...]}}                                                      modern-English pages, if any
     Pictures: SVG, viewBox 0 0 240 160 shows best, no scripts, links, images or outside files, under 60 KB.
  2. python3 -I cards.py check      the cards are well formed and every phrase lands on its page
  3. python3 -I cards.py install    downloads the "read" texts (https only, at most 15 MB each, kept in
                                    cards/texts/), then -> <install>/.treadmill/extras/<book>.json, the pictures to
                                    extras/<book>/pics/ and the texts to works/<book>/ (live at once)
     python3 -I cards.py remove     takes the book's extra cards and texts out of the reader again"""
import json
import os
import re
import shutil
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402

X = paths.module("extras")
P = paths.module("people")
BOOK, HERE = paths.book_here()
SRC = os.path.join(HERE, "cards", "cards.json")
PICS = os.path.join(HERE, "cards", "pics")
TEXTS = os.path.join(HERE, "cards", "texts")
DEST = os.path.join(paths.STATE, "extras", BOOK + ".json")
DEST_DIR = os.path.join(paths.STATE, "extras", BOOK)
WORKS = os.path.join(paths.STATE, "works", BOOK)
BAD = re.compile(r"<\s*script|\bon[a-z]+\s*=|javascript:|<\s*foreignObject|<\s*image\b|<\s*iframe|<\s*object|<\s*embed|"
                 r"@import|url\(\s*['\"]?\s*(?:https?:|//|data:)|(?:xlink:)?href\s*=\s*['\"]\s*(?:https?:|//|data:)", re.I)
MAX_TEXT = 15 * 1024 * 1024


def load():
    try:
        d = json.load(open(SRC, encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit("cards/cards.json: %s" % e)
    errs = []
    cards = d.get("cards") or {}
    for cid, c in cards.items():
        if not X.ID.fullmatch(cid):
            errs.append("bad card id %r (lower-case letters, digits and -)" % cid)
        if not isinstance(c, dict) or not c.get("name") or not c.get("about"):
            errs.append("%s: needs a name and an about" % cid)
            continue
        for f in c.get("facts") or []:
            if not (isinstance(f, list) and len(f) == 2 and all(isinstance(x, str) for x in f)):
                errs.append("%s: a fact is [label, value]: %r" % (cid, f))
        for L in c.get("links") or []:
            if not (isinstance(L, dict) and X.safe_url(L.get("u"))):
                errs.append("%s: a link is {\"t\", \"u\": \"https://...\"}: %r" % (cid, L))
        if c.get("pic"):
            pid = str(c["pic"]).rsplit(".svg", 1)[0]
            path = os.path.join(PICS, pid + ".svg")
            if not X.ID.fullmatch(pid) or not os.path.isfile(path):
                errs.append("%s: no picture cards/pics/%s.svg" % (cid, pid))
            else:
                svg = open(path, encoding="utf-8").read()
                if BAD.search(svg) or len(svg.encode("utf-8")) > 60000:
                    errs.append("%s: picture %s is too big or not safe (scripts, links, images)" % (cid, pid))
        r = c.get("read")
        if r is not None and not (isinstance(r, dict) and isinstance(r.get("url"), str)
                                  and r["url"].startswith("https://")):
            errs.append("%s: read needs {\"url\": \"https://...\"}" % cid)
    for ver in ("o", "m"):
        for pg, ms in (d.get(ver) or {}).items():
            if not re.fullmatch(r"\d+", str(pg)):
                errs.append("%s: page %r is not a number" % (ver, pg))
            for m in ms:
                if not (isinstance(m, list) and len(m) == 2 and isinstance(m[0], str) and m[1] in cards):
                    errs.append("%s p%s: %r is not [phrase, card id]" % (ver, pg, m))
    return d, cards, errs


def placement(d, cards, show=True):
    """Try every phrase the way the reader will (name cards first): (problems, whole, in part)."""
    try:
        people = json.load(open(os.path.join(paths.STATE, "people", BOOK + ".json"), encoding="utf-8"))
    except (OSError, ValueError):
        people = {}
    probs, whole, part = [], 0, 0
    for ver in ("o", "m"):
        for pg, ms in sorted((d.get(ver) or {}).items(), key=lambda kv: int(kv[0])):
            src = paths.fragment(BOOK, int(pg), ver)
            if src is None:
                probs.append("%s p%s: there is no such page" % (ver, pg))
                continue
            pm = (people.get(ver) or {}).get(str(pg))
            if pm:
                src = P.apply(src, pm, people.get("people") or {})
            for phrase, cid in ms:
                if cid not in cards:
                    continue
                res = X.apply(src, [[phrase, cid]], cards, BOOK)
                if res == src:
                    probs.append("%s p%s: %r is not on the page (copy it word for word)" % (ver, pg, phrase))
                    continue
                got = re.search(r'<b class="who pn nt">(.*?)<span class="tip">', res).group(1)
                if len(re.sub(r"\W", "", got)) >= len(re.sub(r"\W", "", X.enc(phrase))) - 2:
                    whole += 1
                else:
                    part += 1
                    if show:
                        print("only in part (a name card is inside it): %s p%s %r" % (ver, pg, phrase))
    return probs, whole, part


def check():
    d, cards, errs = load()
    if not errs:
        probs, whole, part = placement(d, cards)
        errs += probs
    if errs:
        print("%d problem(s):\n  %s" % (len(errs), "\n  ".join(errs)))
        return False
    print("OK: %d cards, %d phrases land whole, %d in part" % (len(cards), whole, part))
    return True


def fetch(cid, url):
    """The text of a work, downloaded once into cards/texts/<id>.txt."""
    os.makedirs(TEXTS, exist_ok=True)
    path = os.path.join(TEXTS, cid + ".txt")
    if not os.path.exists(path):
        print("downloading %s ..." % url, flush=True)
        req = urllib.request.Request(url, headers={"User-Agent": "treadmill-reader-cards/1.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            if not r.geturl().startswith("https://"):
                raise OSError("redirected away from https")
            blob = r.read(MAX_TEXT + 1)
        if len(blob) > MAX_TEXT:
            raise OSError("bigger than 15 MB")
        text = blob.decode("utf-8", errors="replace")
        if "<html" in text[:2000].lower():
            raise OSError("that is a web page, not a plain text (.txt) file")
        with open(path + ".part", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(path + ".part", path)
    return path


def line_of(path, words):
    """The line (1-based) where the passage starts: its first six words, found across line breaks."""
    want = [w for w in re.findall(r"[a-z0-9]+", (words or "").lower())][:6]
    if not want:
        return 0
    lines = open(path, encoding="utf-8", errors="replace").read().split("\n")
    toks = []
    for i, line in enumerate(lines, 1):
        toks += [(w, i) for w in re.findall(r"[a-z0-9]+", line.lower())]
    for j in range(len(toks) - len(want) + 1):
        if all(toks[j + q][0] == want[q] for q in range(len(want))):
            return toks[j][1]
    return 0


def install():
    if not check():
        sys.exit("nothing installed: fix the problems above")
    d, cards, _ = load()
    out, works = {}, []
    if os.path.isdir(os.path.join(DEST_DIR, "pics")):
        shutil.rmtree(os.path.join(DEST_DIR, "pics"))
    os.makedirs(os.path.join(DEST_DIR, "pics"), exist_ok=True)
    for cid, c in cards.items():
        c = dict(c)
        r = c.pop("read", None)
        if c.get("pic"):
            pid = str(c["pic"]).rsplit(".svg", 1)[0]
            shutil.copyfile(os.path.join(PICS, pid + ".svg"), os.path.join(DEST_DIR, "pics", pid + ".svg"))
            c["pic"] = pid
        if r:
            try:
                path = fetch(cid, r["url"])
            except (OSError, ValueError) as e:
                print("NO TEXT for %s (%s): %s - the card goes in without \"Read it\"" % (cid, r["url"], e))
            else:
                os.makedirs(WORKS, exist_ok=True)
                shutil.copyfile(path, os.path.join(WORKS, cid + ".txt"))
                works.append({"id": cid, "title": r.get("title") or c["name"], "kind": c.get("kind", "book"),
                              "files": [{"path": cid + ".txt", "format": "txt", "source_url": r["url"],
                                         "licence": r.get("licence", "")}]})
                c["work"] = {"w": cid, "f": 0}
                at = line_of(path, r.get("find"))
                if at:
                    c["work"]["at"] = at
                elif r.get("find"):
                    print("%s: the passage was not found in the text; \"Read it\" opens at the start" % cid)
        out[cid] = c
    if works:
        paths.write_json(os.path.join(WORKS, "manifest.json"), works, indent=1, ensure_ascii=False)
    doc = {"what": "extra cards for %s, made by cards.py" % BOOK, "cards": out,
           "o": d.get("o") or {}, "m": d.get("m") or {}}
    paths.write_json(DEST, doc, ensure_ascii=False, separators=(",", ":"))
    print("installed %d cards (%d with a text to read) -> %s" % (len(out), len(works), DEST))


def remove():
    gone = []
    for p in (DEST, DEST_DIR, WORKS):
        if os.path.isdir(p):
            shutil.rmtree(p)
            gone.append(p)
        elif os.path.exists(p):
            os.remove(p)
            gone.append(p)
    print("removed: %s" % (", ".join(gone) or "nothing was installed for " + BOOK))


def main():
    a = sys.argv[1:]
    if a == ["check"]:
        sys.exit(0 if check() else 1)
    elif a == ["install"]:
        install()
    elif a == ["remove"]:
        remove()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
