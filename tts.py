#!/usr/bin/env python3
"""The audiobook maker of the treadmill reader: reads every book's pages aloud, one MP3 per page.

Runs on its own, beside the reader (systemd user unit `treadmill-tts`), at the lowest priority. It
never holds anything up: `treadmill add` and the control panel build a book's pages in seconds as
before, and this picks the new book up on its next look (every 30 seconds when idle) and works through it.

Order of work: books on the reading list first, from each one's bookmark onward (the next 15 pages
of every book on the list, then the rest of them), then the pages before the bookmarks, then the
bookshelf, then the archive. So the part you are about to listen to is made first.

Where things live (the reader's serve.py finds them the same way):
  <root>/.treadmill/audio/<book-id>/pNNN.mp3   one page (mono MP3, 48 kbit/s); a symlink to
                                                ~/data/treadmill/audio on the server
  <root>/.treadmill/audio/<book-id>/manifest.json
      {"v": 1, "pages": {"12": {"h": HASH, "d": SECONDS, "s": BYTES, "m": [MTIME_NS, SIZE]}}}
      a page is listed only once its MP3 is complete; "d": 0 with no file = nothing to say (a picture)
  <root>/.treadmill/audio/worker.json          what the maker is doing (for the reader's pages)
A page whose text changed (the book was rebuilt) loses its MP3 at once and is read again.
Years are said as years, "seventeen oh six" (years(), 16 Dec 2026; test_years.py); pages read before that
keep their audio unless YEARS_REREAD names their book.

Word timings (for the Listen page's follow-along view): after a page is read, Whisper (base.en, a copy
in ~/data/treadmill/models/whisper-base.en, loaded by path) listens to it and every word of the page
(numbered by words.py, as the reader numbers them) gets the time it is said: pNNN.words.json next to the
MP3, {"h": the manifest hash of that audio, "n": words on the page, "t": [centiseconds, -1 = not read
aloud], "m": share of spoken words Whisper matched}. Pages made before this are timed afterwards,
after the audio near each bookmark. A page whose timing fails 3 times gets an empty one (no highlight;
its audio is never touched).

Modern English: a book with <root>/.treadmill/modern/<book-id>/ (pNNN.html fragments + meta.json, a
symlink to ~/data/treadmill/modern; see ~/data/treadmill/modern-work/) also gets its modern pages read,
into audio/<book-id>/m/ with a manifest of its own. A modern page counts only while the original page
still has the text it was made from (meta.json: page -> SHA-1 of the original page text).

usage: tts.py [--root DIR] [--once] [--book ID] [--threads N]
needs: kokoro-onnx, onnxruntime, numpy, lameenc (the venv in ~/data/treadmill/venv); the Kokoro model
files in $TREADMILL_TTS_MODELS (default ~/data/treadmill/models).
"""
import argparse
import hashlib
import json
import os
import re
import signal
import sys
import tempfile
import time
import unicodedata
import difflib
import importlib.util
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PAGE_RE = re.compile(r"p([0-9]{3,4})\.html")
MARK_RE = re.compile(r"p[0-9]{3,4}\.html\|([0-9]{1,4})")
VOICE = os.environ.get("TREADMILL_TTS_VOICE", "af_heart")
SPEED = 1.0
SR = 24000
KBPS = 48
PACE = "bits-v1"       # constant bits per second (see pace()); "even" = the old steady pace
ENGINE = "kokoro-v1.0/%s/%s/x2" % (VOICE, PACE)    # part of every page's hash: changing it re-reads everything
# pages made by an older engine are re-read, but their audio stays (and is served) until the new one is
# made, and is kept afterwards as pNNN.<old hash>.mp3 (serve.py plays it for its old ?v=, so a page
# being listened to is not swapped under the listener; going back is renaming files)
OLD_ENGINES = ["kokoro-v1.0/%s/%.2f/x2" % (VOICE, SPEED)]
# Years said as years (16 Dec 2026, see YEAR_RE): pages read before that are read again, the same way (old
# audio kept and served until the new is made), only in the books named here ("*": every book). The others
# keep their audio until their text changes; new pages and books are always read the new way. Re-reading
# all of them (396 pages, 16.5 h of audio) is about 27 CPU-hours, 8+ hours of this worker: Ady's call.
YEARS_REREAD = {"franklin-autobiography", "macbeth"}     # 16 Dec: the two books shared with a friend (about 2 h at idle)
WINDOW = 15            # pages after a bookmark that come before everything else
IDLE = 30              # seconds between looks when there is nothing to do
CHUNK = 320            # characters per synthesis call (whole sentences)

# pauses, seconds
GAP_SENT = 0.12
GAP_PARA = 0.55
GAP_HEAD = 0.85


# --------------------------------------------------------------------------- text
class SpeechParser(HTMLParser):
    """The words of a page's <div id="text">, as blocks: [("h"|"p", text), ...].

    Left out: name cards (span.tip), footnote numbers (<sup>), the modern column of a play (td.m) and
    its both-columns copy (tr.b), pictures. A reader comment's "<strong>Name</strong> <em>date</em><br>"
    opening becomes "Name writes:"."""
    SKIP_TAGS = {"sup", "script", "style", "img", "nav", "svg"}
    HEAD = {"h1", "h2", "h3", "h4", "h5", "h6"}
    # a table row is not a block of its own: a play's speech (one table, a row per line of verse) is read
    # as one flowing passage
    BLOCKS = {"p", "li", "dt", "dd", "blockquote", "pre", "div", "table", "ul", "ol", "dl", "caption"} | HEAD
    VOID = {"br", "hr", "img", "meta", "link", "input", "area", "base", "col", "param", "source", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0            # divs inside #text (0 = not inside it yet / any more)
        self.inside = False
        self.done = False
        self.stack = []           # open tags inside #text: (tag, skipping)
        self.skip = 0
        self.blocks = []
        self.cur = []
        self.kind = "p"
        self.comment = None       # [stage, name] while the opening of a reader comment is read

    def flush(self):
        t = re.sub(r"\s+", " ", "".join(self.cur)).strip()
        if t:
            self.blocks.append((self.kind, t))
        self.cur = []
        self.kind = "p"
        self.comment = None

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        a = dict(attrs)
        if not self.inside:
            if tag == "div" and a.get("id") == "text":
                self.inside = True
                self.depth = 1
            return
        cls = " " + (a.get("class") or "") + " "
        skipping = (tag in self.SKIP_TAGS or " tip " in cls or (tag == "td" and " m " in cls)
                    or (tag == "tr" and " b " in cls))
        if tag in self.VOID:
            if tag == "br" and not self.skip:
                if self.comment and self.comment[0] == "date":
                    self.comment = None     # the comment's own text starts here
                else:
                    self.cur.append(" ")
            return
        if tag == "div":
            self.depth += 1
        if tag in self.BLOCKS and not self.skip:
            self.flush()
            if tag in self.HEAD:
                self.kind = "h"
            if tag == "p" and " cm " in cls:
                self.comment = ["name", ""]
        if tag in ("td", "th") and not self.skip:
            self.cur.append(" ")
        if not self.skip and self.comment:
            if self.comment[0] == "name" and tag == "strong":
                self.comment[0] = "in-name"
            elif self.comment[0] == "named" and tag == "em":
                self.comment[0] = "in-date"
        self.stack.append((tag, skipping))
        if skipping:
            self.skip += 1

    def handle_endtag(self, tag):
        if not self.inside or self.done:
            return
        if tag == "div":
            self.depth -= 1
            if self.depth == 0:
                self.flush()
                self.inside, self.done = False, True
                return
        # close up to the matching tag (pages are well formed; this also copes with stray ends)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for _, sk in self.stack[i:]:
                    if sk:
                        self.skip -= 1
                del self.stack[i:]
                break
        else:
            return
        if self.skip:
            return
        if self.comment:
            if self.comment[0] == "in-name" and tag == "strong":
                name = self.comment[1].strip()
                self.cur.append(name + " writes: " if name else "")
                self.comment = ["named", name]
            elif self.comment[0] == "in-date" and tag == "em":
                self.comment[0] = "date"
        if tag in self.BLOCKS:
            self.flush()
        elif tag == "tr":
            self.cur.append(" ")

    def handle_data(self, data):
        if not self.inside or self.done or self.skip:
            return
        if self.comment:
            st = self.comment[0]
            if st == "in-name":
                self.comment[1] += data
                return
            if st in ("in-date", "date"):
                return
            if st == "named" and not data.strip():
                return
            if st in ("name", "named"):
                self.comment = None        # not the usual opening: read it as it is
        self.cur.append(data)


ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def roman(s):
    total, prev = 0, 0
    for ch in reversed(s):
        v = ROMAN[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total


HEAD_ROMAN = re.compile(r"\b(Act|Scene|Chapter|Part|Book|Section|Letter)\s+([IVXLC]+)\b(?=[\s.:,;)]|$)")
LEAD_ROMAN = re.compile(r"^([IVXLC]+)([.:])\s+")
ALONE_ROMAN = re.compile(r"^([IVXLC]+)\.?$")
URL = re.compile(r"\b(?:https?://|www\.)\S+", re.I)
# a bare web address in a note ("nytimes.com/2018/10/15/business/...html"): say the site, not the path
SITE_PATH = re.compile(r"\b((?:[a-z0-9-]+\.)+(?:com|org|net|edu|gov|io|co|uk|au|ca|de|fr|info|me|ly|us|ai|"
                       r"app|dev|news|tv|int|eu))/[^\s;,)\]]*", re.I)
PATHLIKE = re.compile(r"(?<!\S)(?=\S*[A-Za-z])[^\s/]*/[^\s/]*/\S*")   # doi:10.1016/j.x/y and the like

# Years (Ady, 16 Dec 2026: "4 digit numbers be read like twentytwentysix rather than two thousand twenty
# six bc they're usually years"). espeak, which turns Kokoro's and Piper's text into sounds, says "1706" as
# "one thousand seven hundred six", "1970s" as "nineteen hundred seventy z" and "1945-1946" with a "dash",
# so a 4-digit number from 1000 to 2099 is written out in words before it gets there: 1706 "seventeen oh
# six", 1700 "seventeen hundred", 2006 "two thousand six", 2026 "twenty twenty-six", 1970s "nineteen
# seventies", 1688-1744 "sixteen eighty-eight to seventeen forty-four", 1960-61 "... to sixty-one", 1726/7
# (old-style dating) "seventeen twenty-six slash twenty-seven". Measured on the whole library that day:
# 1,664 standalone 4-digit numbers, every one from 1000 to 2099 a year except page ranges, issue numbers and
# ratios in reference notes, which are left alone: after a currency sign ($1000), after "(2013): " or
# "48(12):" (pages), after p./pp./no./vol. and the like, before ":1" (1000:1), "%" or a decimal/thousands
# part (1706.5, 1,706), and inside a longer digit chain (phone numbers, ZIP+4, ISBNs). Addresses (2133 Third
# Ave.) are above 2099. The page shows the digits and the words are numbered as before (words.py); Whisper
# times the spoken words against them.
YEAR_RE = re.compile(r"(?<!\w)(\d{4})(s?)(?:(-|\s?[–—]\s?|/)(\d{1,4}))?(?!\w)")
YEAR_SKIP_BEFORE = re.compile(r"(?:[$£€¥#]\s*|\d[-–—.,/:]|[\d)]\s*:\s*|(?i:\b(?:pp?|nos?|vols?|figs?|ch|art)\.\s*)"
                              r"|(?i:\b(?:page|pages|line|lines|number|verse|verses|room|flight|route)\s+))$")
YEAR_SKIP_AFTER = re.compile(r"[.,]\d|\s?%|\s*per\s?cent\b|:\d|[-–—]\d")
ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def two_digits(n):
    return ONES[n] if n < 20 else TENS[n // 10] + ("-" + ONES[n % 10] if n % 10 else "")


def year_words(n):
    """1706 -> "seventeen oh six" (1000 <= n <= 2099)."""
    if n % 1000 == 0:
        return ONES[n // 1000] + " thousand"
    if 2000 < n < 2010:
        return "two thousand " + ONES[n % 10]
    hi, lo = divmod(n, 100)
    return two_digits(hi) + (" hundred" if lo == 0 else " oh " + ONES[lo] if lo < 10 else " " + two_digits(lo))


def _year(m):
    t, a, s, sep, b = m.string, int(m.group(1)), m.group(2), m.group(3), m.group(4)
    if not 1000 <= a <= 2099 or (s and a % 10) or YEAR_SKIP_BEFORE.search(t[max(0, m.start() - 20):m.start()]):
        return m.group(0)                                    # not a year ("1706s" is not a decade either)
    words = year_words(a)
    if s:
        words = words[:-1] + "ies" if words.endswith("y") else words + "s"
    rest = t[m.end(1) + len(s):m.end()]                       # what follows, unless it is read with the year
    if sep and not s:
        bn = int(b)
        if sep == "/":
            if len(b) <= 2 and bn == (a + 1) % 10 ** len(b):  # 1726/7: old-style dating
                words, rest = words + " slash " + year_words(a + 1).split(" ")[-1], ""
        elif len(b) == 4 and a < bn <= 2099:
            words, rest = words + " to " + year_words(bn), ""
        elif len(b) == 2 and bn > a % 100:
            words, rest = words + " to " + (two_digits(bn) if bn >= 10 else "oh " + ONES[bn]), ""
        else:
            return m.group(0)                                 # 1494-1301, 1999-123: not a range of years
    if not rest and YEAR_SKIP_AFTER.match(t, m.end()):
        return m.group(0)
    pre = t[:m.start()]
    if not pre.strip() or re.search(r"[.!?…][\"'”’)\]]*\s+$", pre[-8:]):
        words = words[0].upper() + words[1:]                  # it starts a sentence (SENT splits before a capital)
    return words + rest


def years(t):
    """Say the years in t as years (see YEAR_RE)."""
    return YEAR_RE.sub(_year, t) if re.search(r"\d{4}", t) else t


def tidy(t, heading=False, say_years=True):
    t = URL.sub("link", t)
    t = SITE_PATH.sub(r"\1", t)
    t = PATHLIKE.sub("", t)
    t = re.sub(r"\b(?:doi|DOI|isbn|ISBN):?\s*[0-9][0-9X./-]{6,}\S*", "", t)
    t = t.replace(" ", " ").replace("&", " and ").replace("†", "").replace("‡", "")
    t = re.sub(r"\[\s*(?:\d+|[a-z])\s*\]", "", t)            # [12] style references
    t = re.sub(r"[*•·]{1,3}(?=\s|$)", "", t)          # footnote stars, bullets, dot leaders
    t = "".join(c for c in t if unicodedata.category(c) not in ("So", "Sk", "Co", "Cn"))   # ♦ markers, emoji
    if heading:
        t = HEAD_ROMAN.sub(lambda m: "%s %d" % (m.group(1), roman(m.group(2))), t)
        t = LEAD_ROMAN.sub(lambda m: "Chapter %d. " % roman(m.group(1)), t)
        t = ALONE_ROMAN.sub(lambda m: "Chapter %d." % roman(m.group(1)), t.strip())
    if say_years:
        t = years(t)
    t = re.sub(r"\s+", " ", t).strip()
    if t and t[-1].isalnum():
        t += "."                    # a heading, a speaker's name, a verse line: end it like a sentence
    return t if re.search(r"[A-Za-z0-9]", t) else ""


def page_speech(html_text, say_years=True):
    """[("h"|"p", text), ...] to be spoken for one page (empty when there is nothing to say). say_years=False:
    as it was before years were said as years (16 Dec 2026), to recognise audio made then."""
    p = SpeechParser()
    try:
        p.feed(html_text)
        p.close()
    except Exception:          # a page the parser chokes on: say nothing rather than stop the maker
        return []
    p.flush()
    out = []
    for kind, t in p.blocks:
        t = tidy(unescape(t), heading=(kind == "h"), say_years=say_years)
        if t:
            out.append((kind, t))
    return out


SENT = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+(?=[\"'“‘(\[A-Z0-9])")


def chunks(text, limit=CHUNK, pack=True):
    """Whole sentences, packed into pieces of at most `limit` characters (a longer sentence is cut at a
    semicolon, colon, comma or space). pack=False: one sentence per piece."""
    pieces = []
    for s in SENT.split(text):
        s = s.strip()
        while len(s) > limit + 80:
            cut = -1
            for sep in ("; ", ": ", ", ", " —", " "):
                cut = s.rfind(sep, limit // 2, limit)
                if cut > 0:
                    cut += len(sep) if sep != " —" else 0
                    break
            if cut <= 0:
                cut = limit
            pieces.append(s[:cut].strip())
            s = s[cut:].strip()
        if s:
            pieces.append(s)
    if not pack:
        return pieces
    out, cur = [], ""
    for s in pieces:
        if cur and len(cur) + 1 + len(s) > limit:
            out.append(cur)
            cur = s
        else:
            cur = (cur + " " + s) if cur else s
    if cur:
        out.append(cur)
    return out


def speech_hash(blocks, engine=None):
    h = hashlib.sha1((engine or ENGINE).encode())
    for kind, t in blocks:
        h.update(b"\x00" + kind.encode() + b"\x01" + t.encode("utf-8"))
    return h.hexdigest()[:16]


def older_hashes(page, blocks, even_only=False):
    """The hashes this page's audio has when it was made the older ways: by an older engine (evenly paced,
    OLD_ENGINES), or before years were said as years (16 Dec 2026). Such audio is read again but kept, and
    served, until then. even_only: only the evenly paced ones."""
    out = [speech_hash(blocks, e) for e in OLD_ENGINES]
    before = page_speech(page, say_years=False)
    if before != blocks:
        out += [speech_hash(before, e) for e in OLD_ENGINES] + ([] if even_only else [speech_hash(before)])
    return out


# --------------------------------------------------------------------------- files
def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, separators=(",", ":"))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def book_pages(site, bid):
    """{n: filename} of a book's pages."""
    out = {}
    try:
        for name in os.listdir(site / bid):
            m = PAGE_RE.fullmatch(name)
            if m:
                out[int(m.group(1))] = name
    except OSError:
        pass
    return out


class Library:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.site = self.root / "site"
        self.state_file = self.root / ".treadmill" / "state.json"
        self.audio = self.root / ".treadmill" / "audio"
        self.modern = self.root / ".treadmill" / "modern"
        self.cache = {}        # (page path, wrapped) -> ((mtime_ns, size), hash, chars)
        self.inner_cache = {}  # original page path -> ((mtime_ns, size), sha1 of its text)

    def books(self):
        found = {}
        try:
            names = sorted(os.listdir(self.site))
        except OSError:
            return found
        for name in names:
            if not ID_RE.fullmatch(name):
                continue
            m = read_json(self.site / name / "book.json", {})
            if isinstance(m.get("pages"), int) and isinstance(m.get("first"), str):
                found[name] = m
        return found

    def speech(self, path, wrap=False):
        """(hash, characters) of a page, from the cache when the file has not changed. wrap: the file is
        a bare fragment (a modern page), not a whole reader page."""
        try:
            st = os.stat(path)
        except OSError:
            return None
        key = (st.st_mtime_ns, st.st_size)
        hit = self.cache.get((path, wrap))
        if hit and hit[0] == key:
            return hit[1], hit[2]
        try:
            page = read_page(path, wrap)
        except OSError:
            return None
        blocks = page_speech(page)
        before = page_speech(page, say_years=False)
        val = (key, speech_hash(blocks), sum(len(t) for _, t in blocks), older_hashes(page, blocks),
               speech_hash(before) if before != blocks else None)
        self.cache[(path, wrap)] = val
        return val[1], val[2]

    def old_hashes(self, path, wrap):
        """Hashes of the same page made the older ways (see older_hashes)."""
        hit = self.cache.get((path, wrap))
        return hit[3] if hit else []

    def kept(self, bid, path, wrap, have, mp3):
        """The hash the audio of a page counts as up to date with: its own (from speech()), or `have` (the
        manifest's) when that audio was made before years were said as years and YEARS_REREAD leaves the
        book as it is (only while the MP3 is there)."""
        hit = self.cache.get((path, wrap))
        if not hit:
            return None
        if (have and have != hit[1] and have == hit[4] and not ({"*", bid} & YEARS_REREAD)
                and os.path.isfile(mp3)):
            return have
        return hit[1]

    def modern_pages(self, bid, pages):
        """{n: path} of the book's modern-English pages that still match their original page."""
        meta = read_json(self.modern / bid / "meta.json", {})
        made = meta.get("pages") if isinstance(meta.get("pages"), dict) else {}
        out = {}
        for k, want in made.items():
            if not (k.isdigit() and int(k) in pages):
                continue
            n = int(k)
            src = self.modern / bid / pages[n]
            orig = str(self.site / bid / pages[n])
            try:
                st = os.stat(orig)
            except OSError:
                continue
            hit = self.inner_cache.get(orig)
            if not hit or hit[0] != (st.st_mtime_ns, st.st_size):
                with open(orig, encoding="ascii", errors="replace") as f:
                    hit = ((st.st_mtime_ns, st.st_size), hashlib.sha1(text_inner(f.read()).encode("utf-8")).hexdigest()[:16])
                self.inner_cache[orig] = hit
            if hit[1] == want and src.is_file():
                out[n] = src
        return out

    def scan(self):
        """Bring every manifest up to date with the pages (dropping stale audio at once) and return
        (todo, left): todo = [(key, bid, n, filename, chars)] sorted, left = {bid: (pages_left, chars_left)}."""
        books = self.books()
        state = read_json(self.state_file, {})
        archive = [b for b in state.get("archive", []) if isinstance(b, str)]
        if isinstance(state.get("reading"), list):
            reading = [b for b in state["reading"] if b in books and b not in archive]
        else:
            reading = sorted((b for b in books if b not in archive), key=lambda b: str(books[b].get("title", b)).lower())
        marks = state.get("p") if isinstance(state.get("p"), dict) else {}
        # the version each book is listened to in (the Listen page's Original / Modern English switch):
        # pages of the other version never count as "right ahead of the listener"
        prefs = read_json(self.root / ".treadmill" / "listen.json", {})
        todo, left = [], {}
        for bid, meta in books.items():
            if bid in reading:
                group, order = 0, reading.index(bid)
            elif bid in archive:
                group, order = 2, 0
            else:
                group, order = 1, 0
            m = MARK_RE.fullmatch(str(marks.get(bid, "")))
            mark = int(m.group(1)) if m else 1
            pages = book_pages(self.site, bid)
            width = max(3, len(str(meta.get("first", ""))) - len("p.html"))
            variants = [("", {n: self.site / bid / f for n, f in pages.items()}, False)]
            mod = self.modern_pages(bid, pages)
            if mod:
                variants.append(("m", mod, True))
            pv = prefs.get(bid, {}).get("ver") if isinstance(prefs.get(bid), dict) else None
            pref = "m" if pv == "m" and mod else ""
            for var, srcs, wrap in variants:
                self._scan_one(bid, var, srcs, wrap, pages, width, group, order, mark, todo, left, var != pref)
        todo.sort(key=lambda x: x[0])
        return todo, left

    def _scan_one(self, bid, var, srcs, wrap, pages, width, group, order, mark, todo, left, other=False):
        """One version of a book (var "": the book itself, "m": its modern English) - see scan()."""
        adir = self.audio / bid / var if var else self.audio / bid
        man_f = adir / "manifest.json"
        man = read_json(man_f, {})
        entries = man.get("pages") if isinstance(man.get("pages"), dict) else {}
        changed = False
        for k in list(entries):
            if not k.isdigit() or int(k) not in srcs:           # page gone (rebuilt shorter)
                if k.isdigit():
                    self._drop(adir, "p%0*d.html" % (width, int(k)))
                del entries[k]
                changed = True
        nleft, cleft = 0, 0
        for n, src in sorted(srcs.items()):
            fname = pages[n]
            sp = self.speech(str(src), wrap)
            if sp is None:
                continue
            h, chars = sp
            e = entries.get(str(n))
            if e:
                h = self.kept(bid, str(src), wrap, e.get("h"), adir / mp3_name(fname)) or h
            dist = n - mark if n >= mark else 100000 + (mark - n)
            window = 0 if 0 <= n - mark < WINDOW and not other else 1
            if e and e.get("h") == h and (e.get("d") == 0 or (adir / mp3_name(fname)).is_file()):
                if e.get("d", 0) > 0 and read_json(adir / (fname[:-5] + ".words.json"), {}).get("h") != h:
                    todo.append(((group, window, 2, dist, order, bid, var), bid, n, fname, chars, h, src, adir, wrap, "time"))
                continue
            if (e and e.get("h") in self.old_hashes(str(src), wrap) and e.get("d", 0) > 0
                    and (adir / mp3_name(fname)).is_file()):
                # same text, older engine: read it again, keeping the old audio until then. Not the page
                # being listened to or the next one (they come last), and not if that failed before.
                if e.get("x") != "pace-failed":
                    # new audio first, then re-pacing (but right ahead of the listener it is next either way)
                    rank = 4 if 0 <= n - mark < 2 else (0 if window == 0 else 1)
                    todo.append(((group, window, rank, dist, order, bid, var), bid, n, fname, chars, h, src, adir, wrap, "redo"))
                continue
            if e:                                                  # the text changed: old audio goes now
                self._drop(adir, fname)
                del entries[str(n)]
                changed = True
            todo.append(((group, window, 0, dist, order, bid, var), bid, n, fname, chars, h, src, adir, wrap, "read"))
            nleft += 1
            cleft += chars
        if changed:
            adir.mkdir(parents=True, exist_ok=True)
            write_json(man_f, {"v": 1, "pages": entries})
        left[bid + ("/" + var if var else "")] = (nleft, cleft)

    @staticmethod
    def _drop(adir, fname):
        for f in (mp3_name(fname), fname[:-5] + ".words.json"):
            try:
                os.unlink(adir / f)
            except OSError:
                pass


def mp3_name(page_file):
    return page_file[:-5] + ".mp3"


def text_inner(src):
    """The text of a reader page: the inside of its <div id="text">, stripped."""
    i = src.find('<div id="text">')
    if i < 0:
        return ""
    i += len('<div id="text">')
    depth = 1
    for m in re.finditer(r"<div\b|</div>", src[i:]):
        depth += 1 if m.group(0) != "</div>" else -1
        if depth == 0:
            return src[i:i + m.start()].strip()
    return ""


def read_page(path, wrap):
    with open(path, encoding="utf-8", errors="replace") as f:
        t = f.read()
    return '<div id="text">' + t + "</div>" if wrap else t


# --------------------------------------------------------------------------- voice
class Voice:
    def __init__(self, models, threads):
        import numpy as np
        import onnxruntime as ort
        from kokoro_onnx import Kokoro
        self.np = np
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        sess = ort.InferenceSession(str(Path(models) / "kokoro-v1.0.onnx"), so, providers=["CPUExecutionProvider"])
        self.k = Kokoro.from_session(sess, str(Path(models) / "voices-v1.0.bin"))

    def trim(self, a):
        """Cut the silence Kokoro leaves before and after a piece (keeps 40 ms either side)."""
        np = self.np
        if len(a) == 0:
            return a
        hop = 240
        n = len(a) // hop
        if n == 0:
            return a
        env = np.sqrt((a[: n * hop].reshape(n, hop) ** 2).mean(axis=1))
        voiced = np.flatnonzero(env > max(env.max() * 0.02, 1e-4))
        if len(voiced) == 0:
            return a[:0]
        s = max(0, voiced[0] * hop - 960)
        e = min(len(a), (voiced[-1] + 1) * hop + 960)
        return a[s:e]

    def phonemes(self, text):
        """How many sounds a piece has (its length when read at speed 1 is about SPP seconds each)."""
        return max(1, len(re.sub(r"[\u02c8\u02cc\u02d0\s]", "", self.k.tokenizer.phonemize(text, "en-us"))))

    def say(self, blocks, speeds=None, lens=None):
        """The page as one clip. speeds: one speed per piece of plan(blocks) (constant-bits pacing);
        None reads the old way (pieces of up to CHUNK characters, speed 1). lens: filled with each
        piece's seconds."""
        np = self.np
        parts = []

        def gap(sec):
            parts.append(np.zeros(int(SR * sec), dtype=np.float32))

        gap(0.3)
        pl = plan(blocks) if speeds is not None else None
        i = 0
        for b, (kind, text) in enumerate(blocks):
            if kind == "h":
                gap(GAP_HEAD - GAP_PARA)
            pieces = [p for bb, p in pl if bb == b] if pl is not None else chunks(text)
            for piece in pieces:
                sp = speeds[i] if speeds is not None else SPEED
                i += 1
                audio, sr = self.k.create(piece, voice=VOICE, speed=float(sp), lang="en-us")
                if sr != SR:
                    raise RuntimeError("unexpected sample rate %r" % sr)
                clip = self.trim(np.asarray(audio, dtype=np.float32))
                if lens is not None:
                    lens.append(len(clip) / float(SR))
                parts.append(clip)
                gap(GAP_SENT)
            gap(GAP_HEAD if kind == "h" else GAP_PARA)
        a = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        peak = float(np.abs(a).max()) if len(a) else 0.0
        if peak > 0:
            a = a * min(4.0, 0.89 / peak)          # even loudness page to page
        return a


# --------------------------------------------------------------------------- constant bits per second
# Ady (8 Dec): "constant bits per second rather than syllables". A small language model (SmolLM2-360M,
# 4-bit ONNX, ~1 GB in memory) scores how surprising each word is, in bits, with the end of the page
# before as context; each sentence then gets the speed that brings it to one library-wide rate of
# bits per second (TARGET_BPS), smoothed with its neighbours and kept within SPEED_LO..SPEED_HI, so
# dense sentences are read slower and easy ones faster while a book takes about as long as before.
LM_DIR = os.path.expanduser("~/data/treadmill/models/smollm2-360m")
LM_FILE = "model_q4.onnx"
SPP = 0.0751          # seconds per sound at speed 1 (measured 8 Dec on Kokoro af_heart: modern Franklin p45)
TARGET_BPS = 16.14    # bits per second at speed 1 across the library (8 Dec: 3 pages from every book)
SPEED_LO, SPEED_HI = 0.75, 1.45
LM_WINDOW, LM_CONTEXT = 256, 64


def plan(blocks):
    """[(block index, piece)]: every sentence its own piece (a very long one cut at a pause), so each
    gets its own speed."""
    out = []
    for b, (kind, text) in enumerate(blocks):
        for piece in chunks(text, pack=False):
            out.append((b, piece))
    return out


class Bits:
    """Surprisal in bits from SmolLM2 (ONNX, loaded once, by path)."""
    def __init__(self, threads):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.np = np
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.s = ort.InferenceSession(os.path.join(LM_DIR, LM_FILE), so, providers=["CPUExecutionProvider"])
        self.tok = Tokenizer.from_file(os.path.join(LM_DIR, "tokenizer.json"))
        cfg = read_json(Path(LM_DIR) / "config.json", {})
        self.kvh = int(cfg.get("num_key_value_heads", 5))
        self.hd = int(cfg.get("hidden_size", 960)) // int(cfg.get("num_attention_heads", 15))
        self.names = [i.name for i in self.s.get_inputs()]

    def _run(self, ids):
        np = self.np
        L = len(ids)
        feed = {"input_ids": np.array([ids], dtype=np.int64), "attention_mask": np.ones((1, L), dtype=np.int64)}
        if "position_ids" in self.names:
            feed["position_ids"] = np.arange(L, dtype=np.int64)[None]
        for nm in self.names:
            if nm.startswith("past_key_values"):
                feed[nm] = np.zeros((1, self.kvh, 0, self.hd), dtype=np.float32)
        lg = self.s.run(["logits"], feed)[0][0]
        lg = lg - lg.max(axis=1, keepdims=True)
        lp = lg - np.log(np.exp(lg).sum(axis=1, keepdims=True))
        return -lp[np.arange(L - 1), np.asarray(ids[1:])] / np.log(2.0)     # bits of token 1..L-1

    def pieces(self, context, pieces):
        """Bits of each piece, read after `context`."""
        text, spans = context.strip(), []
        for p in pieces:
            text += " "
            spans.append((len(text), len(text) + len(p)))
            text += p
        enc = self.tok.encode(text)
        ids, offs = enc.ids, enc.offsets
        bits = [0.0] * len(ids)
        start = 1
        while start < len(ids):                        # windows: LM_CONTEXT tokens of context, then new ones
            a = max(0, start - LM_CONTEXT)
            b = min(len(ids), a + LM_WINDOW)
            got = self._run(ids[a:b])                  # got[j] = bits of token a+j+1
            for t in range(start, b):
                bits[t] = float(got[t - a - 1])
            start = b
        out = [0.0] * len(pieces)
        k = 0
        for t, (c0, _) in enumerate(offs):
            while k < len(spans) and c0 >= spans[k][1]:
                k += 1
            if k < len(spans) and c0 >= spans[k][0]:
                out[k] += bits[t]
        return out


def pace(voice, lm, blocks, context):
    """Speeds for the pieces of plan(blocks), and (bits, sounds) per piece."""
    pl = [p for _, p in plan(blocks)]
    if not pl:
        return [], [], []
    bits = lm.pieces(context, pl)
    snd = [voice.phonemes(p) for p in pl]
    raw = []
    for bt, n in zip(bits, snd):
        sec = n * SPP
        raw.append(TARGET_BPS * sec / bt if bt > 0 else 1.0)       # speed that gives TARGET_BPS
    raw = [min(SPEED_HI, max(SPEED_LO, r)) for r in raw]
    sm = []
    for i, r in enumerate(raw):                        # smooth: no jolts from one sentence to the next
        lo, hi = raw[i - 1] if i > 0 else r, raw[i + 1] if i + 1 < len(raw) else r
        sm.append(round(min(SPEED_HI, max(SPEED_LO, 0.5 * r + 0.25 * (lo + hi))), 3))
    return sm, bits, snd


def encode_mp3(np, audio):
    import lameenc
    enc = lameenc.Encoder()
    enc.set_bit_rate(KBPS)
    enc.set_in_sample_rate(SR)
    enc.set_out_sample_rate(SR)
    enc.set_channels(1)
    enc.set_quality(2)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    return bytes(enc.encode(pcm) + enc.flush())


# --------------------------------------------------------------------------- the loop
MAX_TRIES = 3        # a page that fails (or takes the worker down) this often is skipped, so it cannot stall the rest
WHISPER = os.path.expanduser("~/data/treadmill/models/whisper-base.en")
_words = None


def words_mod():
    """words.py (next to this file): the reader's word numbering."""
    global _words
    if _words is None:
        spec = importlib.util.spec_from_file_location("words", str(Path(__file__).resolve().parent / "words.py"))
        _words = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_words)
    return _words


def fragment_of(path, wrap):
    """The page text the reader shows (what words.py numbers): a modern page is the fragment itself."""
    with open(path, encoding="utf-8", errors="replace") as f:
        t = f.read()
    return t if wrap else text_inner(t)


def align(tokens, heard, total):
    """Word start times (centiseconds; -1 for words not read aloud) for tokens [(word, spoken)], from
    Whisper's heard words [(word, start s, end s)]: matched words take Whisper's time, the others are
    spread between their matched neighbours by length; times never go backwards. Returns (times, share
    of spoken words matched)."""
    W = words_mod()
    mine = []                                     # (token index, piece)
    for i, (t, sp) in enumerate(tokens):
        if sp:
            for piece in W.parts(t):
                mine.append((i, piece))
    theirs = []
    for w, a, b in heard:
        for piece in W.parts(w):
            theirs.append((piece, a))
    times = [None] * len(tokens)
    sm = difflib.SequenceMatcher(None, [p for _, p in mine], [p for p, _ in theirs], autojunk=False)
    for a, b, size in sm.get_matching_blocks():
        for k in range(size):
            i = mine[a + k][0]
            if times[i] is None:
                times[i] = theirs[b + k][1]
    spoken = [i for i, (_, sp) in enumerate(tokens) if sp and W.parts(tokens[i][0])]
    matched = sum(1 for i in spoken if times[i] is not None)
    # fill the gaps: between known times, by the length of the words
    known = [(-1, 0.0)] + [(i, times[i]) for i in spoken if times[i] is not None] + [(len(tokens), float(total))]
    for (i0, t0), (i1, t1) in zip(known, known[1:]):
        gap = [i for i in spoken if i0 < i < i1]
        if not gap:
            continue
        lens = [max(1, len(tokens[i][0])) for i in gap]
        start = t0 + (0.25 if i0 >= 0 else 0.0)
        span = max(0.0, t1 - start)
        acc = 0
        for i, L in zip(gap, lens):
            times[i] = start + span * acc / float(sum(lens) + 1)
            acc += L
    out, last = [], 0
    for i, (t, sp) in enumerate(tokens):
        if times[i] is None or not sp:
            out.append(-1)
            continue
        c = max(last, int(round(times[i] * 100)))
        out.append(c)
        last = c
    return out, (matched / float(len(spoken)) if spoken else 0.0)


class Ears:
    """Whisper, loaded once, by path (no downloads)."""
    def __init__(self, threads):
        from faster_whisper import WhisperModel
        self.m = WhisperModel(WHISPER, device="cpu", compute_type="int8", cpu_threads=threads, local_files_only=True)

    def words(self, audio16k):
        segs, _ = self.m.transcribe(audio16k, language="en", beam_size=1, word_timestamps=True,
                                    condition_on_previous_text=False, vad_filter=False)
        return [(w.word, float(w.start), float(w.end)) for s in segs for w in (s.words or [])]


def to16k(np, audio24k):
    n = int(len(audio24k) * 16000 / SR)
    return np.interp(np.arange(n) * (SR / 16000.0), np.arange(len(audio24k)), audio24k).astype("float32")


def time_page(ears, np, src, wrap, adir, fname, h, audio16k):
    """Time every word of one page and file pNNN.words.json. Returns the share matched."""
    toks = words_mod().tokens(fragment_of(src, wrap))
    heard = ears.words(audio16k)
    t, share = align(toks, heard, len(audio16k) / 16000.0)
    write_json(adir / (fname[:-5] + ".words.json"), {"h": h, "n": len(toks), "t": t, "m": round(share, 3)})
    return share


def decode16k(path):
    import miniaudio
    import numpy as np
    d = miniaudio.decode_file(str(path), output_format=miniaudio.SampleFormat.FLOAT32, nchannels=1, sample_rate=16000)
    return np.asarray(d.samples, dtype=np.float32)


def _on_term(signum, frame):
    # stop at once, even in the middle of a page: nothing half-made is ever filed (a page is written to a
    # temporary file and renamed when complete; leftovers are cleared at the next start)
    raise SystemExit(0)


def status(lib, now, left, rate, todo_n):
    try:
        lib.audio.mkdir(parents=True, exist_ok=True)
        write_json(lib.audio / "worker.json", {
            "t": int(time.time()), "pid": os.getpid(), "now": now, "voice": VOICE,
            "rate": round(rate, 2), "todo": todo_n,
            "books": {b: {"left": nl, "eta": int(cl / rate) if rate > 0 else None} for b, (nl, cl) in left.items()}})
    except OSError:
        pass


def context_before(lib, bid, n, fname, path, wrap):
    """The spoken text at the end of the page before (the language model reads a page after it)."""
    w = len(fname) - len("p.html")
    prev = "p%0*d.html" % (w, n - 1)
    cand = [(Path(path).parent / prev, True)] if wrap else []
    cand.append((lib.site / bid / prev, False))
    for p, wr in cand:
        try:
            return " ".join(t for _, t in page_speech(read_page(p, wr)))[-600:]
        except OSError:
            continue
    return ""


def make_page(lib, voice, bid, n, fname, h, path, adir, wrap, lm=None):
    """Read one page aloud and file it. Returns (seconds of audio, seconds it took, the audio)."""
    t0 = time.time()
    page = read_page(path, wrap)
    blocks = page_speech(page)
    if speech_hash(blocks) != h:             # changed under our feet: the next scan will see it
        return None
    adir.mkdir(parents=True, exist_ok=True)
    out_old = adir / mp3_name(fname)
    old = read_json(adir / "manifest.json", {}).get("pages", {}).get(str(n))
    out = adir / mp3_name(fname)
    audio = None
    if blocks:
        speeds = None
        if PACE != "even" and lm is not None:
            speeds, _, _ = pace(voice, lm, blocks, context_before(lib, bid, n, fname, path, wrap))
        audio = voice.say(blocks, speeds=speeds)
        data = encode_mp3(voice.np, audio)
        fd, tmp = tempfile.mkstemp(dir=adir, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o644)
            if isinstance(old, dict) and old.get("h") and old.get("h") != h and out_old.is_file():
                os.replace(out_old, adir / ("%s.%s.mp3" % (fname[:-5], old["h"])))     # keep the old reading
            os.replace(tmp, out)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        entry = {"h": h, "d": round(len(audio) / SR, 2), "s": len(data)}
        if isinstance(old, dict) and old.get("h") and old.get("h") != h:
            # "prev" is the evenly paced reading (the Listen page's "Pace: even"): the one just replaced if
            # it was that, else the one the page had kept. A reading replaced for any other reason (years,
            # 16 Dec) is only kept as a file, for a Listen page that still asks for it by its ?v=.
            if old["h"] in older_hashes(page, blocks, even_only=True):
                entry["prev"] = old["h"]
            elif isinstance(old.get("prev"), str):
                entry["prev"] = old["prev"]
    else:
        entry = {"h": h, "d": 0, "s": 0}
    file_entry(adir, n, path, entry)
    return entry["d"], time.time() - t0, audio


def file_entry(adir, n, path, entry):
    adir.mkdir(parents=True, exist_ok=True)
    st = os.stat(path)
    entry["m"] = [st.st_mtime_ns, st.st_size]
    man_f = adir / "manifest.json"
    man = read_json(man_f, {})
    pages = man.get("pages") if isinstance(man.get("pages"), dict) else {}
    pages[str(n)] = entry
    write_json(man_f, {"v": 1, "pages": pages})


def main():
    ap = argparse.ArgumentParser(description="Make the treadmill reader's audiobooks.")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent))
    ap.add_argument("--models", default=os.environ.get("TREADMILL_TTS_MODELS", os.path.expanduser("~/data/treadmill/models")))
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--once", action="store_true", help="make one page and stop (for trying it out)")
    ap.add_argument("--book", help="only this book")
    ap.add_argument("--dry-run", action="store_true", help="print what is left to do and stop")
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, _on_term)
    lib = Library(a.root)
    lib.audio.mkdir(parents=True, exist_ok=True)
    for t in lib.audio.rglob(".tmp-*"):                       # leftovers of a killed run
        try:
            t.unlink()
        except OSError:
            pass
    voice = None
    ears = None
    lm = None
    rate = 0.0       # characters read aloud per second of work (for the "about N hours" estimates)
    rate_f = lib.audio / "worker.json"
    rate = float(read_json(rate_f, {}).get("rate") or 0.0)
    fails_f = lib.audio / "failures.json"         # {"book/page/hash": attempts} - kept across restarts
    fails = read_json(fails_f, {})
    while True:
        todo, left = lib.scan()
        if a.book:
            todo = [t for t in todo if t[1] == a.book]
        if a.dry_run:
            for t in todo[:40]:
                print(t[1], t[2], t[4])
            print("%d pages to make" % len(todo))
            return
        if not todo:
            status(lib, "", left, rate, 0)
            if a.once:
                return
            time.sleep(IDLE)
            continue
        _, bid, n, fname, chars, h, src, adir, wrap, job = todo[0]
        what = "%s%s p%d" % (bid, " (modern)" if wrap else "", n)
        key = "%s%s/%d/%s" % ("time:" if job == "time" else "", adir.relative_to(lib.audio), n, h)
        if job == "time":
            if fails.get(key, 0) >= MAX_TRIES:                  # give up on the highlight, never on the audio
                write_json(adir / (fname[:-5] + ".words.json"), {"h": h, "n": 0, "t": [], "m": 0})
                print("%s: word timing skipped after %d failed tries" % (what, MAX_TRIES), flush=True)
                fails.pop(key, None)
                write_json(fails_f, fails)
                continue
            status(lib, "%s/%d" % (bid, n), left, rate, len(todo))
            if ears is None:
                ears = Ears(a.threads)
            fails[key] = fails.get(key, 0) + 1
            write_json(fails_f, fails)
            t0 = time.time()
            try:
                share = time_page(ears, None, src, wrap, adir, fname, h, decode16k(adir / mp3_name(fname)))
            except OSError as e:
                fails[key] -= 1
                write_json(fails_f, fails)
                print("%s: could not time it (%r); trying again in a minute" % (what, e), flush=True)
                time.sleep(60)
                continue
            except Exception as e:
                print("%s: timing failed (try %d of %d): %r" % (what, fails[key], MAX_TRIES, e), flush=True)
                time.sleep(10)
                continue
            fails.pop(key, None)
            write_json(fails_f, fails)
            print("%s: words timed in %.0f s, %d%% matched" % (what, time.time() - t0, round(100 * share)), flush=True)
            if a.once:
                return
            continue
        if fails.get(key, 0) >= MAX_TRIES and job == "redo":
            # re-reading it keeps failing: keep the old reading (never hide a working page)
            man = read_json(adir / "manifest.json", {})
            pg = man.get("pages", {})
            if isinstance(pg.get(str(n)), dict):
                pg[str(n)]["x"] = "pace-failed"
                write_json(adir / "manifest.json", man)
            print("%s: kept the old reading after %d failed tries" % (what, MAX_TRIES), flush=True)
            fails.pop(key, None)
            write_json(fails_f, fails)
            continue
        if fails.get(key, 0) >= MAX_TRIES:
            # give up on this page: file it as "nothing to say" so the player skips it and the queue moves
            # on (a later rebuild that changes its text gives it a fresh try)
            file_entry(adir, n, src, {"h": h, "d": 0, "s": 0, "x": "failed"})
            print("%s: skipped after %d failed tries" % (what, MAX_TRIES), flush=True)
            fails.pop(key, None)
            write_json(fails_f, fails)
            continue
        status(lib, "%s/%d" % (bid, n), left, rate, len(todo))
        if voice is None:
            voice = Voice(a.models, a.threads)       # failing here is not the page's fault: let systemd retry
        fails[key] = fails.get(key, 0) + 1          # counted before the try: a crash counts too
        write_json(fails_f, fails)
        try:
            if lm is None and PACE != "even":
                lm = Bits(a.threads)
            r = make_page(lib, voice, bid, n, fname, h, src, adir, wrap, lm)
        except OSError as e:                         # disk full, a file gone: not the page's fault either
            fails[key] -= 1
            write_json(fails_f, fails)
            print("%s: could not file it (%r); trying again in a minute" % (what, e), flush=True)
            time.sleep(60)
            continue
        except Exception as e:                       # one bad page must not stop the rest
            print("%s failed (try %d of %d): %r" % (what, fails[key], MAX_TRIES, e), flush=True)
            time.sleep(10)
            continue
        fails.pop(key, None)
        write_json(fails_f, fails)
        if r:
            secs, took, audio = r
            if audio is not None:                     # time its words now, while the audio is in memory
                try:
                    if ears is None:
                        ears = Ears(a.threads)
                    share = time_page(ears, voice.np, src, wrap, adir, fname, h, to16k(voice.np, audio))
                    print("%s: words timed, %d%% matched" % (what, round(100 * share)), flush=True)
                except Exception as e:                # left for the catch-up pass
                    print("%s: word timing failed (%r), will retry later" % (what, e), flush=True)
            if chars and took > 0:
                rate = chars / took if rate == 0 else 0.8 * rate + 0.2 * (chars / took)
            print("%s: %.0f s of audio in %.0f s (%d to go)" % (what, secs, took, len(todo) - 1), flush=True)
        if a.once:
            todo, left = lib.scan()
            status(lib, "", left, rate, len(todo))
            return


if __name__ == "__main__":
    main()
