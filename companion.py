"""Reading companion for the treadmill reader (stdlib only): the reading tracker, bookmarks and
notes, and the per-book folder that a Claude Code session is opened in.

serve.py and ./treadmill load this file by path (they run with `python3 -I`, which has no
import path of its own).

Everything about one book lives in  books/<book-id>/ :
    track.log      one JSON line per reading heartbeat the pages send (see log_view)
    reading.json   {"base": N}: pages 1..N were read once before the tracker existed
    notes.json     {"marks": [...bookmarks], "notes": [...notes]} - plain JSON, safe to edit by hand
    book.md        the whole text with "## [Page N]" markers          (made by prepare_folder)
    notes.md       notes.json as readable text                        (made by prepare_folder)
    reading.md     where the reader is, time spent, heat map numbers  (made by prepare_folder)
    CLAUDE.md      what a Claude Code session started in this folder needs to know (made once)
    conversations/ summaries of the chats about the book (Claude writes them there)

What counts as reading (the constants below):
  - a page counts as READ in a session when the time spent on it in that session is over
    READ_SECS seconds (visible time: a hidden tab does not count);
  - a session is a run of page views with gaps of at most SESSION_GAP seconds;
  - a session counts only when it read at least MIN_PAGES different pages; the time of a session
    that does not count is not kept in the totals or the heat map;
  - one visit to one page counts at most MAX_DWELL seconds (a page left open and forgotten).
"""
import hashlib
import html
import json
import os
import re
import tempfile
import threading
import time
from html.parser import HTMLParser

READ_SECS = 30
MIN_PAGES = 2
SESSION_GAP = 20 * 60
MAX_DWELL = 10 * 60
LOG_MAX = 16 * 1024 * 1024      # a book's heartbeat log stops growing here (about a year of reading)
MAX_MARKS = 500
MAX_NOTES = 2000
NOTE_MAX = 4000
QUOTE_MAX = 1000
AT_MAX = 10 ** 7

LOCK = threading.RLock()
VISIT_RE = re.compile(r"[a-z0-9]{6,24}")
NOTE_ID_RE = re.compile(r"[a-z0-9]{6,16}")
_last_secs = {}                 # (book, visit) -> last seconds logged, so repeats are not written twice


class NotesUnreadable(Exception):
    """notes.json exists but is not valid JSON: it is left alone until someone fixes it."""


class NotesFull(Exception):
    """The book already holds MAX_NOTES notes."""


def book_dir(books, bid):
    return os.path.join(books, bid)


# ------------------------------------------------------------------ the tracker
def log_view(books, bid, visit, n, secs, now=None):
    """Append one heartbeat: visit `visit` of page n has had `secs` seconds on screen so far.
    Returns True when a line was written."""
    if not (isinstance(visit, str) and VISIT_RE.fullmatch(visit)):
        return False
    if not (isinstance(n, int) and 1 <= n <= 99999 and isinstance(secs, int) and 0 <= secs <= 86400):
        return False
    key = (bid, visit)
    with LOCK:
        if _last_secs.get(key) == secs:
            return False
        if len(_last_secs) > 4000:
            _last_secs.clear()
        d = book_dir(books, bid)
        path = os.path.join(d, "track.log")
        try:
            os.makedirs(d, exist_ok=True)
            if os.path.exists(path) and os.path.getsize(path) >= LOG_MAX:
                return False
            line = json.dumps({"t": round(now if now is not None else time.time(), 1),
                               "v": visit, "n": n, "s": secs}, separators=(",", ":"))
            with open(path, "a", encoding="ascii") as f:
                f.write(line + "\n")
        except OSError:
            return False
        _last_secs[key] = secs
    return True


def read_visits(books, bid):
    """Every visit in the log, oldest first: {"n", "t0" (start), "t1" (last heartbeat), "s" (seconds)}."""
    found = {}
    try:
        with open(os.path.join(book_dir(books, bid), "track.log"), encoding="ascii", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    v, n, s, t = r["v"], r["n"], r["s"], r["t"]
                except (ValueError, KeyError, TypeError):
                    continue
                if not (isinstance(v, str) and isinstance(n, int) and isinstance(s, int)
                        and isinstance(t, (int, float))) or isinstance(n, bool) or isinstance(s, bool):
                    continue
                e = found.get(v)
                if e is None:
                    found[v] = {"n": n, "t0": t - s, "t1": t, "s": s}
                else:
                    e["t1"] = max(e["t1"], t)
                    e["s"] = max(e["s"], s)
    except OSError:
        return []
    return sorted(found.values(), key=lambda e: (e["t0"], e["n"]))


def sessions_of(visits):
    out, cur = [], None
    for e in visits:
        if cur is not None and e["t0"] - cur["end"] <= SESSION_GAP:
            cur["visits"].append(e)
            cur["end"] = max(cur["end"], e["t1"])
        else:
            cur = {"start": e["t0"], "end": e["t1"], "visits": [e]}
            out.append(cur)
    return out


def get_base(books, bid):
    try:
        with open(os.path.join(book_dir(books, bid), "reading.json"), encoding="utf-8") as f:
            b = json.load(f).get("base")
    except (OSError, ValueError, AttributeError):
        return 0
    return b if isinstance(b, int) and not isinstance(b, bool) and 0 <= b <= 99999 else 0


def set_base(books, bid, n, pages):
    """Pages 1..n count as read once. n is limited to the book's length."""
    n = max(0, min(int(n), pages))
    d = book_dir(books, bid)
    with LOCK:
        os.makedirs(d, exist_ok=True)
        write_json(os.path.join(d, "reading.json"),
                   {"base": n, "pages": pages, "set": time.strftime("%Y-%m-%d %H:%M")})
    return n


def recorded_pages(books, bid):
    """How many pages the book had when the reading record was last set, or None."""
    try:
        with open(os.path.join(book_dir(books, bid), "reading.json"), encoding="utf-8") as f:
            p = json.load(f).get("pages")
    except (OSError, ValueError, AttributeError):
        return None
    return p if isinstance(p, int) and not isinstance(p, bool) and p > 0 else None


def stats(books, bid, pages):
    """The numbers behind the heat map. cells[i] is page i+1:
        reads  - tracked reads + 1 when the page is inside the 'read before tracking' base
        secs   - time spent there in counted sessions
        tracked - tracked reads alone"""
    base = min(get_base(books, bid), pages)
    cells = [{"n": i + 1, "reads": 1 if i < base else 0, "tracked": 0, "secs": 0} for i in range(pages)]
    sess, counted, ignored, total = [], 0, 0, 0
    for s in sessions_of(read_visits(books, bid)):
        per = {}
        for e in s["visits"]:
            if 1 <= e["n"] <= pages:
                per[e["n"]] = per.get(e["n"], 0) + min(e["s"], MAX_DWELL)
        read = sorted(n for n, secs in per.items() if secs > READ_SECS)
        ok = len(read) >= MIN_PAGES
        secs = sum(per.values())
        sess.append({"start": s["start"], "end": s["end"], "secs": secs, "pages": sorted(per),
                     "read": read, "counted": ok})
        if ok:
            counted += 1
            total += secs
            for n, v in per.items():
                cells[n - 1]["secs"] += v
            for n in read:
                cells[n - 1]["reads"] += 1
                cells[n - 1]["tracked"] += 1
        else:
            ignored += 1
    return {"base": base, "cells": cells, "sessions": sess, "counted": counted, "ignored": ignored,
            "secs": total}


def fmt_time(secs):
    secs = int(round(secs))
    if secs < 60:
        return "%ds" % secs
    m, s = divmod(secs, 60)
    if m < 60:
        return "%dm %02ds" % (m, s) if s else "%dm" % m
    h, m = divmod(m, 60)
    return "%dh %02dm" % (h, m)


# --------------------------------------------------------------- json helpers
def write_json(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ----------------------------------------------------------- bookmarks / notes
def _clean_notes(raw):
    marks, notes = [], []
    if not isinstance(raw, dict):
        raw = {}
    seen = set()
    for m in raw.get("marks") or []:
        if (isinstance(m, dict) and isinstance(m.get("n"), int) and not isinstance(m.get("n"), bool)
                and 1 <= m["n"] <= 99999 and m["n"] not in seen):
            seen.add(m["n"])
            marks.append({"n": m["n"], "t": m["t"] if isinstance(m.get("t"), (int, float)) else 0,
                          "label": str(m.get("label") or "")[:120]})
    ids = set()
    for x in raw.get("notes") or []:
        # a note has text, a passage ("quote") or both; a passage alone is a highlight
        if not (isinstance(x, dict) and isinstance(x.get("n"), int) and not isinstance(x.get("n"), bool)
                and 1 <= x["n"] <= 99999):
            continue
        text, quote = x.get("text"), x.get("quote")
        text = text if isinstance(text, str) else ""
        quote = quote if isinstance(quote, str) else str(quote or "")
        if not (text.strip() or quote.strip()):
            continue
        nid = x.get("id")
        if not (isinstance(nid, str) and NOTE_ID_RE.fullmatch(nid)) or nid in ids:
            # a hand-written note with no usable id: make one from the note itself, so it is the same on
            # every load (the reader's Edit and Delete find a note by its id)
            seed, k = "%d|%s|%s|%s|%s" % (len(notes), x["n"], x.get("t"), quote, text), 0
            nid = hashlib.sha1(seed.encode("utf-8", "replace")).hexdigest()[:12]
            while nid in ids:
                k += 1
                nid = hashlib.sha1(("%s|%d" % (seed, k)).encode("utf-8", "replace")).hexdigest()[:12]
        ids.add(nid)
        y = {"id": nid, "n": x["n"], "t": x["t"] if isinstance(x.get("t"), (int, float)) else 0,
             "quote": quote[:QUOTE_MAX], "text": text[:NOTE_MAX]}
        at = x.get("at")
        if isinstance(at, int) and not isinstance(at, bool) and 0 <= at <= AT_MAX:
            y["at"] = at        # where on the page the passage starts (letters before it, spaces not counted)
        notes.append(y)
    marks.sort(key=lambda m: m["n"])
    notes.sort(key=lambda x: (x["n"], x["t"]))
    return {"marks": marks, "notes": notes}


def _new_id(used):
    while True:
        i = "%x%s" % (int(time.time() * 1000) & 0xFFFFFF, os.urandom(3).hex())
        if i not in used:
            return i


def load_notes(books, bid):
    """Bookmarks and notes for display. A file that cannot be read shows as empty."""
    try:
        return load_notes_for_write(books, bid)
    except NotesUnreadable:
        return {"marks": [], "notes": []}


def load_notes_for_write(books, bid):
    path = os.path.join(book_dir(books, bid), "notes.json")
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {"marks": [], "notes": []}
    except (ValueError, OSError, UnicodeError):
        raise NotesUnreadable(path)
    return _clean_notes(raw)


def _save_notes(books, bid, data):
    d = book_dir(books, bid)
    os.makedirs(d, exist_ok=True)
    write_json(os.path.join(d, "notes.json"), data)


def set_mark(books, bid, n, on, pages, now=None):
    if not (isinstance(n, int) and 1 <= n <= pages):
        return False
    with LOCK:
        data = load_notes_for_write(books, bid)
        have = [m for m in data["marks"] if m["n"] == n]
        if on and not have:
            if len(data["marks"]) >= MAX_MARKS:
                return False
            data["marks"].append({"n": n, "t": round(now or time.time()), "label": ""})
        elif not on:
            data["marks"] = [m for m in data["marks"] if m["n"] != n]
        else:
            return True
        _save_notes(books, bid, _clean_notes(data))
    return True


def add_note(books, bid, n, text, quote, pages, now=None, at=None):
    """Save a note on page n: text, a passage from the page (quote), or both - a passage with no text
    is a highlight. `at` says where on the page the passage starts (see _clean_notes).
    Returns the new note's id, or None when there was nothing to save; raises NotesFull when the book
    already holds MAX_NOTES notes."""
    text = (text or "").replace("\r\n", "\n").strip()
    quote = " ".join((quote or "").split())[:QUOTE_MAX]
    if not (isinstance(n, int) and 1 <= n <= pages) or not (text or quote):
        return None
    with LOCK:
        data = load_notes_for_write(books, bid)
        if len(data["notes"]) >= MAX_NOTES:
            raise NotesFull(bid)
        nid = _new_id({x["id"] for x in data["notes"]})
        x = {"id": nid, "n": n, "t": round(now or time.time()), "quote": quote, "text": text[:NOTE_MAX]}
        if isinstance(at, int) and not isinstance(at, bool) and 0 <= at <= AT_MAX:
            x["at"] = at
        data["notes"].append(x)
        _save_notes(books, bid, _clean_notes(data))
    return nid


def edit_note(books, bid, nid, text):
    """Replace a note's text (adding a note to a highlight, or changing one). Empty text leaves the
    passage as a plain highlight; a note with no passage and no text is deleted."""
    text = (text or "").replace("\r\n", "\n").strip()[:NOTE_MAX]
    with LOCK:
        data = load_notes_for_write(books, bid)
        hit = [x for x in data["notes"] if x["id"] == nid]
        if not hit:
            return False
        if not text and not hit[0]["quote"]:
            data["notes"] = [x for x in data["notes"] if x["id"] != nid]
        else:
            hit[0]["text"] = text
        _save_notes(books, bid, _clean_notes(data))
    return True


def delete_note(books, bid, nid):
    with LOCK:
        data = load_notes_for_write(books, bid)
        keep = [x for x in data["notes"] if x["id"] != nid]
        if len(keep) == len(data["notes"]):
            return False
        data["notes"] = keep
        _save_notes(books, bid, data)
    return True


# ------------------------------------------------------------- page text / labels
def page_label(site, bid, n, width=3):
    """The 'where in the book' label of a page: its <title> without the ' - 5/67' counter."""
    name = "p%0*d.html" % (max(width, 3), n)
    try:
        with open(os.path.join(site, bid, name), encoding="ascii", errors="replace") as f:
            head = f.read(2500)
    except OSError:
        return ""
    m = re.search(r"<title>(.*?)</title>", head, re.S)
    t = html.unescape(m.group(1)).strip() if m else ""
    return re.sub(r"\s+-\s+\d+/\d+$", "", t)


def page_width(pages):
    return max(3, len(str(pages)))


def sections(site, bid, cells):
    """Consecutive pages with the same label -> [{"label", "first", "last", "pages", "secs", "reads"}]."""
    out = []
    w = page_width(len(cells))
    for c in cells:
        lab = page_label(site, bid, c["n"], w)
        if out and out[-1]["label"] == lab:
            s = out[-1]
        else:
            s = {"label": lab, "first": c["n"], "last": c["n"], "pages": 0, "secs": 0, "reads": 0, "tracked": 0}
            out.append(s)
        s["last"] = c["n"]
        s["pages"] += 1
        s["secs"] += c["secs"]
        s["reads"] += c["reads"]
        s["tracked"] += c["tracked"]
    return out


class _PageText(HTMLParser):
    """The reading text of one built page (the <div id="text"> part) as plain markdown-ish lines."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0          # div depth inside #text (0 = not inside)
        self.skip = []          # stack of tags being skipped (tooltips, hidden duplicate rows, scripts)
        self.lines = []
        self.buf = []
        self.prefix = ""
        self.cell = None        # "o" / "m" inside a paired-table cell
        self.skip_link = None

    def flush(self):
        t = re.sub(r"[ \t\r\n\f\xa0]+", " ", "".join(self.buf)).strip()
        self.buf = []
        if t:
            self.lines.append(self.prefix + t)

    def blank(self):
        self.flush()
        if self.lines and self.lines[-1] != "":
            self.lines.append("")

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if self.depth == 0:
            if tag == "div" and a.get("id") == "text":
                self.depth = 1
            return
        if self.skip:
            if tag not in ("br", "img", "hr", "input", "meta", "link"):
                self.skip.append(tag)
            return
        if tag == "div":
            self.depth += 1
            return
        if tag in ("script", "style") or "tip" in cls or (tag == "tr" and "s" in cls) \
                or (tag == "span" and "same" in cls):
            self.skip.append(tag)
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.blank()
            self.prefix = "#" * min(6, int(tag[1])) + " "
        elif tag == "p":
            self.blank()
            m = [c for c in cls if re.fullmatch(r"cm\d", c)]
            if m:
                self.prefix = "> " * (int(m[0][2:]) + 1)
            elif "cap" in cls:
                self.prefix = "*Caption:* "
            elif "dir" in cls:
                self.prefix = "*[stage direction]* "
        elif tag in ("li",):
            self.flush()
            self.prefix = "- "
        elif tag == "blockquote":
            self.blank()
            self.prefix = "> "
        elif tag in ("tr",):
            self.flush()
        elif tag in ("td", "th"):
            self.flush()
            self.cell = "m" if "m" in cls else ("o" if "o" in cls else None)
            if self.cell == "m":
                self.prefix = "    (modern) "
        elif tag == "br":
            self.flush()
        elif tag == "hr":
            self.blank()
            self.lines.append("---")
            self.lines.append("")
        elif tag == "img":
            alt = (a.get("alt") or "").strip()
            self.blank()
            self.lines.append("[image: %s] (%s)" % (alt or "figure", a.get("src", "")))
            self.lines.append("")
        elif tag == "a":
            href = a.get("href") or ""
            if re.match(r"https?://", href, re.I):
                self.buf.append("[")
                self.skip_link = href
                return
        elif tag in ("em", "i"):
            self.buf.append("*")
        elif tag in ("strong", "b"):
            self.buf.append("**")

    def handle_endtag(self, tag):
        if self.depth == 0 or tag in ("br", "img", "hr", "input", "meta", "link"):
            return
        if self.skip:
            self.skip.pop()
            return
        if tag == "div":
            self.depth -= 1
            if self.depth == 0:
                self.blank()
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "tr", "td", "th"):
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote"):
                self.blank()
            else:
                self.flush()
            self.prefix = ""
            if tag in ("td", "th"):
                self.cell = None
        elif tag in ("em", "i"):
            self.buf.append("*")
        elif tag in ("strong", "b"):
            self.buf.append("**")
        elif tag == "a" and self.skip_link:
            self.buf.append("](%s)" % self.skip_link)
            self.skip_link = None

    def handle_data(self, data):
        if self.depth and not self.skip:
            self.buf.append(data)


def page_text(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            raw = f.read()
    except OSError:
        return ""
    p = _PageText()
    p.feed(raw)
    p.close()
    p.blank()
    text = "\n".join(p.lines).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def book_markdown(site, bid, title, authors, pages):
    w = page_width(pages)
    out = ["# %s" % title, "", "By %s. %d pages in the reader; every page starts with a `## [Page N]` line." % (
        authors or "unknown", pages), ""]
    for n in range(1, pages + 1):
        path = os.path.join(site, bid, "p%0*d.html" % (w, n))
        label = page_label(site, bid, n, w)
        out.append("## [Page %d]%s" % (n, " - " + label if label else ""))
        out.append("")
        out.append(page_text(path))
        out.append("")
    return "\n".join(out)


# ------------------------------------------------------------------ exports
def notes_markdown(title, notes, pages):
    out = ["# Bookmarks and notes - %s" % title, ""]
    if notes["marks"]:
        out += ["## Bookmarks", ""]
        for m in notes["marks"]:
            out.append("- page %d%s" % (m["n"], " - " + m["label"] if m["label"] else ""))
        out.append("")
    if notes["notes"]:
        out += ["## Notes", ""]
        for x in notes["notes"]:
            out.append("### Page %d (%s)" % (x["n"], time.strftime("%Y-%m-%d", time.localtime(x["t"])) if x["t"] else "undated"))
            if x["quote"]:
                out.append("> " + x["quote"])
            out += ["", x["text"] or "(highlighted, no note)", ""]
    if not notes["marks"] and not notes["notes"]:
        out.append("(no bookmarks or notes yet)")
    return "\n".join(out) + "\n"


def reading_markdown(title, pages, st, secs_sections, bookmark):
    cells = st["cells"]
    read_to = 0
    while read_to < pages and cells[read_to]["reads"] > 0:
        read_to += 1
    seen = sum(1 for c in cells if c["reads"])
    lines = ["# Reading record - %s" % title, "",
             "- Bookmark (where the reader stopped last): %s" % ("page %d of %d" % (bookmark, pages) if bookmark else "none yet"),
             "- Read without a gap from the start up to: page %d of %d" % (read_to, pages),
             "- Pages read at least once: %d of %d" % (seen, pages),
             "- Pages 1-%d were marked as read once before the tracker existed (they have no timing)." % st["base"]
             if st["base"] else "- No pages were marked as read before the tracker existed.",
             "- Time spent in counted sessions: %s over %d session%s (%d session%s ignored: fewer than %d pages read)" % (
                 fmt_time(st["secs"]), st["counted"], "" if st["counted"] == 1 else "s",
                 st["ignored"], "" if st["ignored"] == 1 else "s", MIN_PAGES),
             "- A page counts as read after %d s on it; one visit counts at most %s." % (READ_SECS, fmt_time(MAX_DWELL)),
             ""]
    timed = [s for s in secs_sections if s["secs"]]
    if timed:
        lines += ["## Time by section", ""]
        for s in timed:
            lines.append("- %s (pages %d-%d): %s, read %d time%s" % (
                s["label"] or "untitled", s["first"], s["last"], fmt_time(s["secs"]), s["tracked"],
                "" if s["tracked"] == 1 else "s"))
        lines.append("")
    rows = [c for c in cells if c["reads"] or c["secs"]]
    if rows:
        lines += ["## Per page (page, times read incl. before tracking, seconds)", ""]
        lines.append(" ".join("%d:%d:%d" % (c["n"], c["reads"], c["secs"]) for c in rows))
        lines.append("")
    recent = [s for s in st["sessions"] if s["counted"]][-8:]
    if recent:
        lines += ["## Recent sessions", ""]
        for s in reversed(recent):
            lines.append("- %s: %s, pages %s" % (time.strftime("%Y-%m-%d %H:%M", time.localtime(s["start"])),
                                                 fmt_time(s["secs"]), _ranges(s["read"])))
        lines.append("")
    return "\n".join(lines)


def _ranges(nums):
    out, i = [], 0
    nums = sorted(nums)
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else "%d-%d" % (nums[i], nums[j]))
        i = j + 1
    return ", ".join(out) or "-"


def claude_md(title, authors, bid):
    return """# Reading companion: %(title)s

I (the user) am reading **%(title)s**%(by)s in my own reader, page by page. This folder is where we talk
about it. You are my reading companion: someone to think the book through with, not a summariser.

## What is here
- `book.md` - the whole text. Every page starts with a `## [Page N]` line, the same page numbers my
  reader and my notes use. It can be long: read the parts we are talking about (search for a phrase
  or a page marker), do not read it all at once.
- @reading.md - where I am, what I have read, and how long I spent on which parts (kept up to date
  every time a session is opened from my reader).
- @notes.md - my bookmarks and notes. `notes.json` is the same data: if I ask you to add a note or a
  bookmark, edit `notes.json` (`{"marks": [{"n": page, "t": 0, "label": ""}], "notes": [{"id": "c1a2u3d4e5",
  "n": page, "t": 0, "quote": "", "text": "..."}]}`; an id is 6-16 letters a-z or digits, a new one for each
  note; a note with a "quote" and an empty "text" is a highlight), keep it valid JSON, and say what you changed.
- `conversations/` - when we finish a discussion (or when I ask), write a short summary to
  `conversations/YYYY-MM-DD-topic.md`: what we asked, what we concluded, open questions, page
  numbers. Read the latest ones at the start so we continue where we left off.

## How to be useful
- **Do not spoil.** Treat the page in `reading.md` ("Read without a gap ... up to") as how far I have
  got. Do not reveal what happens or is argued beyond it unless I ask. If a question needs something
  later, say so and ask whether I want it.
- Quote the book with page numbers (`p. 12`) so I can jump there.
- When I have a note, take it seriously: argue with it, connect it to other parts I have read.
- Be direct about where you are unsure. Prefer a question that makes me think over a long summary.
""" % {"title": title, "by": (" by " + authors) if authors else ""}


def prepare_folder(root, bid, title, authors, pages, bookmark):
    """Make books/<bid>/ ready for a Claude Code session: fresh book.md, notes.md, reading.md,
    CLAUDE.md (only if it is not there yet - it may have been edited) and conversations/."""
    books, site = os.path.join(root, "books"), os.path.join(root, "site")
    d = book_dir(books, bid)
    os.makedirs(os.path.join(d, "conversations"), exist_ok=True)
    w = page_width(pages)
    newest = 0.0
    for n in range(1, pages + 1):
        try:
            newest = max(newest, os.path.getmtime(os.path.join(site, bid, "p%0*d.html" % (w, n))))
        except OSError:
            pass
    bm = os.path.join(d, "book.md")
    if not os.path.exists(bm) or os.path.getmtime(bm) < newest:
        with open(bm, "w", encoding="utf-8") as f:
            f.write(book_markdown(site, bid, title, authors, pages))
    with LOCK:
        notes = load_notes(books, bid)
    with open(os.path.join(d, "notes.md"), "w", encoding="utf-8") as f:
        f.write(notes_markdown(title, notes, pages))
    st = stats(books, bid, pages)
    with open(os.path.join(d, "reading.md"), "w", encoding="utf-8") as f:
        f.write(reading_markdown(title, pages, st, sections(site, bid, st["cells"]), bookmark))
    cm = os.path.join(d, "CLAUDE.md")
    if not os.path.exists(cm):
        with open(cm, "w", encoding="utf-8") as f:
            f.write(claude_md(title, authors, bid))
    return d


# --------------------------------------------------------------- html pieces
def level_reads(reads):
    return min(reads, 4) if reads else 0


def heat_level(c, mode, top):
    if mode == "time":
        if not c["secs"] or top <= 0:
            return 0
        return max(1, min(5, int(round(5.0 * (c["secs"] / float(top)) ** 0.5))))
    return level_reads(c["reads"])


def cell_title(c):
    bits = ["page %d" % c["n"]]
    if c["reads"]:
        bits.append("read %d time%s" % (c["reads"], "" if c["reads"] == 1 else "s"))
    if c["secs"]:
        bits.append(fmt_time(c["secs"]))
    return ", ".join(bits)


def heatmap_html(bid, cells, mode, marks, current, cols=None):
    """The grid: one cell per page, a link to it; colour = how many times read, or time spent."""
    pages = len(cells)
    cols = cols or (10 if pages <= 40 else 20)
    top = max([c["secs"] for c in cells] + [0])
    w = page_width(pages)
    rows = []
    for r in range(0, pages, cols):
        tds = []
        for c in cells[r:r + cols]:
            lv = heat_level(c, mode, top)
            cls = "hm h%d%s" % (lv, " cur" if c["n"] == current else "")
            star = "&#9733;" if c["n"] in marks else "&nbsp;"
            tds.append('<td class="%s" width="%d%%"><a href="/%s/p%0*d.html" title="%s">%s</a></td>' % (
                cls, 100 // cols, bid, w, c["n"], html.escape(cell_title(c), quote=True), star))
        tds += ['<td class="hm none" width="%d%%">&nbsp;</td>' % (100 // cols)] * (cols - len(tds))
        rows.append("<tr>%s</tr>" % "".join(tds))
    return ('<table class="hmgrid" width="100%%" cellspacing="2" cellpadding="0">%s</table>\n' % "".join(rows))


def strip_html(cells, mode, bins=48):
    """A single thin row for the overview: each cell stands for a few pages."""
    pages = len(cells)
    if not pages:
        return ""
    bins = min(bins, pages)
    top = max([c["secs"] for c in cells] + [0])
    tds = []
    for b in range(bins):
        lo, hi = b * pages // bins, (b + 1) * pages // bins
        grp = cells[lo:hi] or cells[lo:lo + 1]
        if mode == "time":
            avg = {"secs": sum(c["secs"] for c in grp) / float(len(grp)), "reads": 0}
            lv = heat_level(avg, "time", top)
        else:
            lv = min(4, int(round(sum(c["reads"] for c in grp) / float(len(grp)))))
        tds.append('<td class="hm h%d">&nbsp;</td>' % lv)
    return '<table class="hmstrip" width="100%%" cellspacing="1" cellpadding="0"><tr>%s</tr></table>' % "".join(tds)
