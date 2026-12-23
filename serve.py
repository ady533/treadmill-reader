#!/usr/bin/env python3
"""Tiny backend for the treadmill reader (stdlib only).

Serves a LIBRARY: the generated site/ folder holds one sub-folder per book
(site/<book-id>/ with index.html, pNNN.html and book.json) plus the shared
style.css / reader.js. On top of the static files it keeps the reader's state ON
THE LAPTOP, so it survives the public tunnel address changing between sessions:
bookmarks, the reading list and the THEME are shared by every device that opens the
reader (any number: whichever device turns a page last sets the bookmark, whichever
changes the theme last sets it for the whole library); font size is per browser, the
laptop's saved size only seeds a browser that has none.

  GET  /                  "Reading now": the current reading list, with Continue buttons (and now and then
                          a quote of Ady's, see _quote(); /?quote always shows it)
                          and, on Ady's own devices, the routines header in the title's place when bedtime, morning or
                          packing is due (see _routines(); GET /_routine.js, POST /_routine)
  GET  /shelf             the bookshelf; add a book to / move it off the reading list, or archive it
  POST /_shelf            b=<book-id>&to=reading|shelf|archive  (the buttons on /shelf and /archive)
  GET  /archive           the ARCHIVE, a deeper reserve than the bookshelf: raw list (A-Z); /archive/recent: by
                          last read; /archive/sorted: the categories Claude made (see archive.py; to sort, a
                          button for local viewers, POST /_archive_sort)
  GET  /_state.js         "var YC_STATE = {...};" (size, theme, bookmarks, reading list)
  GET  /_save?z=..&t=..   validated, stored in the state file, returns a 1x1 gif
  GET  /_save?b=<id>&p=..   bookmark of one book ("p012.html|12")
  GET  /_probe.gif        1x1 gif, used to test reachability
  GET  /_track?b=..&n=..&v=..&s=..   a reading heartbeat (visit v of page n has had s seconds on screen)
  GET  /stats, /stats/<id>           reading tracker: heat map, time, sessions   (see companion.py)
  GET  /notes/<id>, /notes/<id>/<n>  bookmarks and notes
  GET  /_marks.js?b=<id>  bookmarks + note counts of a book, for the buttons on the reading pages
  GET  /_mark?b=..&n=..&on=0|1       toggle a bookmark;   POST /_note, /_base: add/delete notes, set the base
  GET  /listen/<id>[?n=N]            the audiobook: plays the book page by page from the bookmark (or page N),
                                     moving the bookmark as it goes (see assets/listen.js)
  GET  /_audio/<id>/pNNN.mp3          one page read aloud (byte ranges: iPhones need them to play / seek);
                                     /_audio/<id>/m/pNNN.mp3: its modern-English version, where there is one;
                                     .../ie/pNNN.mp3: the same page in the Irish voice (irish.py), where made
  Modern English: <state dir>/modern/<id>/ (pNNN.html fragments + meta.json, made with Claude - see
  ~/data/treadmill/modern-work/). The Listen page then has an Original / Modern English switch
  (?ver=o|m, remembered per book; GET /_ver?b=&v= from the page's script); a page with no modern
  version, or whose original changed since, plays and shows the original.
  GET  /_audio.json?b=<id>            which pages have audio yet;   GET /_ptext?b=<id>&n=N  a page's text
  People cards: <state dir>/people/<id>.json (see people.py) puts a hover card on every person named in a
  book's text - on its reading pages (served through here, not as plain files, while there is such a file)
  and on the Listen page, in both versions.
  GET  /_words?b=<id>&n=N&ver=o|m[&voice=ie]    when each word of a page is said (tts.py's pNNN.words.json, only while it
                                     matches the audio and the page's words - see words.py), for the highlight
  GET  /_spot?b=&n=&s=&p=&k=&t=&v=&q= where the listening is (also POST, from a closing page); see _spot().
                                     Kept in <state dir>/listen.json with the last tap and the spots you
                                     jumped away from, which the Listen page offers to go back to
  The audio is made by tts.py (a service of its own, at the lowest priority) into <state dir>/audio/; when
  that folder does not exist (e.g. on the laptop) there is no Listen button anywhere.
  GET  /_download/reading-now.zip, /_download/reading-now-audio.zip   a copy of the books on the reading list
                                     to keep: text (EPUB + one HTML file each), or also the audio (see offline.py)
  GET  /admin, /admin/api/*          the control panel - the machine the reader runs on only (and, when started
                                     with --admin-tailnet, your own Tailscale devices; see admin.py and _is_local)

The state file holds: z (font size 0-4), t (theme), p ({book-id: "pNNN.html|N"}),
reading ([book-id, ...] - when absent, every book not archived counts as being read) and
archive ([book-id, ...] - books in the deep reserve: neither on the reading list nor on the shelf).
Everything else is plain static files (never anything whose path has a part starting with
"."). All values are validated strictly, so the public endpoints can only ever store a size
0-4, a theme, a page of a book that exists, or move an existing book between the lists.
A state file that cannot be read is never overwritten.

usage: python3 -I serve.py --dir site --state state.json [--root PROJECT-DIR] [--bind ADDR]... [--port 8777]
                           [--admin-tailnet]

--bind can be given several times. ADDR is an address (default 127.0.0.1) or the word `tailscale`: this
machine's Tailscale address (100.x.y.z), looked up with the tailscale command and waited for until it is up
- so a server can start before Tailscale does. Nothing but those addresses is ever listened on.
"""
import argparse
import functools
import hashlib
import html
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

# 1x1 transparent GIF89a
GIF = bytes.fromhex(
    "47494638396101000100800000ffffff00000021f9040100000000"
    "2c00000000010001000002024401003b"
)

# every pattern is used with .fullmatch() and ASCII-only (no "$" newline quirk, no unicode digits)
ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PAGE_RE = re.compile(r"p[0-9]{3,4}\.html")
P_RE = re.compile(r"(p[0-9]{3,4}\.html)\|([0-9]{1,4})")   # "p012.html|12"
Z_RE = re.compile(r"[0-4]")                                  # font size level
T_RE = re.compile(r"light|sepia|dark")                       # theme

# Before the library existed the site was a single book at the root; its old page URLs
# (/p012.html) and its saved bookmark belong to this book.
LEGACY_BOOK = "you-can-just-do-things"

# URL parts the reader itself answers: no book may use them as its id (/stats/ would clash)
RESERVED = {"stats", "notes", "admin", "shelf", "img", "archive", "listen"}
INT_RE = re.compile(r"[0-9]{1,6}")
AUDIO_RE = re.compile(r"/_audio/([a-z0-9]+(?:-[a-z0-9]+)*)/(m/)?(ie/)?(p[0-9]{3,4})\.mp3")
RANGE_RE = re.compile(r"bytes=([0-9]{0,15})-([0-9]{0,15})")
HASH_RE = re.compile(r"[0-9a-f]{8,40}")
SPOT_VERS = ("o", "m", "oe", "me", "oi", "mi")   # what was playing: original / modern English; e: evenly paced, i: Irish voice
VISIT_RE = re.compile(r"[a-z0-9]{1,20}")
SPOT_KINDS = ("h", "pause", "x")   # heartbeat while playing / just paused / a tap (where you were when you touched)
BACK_MAX = 10           # spots you jumped away from, kept per book (the last 10)
BURST = 20              # seconds: jumps closer together than this keep only the first spot
TOC_RE = re.compile(r'<div class="toc d([0-9])"><a href="p([0-9]{3,4})\.html(#[^"]*)?">(.*?)</a>', re.S)
WORKER_STALE = 600      # seconds: an audio maker silent for longer than this is not running
HOST_RE = re.compile(r"(127\.0\.0\.1|localhost|\[::1\])(:[0-9]{1,5})?")
# a request that came through the public tunnel carries at least one of these
PROXY_HEADERS = ("Cf-Connecting-Ip", "Cf-Ray", "Cf-Visitor", "Cf-Ipcountry", "Cdn-Loop", "True-Client-Ip",
                 "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-Ip", "Forwarded", "Via")

TAILNET_V4 = ipaddress.ip_network("100.64.0.0/10")       # the addresses Tailscale hands out
HOSTNAME_RE = re.compile(r"([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)(:[0-9]{1,5})?")
_tailnet_cache = {"t": 0.0, "v": ([], set())}


def in_tailnet(addr):
    try:
        return ipaddress.ip_address(addr) in TAILNET_V4
    except ValueError:
        return False


def tailnet_info():
    """(this machine's Tailscale IPv4 addresses, the names it answers to on the tailnet), asked of the
    tailscale command (at most once a minute). ([], set()) when Tailscale is missing, stopped or odd.
    Also keeps, in _tailnet_owner, which tailnet addresses are the machine owner's own devices (a device
    shared in from someone else's account is not)."""
    now = time.time()
    if now - _tailnet_cache["t"] < 60 and _tailnet_cache["v"][0]:
        return _tailnet_cache["v"]
    ips, names, mine = [], set(), set()
    exe = next((c for c in (shutil.which("tailscale"), "/usr/bin/tailscale", "/usr/local/bin/tailscale",
                            "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
                if c and os.access(c, os.X_OK)), None)
    if exe:
        try:
            r = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=8)
            st = json.loads(r.stdout)
            me = st.get("Self") or {}
            ips = [a for a in (me.get("TailscaleIPs") or []) if isinstance(a, str) and in_tailnet(a)]
            owner = me.get("UserID")
            mine = set(ips)
            for peer in (st.get("Peer") or {}).values():
                if owner is not None and peer.get("UserID") == owner and not peer.get("ShareeNode"):
                    mine.update(a for a in (peer.get("TailscaleIPs") or []) if isinstance(a, str) and in_tailnet(a))
            dns = (me.get("DNSName") or "").rstrip(".").lower()
            if re.fullmatch(r"[a-z0-9.-]{1,253}", dns):
                names = {dns, dns.split(".")[0]}
        except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
            pass
    _tailnet_cache["t"], _tailnet_cache["v"] = now, (ips, names)
    _tailnet_owner.clear()
    _tailnet_owner.update(mine)
    return ips, names


_tailnet_owner = set()       # the owner's own devices' tailnet addresses (see tailnet_info)

_lock = threading.Lock()


def load_module(root, name):
    """companion.py / admin.py sit next to this file; `python3 -I` has no import path, so load by path."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(root, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def esc(s):
    """HTML-escape and turn anything non-ASCII into numeric character references."""
    return html.escape(str(s), quote=True).encode("ascii", "xmlcharrefreplace").decode("ascii")


def valid_id(s):
    return isinstance(s, str) and len(s) <= 48 and ID_RE.fullmatch(s) is not None


def valid_mark(v):
    """"p012.html|12": the number must be the page file's own number."""
    m = P_RE.fullmatch(v) if isinstance(v, str) else None
    return bool(m) and int(m.group(1)[1:-5]) == int(m.group(2))


class Handler(SimpleHTTPRequestHandler):
    state_file = None
    site_dir = None
    root = None        # the project folder (books/, treadmill, companion.py ...)
    books_dir = None   # books/ : one folder per book with its tracker log, notes and Claude folder
    companion = None
    admin = None
    archive = None
    audio_dir = None   # <state dir>/audio: the audiobooks made by tts.py (None when there are none)
    modern_dir = None  # <state dir>/modern: modern-English versions of some books' pages
    _modern_cache = {}
    offline = None     # offline.py: the "keep a copy" zips
    words = None       # words.py: the word numbering shared with tts.py
    people = None      # people.py: name cards
    people_dir = None
    _people_cache = {}
    scenes = None      # scenes.py: moving maps
    scenes_dir = None
    _scenes_cache = {}
    extras = None      # extras.py: cards for the works a book quotes, its foods, money, customs
    extras_dir = None  # <state dir>/extras
    works_dir = None   # <state dir>/works: the texts of those works (manifest.json per book)
    _extras_cache = {}
    _anchor_cache = {}
    admin_tailnet = False   # --admin-tailnet: the control panel also answers your own Tailscale devices
    guests = False          # --guests: also answer devices shared in from other Tailscale accounts (a friend's copy)
    timeout = 30       # a client that stalls cannot hold a thread and a file descriptor forever
    path = ""          # set by the parser; present even when a malformed request is rejected early
    _dynamic = False   # True once a generated response has set its own Cache-Control

    # ------------------------------------------------------------- plumbing
    def _send(self, body, ctype, head=False):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._dynamic = True
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _redirect(self, where):
        self.send_response(302)
        self.send_header("Location", where)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self._dynamic = True
        self.end_headers()

    def send_response(self, code, message=None):
        self._status = code
        super().send_response(code, message)

    def end_headers(self):
        # /_state.js, /_save, /_probe.gif and the generated pages set their own "no-store"
        # in _send(). The books do not change while they are being read, so let browsers keep
        # book pages and assets for 10 minutes: reader.js fetches the next page in the
        # background, and turning to it (and re-loading style.css / reader.js) then needs no
        # network round trip at all. Contents pages always revalidate so "Continue" is never
        # stale, and errors / redirects are never cached.
        if not self.path.startswith("/_") and not self._dynamic:
            ok = getattr(self, "_status", 200) in (200, 206, 304)
            page = urlsplit(self.path).path
            if not ok:
                cc = "no-store"
            elif page.endswith("/") or page.endswith("/index.html"):
                cc = "no-cache"
            else:
                cc = "public, max-age=600"
            self.send_header("Cache-Control", cc)
        super().end_headers()

    def log_message(self, fmt, *args):
        # the pages send a heartbeat every few seconds; keep them out of the log
        if self.path.startswith(("/_track", "/_save", "/_marks", "/_mark", "/_probe", "/admin/api/", "/_audio", "/_ptext",
                                 "/_spot", "/_ver", "/_words", "/_routine", "/_person", "/_x", "/_work")):
            return
        super().log_message(fmt, *args)

    def list_directory(self, path):
        self.send_error(404, "File not found")  # never show folder listings
        return None

    def send_head(self):
        try:
            return super().send_head()
        except (ValueError, UnicodeError):       # e.g. an embedded NUL byte in the path
            self.send_error(404, "File not found")
            return None

    def _hidden(self):
        """True for any path with a part that starts with "." (.git, .DS_Store, build folders)."""
        try:
            path = unquote(urlsplit(self.path).path, errors="strict")
        except (ValueError, UnicodeError):
            return True
        return any(seg.startswith(".") for seg in path.replace("\\", "/").split("/"))

    # ---------------------------------------------------------------- books
    def _books(self):
        """{id: {"id","title","authors","pages","first","note"}} for every folder with a book.json."""
        found = {}
        try:
            names = sorted(os.listdir(self.site_dir))
        except OSError:
            return found
        for name in names:
            if not valid_id(name) or name in RESERVED:
                continue
            try:
                with open(os.path.join(self.site_dir, name, "book.json"), encoding="ascii") as f:
                    m = json.load(f)
                first, pages = m.get("first"), m.get("pages")
                if not (isinstance(first, str) and PAGE_RE.fullmatch(first)
                        and isinstance(pages, int) and not isinstance(pages, bool)):
                    continue
                found[name] = {"id": name, "title": str(m.get("title") or name)[:300],
                               "authors": str(m.get("authors") or "")[:300],
                               "pages": pages, "first": first,
                               "note": str(m.get("note") or "")[:300]}
            except (OSError, ValueError, UnicodeError):
                continue
        return found

    # ---------------------------------------------------------------- state
    @staticmethod
    def _clean(raw):
        """Whatever was in the state file -> only values that are valid (nothing unexpected)."""
        out = {}
        if isinstance(raw.get("z"), str) and Z_RE.fullmatch(raw["z"]):
            out["z"] = raw["z"]
        if isinstance(raw.get("t"), str) and T_RE.fullmatch(raw["t"]):
            out["t"] = raw["t"]
        p = raw.get("p")
        if isinstance(p, str) and valid_mark(p):          # pre-library state file: one bookmark
            p = {LEGACY_BOOK: p}
        marks = {}
        if isinstance(p, dict):
            for k, v in p.items():
                if valid_id(k) and valid_mark(v):
                    marks[k] = v
        out["p"] = marks
        rd = raw.get("reading")
        if isinstance(rd, list):
            seen, lst = set(), []
            for b in rd:
                if valid_id(b) and b not in seen:
                    seen.add(b)
                    lst.append(b)
            out["reading"] = lst
        ar = raw.get("archive")
        if isinstance(ar, list):
            seen, lst = set(), []
            for b in ar:
                if valid_id(b) and b not in seen:
                    seen.add(b)
                    lst.append(b)
            out["archive"] = lst
        return out

    def _load(self):
        """The saved state for display; an unreadable file just looks empty (and is not touched)."""
        try:
            with open(self.state_file) as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return self._clean({})
        return self._clean(raw if isinstance(raw, dict) else {})

    def _load_for_write(self):
        """The state to change and store, or None when it must not be written.

        A missing file is an empty state. A file that is not valid JSON (someone edited it) is
        moved aside to <state>.corrupt so nothing is lost, then we start fresh. Any other read
        failure (e.g. out of file descriptors) means: do not write anything."""
        try:
            with open(self.state_file) as f:
                raw = json.load(f)
        except FileNotFoundError:
            return self._clean({})
        except ValueError:
            try:
                os.replace(self.state_file, self.state_file + ".corrupt")
            except OSError:
                return None
            return self._clean({})
        except OSError:
            return None
        return self._clean(raw if isinstance(raw, dict) else {})

    def _store(self, data):
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.state_file))
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
            os.replace(tmp, self.state_file)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def _view(self, books):
        """State for display: bookmarks that point at a page that is gone (e.g. after a
        rebuild with fewer pages) are left out."""
        st = self._load()
        st["p"] = {b: v for b, v in st["p"].items()
                   if b in books and os.path.isfile(os.path.join(self.site_dir, b, v.partition("|")[0]))}
        return st

    @staticmethod
    def _reading_ids(state, books):
        """Reading list in order, only books that exist and are not archived (no list saved yet = everything else)."""
        archived = set(state.get("archive", ()))
        if "reading" not in state:
            return sorted((i for i in books if i not in archived), key=lambda i: (books[i]["title"].lower(), i))
        return [b for b in state["reading"] if b in books and b not in archived]

    # ---------------------------------------------------------------- pages
    def _css_version(self):
        try:
            return int(os.path.getmtime(os.path.join(self.site_dir, "style.css")))
        except OSError:
            return 0

    def _page(self, title, body, state):
        js_state = json.dumps(state).replace("</", "<\\/")
        return ('<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">\n<html>\n<head>\n'
                '<meta http-equiv="Content-Type" content="text/html; charset=utf-8">\n'
                '<meta name="robots" content="noindex,nofollow,noarchive">\n'
                '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
                '<link rel="stylesheet" type="text/css" href="/style.css?v=%d">\n'
                '<title>%s</title>\n'
                '<script type="text/javascript">var YC_STATE = %s;</script>\n'
                '<script type="text/javascript" src="/reader.js"></script>\n'
                '</head>\n<body>\n<div id="wrap">\n%s</div>\n</body>\n</html>\n'
                % (self._css_version(), esc(title), js_state, body)).encode("ascii")

    CONTROLS = ('<div class="jsonly"><table class="nav" width="100%" cellspacing="0" '
                'cellpadding="0"><tr>'
                '<td width="33%"><a class="btn" href="#" onclick="return YC.size(-1)">A-</a></td>'
                '<td width="34%"><a class="btn" href="#" onclick="return YC.size(1)">A+</a></td>'
                '<td width="33%"><a class="btn" href="#" onclick="return YC.theme()">Theme</a></td>'
                '</tr></table></div>\n')

    @staticmethod
    def _progress(book, mark):
        """(link, text) for the Continue / Start line of a book (marks are checked in _view)."""
        if mark:
            file, _, num = mark.partition("|")
            return file, "Continue &middot; page %s of %d" % (esc(num), book["pages"])
        return book["first"], "Start reading &middot; %d pages" % book["pages"]

    def _book_row(self, book, mark, extra=""):
        """One card: title, author, progress bar, Continue / Start line, then a Contents link."""
        link, prog = self._progress(book, mark)
        pct = 0
        if mark:
            pct = max(0, min(100, int(round(100.0 * int(mark.partition("|")[2]) / max(1, book["pages"])))))
        return ('<div class="shelfitem"><a class="bk" href="/%s/%s"><span class="t">%s</span>'
                '<span class="by">%s</span><span class="bar"><span class="fill" style="width:%d%%"></span></span>'
                '<span class="prog">%s</span></a>%s'
                '<a class="sub" href="/%s/">Contents &raquo;</a>%s</div>\n'
                % (book["id"], link, esc(book["title"]), esc(book["authors"]), pct, prog, self._listen_link(book),
                   book["id"], extra))

    # ------------------------------------------------------------- audiobooks
    def _audio_ready(self, book, sub=""):
        """{page number: (seconds, hash)} of the pages of `book` that have audio (seconds 0: nothing to say).
        sub "m": its modern-English version."""
        if not self.audio_dir:
            return {}
        bid = book["id"]
        try:
            with open(os.path.join(self.audio_dir, bid, sub, "manifest.json"), encoding="utf-8") as f:
                man = json.load(f)
            pages = man.get("pages")
            if not isinstance(pages, dict):
                return {}
        except (OSError, ValueError):
            return {}
        w = self._width(book)
        out = {}
        for k, e in pages.items():
            if not (isinstance(k, str) and INT_RE.fullmatch(k) and isinstance(e, dict)):
                continue
            n, d, h = int(k), e.get("d"), e.get("h")
            if not (1 <= n <= book["pages"] and isinstance(d, (int, float)) and not isinstance(d, bool)
                    and d >= 0 and isinstance(h, str) and HASH_RE.fullmatch(h)):
                continue
            if d > 0 and not os.path.isfile(os.path.join(self.audio_dir, bid, sub, "p%0*d.mp3" % (w, n))):
                continue
            out[n] = (round(float(d), 1), h)
        return out

    def _audio_worker(self):
        """What tts.py last said it was doing: {"t", "now", "books": {id: {"left", "eta"}}}, or {}."""
        try:
            with open(os.path.join(self.audio_dir, "worker.json"), encoding="utf-8") as f:
                w = json.load(f)
            return w if isinstance(w, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    @staticmethod
    def _width(book):
        return max(3, len(book["first"]) - len("p.html"))

    def _audio_line(self, book, ready):
        """One line on how far the audiobook of `book` has got."""
        made, total = len(ready), book["pages"]
        if made >= total:
            return "The whole book is ready to listen to (%s)." % self._hm(sum(d for d, _ in ready.values()))
        wk = self._audio_worker()
        fresh = isinstance(wk.get("t"), (int, float)) and time.time() - wk["t"] < WORKER_STALE
        info = (wk.get("books") or {}).get(book["id"]) if isinstance(wk.get("books"), dict) else None
        now = str(wk.get("now") or "")
        line = "Audio made for %d of %d pages (%d%%)." % (made, total, int(100.0 * made / max(1, total)))
        if not fresh:
            return line + " The audio maker is not running right now."
        if now.partition("/")[0] == book["id"]:
            line += " Being made now"
        else:
            line += " Waiting its turn (books on the reading list go first, from the bookmark on)"
        eta = info.get("eta") if isinstance(info, dict) else None
        if isinstance(eta, int) and eta > 0 and now.partition("/")[0] == book["id"]:
            line += ", about %s of work left" % self._hm(eta)
        return line + "."

    @staticmethod
    def _hm(secs):
        secs = int(secs)
        if secs < 3600:
            return "%d min" % max(1, round(secs / 60.0))
        return "%d h %02d min" % (secs // 3600, (secs % 3600) // 60)

    def _listen_link(self, book):
        """The Listen line under a book's card (nothing when this machine makes no audio)."""
        if not self.audio_dir:
            return ""
        ready = self._audio_ready(book)
        made, total = len(ready), book["pages"]
        if made >= total:
            label = "Listen &raquo;"
        elif made == 0:
            label = "Listen &raquo; <span class=\"aunote\">(audio on its way)</span>"
        else:
            label = "Listen &raquo; <span class=\"aunote\">(%d%% made)</span>" % int(100.0 * made / max(1, total))
        return '<a class="sub au" href="/listen/%s">%s</a>' % (book["id"], label)

    @staticmethod
    def _inner(src):
        """The inside of a reader page's <div id="text">."""
        i = src.find('<div id="text">')
        if i < 0:
            return ""
        i += len('<div id="text">')
        depth = 1
        for m in re.finditer(r"<div\b|</div>", src[i:]):
            depth += 1 if m.group(0) != "</div>" else -1
            if depth == 0:
                return src[i:i + m.start()]
        return ""

    def _modern(self, book):
        """The page numbers of `book` that have a modern-English version still matching their original."""
        if not self.modern_dir:
            return frozenset()
        bid, w = book["id"], self._width(book)
        mdir = os.path.join(self.modern_dir, bid)
        try:
            meta_m = os.stat(os.path.join(mdir, "meta.json")).st_mtime_ns
        except OSError:
            return frozenset()
        try:
            with open(os.path.join(mdir, "meta.json"), encoding="utf-8") as f:
                made = json.load(f).get("pages")
            made = {int(k): v for k, v in made.items() if INT_RE.fullmatch(str(k)) and isinstance(v, str)}
        except (OSError, ValueError, AttributeError):
            return frozenset()
        stamps = []
        for n in sorted(made):
            try:
                stamps.append(os.stat(os.path.join(self.site_dir, bid, "p%0*d.html" % (w, n))).st_mtime_ns)
            except OSError:
                stamps.append(None)
        key = (meta_m, tuple(stamps))
        hit = Handler._modern_cache.get(bid)
        if hit and hit[0] == key:
            return hit[1]
        ok = set()
        for n, want in made.items():
            name = "p%0*d.html" % (w, n)
            try:
                with open(os.path.join(self.site_dir, bid, name), encoding="ascii", errors="replace") as f:
                    orig = self._inner(f.read()).strip()
            except OSError:
                continue
            if (1 <= n <= book["pages"] and os.path.isfile(os.path.join(mdir, name))
                    and hashlib.sha1(orig.encode("utf-8")).hexdigest()[:16] == want):
                ok.add(n)
        Handler._modern_cache[bid] = (key, frozenset(ok))
        return frozenset(ok)

    def _even_backups(self, book, sub=""):
        """{page: (hash, seconds)} of pages whose older, evenly paced reading tts.py kept when it re-paced
        them by bits per second (pNNN.<hash>.mp3; 48 kbit/s, so its length is its size)."""
        out = {}
        folder = os.path.join(self.audio_dir or "", book["id"], sub)
        try:
            with open(os.path.join(folder, "manifest.json"), encoding="utf-8") as f:
                pages = json.load(f).get("pages")
        except (OSError, ValueError, AttributeError):
            return out
        w = self._width(book)
        for k, e in (pages or {}).items():
            prev = e.get("prev") if isinstance(e, dict) else None
            if not (INT_RE.fullmatch(str(k)) and isinstance(prev, str) and HASH_RE.fullmatch(prev)):
                continue
            try:
                size = os.path.getsize(os.path.join(folder, "p%0*d.%s.mp3" % (w, int(k), prev)))
            except OSError:
                continue
            out[int(k)] = (prev, round(size * 8 / 48000.0, 1))
        return out

    def _ready_map(self, book, ver):
        """{"n": [seconds, hash, sub(, even hash, even seconds)]} for the Listen page: with ver "m", a page
        that has a modern version is ready only when its modern audio is (sub "m"); every other page is
        the original (sub ""). The last two are there when the page's evenly paced reading was kept."""
        even = self._even_backups(book)
        out = {str(k): [d, h, ""] + (list(even[k]) if k in even else []) for k, (d, h) in self._audio_ready(book).items()}
        if ver == "m":
            mod = self._modern(book)
            mready = self._audio_ready(book, "m")
            meven = self._even_backups(book, "m")
            for k in mod:
                out.pop(str(k), None)
                if k in mready:
                    out[str(k)] = [mready[k][0], mready[k][1], "m"] + (list(meven[k]) if k in meven else [])
        return dict(sorted(out.items(), key=lambda kv: int(kv[0])))

    def _ie_map(self, book, ver):
        """{"n": [seconds, hash]} of the pages that also have the Irish voice (irish.py: made by hand for a
        stretch of a book), in the version _ready_map(book, ver) plays. Never instead of it: a page that is
        not here is read by the usual voice."""
        out = {k: [d, h] for k, (d, h) in self._audio_ready(book, "ie").items()}
        if ver == "m":
            for k in self._modern(book):
                out.pop(k, None)
            out.update({k: [d, h] for k, (d, h) in self._audio_ready(book, os.path.join("m", "ie")).items()
                        if k in self._modern(book)})
        return {str(k): out[k] for k in sorted(out)}

    def _usual_secs(self, bid, n, s, tag):
        """Second `s` of page n as the version `tag` reads it -> the same place in the usual voice's reading
        (the places kept for "Go back to", and the one a Listen page starts from, are in its seconds)."""
        if not str(tag).endswith("i"):
            return s
        d0, d1 = self._audio_durs(bid, tag).get(n, 0), self._audio_durs(bid, tag[:1]).get(n, 0)
        return int(s * d1 / d0) if d0 > 0 and d1 > 0 else s

    def _ver_pref(self, bid):
        b = self._spots_load().get(bid)
        return b.get("ver") if isinstance(b, dict) and b.get("ver") in ("o", "m") else "o"

    def _set_ver(self, bid, ver):
        with _lock:
            data = self._spots_load()
            b = data.get(bid) if isinstance(data.get(bid), dict) else {}
            if b.get("ver") != ver:
                b["ver"] = ver
                data[bid] = b
                self._spots_store(data)

    def _people_of(self, bid):
        """The people file of a book ({} when there is none), re-read when it changes."""
        if not self.people_dir or self.people is None:
            return {}
        path = os.path.join(self.people_dir, bid + ".json")
        try:
            m = os.stat(path).st_mtime_ns
        except OSError:
            return {}
        hit = Handler._people_cache.get(bid)
        if hit and hit[0] == m:
            return hit[1]
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data = data if isinstance(data, dict) and isinstance(data.get("people"), dict) else {}
        except (OSError, ValueError):
            data = {}
        Handler._people_cache[bid] = (m, data)
        return data

    def _person(self, head, u):
        """/_person?b=<book>&p=<id>: the inside of one name card, for a name tapped inside another card."""
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        b, p = (q.get("b") or [""])[0], (q.get("p") or [""])[0]
        data = self._people_of(b) if valid_id(b) and b in self._books() else {}
        person = data.get("people", {}).get(p) if data else None
        if not person:
            return self.send_error(404, "File not found")
        self._send(self.people.tip(person, data["people"], p).encode("ascii", "xmlcharrefreplace"),
                   "text/html; charset=utf-8", head)

    def _cards(self, bid, n, frag, ver):
        data = self._people_of(bid)
        ments = (data.get(ver) or {}).get(str(n)) if data else None
        if not ments:
            return frag
        try:
            return self.people.apply(frag, ments, data["people"])
        except Exception:                      # a bad people file must never break a page
            return frag

    def _people_page(self, head, bid, name):
        """A reading page of a book with people cards: the file, with cards in its text."""
        try:
            with open(os.path.join(self.site_dir, bid, name), encoding="ascii", errors="replace") as f:
                src = f.read()
        except OSError:
            return self.send_error(404, "File not found")
        i = src.find('<div id="text">')
        frag = self._inner(src) if i >= 0 else ""
        if frag:
            i += len('<div id="text">')
            n = int(name[1:-5])
            src = src[:i] + self._scene_still(bid, n) + self._scene_marks(bid, n, self._xcards(bid, n, self._cards(bid, n, frag, "o"), "o")) + src[i + len(frag):]
            tag = self._scenes_tag(bid, n)
            j = src.rfind("</body>")
            if tag and j >= 0:
                src = src[:j] + tag + src[j:]
        body = src.encode("ascii", "xmlcharrefreplace")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=600")
        self._dynamic = True
        self.end_headers()
        if not head:
            self.wfile.write(body)

    # ------------------------------------------------------- extra cards (extras.py)
    def _extras_of(self, bid):
        """The extra cards of a book ({} when there are none or the file is broken), re-read when it changes."""
        if not self.extras_dir or self.extras is None or not valid_id(bid):
            return {}
        path = os.path.join(self.extras_dir, bid + ".json")
        try:
            m = os.stat(path).st_mtime_ns
        except OSError:
            return {}
        hit = Handler._extras_cache.get(bid)
        if hit and hit[0] == m:
            return hit[1]
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data = data if isinstance(data, dict) and isinstance(data.get("cards"), dict) else {}
        except (OSError, ValueError):
            data = {}
        Handler._extras_cache[bid] = (m, data)
        return data

    def _xcards(self, bid, n, frag, ver, dot=False):
        data = self._extras_of(bid)
        ments = (data.get(ver) or {}).get(str(n)) if data else None
        if not ments:
            return frag
        try:
            return self.extras.apply(frag, ments, data["cards"], bid, dot)
        except Exception:                      # a bad file must never break a page
            return frag

    def _extras_route(self, head, u):
        """/_x?b=&c= a whole card; /_xpic?b=&p= a card's picture (SVG, only ever shown through <img>);
        /_work?b=&w=&f=[&at=|&from=] a window of a downloaded work as our own page; /_workfile the file itself,
        as a download. Only names from the book's own files, only files inside its own folders."""
        try:
            q = parse_qs(u.query, max_num_fields=8)
        except ValueError:
            return self.send_error(400, "Bad request")
        g = lambda k: (q.get(k) or [""])[0]
        b = g("b")
        if not (self.extras and valid_id(b) and b in self._books()):
            return self.send_error(404, "File not found")
        safe = [("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer")]
        page_csp = ("Content-Security-Policy", "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
                    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        dark = self._load().get("t") == "dark"
        if u.path == "/_x":
            card = (self._extras_of(b).get("cards") or {}).get(g("c"))
            if not card or not self.extras.ID.fullmatch(g("c")):
                return self.send_error(404, "File not found")
            return self._send_with(self.extras.card_page(card, b, g("c"), dark).encode("ascii", "xmlcharrefreplace"),
                                   "text/html; charset=utf-8", head, safe + [page_csp], self.AHEAD_CACHE)
        if u.path == "/_xpic":
            p = g("p")
            if not (self.extras_dir and self.extras.ID.fullmatch(p)):
                return self.send_error(404, "File not found")
            try:
                with open(os.path.join(self.extras_dir, b, "pics", p + ".svg"), "rb") as f:
                    svg = f.read(200000)
            except OSError:
                return self.send_error(404, "File not found")
            if re.search(rb"<\s*script|\bon[a-z]+\s*=|javascript:|<\s*foreignObject|<\s*iframe|<\s*object|<\s*embed",
                         svg, re.I):
                return self.send_error(404, "File not found")
            return self._send_with(svg, "image/svg+xml", head, safe + [(
                "Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; sandbox")],
                "public, max-age=3600")
        # a work's text
        if not self.works_dir:
            return self.send_error(404, "File not found")
        try:
            with open(os.path.join(self.works_dir, b, "manifest.json"), encoding="utf-8") as f:
                works = json.load(f)
        except (OSError, ValueError):
            return self.send_error(404, "File not found")
        w = next((x for x in works if isinstance(x, dict) and x.get("id") == g("w")), None) \
            if self.extras.ID.fullmatch(g("w")) else None
        fno = int(g("f")) if INT_RE.fullmatch(g("f") or "0") else -1
        files = (w or {}).get("files") or []
        if not w or not (0 <= fno < len(files)) or not isinstance(files[fno], dict):
            return self.send_error(404, "File not found")
        fi = files[fno]
        top = os.path.realpath(os.path.join(self.works_dir, b))
        path = os.path.realpath(os.path.join(top, str(fi.get("path") or "")))
        if not path.startswith(top + os.sep) or not os.path.isfile(path):
            return self.send_error(404, "File not found")
        fmt = fi.get("format")
        if u.path == "/_workfile":
            ctype = {"txt": "text/plain; charset=utf-8", "epub": "application/epub+zip",
                     "tei-xml": "text/plain; charset=utf-8"}.get(fmt)
            if not ctype:
                return self.send_error(404, "File not found")
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(path))
            return self._static_file(path, ctype, head, "public, max-age=3600", safe + [
                ("Content-Disposition", 'attachment; filename="%s"' % name),
                ("Content-Security-Policy", "default-src 'none'; sandbox")])
        if fmt != "txt":
            return self.send_error(404, "File not found")
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read(12000000).split("\n")
        except OSError:
            return self.send_error(404, "File not found")
        # a machine-cleaned copy (works/<book>/_clean/<same path>, made by ocrclean.py) is shown instead when it
        # has exactly as many lines, so `at` and #L anchors still point at the same text; &raw=1 shows the scan
        clean, raw = None, g("raw") == "1"
        cpath = os.path.realpath(os.path.join(top, "_clean", str(fi.get("path") or "")))
        if cpath.startswith(top + os.sep) and os.path.isfile(cpath):
            try:
                with open(cpath, encoding="utf-8", errors="replace") as f:
                    clean = f.read(12000000).split("\n")
            except OSError:
                clean = None
            if clean is not None and len(clean) != len(lines):
                clean = None
        if clean is not None and not raw:
            lines = clean
        at = int(g("at")) if INT_RE.fullmatch(g("at") or "") else 0
        start = int(g("from")) if INT_RE.fullmatch(g("from") or "") else (max(1, at - 30) if at else 1)
        start = max(1, min(start, max(1, len(lines))))
        body = self.extras.work_page(w, fno, lines, start, at, b, dark,
                                     clean="raw" if clean is not None and raw else bool(clean is not None))
        self._send_with(body.encode("ascii", "xmlcharrefreplace"), "text/html; charset=utf-8", head, safe + [page_csp],
                        self.AHEAD_CACHE)

    # card pages and works: the Listen page fetches them ahead of the tap, so the browser must be let keep them
    AHEAD_CACHE = "private, max-age=600"

    def _send_with(self, body, ctype, head, headers, cache="no-store"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        for k, v in headers:
            self.send_header(k, v)
        self._dynamic = True
        self.end_headers()
        if not head:
            self.wfile.write(body)

    # ------------------------------------------------------- moving maps (scenes.py)
    def _scenes_of(self, bid):
        """The scenes file of a book ({} when there is none or it is broken), re-read when it changes."""
        if not self.scenes_dir or self.scenes is None or not valid_id(bid):
            return {}
        path = os.path.join(self.scenes_dir, bid + ".json")
        try:
            m = os.stat(path).st_mtime_ns
        except OSError:
            return {}
        hit = Handler._scenes_cache.get(bid)
        if hit and hit[0] == m:
            return hit[1]
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data = data if isinstance(data, dict) and isinstance(data.get("scenes"), list) and data["scenes"] else {}
        except (OSError, ValueError):
            data = {}
        if data:
            data["_v"] = m // 1000000000
        Handler._scenes_cache[bid] = (m, data)
        return data

    def _used_ver(self, book, n, ver):
        name = "p%0*d.html" % (self._width(book), n)
        if ver == "m" and self.modern_dir and n in self._modern(book) and \
                os.path.exists(os.path.join(self.modern_dir, book["id"], name)):
            return "m"
        return "o"

    def _scene_anchors(self, book, ver):
        """scenes.anchors() for this version, plus the word count of every page a scene covers."""
        data = self._scenes_of(book["id"])
        if not data or self.words is None:
            return None
        key = (book["id"], ver, data.get("_v"))
        hit = Handler._anchor_cache.get(key)
        if hit and time.time() - hit[0] < 60:
            return hit[1]

        def page_tokens(n):
            if not 1 <= n <= book["pages"]:
                return None
            return self.words.tokens(self._page_text(book, n, ver, raw=True)), self._used_ver(book, n, ver)
        try:
            r = self.scenes.anchors(data, page_tokens, ver)
            pages = {}
            for si in set(a[0] for a in r["at"]):
                ps = [a[2] for a in r["at"] if a[0] == si]
                for n in range(min(ps), max(ps) + 1):
                    pages[str(n)] = r["pages"].get(str(n)) or len(page_tokens(n)[0])
            r["pages"] = pages
        except Exception:                      # a bad scenes file must never break a page
            r = None
        Handler._anchor_cache[key] = (time.time(), r)
        return r

    def _scene_pages(self, book):
        """The pages (original version) a scene is shown on."""
        r = self._scene_anchors(book, "o")
        return set(int(k) for k in r["pages"]) if r else set()

    def _scenes_tag(self, bid, n=None):
        """The <script> of the moving maps: always on the Listen page of a book that has them, on a reading
        page only where a scene is (n)."""
        data = self._scenes_of(bid)
        if not data:
            return ""
        if n is not None:
            book = self._books().get(bid)
            if not book or n not in self._scene_pages(book):
                return ""
        try:
            v = int(os.path.getmtime(os.path.join(self.root or "", "assets", "scenes.js")))
        except OSError:
            return ""
        return ('<script type="text/javascript">var YS_PAGE = %s;</script>\n'
                '<script type="text/javascript" src="/_scenes.js?v=%d"></script>\n'
                % (json.dumps({"b": bid, "n": n or 0}), v))

    def _scene_marks(self, bid, n, frag):
        """A reading page's text with an invisible mark where each event of a scene happens (scenes.js finds
        them to follow your scrolling)."""
        book = self._books().get(bid)
        r = self._scene_anchors(book, "o") if book else None
        if not r:
            return frag
        at = {a[3]: "%d.%d" % (a[0], a[1]) for a in r["at"] if a[2] == n}
        try:
            return self.scenes.mark(frag, at, self.words.scan)
        except Exception:
            return frag

    def _scene_still(self, bid, n):
        """The still picture of a page's map (stills.py), for browsers that cannot run scenes.js (it swaps it)."""
        if not self.scenes_dir or not self._scenes_of(bid):
            return ""
        try:
            v = int(os.path.getmtime(os.path.join(self.scenes_dir, bid, "stills", "p%03d.png" % n)))
        except OSError:
            return ""
        return ('<div id="ys-still"><img src="/_scenestill?b=%s&amp;n=%d&amp;v=%d" width="100%%" '
                'alt="Map of this part of the story"></div>\n' % (bid, n, v))

    def _scenes_json(self, head, u):
        """/_scenes?b=<id>&ver=o|m: the book's scenes, where each event is in that version, the maps' versions."""
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        b = (q.get("b") or [""])[0]
        book = self._books().get(b) if valid_id(b) else None
        data = self._scenes_of(b) if book else {}
        if not data:
            return self.send_error(404, "File not found")
        ver = "m" if q.get("ver") == ["m"] else "o"
        r = self._scene_anchors(book, ver) or {"at": [], "pages": {}}
        maps = {}
        for sc in data["scenes"]:
            mid = sc.get("map") if isinstance(sc, dict) else None
            if isinstance(mid, str) and re.fullmatch(r"[a-z0-9-]{1,40}", mid):
                try:
                    maps[mid] = int(os.path.getmtime(os.path.join(self.scenes_dir, b, mid + ".json")))
                except OSError:
                    pass
        body = json.dumps({"v": data.get("_v"), "ver": ver, "scenes": data["scenes"], "at": r["at"],
                           "pages": r["pages"], "maps": maps, "projs": data.get("projs") or {}}, separators=(",", ":"))
        self._send(body.encode("ascii", "xmlcharrefreplace"), "application/json", head)

    def _scene_map(self, head, u):
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        b, m = (q.get("b") or [""])[0], (q.get("m") or [""])[0]
        if not (self.scenes_dir and valid_id(b) and re.fullmatch(r"[a-z0-9-]{1,40}", m)):
            return self.send_error(404, "File not found")
        self._static_file(os.path.join(self.scenes_dir, b, m + ".json"), "application/json", head,
                          "public, max-age=86400" if q.get("v") else "no-cache")

    @staticmethod
    def _listen_link_tag(bid, tag):
        """A link of the book's text as the Listen page has it. A page of this book (a footnote, a
        cross-reference): listen.js shows it in a card, and without that the link opens the page in the
        Listen view (never the reading page, which would move the bookmark). The web or a picture: a new
        tab. Anything else is not a link. A named place keeps its name (data-n), for the card to find."""
        h = re.search(r'\shref="([^"]*)"', tag)
        if h:
            href = h.group(1)
            local = re.fullmatch(r"p([0-9]{3,4})\.html(?:#([A-Za-z0-9_.:-]+))?", href)
            if local:
                n = int(local.group(1))
                return ('<a class="au-ln" href="/listen/%s?n=%d" data-p="%d" data-a="%s">'
                        % (bid, n, n, local.group(2) or ""))
            if re.match(r"(?i)https?://", href):
                return '<a class="au-ln" href="%s" target="_blank" rel="noopener noreferrer">' % href
            if re.fullmatch(r"img/[A-Za-z0-9_-][A-Za-z0-9_.-]*", href):
                return '<a class="au-ln" href="/%s/%s" target="_blank">' % (bid, href)
        name = re.search(r'\s(?:name|id)="([A-Za-z0-9_.:-]+)"', tag)
        return '<a data-n="%s">' % name.group(1) if name else "<a>"

    def _page_text(self, book, n, ver="o", raw=False):
        """The inside of <div id="text"> of page n (its modern version with ver "m", where there is one),
        for the Listen page: pictures and links made to work from there."""
        name = "p%0*d.html" % (self._width(book), n)
        used = "o"
        if ver == "m" and n in self._modern(book):
            try:
                with open(os.path.join(self.modern_dir, book["id"], name), encoding="ascii", errors="replace") as f:
                    frag = f.read()
                used = "m"
            except OSError:
                frag = None
        else:
            frag = None
        if frag is None:
            try:
                with open(os.path.join(self.site_dir, book["id"], name), encoding="ascii", errors="replace") as f:
                    frag = self._inner(f.read())
            except OSError:
                return ""
        frag = self._cards(book["id"], n, frag, used)
        # pictures belong to the book's folder; links must not take you off the Listen page by a stray tap
        frag = re.sub(r'(\ssrc)="(?![a-zA-Z][a-zA-Z0-9+.-]*:|/|#)', r'\1="/%s/' % book["id"], frag)
        frag = re.sub(r"<a\s[^>]*>", lambda m: self._listen_link_tag(book["id"], m.group(0)), frag)
        # after: their own links stay as they are; a dot opens each, so a tap on the words still plays from there
        frag = self._xcards(book["id"], n, frag, used, dot=True)
        return frag if raw or self.words is None else self.words.wrap(frag)

    # ------------------------------------------------------- where the listening is
    def _spots_file(self):
        return os.path.join(os.path.dirname(self.state_file), "listen.json")

    def _spots_load(self):
        try:
            with open(self._spots_file(), encoding="utf-8") as f:
                v = json.load(f)
            return v if isinstance(v, dict) else {}
        except (OSError, ValueError):
            return {}

    def _spots_store(self, data):
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.state_file), prefix=".listen-")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, separators=(",", ":"))
            os.replace(tmp, self._spots_file())
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    @staticmethod
    def _spot_ok(x, n_max, size=3):
        return (isinstance(x, list) and len(x) >= size and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in x[:3])
                and 1 <= x[0] <= n_max and 0 <= x[1] < 100000)

    def _book_spots(self, bid, pages):
        """{"at": [n, s, t, playing], "tap": [n, s, t], "back": [[n, s, t], ...]} of one book, checked."""
        b = self._spots_load().get(bid)
        b = b if isinstance(b, dict) else {}
        at, tap, back = b.get("at"), b.get("tap"), b.get("back")
        return {"at": at if self._spot_ok(at, pages, 4) else None,
                "tap": tap if self._spot_ok(tap, pages) else None,
                "back": [x for x in back if self._spot_ok(x, pages)] if isinstance(back, list) else []}

    def _audio_durs(self, bid, ver="o"):
        """{page: seconds} as the version `ver` (SPOT_VERS) plays them."""
        def durs(sub):
            try:
                with open(os.path.join(self.audio_dir or "", bid, sub, "manifest.json"), encoding="utf-8") as f:
                    pages = json.load(f).get("pages")
                return {int(k): float(e["d"]) for k, e in pages.items()
                        if INT_RE.fullmatch(str(k)) and isinstance(e, dict) and isinstance(e.get("d"), (int, float))}
            except (OSError, ValueError, AttributeError, TypeError, KeyError):
                return {}
        out = durs("")
        if ver.endswith("i"):
            out.update(durs("ie"))
        if ver[:1] == "m":
            out.update(durs("m"))
            if ver.endswith("i"):
                out.update(durs(os.path.join("m", "ie")))
        return out

    @staticmethod
    def _goes_on(prev, n, s, now, durs, reading):
        """Is (n, s) where you would naturally be now, coming from `prev` - or a jump?
        Listening: the same page a little further on, or the next page(s) (empty ones skipped) - no more
        than could have been heard since the last report at up to 2x speed, while it was playing.
        Reading: the same page or the next one."""
        n0, s0, t0, playing0 = prev[0], prev[1], prev[2], bool(prev[3])
        if reading:
            return n in (n0, n0 + 1)
        if len(prev) > 4 and prev[4] != durs.get("ver") and n == n0:
            return True                                # switched Original <-> Modern on the same page
        budget = (max(0.0, now - t0) * 2.1 if playing0 else 0.0) + 15
        if n == n0:
            return -8 <= s - s0 <= budget
        if n0 < n <= n0 + 4 and all(durs.get(k, 1) == 0 for k in range(n0 + 1, n)):
            return max(0.0, durs.get(n0, 0.0) - s0) + s <= budget
        return False

    def _move_spot(self, bid, n, s, kind, playing=False, tap=False, visit=None, seq=None, ver="o"):
        """Record a report. kind: "h" / "pause" (listening, moves the spot and the bookmark), "x" (a tap
        only), "read" (a reading page was opened). Before the spot moves anywhere that is not a natural
        continuation, the old spot is kept in "back" (the Listen page offers it), so a stray tap, a
        scrub or a footnote never loses your place."""
        book = self._books().get(bid)
        if book is None or not 1 <= n <= book["pages"]:
            return
        durs = self._audio_durs(bid, ver) if kind in ("h", "pause") else {}
        durs["ver"] = ver
        now = int(time.time())
        with _lock:
            data = self._spots_load()
            b = data.get(bid) if isinstance(data.get(bid), dict) else {}
            if visit is not None:                     # beacons can arrive out of order: drop stale ones
                if b.get("v") == visit and isinstance(b.get("q"), int) and seq <= b["q"]:
                    return
                b["v"], b["q"] = visit, seq
            if tap or kind == "read":
                b["tap"] = [n, self._usual_secs(bid, n, s, ver), now]
            if kind in ("h", "pause", "read"):
                at = b.get("at")
                if not self._spot_ok(at, book["pages"], 4):
                    at = None
                if kind == "read" and at and at[0] == n:
                    s = at[1]                          # reading the page you were listening to: keep the second
                was = str(at[4]) if at and len(at) > 4 else "o"
                if durs and was != ver and was in SPOT_VERS and at[0] != n:     # the page left was read by another voice
                    durs[at[0]] = self._audio_durs(bid, was).get(at[0], durs.get(at[0], 0.0))
                if at and not self._goes_on(at, n, s, now, durs, kind == "read"):
                    back = [x for x in b.get("back", []) if self._spot_ok(x, book["pages"])]
                    pushed = b.get("pushed") if isinstance(b.get("pushed"), int) else 0
                    left = int(self._usual_secs(bid, at[0], at[1], was))
                    if not (now - pushed < BURST) and not (
                            back and back[0][0] == at[0] and abs(back[0][1] - left) < 10):
                        back.insert(0, [at[0], left, int(at[2])])
                        b["back"] = back[:BACK_MAX]
                        b["pushed"] = now           # jumps in the next few seconds are one burst
                b["at"] = [n, s, now, 1 if (playing and kind == "h") else 0, ver if kind != "read" else (at[4] if at and len(at) > 4 else "o")]
            data[bid] = b
            self._spots_store(data)
        if kind in ("h", "pause"):                    # listening moves the bookmark (as a reading page does)
            self._save({"b": [bid], "p": ["p%0*d.html|%d" % (self._width(book), n, n)]}, spot=False)

    def _spot(self, q):
        def one(k):
            v = q.get(k)
            return v[0] if v and len(v) == 1 else None
        b, n, s, k = one("b"), one("n"), one("s"), one("k")
        p, t, v, sq, w = one("p"), one("t"), one("v"), one("q"), one("w")
        if not (b and valid_id(b) and n and INT_RE.fullmatch(n) and s and INT_RE.fullmatch(s) and k in SPOT_KINDS
                and v and VISIT_RE.fullmatch(v) and sq and INT_RE.fullmatch(sq)):
            return
        self._move_spot(b, int(n), min(int(s), 99999), k, playing=(p == "1"), tap=(t == "1" or k == "x"),
                        visit=v, seq=int(sq), ver=w if w in SPOT_VERS else "o")
        if k == "x":                               # a tap; audio playing on by itself is not a sign of being awake
            self._routine_seen()

    @staticmethod
    def _ago(t):
        d = max(0, int(time.time()) - int(t))
        if d < 90:
            return "just now"
        if d < 3600:
            return "%d min ago" % round(d / 60.0)
        if d < 86400:
            return "%d h ago" % (d // 3600)
        return time.strftime("%a %-d %b, %H:%M", time.localtime(t))

    def _goback_box(self, book, n, s, spots, more):
        """The "Go back to" list: your last tap and the spots you jumped away from (not the one you are at)."""
        bid, w = book["id"], self._width(book)
        rows, seen = [], [(n, s)]

        def fresh(x):
            return all(not (x[0] == a and abs(x[1] - b) < 15) for a, b in seen)

        def row(x, what):
            seen.append((x[0], x[1]))
            return ('<div class="goback"><a href="/listen/%s?n=%d&amp;s=%d">Page %d, %s</a> '
                    '<span class="by">%s &middot; %s &middot; <a href="/%s/p%0*d.html">read</a></span></div>\n'
                    % (bid, x[0], int(x[1]), x[0], self._clock(x[1]), what, self._ago(x[2]), bid, w, x[0]))

        if spots["tap"] and fresh(spots["tap"]):
            rows.append(row(spots["tap"], "your last tap"))
        for x in spots["back"]:
            if fresh(x):
                rows.append(row(x, "before a jump"))
        if not rows:
            return ""
        shown = rows if more else rows[:3]
        extra = ('<div class="goback"><a href="/listen/%s?n=%d&amp;s=%d&amp;more=1">All %d earlier spots &raquo;</a></div>\n'
                 % (bid, n, s, len(rows)) if len(rows) > len(shown) else "")
        return '<h2 class="gbh">Lost your place? Go back to</h2>\n' + "".join(shown) + extra

    @staticmethod
    def _clock(secs):
        secs = int(secs)
        return "%d:%02d" % (secs // 60, secs % 60)

    def _listen(self, head, u):
        parts = u.path.split("/")
        if len(parts) == 4 and parts[3] != "":
            return self.send_error(404, "File not found")
        book = self._book_from_path(u, 3)
        if book is None:
            return
        bid, total, w = book["id"], book["pages"], self._width(book)
        state = self._view(self._books())
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            q = {}
        n = 0
        v = q.get("n")
        if v and len(v) == 1 and INT_RE.fullmatch(v[0]):
            n = int(v[0])
        if not 1 <= n <= total:
            n = self._bookmark_n(state, bid) or 1
        n = max(1, min(total, n))
        spots = self._book_spots(bid, total)
        has_modern = bool(self.audio_dir and self._modern(book))
        v = q.get("ver")
        if has_modern and v and len(v) == 1 and v[0] in ("o", "m"):
            ver = v[0]
            self._set_ver(bid, ver)
        else:
            ver = self._ver_pref(bid) if has_modern else "o"
        maps = {"o": self._ready_map(book, "o"), "m": self._ready_map(book, "m") if has_modern else {}}
        rmap = maps[ver]
        ie = {"o": self._ie_map(book, "o"), "m": self._ie_map(book, "m") if has_modern else {}}
        v = q.get("s")
        if v and len(v) == 1 and INT_RE.fullmatch(v[0]):
            start = min(int(v[0]), 99999)
        elif spots["at"] and spots["at"][0] == n:
            start = int(self._usual_secs(bid, n, spots["at"][1], str(spots["at"][4]) if len(spots["at"]) > 4 else "o"))
            was = str(spots["at"][4])[:1] if len(spots["at"]) > 4 and str(spots["at"][4])[:1] in maps else "o"
            if was != ver:                              # the same place in the other version, roughly
                d0, d1 = (maps[was].get(str(n)) or [0])[0], (rmap.get(str(n)) or [0])[0]
                start = int(start * d1 / d0) if d0 and d1 else 0
        else:
            start = 0
        ready = {int(k): (e[0], e[1]) for k, e in rmap.items()}
        file = "p%0*d" % (w, n)
        play_href = "#"
        if not self.audio_dir:
            player = '<p class="empty">This machine makes no audio (the audiobooks are made on the server).</p>\n'
        elif n in ready and ready[n][0] > 0:
            mp3 = "/_audio/%s/%s%s.mp3?v=%s" % (bid, "m/" if rmap[str(n)][2] else "", file, ready[n][1])
            play_href = mp3                     # without JavaScript, Play opens the page's MP3
            player = ('<audio id="au" controls preload="auto" src="%s">'
                      '<a class="btn big" href="%s">Play page %d (MP3)</a></audio>\n' % (mp3, mp3, n))
        else:
            player = ('<audio id="au" controls preload="none"></audio>\n'
                      '<p class="empty" id="au-none">The audio of this page is not made yet.</p>\n')
        js = json.dumps({"b": bid, "n": n, "s": start, "pages": total, "w": w, "title": book["title"], "by": book["authors"],
                         "toc": self._contents(book), "ver": ver, "vers": has_modern,
                         "pace": any(len(e) > 3 for mp in maps.values() for e in mp.values()),
                         "ready": rmap, "ready_o": maps["o"], "ready_m": maps["m"],
                         "ie_o": ie["o"], "ie_m": ie["m"], "ie": bool(ie["o"] or ie["m"])}).replace("</", "<\\/")
        switch = ""
        if has_modern:
            nm = len(self._modern(book))
            made = sum(1 for e in maps["m"].values() if e[2] == "m")
            switch = ('<table class="nav" width="100%%" cellspacing="0" cellpadding="0"><tr>'
                      '<td width="50%%"><a class="btn" id="au-vo" href="/listen/%s?n=%d&amp;ver=o" onclick="return YL.ver(\'o\')">%sOriginal</a></td>'
                      '<td width="50%%"><a class="btn" id="au-vm" href="/listen/%s?n=%d&amp;ver=m" onclick="return YL.ver(\'m\')">%sModern English</a></td>'
                      '</tr></table>\n<div class="label">Modern English for %d of %d pages (the rest is as written); '
                      'its audio is made for %d of them so far.</div>\n'
                      % (bid, n, "&#10003; " if ver == "o" else "", bid, n, "&#10003; " if ver == "m" else "",
                         nm, total, made))
        prev_n, next_n = max(1, n - 1), min(total, n + 1)
        body = ('<h1 class="booktitle autitle">%s</h1>\n<div class="label">%s &middot; listening</div>\n%s'
                '<div class="aubox"><div class="auwhere" id="au-where">Page %d of %d</div>\n%s'
                '<div class="small" id="au-msg"></div></div>\n'
                '<table class="nav" width="100%%" cellspacing="0" cellpadding="0"><tr>'
                '<td width="33%%"><a class="btn" id="au-prev" href="/listen/%s?n=%d" onclick="return YL.go(-1)">&laquo; Page</a></td>'
                '<td width="34%%"><a class="btn" id="au-play" href="%s" onclick="return YL.toggle()">Play</a></td>'
                '<td width="33%%"><a class="btn" id="au-next" href="/listen/%s?n=%d" onclick="return YL.go(1)">Page &raquo;</a></td>'
                '</tr></table>\n'
                '<div class="jsonly"><table class="nav" width="100%%" cellspacing="0" cellpadding="0"><tr>'
                '<td width="33%%"><a class="btn" href="#" onclick="return YL.skip(-30)">&minus;30 s</a></td>'
                '<td width="34%%"><a class="btn" id="au-rate" href="#" onclick="return YL.rate()">Speed 1&times;</a></td>'
                '<td width="33%%"><a class="btn" href="#" onclick="return YL.skip(30)">+30 s</a></td>'
                '</tr></table>\n<a class="btn" id="au-sleep" href="#" onclick="return YL.sleepMenu()">&#9790; Sleep timer: off</a>'
                '<div id="au-sleepbox"></div>%s'
                '<a class="btn" id="au-fa" href="#" onclick="return YL.follow()">&#9776; Follow along</a></div>\n'
                '<table class="nav" width="100%%" cellspacing="0" cellpadding="0"><tr>'
                '<td width="33%%"><a class="btn" id="au-read" href="/%s/%s.html">Read this page</a></td>'
                '<td width="34%%"><a class="btn" href="/%s/">Contents</a></td>'
                '<td width="33%%"><a class="btn" href="/">Reading now</a></td>'
                '</tr></table>\n'
                '<div class="label" id="au-stat">%s</div>\n'
                '<div class="label">Listening moves your bookmark, so Continue picks up where the audio got to.</div>\n'
                '%s<h2>On this page</h2>\n<div id="text">%s</div>\n<br>\n%s'
                '<script type="text/javascript">window.onerror = function (m, u, l) { try { (new Image()).src = "/_diag?k=err&m=" + '
                'encodeURIComponent(String(m).substring(0, 150)) + "&l=" + l + "&u=" + encodeURIComponent(String(u).substring(String(u).length - 40)) + '
                '"&_=" + new Date().getTime(); } catch (e) {} return false; };</script>\n'
                '<script type="text/javascript">var YC_AU = %s;</script>\n'
                '<script type="text/javascript" src="/_listen.js?v=%d"></script>\n%s'
                % (esc(book["title"]), esc(book["authors"]), switch, n, total, player,
                   bid, prev_n, play_href, bid, next_n,
                   ('<a class="btn" id="au-voice" href="#" onclick="return YL.voice()">Voice: usual</a>'
                    if ie["o"] or ie["m"] else "") +
                   ('<a class="btn" id="au-pace" href="#" onclick="return YL.pace()">Pace: by bits</a>'
                    if any(len(e) > 3 for mp in maps.values() for e in mp.values()) else ""),
                   bid, file, bid,
                   esc(self._audio_line(book, ready)) if self.audio_dir else "",
                   self._goback_box(book, n, start, spots, bool(q.get("more"))) if self.audio_dir else "",
                   self._page_text(book, n, ver), self.CONTROLS, js, self._listen_js_version(),
                   self._scenes_tag(bid)))
        self._send(self._page("Listen - " + book["title"], body, state), "text/html; charset=utf-8", head)

    def _contents(self, book):
        """The book's contents for the sleep timer: [[page, depth, title (HTML), starts mid-page 0/1], ...]."""
        try:
            with open(os.path.join(self.site_dir, book["id"], "index.html"), encoding="ascii", errors="replace") as f:
                src = f.read()
        except OSError:
            return []
        out = []
        for depth, page, anchor, title in TOC_RE.findall(src):
            t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", title)).strip()
            if t and 1 <= int(page) <= book["pages"]:
                out.append([int(page), int(depth), t[:120], 1 if anchor else 0])
        return out

    def _listen_js_path(self):
        return os.path.join(self.root or "", "assets", "listen.js")

    def _listen_js_version(self):
        try:
            return int(os.path.getmtime(self._listen_js_path()))
        except OSError:
            return 0

    def _audio_status(self, head, u):
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        b = q.get("b")
        book = self._books().get(b[0]) if b and len(b) == 1 and valid_id(b[0]) else None
        if book is None:
            return self.send_error(404, "File not found")
        ver = "m" if q.get("ver") == ["m"] else "o"
        ready = self._audio_ready(book)
        # where you are now, whichever device moved it last (an open Listen tab catches up with it)
        mark = self._bookmark_n(self._view(self._books()), book["id"])
        at = self._book_spots(book["id"], book["pages"])["at"]
        spot = {"n": mark, "s": int(at[1]) if at and at[0] == mark else 0,
                "ver": str(at[4])[:1] if at and len(at) > 4 and at[0] == mark else ""}
        if spot["ver"] and not str(at[4]).endswith("e"):      # how long that page is in the voice it was heard in
            spot["d"] = self._audio_durs(book["id"], str(at[4])).get(mark, 0)
        body = json.dumps({"ready": self._ready_map(book, ver), "ie": self._ie_map(book, ver), "spot": spot,
                           "line": self._audio_line(book, ready) if self.audio_dir else ""})
        self._send(body.encode("ascii"), "application/json", head)

    _diag_count = [0]

    def _diag(self, u):
        """What a browser on the Listen page reports about itself (features, script / audio errors), into the
        log with its User-Agent: how we learn what the treadmill's own old browser can do. Capped."""
        if Handler._diag_count[0] >= 400:
            return
        Handler._diag_count[0] += 1
        try:
            q = parse_qs(u.query, max_num_fields=16)
        except ValueError:
            return
        clean = lambda v: re.sub(r"[^\x20-\x7e]", "?", v)[:200]
        bits = " ".join("%s=%s" % (clean(k), clean(v[0])) for k, v in sorted(q.items()) if k != "_" and v)
        print("DIAG %s | ua=%s" % (bits, clean(self.headers.get("User-Agent") or "")), flush=True)

    def _words_json(self, head, u):
        """The word timings of page n in the version that plays (404 when there are none that fit)."""
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        b, n = q.get("b"), q.get("n")
        book = self._books().get(b[0]) if b and len(b) == 1 and valid_id(b[0]) else None
        if (book is None or self.words is None or not self.audio_dir
                or not (n and len(n) == 1 and INT_RE.fullmatch(n[0]) and 1 <= int(n[0]) <= book["pages"])):
            return self.send_error(404, "File not found")
        n = int(n[0])
        ver = "m" if q.get("ver") == ["m"] else "o"
        e = self._ready_map(book, ver).get(str(n))
        if not e or not e[0]:
            return self.send_error(404, "File not found")
        folder = e[2]
        if q.get("voice") == ["ie"]:
            e, folder = self._ie_map(book, ver).get(str(n)), os.path.join(folder, "ie")
            if not e or not e[0]:
                return self.send_error(404, "File not found")
        path = os.path.join(self.audio_dir, book["id"], folder, "p%0*d.words.json" % (self._width(book), n))
        try:
            with open(path, encoding="utf-8") as f:
                w = json.load(f)
        except (OSError, ValueError):
            return self.send_error(404, "File not found")
        toks = self.words.tokens(self._page_text(book, n, ver, raw=True))
        t = w.get("t") if isinstance(w, dict) else None
        if not (isinstance(t, list) and w.get("h") == e[1] and w.get("n") == len(toks) == len(t)
                and all(isinstance(x, int) for x in t)):
            return self.send_error(404, "File not found")
        self._send(json.dumps({"t": t}, separators=(",", ":")).encode("ascii"), "application/json", head)

    def _ptext(self, head, u):
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        b, n = q.get("b"), q.get("n")
        book = self._books().get(b[0]) if b and len(b) == 1 and valid_id(b[0]) else None
        if book is None or not (n and len(n) == 1 and INT_RE.fullmatch(n[0]) and 1 <= int(n[0]) <= book["pages"]):
            return self.send_error(404, "File not found")
        ver = "m" if q.get("ver") == ["m"] else "o"
        self._send(self._page_text(book, int(n[0]), ver).encode("ascii", "replace"), "text/html; charset=utf-8", head)

    def _static_file(self, path, ctype, head, cache, extra=()):
        """A file sent as it is, with byte ranges (Safari will not play audio without them)."""
        try:
            f = open(path, "rb")
        except OSError:
            return self.send_error(404, "File not found")
        with f:
            size = os.fstat(f.fileno()).st_size
            start, end, status = 0, size - 1, 200
            m = RANGE_RE.fullmatch((self.headers.get("Range") or "").strip())
            if_range = self.headers.get("If-Range")
            if m and if_range and if_range != self.date_time_string(int(os.fstat(f.fileno()).st_mtime)):
                m = None                                    # the file changed since the first part: send it whole
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:                                       # "bytes=-500": the last 500 bytes
                    start, end = max(0, size - int(m.group(2))), size - 1
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self._dynamic = True
                    self.end_headers()
                    return
                status = 206
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if status == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.send_header("Cache-Control", cache)
            self.send_header("Last-Modified", self.date_time_string(int(os.fstat(f.fileno()).st_mtime)))
            for k, v in extra:
                self.send_header(k, v)
            self._dynamic = True
            self.end_headers()
            if head:
                return
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(65536, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass

    def _audio_file(self, head, u):
        m = AUDIO_RE.fullmatch(u.path)
        if not self.audio_dir or not m or m.group(1) in RESERVED:
            return self.send_error(404, "File not found")
        versioned = bool(re.fullmatch(r"v=[0-9a-f]{8,40}", u.query or ""))
        folder = os.path.join(self.audio_dir, m.group(1), "m" if m.group(2) else "", "ie" if m.group(3) else "")
        path = os.path.join(folder, m.group(4) + ".mp3")
        if versioned:                     # an older reading of the page (tts.py keeps it when it re-reads one):
            older = os.path.join(folder, "%s.%s.mp3" % (m.group(4), u.query[2:]))    # the one this page asked for
            if os.path.isfile(older):
                path = older
        self._static_file(path, "audio/mpeg", head,
                          "public, max-age=604800" if versioned else "no-cache")

    def _home(self, head, quote=False):
        books = self._books()
        state = self._view(books)
        ids = self._reading_ids(state, books)
        rows = [self._book_row(books[i], state["p"].get(i)) for i in ids]
        if not rows:
            rows.append('<p class="empty">Nothing on the reading list yet. '
                        'Pick a book from the bookshelf.</p>\n')
        warm = ""
        if ids:
            link, _ = self._progress(books[ids[0]], state["p"].get(ids[0]))
            warm = '<script type="text/javascript">YC.warm("/%s/%s");</script>\n' % (ids[0], link)
        rt = self._routines()
        above, below = rt.header() if rt else ("", "")
        body = ('%s<h1 class="booktitle">Reading now</h1>\n<div class="label">%d on the reading list</div>\n%s'
                '%s%s%s<a class="btn big" href="/shelf">Bookshelf (%d books) &raquo;</a>\n'
                '<a class="btn big" href="/stats">Reading stats &raquo;</a>\n%s%s<br>\n%s%s'
                % (above, len(ids), below, self._quote(quote), "".join(rows), self._claude_button(),
                   len(books) - len([b for b in state.get("archive", []) if b in books]),
                   self._admin_button(), self._keep_copy(ids), self.CONTROLS, warm))
        self._send(self._page("Reading now", body, state), "text/html; charset=utf-8", head)

    # the quotes shared by Ady's apps: quotes.py there, the text itself in ~/data/quotes (not in any repo)
    QUOTES = os.environ.get("TREADMILL_QUOTES") or os.path.expanduser("~/projects/quotes")

    def _quote(self, always=False):
        """Now and then, a note of Ady's to themself above the books. It is personal: only on Ady's own
        devices, never on a guest copy (a friend's reader) and never through the public tunnel."""
        if self.guests or not self._is_local():
            return ""
        try:
            text = load_module(self.QUOTES, "quotes").pick("treadmill", force=always)
        except Exception:                # a nicety: whatever is wrong with it, the page still opens
            return ""
        return '<div class="quote">%s</div>\n' % esc(text) if text else ""

    # bedtime, morning, packing (~/projects/routines): the header that can take the landing page's title
    ROUTINES = os.environ.get("TREADMILL_ROUTINES") or os.path.expanduser("~/projects/routines")
    ROUTINES_TEST = os.environ.get("TREADMILL_ROUTINES_TEST") == "1"      # a scratch copy may use it from 127.0.0.1
    _routines_mod = []

    def _routines(self):
        """The routines module when this request is Ady themself: one of their own devices over the tailnet. Never a guest
        copy or the public tunnel, and never a program on this machine (a test must not look like Ady waking up)."""
        peer = self.client_address[0]
        if self.guests or not self._is_local() or (
                not self.ROUTINES_TEST and (not in_tailnet(peer) or peer == self.server.server_address[0])):
            return None
        if not self._routines_mod:
            try:
                self._routines_mod.append(load_module(self.ROUTINES, "reader"))
            except Exception:            # a nicety, like the quote: the page opens without it
                return None
        return self._routines_mod[0]

    def _routine_seen(self):
        """Ady did something here (opened or turned a page, tapped the audio): routines goes by that, not by timers."""
        rt = self._routines()
        if rt:
            rt.seen()

    def _post_routine(self):
        """The header's buttons, passed on to the routines service."""
        rt = self._routines()
        if not rt or self.headers.get("Origin") != "http://" + self.headers.get("Host", "") or \
                not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.send_error(403, "Forbidden")
        body = self._body(4096)
        if body is None:
            return
        status, reply = rt.call(body)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.send_header("Cache-Control", "no-store")
        self._dynamic = True
        self.end_headers()
        self.wfile.write(reply)

    def _admin_button(self):
        """A way to the control panel from the main screen, shown only where /admin would answer (this machine,
        or your own Tailscale devices with --admin-tailnet) and never on a guest copy."""
        if self.guests or not self._is_local():
            return ""
        return '<a class="btn big" href="/admin">Admin &raquo;</a>\n'

    # Claude on the mill (~/projects/mill-claude) writes the state of its treadmill link here
    CLAUDE_LINK = os.environ.get("TREADMILL_CLAUDE_LINK") or os.path.expanduser("~/data/mill-claude/treadmill.json")

    def _claude_button(self):
        """A button to Claude on the mill's treadmill link: only while that link is open, and never on a
        guest copy (a friend's reader). The link itself still needs Ady's phone to Allow each screen."""
        if self.guests:
            return ""
        try:
            with open(self.CLAUDE_LINK, encoding="utf-8") as f:
                s = json.load(f)
            url, until = s.get("url"), float(s.get("until") or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            return ""
        if s.get("status") != "open" or until < time.time() or not isinstance(url, str) or \
                not re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com", url):
            return ""
        return '<a class="btn big" href="%s/">%s &raquo;</a>\n' % (
            url, "Claude (shell)" if s.get("mode") == "control" else "Claude")

    def _keep_copy(self, ids):
        """Download buttons for a copy of the books on the reading list (text, or text and audio)."""
        if not ids or self.offline is None or not self._is_local():   # your own devices only, never the tunnel
            return ""
        text, audio = self.offline.estimate(self.root, self.site_dir, self.audio_dir, ids)

        def mb(n):
            return "%d MB" % max(1, round(n / 1e6)) if n < 1e9 else "%.1f GB" % (n / 1e9)
        cells = [("Text only (%s)" % mb(text), "/_download/reading-now.zip")]
        if self.audio_dir:
            cells.append(("Text + audio (%s)" % mb(text + audio), "/_download/reading-now-audio.zip"))
        return ('<h2>Keep a copy</h2>\n<div class="label">The books on this list as one zip, for your phone or laptop '
                '(readable with no internet): each book as an EPUB and as one web page%s.</div>\n%s'
                % (", and with audio, an MP3 per chapter of what is made so far" if self.audio_dir else "",
                   self._navrow(cells)))

    def _download(self, head, u):
        name = u.path[len("/_download/"):]
        # the original EPUBs and the audio: for your own devices (this machine, your tailnet), not the tunnel
        if not self._is_local() or self.offline is None or name not in ("reading-now.zip", "reading-now-audio.zip") or (
                name == "reading-now-audio.zip" and not self.audio_dir):
            return self.send_error(404, "File not found")
        books = self._books()
        state = self._view(books)
        ids = self._reading_ids(state, books)
        if not ids:
            return self.send_error(404, "File not found")
        try:
            path = self.offline.build(self.root, self.site_dir, self.audio_dir, os.path.dirname(self.state_file),
                                      books, ids, state["p"], name == "reading-now-audio.zip")
        except OSError as e:
            return self.send_error(500, "Could not make the zip: %s" % e.strerror)
        fname = "%s-%s" % (name[:-4], time.strftime("%Y-%m-%d"))
        self._static_file(path, "application/zip", head, "no-store",
                          [("Content-Disposition", 'attachment; filename="%s.zip"' % fname)])

    @staticmethod
    def _move_form(bid, to, label, back=""):
        return ('<form method="post" action="/_shelf"><input type="hidden" name="b" value="%s">'
                '<input type="hidden" name="to" value="%s"><input type="hidden" name="back" value="%s">'
                '<input class="btn" type="submit" value="%s"></form>' % (bid, to, back, label))

    def _shelf(self, head):
        books = self._books()
        state = self._view(books)
        archived = [b for b in state.get("archive", []) if b in books]
        reading = self._reading_ids(state, books)
        shelved = sorted((i for i in books if i not in reading and i not in archived),
                         key=lambda i: (books[i]["title"].lower(), i))

        def row(i, *moves):
            return self._book_row(books[i], state["p"].get(i), "".join(self._move_form(i, to, label) for to, label in moves))

        none = '<p class="empty">Nothing here.</p>\n'
        body = ('<h1 class="booktitle">Bookshelf</h1>\n<div class="label">%d books</div>\n'
                '<a class="btn big" href="/">&laquo; Reading now</a>\n'
                '<a class="btn big" href="/stats">Reading stats &raquo;</a>\n'
                '<a class="btn big" href="/archive">Archive (%d book%s) &raquo;</a>\n'
                '<h2>Reading now</h2>\n%s<h2>On the shelf</h2>\n%s<br>\n%s'
                % (len(books) - len(archived), len(archived), "" if len(archived) == 1 else "s",
                   "".join(row(i, ("shelf", "Move to the shelf")) for i in reading) or none,
                   "".join(row(i, ("reading", "Add to reading list"), ("archive", "Move to the archive")) for i in shelved) or none,
                   self.CONTROLS))
        self._send(self._page("Bookshelf", body, state), "text/html; charset=utf-8", head)

    # -------------------------------------------------------------- the archive
    ARCHIVE_VIEWS = {"/archive": ("raw", "Raw list"), "/archive/recent": ("recent", "Recently read"),
                     "/archive/sorted": ("sorted", "Sorted by Claude")}

    def _archive(self, head, u):
        view, title = self.ARCHIVE_VIEWS[u.path]
        books = self._books()
        state = self._view(books)
        ids = [b for b in state.get("archive", []) if b in books]
        arc = self.archive
        state_dir = os.path.dirname(self.state_file)

        def row(i, extra=""):
            return self._book_row(books[i], state["p"].get(i), extra
                                  + self._move_form(i, "shelf", "Move to the shelf", view)
                                  + self._move_form(i, "reading", "Add to reading list", view))

        by_title = sorted(ids, key=lambda i: (books[i]["title"].lower(), i))
        none = '<p class="empty">Nothing in the archive yet. Use "Move to the archive" on the Bookshelf page.</p>\n'
        refresh, content = "", ""
        if view == "raw":
            content = "".join(row(i) for i in by_title) or none
        elif view == "recent":
            seen = {i: arc.last_read(self.books_dir, i) for i in ids}
            read = sorted((i for i in ids if seen[i]), key=lambda i: -seen[i])
            unread = [i for i in by_title if not seen[i]]
            content = "".join(row(i, '<div class="small">Last read %s</div>' % esc(arc.when_words(seen[i]))) for i in read)
            if unread:
                content += "<h2>Not read yet</h2>\n" + "".join(row(i) for i in unread)
            content = content or none
        else:
            content, refresh = self._archive_sorted(u, ids, books, row, by_title, state_dir)
        tabs = [(label, path) for path, (v, label) in sorted(self.ARCHIVE_VIEWS.items()) if v != view]
        body = ('<h1 class="booktitle">Archive</h1>\n<div class="label">%d book%s in the archive</div>\n%s'
                '<a class="btn big" href="/shelf">&laquo; Bookshelf</a>\n<h2>%s</h2>\n%s<br>\n%s'
                % (len(ids), "" if len(ids) == 1 else "s", self._navrow(tabs), esc(title), content, self.CONTROLS))
        page = self._page("Archive - " + title, body, state)
        if refresh:
            page = page.replace(b"<title>", ('<meta http-equiv="refresh" content="%s">\n<title>' % refresh).encode("ascii"), 1)
        self._send(page, "text/html; charset=utf-8", head)

    def _archive_sorted(self, u, ids, books, row, by_title, state_dir):
        """(html, refresh seconds or "") for the Sorted-by-Claude view: the categories, what is not sorted yet, and
        (only for the machine's own viewers) the Sort button or the progress of a sort that is running."""
        arc = self.archive
        can_sort = self._is_local()
        out = ""
        try:
            q = parse_qs(u.query, max_num_fields=3)
        except ValueError:
            q = {}
        jid = (q.get("job") or [""])[0]
        info = self.admin.job_info(jid) if can_sort and re.fullmatch(r"[0-9a-f]{12}", jid) else None
        refresh = ""
        if info:
            if not info["done"]:
                refresh = "3"
                out += '<p class="small">Claude is sorting the archive ... this page refreshes by itself.</p>\n'
            else:
                out += ('<p class="small">%s</p>\n<pre>%s</pre>\n'
                        % ("Finished." if info["code"] == 0 else "The sort did not work:", esc(info["log"][-1500:])))
        elif can_sort and ids:
            out += ('<form method="post" action="/_archive_sort"><input class="btn" type="submit" value="%s"></form>\n'
                    % ("Sort the archive again with Claude" if arc.load_sorted(state_dir) else "Sort the archive with Claude"))
        data = arc.load_sorted(state_dir)
        idset = set(ids)
        placed = set()
        if data:
            out += '<div class="small">Sorted by Claude %s.</div>\n' % (
                esc(arc.when_words(data["sorted_at"])) if data["sorted_at"] else "at some point")
            for cat in data["categories"]:
                mine = [b for b in cat["books"] if b in idset and b not in placed]
                if not mine:
                    continue
                placed.update(mine)
                out += "<h2>%s</h2>\n%s" % (esc(cat["name"]), ('<div class="small">%s</div>\n' % esc(cat["description"])
                                                              if cat["description"] else ""))
                out += "".join(row(b) for b in mine)
        rest = [i for i in by_title if i not in placed]
        if rest:
            out += "<h2>%s</h2>\n%s" % ("Not sorted yet" if data else "All of the archive",
                                         "".join(row(i) for i in rest))
        if not data and not ids:
            out = '<p class="empty">Nothing in the archive yet.</p>\n' + out
        if not data:
            out += ('<p class="small">Claude has not sorted the archive yet. %s</p>\n'
                    % ("Press the button above." if can_sort and ids else
                       "To sort it: open the control panel on the machine the reader runs on (or run ./treadmill archive sort)."))
        return out, refresh

    # ------------------------------------------------ tracker, stats, notes pages
    @staticmethod
    def _navrow(items):
        w = 100 // len(items)
        return ('<table class="nav" width="100%%" cellspacing="0" cellpadding="0"><tr>%s</tr></table>\n'
                % "".join('<td width="%d%%"><a class="btn" href="%s">%s</a></td>' % (w, href, label)
                          for label, href in items))

    def _book_from_path(self, u, depth):
        """The book named by a /<thing>/<id>[/<n>] path, or None (a 404 has been sent)."""
        parts = u.path.split("/")
        if len(parts) not in (depth, depth + 1) or not valid_id(parts[2]):
            self.send_error(404, "File not found")
            return None
        book = self._books().get(parts[2])
        if book is None:
            self.send_error(404, "File not found")
        return book

    def _bookmark_n(self, state, bid):
        mark = state["p"].get(bid)
        return int(mark.partition("|")[2]) if mark else 0

    @staticmethod
    def _legend(mode):
        if mode == "time":
            cells = "".join('<td class="hm h%d">&nbsp;</td>' % i for i in range(6)) + \
                    '<td class="lg">none &rarr; most time spent on a page</td>'
        else:
            cells = "".join('<td class="hm h%d">&nbsp;</td><td class="lg">%s</td>' % (i, n) for i, n in
                            enumerate(["not read", "once", "twice", "3 times", "4+ times"]))
        return '<table class="legend" cellspacing="2" cellpadding="0"><tr>%s</tr></table>\n' % cells

    def _read_to(self, cells):
        n = 0
        while n < len(cells) and cells[n]["reads"] > 0:
            n += 1
        return n

    def _stats_book(self, head, u):
        book = self._book_from_path(u, 3)
        if book is None:
            return
        bid, comp = book["id"], self.companion
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        mode = "time" if q.get("m") == ["time"] else "reads"
        state = self._view(self._books())
        cur = self._bookmark_n(state, bid)
        st = comp.stats(self.books_dir, bid, book["pages"])
        notes = comp.load_notes(self.books_dir, bid)
        marks = {m["n"] for m in notes["marks"]}
        cells = st["cells"]
        read_to = self._read_to(cells)
        seen = sum(1 for c in cells if c["reads"])
        tracked = sum(c["tracked"] for c in cells)
        timed = sum(c["secs"] for c in cells if c["tracked"])
        rows = [("Time spent", comp.fmt_time(st["secs"])),
                ("Sessions counted", "%d (%d ignored: fewer than %d pages read)" % (st["counted"], st["ignored"], comp.MIN_PAGES)),
                ("Pages read at least once", "%d of %d" % (seen, book["pages"])),
                ("Read without a gap up to", "page %d" % read_to if read_to else "-"),
                ("Pages read since tracking began", str(tracked))]
        if tracked >= 5 and read_to < book["pages"]:
            rows.append(("Time left at your pace", "about " + comp.fmt_time(timed / float(tracked) * (book["pages"] - read_to))))
        totals = "".join("<tr><td>%s</td><td><b>%s</b></td></tr>" % (esc(a), esc(b)) for a, b in rows)
        sec_rows = ""
        for sec in comp.sections(self.site_dir, bid, cells):
            if sec["secs"] or sec["reads"]:
                sec_rows += ('<tr><td><a href="/%s/p%0*d.html">%s</a></td><td>%s</td><td>%s</td></tr>' % (
                    bid, comp.page_width(book["pages"]), sec["first"], esc(sec["label"] or "(untitled)"),
                    comp.fmt_time(sec["secs"]) if sec["secs"] else "-", "%d read" % sec["reads"] if sec["reads"] else "-"))
        sec_html = ('<table class="kv" width="100%%" cellspacing="0" cellpadding="4">%s</table>' % sec_rows
                    if sec_rows else '<p class="empty">Nothing yet.</p>')
        sess = ""
        for s in reversed(st["sessions"][-12:]):
            when = time.strftime("%b %-d, %H:%M", time.localtime(s["start"]))
            what = ("pages " + comp._ranges(s["read"])) if s["counted"] else \
                   "ignored - %d page%s read" % (len(s["read"]), "" if len(s["read"]) == 1 else "s")
            sess += "<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (esc(when), comp.fmt_time(s["secs"]), esc(what))
        sess_html = ('<table class="kv" width="100%%" cellspacing="0" cellpadding="4">%s</table>' % sess
                     if sess else '<p class="empty">No reading recorded yet.</p>')
        switch = ('<div class="label">%s &middot; %s</div>' % (
            "<b>Times read</b>" if mode == "reads" else '<a href="/stats/%s">Times read</a>' % bid,
            "<b>Time spent</b>" if mode == "time" else '<a href="/stats/%s?m=time">Time spent</a>' % bid))
        link, _ = self._progress(book, state["p"].get(bid))
        body = ('<h1 class="booktitle">%s</h1>\n<div class="label">%s &middot; reading stats</div>\n%s%s'
                '<div id="claudebox"></div>\n<h2>Heat map</h2>\n%s%s%s'
                '<h2>Totals</h2>\n<table class="kv" width="100%%" cellspacing="0" cellpadding="4">%s</table>\n'
                '<h2>Where the time went</h2>\n%s\n<h2>Recent sessions</h2>\n%s\n'
                '<h2>Read before the tracker</h2>\n'
                '<p class="small">%s Change it:</p>\n'
                '<form method="post" action="/_base"><input type="hidden" name="b" value="%s">'
                '<input class="num" type="text" name="n" value="%d" size="5"> '
                '<input class="btn small" type="submit" value="Pages 1 to this number were read once"></form>\n'
                '<p class="small">A page counts as read after %d seconds on it. A session (page views less than %d '
                'minutes apart) counts only when it read at least %d different pages. One visit counts at most %s. '
                'Time with the page hidden is not counted.</p>\n%s<script type="text/javascript">'
                'if (window.YC && YC.claudeBox) { YC.claudeBox("%s"); }</script>\n'
                % (esc(book["title"]), esc(book["authors"]),
                   self._navrow([("Contents", "/%s/" % bid), ("Notes", "/notes/%s" % bid),
                                 ("Continue" if cur else "Start", "/%s/%s" % (bid, link))]),
                   self._stale_banner(book), switch, comp.heatmap_html(bid, cells, mode, marks, cur), self._legend(mode),
                   totals, sec_html, sess_html,
                   ("Pages 1&ndash;%d count as read once (they have no timing)." % st["base"]) if st["base"] else
                   "No pages are counted as read from before the tracker.", bid, st["base"], comp.READ_SECS,
                   comp.SESSION_GAP // 60, comp.MIN_PAGES, comp.fmt_time(comp.MAX_DWELL), self.CONTROLS, bid))
        self._send(self._page("Reading stats - " + book["title"], body, state), "text/html; charset=utf-8", head)

    def _stats_all(self, head):
        books = self._books()
        state = self._view(books)
        comp = self.companion
        rows, grand = [], 0
        for i in sorted(books, key=lambda i: (books[i]["title"].lower(), i)):
            b = books[i]
            st = comp.stats(self.books_dir, i, b["pages"])
            seen = sum(1 for c in st["cells"] if c["reads"])
            grand += st["secs"]
            rows.append('<div class="shelfitem"><a class="bk" href="/stats/%s"><span class="t">%s</span>'
                        '<span class="by">%s</span>%s<span class="prog">%d of %d pages read &middot; %s &middot; '
                        '%d session%s</span></a></div>\n' % (
                            i, esc(b["title"]), esc(b["authors"]), comp.strip_html(st["cells"], "reads"), seen, b["pages"],
                            comp.fmt_time(st["secs"]), st["counted"], "" if st["counted"] == 1 else "s"))
        body = ('<h1 class="booktitle">Reading stats</h1>\n<div class="label">%s in counted sessions, all books</div>\n'
                '%s%s%s' % (comp.fmt_time(grand), self._navrow([("&laquo; Reading now", "/"), ("Bookshelf", "/shelf")]),
                            "".join(rows), self.CONTROLS))
        self._send(self._page("Reading stats", body, state), "text/html; charset=utf-8", head)

    def _stale_banner(self, book):
        """Page numbers are what bookmarks, notes and the heat map hang on: say so when the book changed."""
        was = self.companion.recorded_pages(self.books_dir, book["id"])
        if not was or was == book["pages"]:
            return ""
        return ('<p class="warn">This book now has %d pages; it had %d when the reading record was last set. '
                'If the text changed, bookmarks, notes and the heat map may point a little off.</p>\n'
                '<form method="post" action="/_base"><input type="hidden" name="b" value="%s">'
                '<input type="hidden" name="n" value="%d"><input class="btn small" type="submit" '
                'value="Keep my page numbers as they are"></form>\n' % (
                    book["pages"], was, book["id"], self.companion.get_base(self.books_dir, book["id"])))

    def _notes_banner(self, bid):
        try:
            self.companion.load_notes_for_write(self.books_dir, bid)
        except self.companion.NotesUnreadable:
            return ('<p class="warn">books/%s/notes.json cannot be read (it is not valid JSON), so no notes are '
                    'shown and none can be saved. Fix the file or delete it.</p>\n' % bid)
        return ""

    def _note_form(self, bid, action, fields, label, cls="btn small"):
        hidden = "".join('<input type="hidden" name="%s" value="%s">' % (k, esc(v)) for k, v in fields.items())
        return ('<form class="inl" method="post" action="/_note"><input type="hidden" name="b" value="%s">'
                '<input type="hidden" name="a" value="%s">%s<input class="%s" type="submit" value="%s"></form>'
                % (bid, action, hidden, cls, esc(label)))

    @staticmethod
    def _note_html(x):
        """A saved note's passage and text; a passage with no text is a highlight."""
        quote = "<blockquote>%s</blockquote>" % esc(x["quote"]) if x["quote"] else ""
        if not x["text"]:
            return quote + '<p class="small">Highlight</p>'
        return quote + "<p>%s</p>" % esc(x["text"]).replace("\n", "<br>\n")

    def _notes_book(self, head, u):
        book = self._book_from_path(u, 3)
        if book is None:
            return
        bid, comp = book["id"], self.companion
        state = self._view(self._books())
        notes = comp.load_notes(self.books_dir, bid)
        w = comp.page_width(book["pages"])
        marks = ""
        for m in notes["marks"]:
            marks += ('<div class="note"><a href="/%s/p%0*d.html">Page %d</a> <span class="by">%s</span> &middot; '
                      '<a href="/notes/%s/%d">notes</a> %s</div>\n' % (
                          bid, w, m["n"], m["n"], esc(comp.page_label(self.site_dir, bid, m["n"], w)), bid, m["n"],
                          self._note_form(bid, "unmark", {"n": m["n"], "back": "book"}, "Remove")))
        items = ""
        for x in notes["notes"]:
            when = time.strftime("%b %-d, %Y", time.localtime(x["t"])) if x["t"] else ""
            items += ('<div class="note"><div class="by"><a href="/notes/%s/%d">Page %d</a> &middot; %s &middot; '
                      '<a href="/%s/p%0*d.html">open the page</a></div>%s%s</div>\n' % (
                          bid, x["n"], x["n"], esc(when), bid, w, x["n"], self._note_html(x),
                          self._note_form(bid, "del", {"id": x["id"], "n": x["n"], "back": "book"}, "Delete")))
        cur = self._bookmark_n(state, bid)
        body = ('<h1 class="booktitle">%s</h1>\n<div class="label">bookmarks and notes</div>\n%s%s'
                '<h2>Bookmarks (%d)</h2>\n%s<h2>Notes (%d)</h2>\n%s'
                '<p class="small">To highlight a passage or write a note, select text on a page of the book. '
                'The buttons under a page add a bookmark or a note on the whole page.</p>\n%s'
                % (esc(book["title"]), self._navrow([("Contents", "/%s/" % bid), ("Stats", "/stats/%s" % bid),
                                                     ("Continue" if cur else "Start", "/%s/%s" % (bid, self._progress(book, state["p"].get(bid))[0]))]),
                   self._stale_banner(book) + self._notes_banner(bid), len(notes["marks"]), marks or '<p class="empty">None yet.</p>\n',
                   len(notes["notes"]), items or '<p class="empty">None yet.</p>\n', self.CONTROLS))
        self._send(self._page("Notes - " + book["title"], body, state), "text/html; charset=utf-8", head)

    def _notes_page(self, head, u):
        parts = u.path.split("/")
        if len(parts) != 4 or not valid_id(parts[2]) or not INT_RE.fullmatch(parts[3]):
            return self.send_error(404, "File not found")
        book = self._books().get(parts[2])
        n = int(parts[3])
        if book is None or not 1 <= n <= book["pages"]:
            return self.send_error(404, "File not found")
        bid, comp = book["id"], self.companion
        state = self._view(self._books())
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        quote = " ".join((q.get("q") or [""])[0].split())[:comp.QUOTE_MAX]
        notes = comp.load_notes(self.books_dir, bid)
        w = comp.page_width(book["pages"])
        marked = any(m["n"] == n for m in notes["marks"])
        here = ""
        for x in notes["notes"]:
            if x["n"] != n:
                continue
            when = time.strftime("%b %-d, %Y", time.localtime(x["t"])) if x["t"] else ""
            here += ('<div class="note"><div class="by">%s</div>%s%s</div>\n' % (
                esc(when), self._note_html(x), self._note_form(bid, "del", {"id": x["id"], "n": n}, "Delete")))
        label = comp.page_label(self.site_dir, bid, n, w)
        err = {"1": '<p class="warn">Nothing was saved: write a note, or put a passage from the page in the first '
                    'box (a passage on its own is kept as a highlight).</p>\n',
               "2": '<p class="warn">Nothing was saved: this book already has %d notes, the most it can keep. '
                    'Delete some first.</p>\n' % comp.MAX_NOTES}.get((q.get("e") or [""])[0], "")
        body = ('<h1 class="booktitle">%s</h1>\n<div class="label">page %d of %d%s</div>\n%s%s'
                '<h2>Add a note</h2>\n<form method="post" action="/_note"><input type="hidden" name="b" value="%s">'
                '<input type="hidden" name="a" value="add"><input type="hidden" name="n" value="%d">'
                '<div class="small">A passage from the page (optional):</div>'
                '<textarea name="quote" rows="3" cols="40">%s</textarea>'
                '<div class="small">Your note (leave it empty to just highlight the passage):</div>'
                '<textarea name="text" rows="6" cols="40"></textarea><br>'
                '<input class="btn" type="submit" value="Save"></form>\n'
                '<h2>Bookmark</h2>\n%s\n<h2>Notes on this page (%d)</h2>\n%s%s'
                % (esc(book["title"]), n, book["pages"], " &middot; " + esc(label) if label else "",
                   self._navrow([("&laquo; Back to the page", "/%s/p%0*d.html" % (bid, w, n)),
                                 ("All notes", "/notes/%s" % bid)]),
                   self._notes_banner(bid) + err, bid, n, esc(quote),
                   self._note_form(bid, "unmark" if marked else "mark", {"n": n},
                                   "Remove the bookmark on this page" if marked else "Bookmark this page", "btn"),
                   sum(1 for x in notes["notes"] if x["n"] == n), here or '<p class="empty">None yet.</p>\n',
                   self.CONTROLS))
        self._send(self._page("Note - %s, page %d" % (book["title"], n), body, state), "text/html; charset=utf-8", head)

    def _marks_js(self, head, u):
        try:
            q = parse_qs(u.query, max_num_fields=4)
        except ValueError:
            return self.send_error(400, "Bad request")
        bid = (q.get("b") or [""])[0]
        n = (q.get("n") or [""])[0]
        n = int(n) if INT_RE.fullmatch(n) else 0
        book = self._books().get(bid) if valid_id(bid) else None
        data = {"marks": [], "notes": {}, "hl": []}
        # A script tag on another website could load this file too; browsers say so (Sec-Fetch-Site:
        # cross-site) and cannot be made to hide it, so such a request gets no note text. Old browsers send
        # no such header and get the highlights as before.
        own = self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")
        if book:
            notes = self.companion.load_notes(self.books_dir, bid)
            data["marks"] = [m["n"] for m in notes["marks"]]
            for x in notes["notes"]:
                data["notes"][str(x["n"])] = data["notes"].get(str(x["n"]), 0) + 1
                if own and x["n"] == n and x["quote"]:  # the highlights of the page asking (painted by reader.js)
                    data["hl"].append({"id": x["id"], "q": x["quote"], "t": x["text"], "at": x.get("at", -1)})
        self._send(("var YC_MARKS = %s;\n" % json.dumps(data)).encode("ascii"), "application/javascript", head)

    def _track(self, q):
        """A reading heartbeat from a page (GET image beacon or POST sendBeacon)."""
        def one(k):
            v = q.get(k)
            return v[0] if v and len(v) == 1 else None
        b, n, v, s = one("b"), one("n"), one("v"), one("s")
        book = self._books().get(b) if valid_id(b) else None
        if book and n and s and INT_RE.fullmatch(n) and INT_RE.fullmatch(s) and 1 <= int(n) <= book["pages"]:
            self.companion.log_view(self.books_dir, b, v, int(n), int(s))
            if int(s) == 0:                        # a page just turned to (it may have been fetched ahead); later
                self._routine_seen()               # heartbeats only say that it is still open

    def _mark(self, q):
        def one(k):
            v = q.get(k)
            return v[0] if v and len(v) == 1 else None
        b, n, on = one("b"), one("n"), one("on")
        book = self._books().get(b) if valid_id(b) else None
        if book and n and INT_RE.fullmatch(n) and on in ("0", "1"):
            try:
                self.companion.set_mark(self.books_dir, b, int(n), on == "1", book["pages"])
            except self.companion.NotesUnreadable:
                pass

    # ----------------------------------------------------- the control panel
    def _is_local(self):
        """True only for a request from the machine the reader runs on: a loopback connection, a
        127.0.0.1 / localhost Host header (a tunneled request carries the tunnel's name; this also
        stops DNS-rebinding pages) and none of the headers a proxy adds.
        With --admin-tailnet a request from one of your own Tailscale devices counts too (your account's, not a
        device someone shared in - checked with tailscale status): it arrived
        on the reader's Tailscale address, from a Tailscale address, with this machine's own address
        or tailnet name as Host (so a page on another site cannot reach it either)."""
        if any(self.headers.get(h) is not None for h in PROXY_HEADERS):
            return False
        peer, mine = self.client_address[0], self.server.server_address[0]
        if peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            m = HOST_RE.fullmatch(self.headers.get("Host", ""))
            return bool(m) and not (m.group(2) and int(m.group(2)[1:]) != self.server.server_address[1])
        if self.admin_tailnet and in_tailnet(peer) and in_tailnet(mine) and (tailnet_info() and peer in _tailnet_owner):
            m = HOSTNAME_RE.fullmatch(self.headers.get("Host", ""))
            if not m or (m.group(2) and int(m.group(2)[1:]) != self.server.server_address[1]):
                return False
            return m.group(1).lower() == mine or m.group(1).lower() in tailnet_info()[1]
        return False

    def _admin_gate(self, post=False, api=False):
        """True when the control panel may answer this request; otherwise a plain 404 has been sent."""
        ok = self._is_local()
        if ok and (post or api):
            host = self.headers.get("Host", "")
            ok = self.headers.get("X-Treadmill-Admin") == "1" and (
                not post or self.headers.get("Origin") == "http://" + host)
        if not ok:
            self.send_error(404, "File not found")
        return ok

    def _json(self, obj, status=200, head=False):
        body = json.dumps(obj).encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._dynamic = True
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def _cli_status(self):
        try:
            r = subprocess.run([sys.executable, "-I", os.path.join(self.root, "treadmill"), "status", "--json"],
                               capture_output=True, text=True, timeout=20)
            return json.loads(r.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return {}

    def _admin_get(self, u, head):
        if u.path == "/admin":
            if not self._admin_gate():
                return
            return self._send(self.admin.PAGE.encode("utf-8"), "text/html; charset=utf-8", head)
        if not self._admin_gate(api=True):
            return
        if u.path == "/admin/api/status":
            books = self._books()
            state = self._view(books)
            ids = self._reading_ids(state, books)
            archived = set(state.get("archive", ()))
            sorted_info = self.archive.load_sorted(os.path.dirname(self.state_file))
            out = []
            for i in sorted(books, key=lambda i: (books[i]["title"].lower(), i)):
                st = self.companion.stats(self.books_dir, i, books[i]["pages"])
                out.append({"id": i, "title": books[i]["title"], "authors": books[i]["authors"],
                            "pages": books[i]["pages"], "reading": i in ids, "archived": i in archived,
                            "read": sum(1 for c in st["cells"] if c["reads"]),
                            "time": self.companion.fmt_time(st["secs"]) if st["secs"] else "-"})
            return self._json({"cli": self._cli_status(), "books": out,
                               "archive": {"count": len(archived & set(books)),
                                           "sorted_at": sorted_info["sorted_at"] if sorted_info else None}}, head=head)
        if u.path == "/admin/api/job":
            try:
                jid = (parse_qs(u.query, max_num_fields=3).get("id") or [""])[0]
            except ValueError:
                jid = ""
            info = self.admin.job_info(jid) if re.fullmatch(r"[0-9a-f]{12}", jid) else None
            return self._json(info or {"error": "unknown job"}, 200 if info else 404, head)
        self.send_error(404, "File not found")

    def _body(self, limit):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = -1
        if not 0 <= n <= limit:
            self.send_error(400, "Bad request")
            return None
        return self.rfile.read(n)

    def _admin_post(self, u):
        if not self._admin_gate(post=True):
            return
        adm = self.admin
        if u.path == "/admin/api/run":
            raw = self._body(4096)
            if raw is None:
                return
            try:
                spec = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeError):
                spec = None
            if not isinstance(spec, dict):
                return self._json({"error": "bad request"}, 400)
            books = self._books()
            argv = adm.argv_for(self.root, spec, books)
            if isinstance(argv, str):
                return self._json({"error": argv}, 400)
            label = " ".join(str(spec.get(k)) for k in ("cmd", "id", "url") if spec.get(k))
            return self._json({"id": adm.start_job(self.root, argv, "treadmill " + label)})
        if u.path == "/admin/api/upload":
            try:
                q = parse_qs(u.query, max_num_fields=10)
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self._json({"error": "bad request"}, 400)

            def one(k):
                return (q.get(k) or [""])[0]
            name = os.path.basename(one("name"))
            if not name.lower().endswith(".epub"):
                return self._json({"error": "choose an .epub file"}, 400)
            bid = re.sub(r"[^a-z0-9]+", "-", name[:-5].lower()).strip("-")[:48]
            if not adm.valid_book_id(bid):
                return self._json({"error": "cannot make a book id from that file name: %r" % name}, 400)
            dest = os.path.join(self.books_dir, bid + ".epub")
            if os.path.exists(dest):
                return self._json({"error": "a book with the id %s already exists: rename the file" % bid}, 400)
            tmp, err = adm.save_upload(self.root, self.rfile, length, name, self.books_dir)
            if err:
                return self._json({"error": err}, 400)
            os.replace(tmp, dest)
            argv = [sys.executable, "-I", os.path.join(self.root, "treadmill"), "add", dest, "--id", bid]
            for k in ("title", "author", "note"):
                if one(k).strip():
                    argv += ["--" + k, one(k).strip()[:600]]
            if one("web") == "1":
                argv.append("--web")
            return self._json({"id": adm.start_job(self.root, argv, "treadmill add %s.epub" % bid)})
        self.send_error(404, "File not found")

    # ------------------------------------------------------------- requests
    def _route(self, head):
        """Handle the generated pages and endpoints; False means: a static file."""
        u = urlsplit(self.path)
        if u.path == "/":
            self._home(head, "quote" in u.query.split("&"))
        elif u.path == "/shelf":
            self._shelf(head)
        elif u.path in self.ARCHIVE_VIEWS:
            self._archive(head, u)
        elif u.path == "/index.html":
            self._redirect("/")
        elif PAGE_RE.fullmatch(u.path.lstrip("/")) and u.path.count("/") == 1:     # old flat URL
            self._redirect("/%s%s" % (LEGACY_BOOK, u.path))
        elif u.path == "/_state.js":
            st = self._view(self._books())
            if self.audio_dir:
                st["au"] = 1                      # this machine has audiobooks: contents pages show Listen
            body = ("var YC_STATE = %s;\n" % json.dumps(st)).encode("ascii")
            self._send(body, "application/javascript", head)
        elif u.path == "/_probe.gif":
            self._send(GIF, "image/gif", head)
        elif u.path == "/_routine.js" and self._routines():
            self._send(self._routines().script(), "application/javascript", head)
        elif u.path == "/listen" or u.path == "/listen/":
            self._redirect("/")
        elif u.path.startswith("/listen/"):
            self._listen(head, u)
        elif u.path.startswith("/_audio/_samples/") and self.audio_dir:
            name = u.path[len("/_audio/_samples/"):]
            if re.fullmatch(r"[a-z0-9-]{1,80}\.mp3", name):
                self._static_file(os.path.join(self.audio_dir, "_samples", name), "audio/mpeg", head, "no-cache")
            else:
                self.send_error(404, "File not found")
        elif u.path.startswith("/_audio/"):
            self._audio_file(head, u)
        elif u.path == "/_audio.json":
            self._audio_status(head, u)
        elif u.path == "/_ptext":
            self._ptext(head, u)
        elif (re.fullmatch(r"/[a-z0-9]+(?:-[a-z0-9]+)*/p[0-9]{3,4}\.html", u.path)
              and (self.people_dir and self._people_of(u.path.split("/")[1])
                   or self._scenes_of(u.path.split("/")[1]) or self._extras_of(u.path.split("/")[1]))):
            self._people_page(head, u.path.split("/")[1], u.path.split("/")[2])
        elif u.path == "/_diag":
            if not head:
                self._diag(u)
            self._send(GIF, "image/gif", head)
        elif u.path == "/_words":
            self._words_json(head, u)
        elif u.path == "/_person":
            self._person(head, u)
        elif u.path == "/_ver":
            if not head and self.audio_dir:
                try:
                    q = parse_qs(u.query, max_num_fields=4)
                except ValueError:
                    q = {}
                b, v = (q.get("b") or [""])[0], (q.get("v") or [""])[0]
                if valid_id(b) and v in ("o", "m") and b in self._books():
                    self._set_ver(b, v)
            self._send(GIF, "image/gif", head)
        elif u.path.startswith("/_download/"):
            self._download(head, u)
        elif u.path == "/_spot":
            if not head and self.audio_dir:
                try:
                    self._spot(parse_qs(u.query, max_num_fields=10))
                except ValueError:
                    self.send_error(400, "Bad request")
                    return True
            self._send(GIF, "image/gif", head)
        elif u.path == "/_scenes":
            self._scenes_json(head, u)
        elif u.path in ("/_x", "/_xpic", "/_work", "/_workfile"):
            self._extras_route(head, u)
        elif u.path == "/_scenemap":
            self._scene_map(head, u)
        elif u.path == "/_scenestill":
            try:
                q = parse_qs(u.query, max_num_fields=4)
            except ValueError:
                q = {}
            b, n = (q.get("b") or [""])[0], (q.get("n") or [""])[0]
            if self.scenes_dir and valid_id(b) and INT_RE.fullmatch(n) and int(n) < 100000:
                self._static_file(os.path.join(self.scenes_dir, b, "stills", "p%03d.png" % int(n)), "image/png", head,
                                  "public, max-age=86400" if q.get("v") else "no-cache")
            else:
                self.send_error(404, "File not found")
        elif u.path == "/_scenes.js":
            self._static_file(os.path.join(self.root or "", "assets", "scenes.js"), "application/javascript", head,
                              "public, max-age=86400" if u.query else "no-cache")
        elif u.path == "/_listen.js":
            self._static_file(self._listen_js_path(), "application/javascript", head,
                              "public, max-age=86400" if u.query else "no-cache")
        elif u.path == "/stats":
            self._stats_all(head)
        elif u.path.startswith("/stats/"):
            self._stats_book(head, u)
        elif u.path.startswith("/notes/"):
            if u.path.count("/") == 3:
                self._notes_page(head, u)
            else:
                self._notes_book(head, u)
        elif u.path == "/_marks.js":
            self._marks_js(head, u)
        elif u.path in ("/_track", "/_mark"):
            if not head:
                try:
                    q = parse_qs(u.query, max_num_fields=8)
                except ValueError:
                    self.send_error(400, "Bad request")
                    return True
                (self._track if u.path == "/_track" else self._mark)(q)
            self._send(GIF, "image/gif", head)
        elif u.path == "/admin" or u.path.startswith("/admin/"):
            self._admin_get(u, head)
        elif u.path == "/_save":
            if not head:
                try:
                    q = parse_qs(u.query, max_num_fields=8)
                except ValueError:
                    self.send_error(400, "Bad request")
                    return True
                self._save(q)
            self._send(GIF, "image/gif", head)
        else:
            return False
        return True

    def _save(self, q, spot=True):
        def one(k):
            v = q.get(k)
            return v[0] if v and len(v) == 1 else None

        z, t, b, p = one("z"), one("t"), one("b"), one("p")
        if b is None and p is not None:       # a page from before the library existed
            b = LEGACY_BOOK
        with _lock:
            data = self._load_for_write()
            if data is None:
                return
            if z is not None and Z_RE.fullmatch(z):
                data["z"] = z
            if t is not None and T_RE.fullmatch(t):
                data["t"] = t
            if b is not None and p is not None and valid_id(b) and valid_mark(p):
                book = self._books().get(b)
                file, _, num = p.partition("|")
                if (book and int(num) <= book["pages"]
                        and os.path.isfile(os.path.join(self.site_dir, b, file))):
                    data["p"][b] = p
                else:
                    spot = False
            else:
                spot = False
            self._store(data)
        if spot and self.audio_dir:                   # a reading page was opened: a spot (and a tap)
            self._move_spot(b, int(p.partition("|")[2]), 0, "read")

    def _guest_refused(self):
        """A device shared in from someone else's Tailscale account, on a reader that is not for guests:
        refused (it would see your notes and move your bookmarks). The friend's copy runs with --guests."""
        peer = self.client_address[0]
        if self.guests or not in_tailnet(peer):
            return False
        tailnet_info()
        if peer in _tailnet_owner:
            return False
        self.send_error(403, "Forbidden")
        return True

    def _tidy_link(self):
        """A pasted link often brings the line break or space after it along ("/%0A"): send the reader to
        the page that was meant instead of "File not found"."""
        u = urlsplit(self.path)
        clean = re.sub(r"(?:%0[aAdD9]|%20|\s)+$", "", u.path)
        if clean == u.path:
            return False
        self._redirect((clean or "/") + ("?" + u.query if u.query else ""))
        return True

    def do_GET(self):
        if self._guest_refused():
            return
        if self._tidy_link():
            return
        if self._hidden():
            return self.send_error(404, "File not found")
        if self.headers.get("Accept", "").startswith("text/html"):       # a page opened by hand, not one fetched by a script
            self._routine_seen()
        if not self._route(False):
            super().do_GET()

    def do_HEAD(self):
        if self._guest_refused():
            return
        if self._hidden():
            return self.send_error(404, "File not found")
        if not self._route(True):
            super().do_HEAD()

    def _same_origin(self):
        """Only the page's own forms may post (blocks cross-site form posts). Old browsers that send
        no Origin header are let through, as before."""
        origin, host = self.headers.get("Origin"), self.headers.get("Host", "")
        return not origin or origin in ("http://" + host, "https://" + host)

    def do_POST(self):
        if self._guest_refused():
            return
        u = urlsplit(self.path)
        if u.path == "/_routine":
            return self._post_routine()
        if u.path == "/_track":                       # navigator.sendBeacon from a page that is closing
            if self._body(4096) is None:
                return
            try:
                self._track(parse_qs(u.query, max_num_fields=8))
            except ValueError:
                return self.send_error(400, "Bad request")
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self._dynamic = True
            return self.end_headers()
        if u.path == "/_spot":                        # sendBeacon from a Listen page that is closing
            if self._body(4096) is None:
                return
            try:
                if self.audio_dir:
                    self._spot(parse_qs(u.query, max_num_fields=10))
            except ValueError:
                return self.send_error(400, "Bad request")
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self._dynamic = True
            return self.end_headers()
        if u.path.startswith("/admin/"):
            return self._admin_post(u)
        limits = {"/_shelf": 1024, "/_note": 64000, "/_base": 512, "/_archive_sort": 256}
        if u.path not in limits:
            return self.send_error(404, "File not found")
        if not self._same_origin():
            return self.send_error(403, "Forbidden")
        raw = self._body(limits[u.path])
        if raw is None:
            return
        try:
            form = parse_qs(raw.decode("ascii", "replace"), max_num_fields=12)
        except ValueError:
            return self.send_error(400, "Bad request")
        if u.path == "/_note":
            return self._post_note(form)
        if u.path == "/_base":
            return self._post_base(form)
        if u.path == "/_archive_sort":
            return self._post_archive_sort()
        b = form.get("b", [None])[0]
        to = form.get("to", [None])[0]
        back = form.get("back", [""])[0]
        with _lock:
            books = self._books()
            if b in books and to in ("reading", "shelf", "archive"):
                data = self._load_for_write()
                if data is not None:
                    # edit the saved lists themselves (not the display lists): a book whose folder is
                    # briefly missing (a rebuild) must keep its place
                    cur = list(data["reading"]) if "reading" in data else self._reading_ids(data, books)
                    arch = [i for i in data.get("archive", []) if i != b]
                    if to == "reading" and b not in cur:
                        cur.append(b)
                    elif to in ("shelf", "archive"):
                        cur = [i for i in cur if i != b]
                    if to == "archive":
                        arch.append(b)
                    data["reading"] = cur
                    data["archive"] = arch
                    self._store(data)
        self._redirect({"raw": "/archive", "recent": "/archive/recent", "sorted": "/archive/sorted"}.get(back, "/shelf"))

    def _post_archive_sort(self):
        """The Sort button on /archive/sorted: only for the machine's own viewers (see _is_local)."""
        if not self._is_local() or self.headers.get("Origin") != "http://" + self.headers.get("Host", ""):
            return self.send_error(403, "Forbidden")           # (this one needs the Origin header, however old the browser)
        argv = [sys.executable, "-I", os.path.join(self.root, "treadmill"), "archive", "sort"]
        jid = self.admin.start_job(self.root, argv, "treadmill archive sort")
        self._redirect("/archive/sorted?job=%s" % jid)

    def _post_note(self, form):
        def one(k):
            v = form.get(k)
            return v[0] if v else ""
        b, a, n = one("b"), one("a"), one("n")
        js = one("js") == "1"        # sent by reader.js (highlights and notes made on the page): answer in JSON
        book = self._books().get(b) if valid_id(b) else None
        if book is None or a not in ("add", "del", "edit", "mark", "unmark"):
            return self.send_error(400, "Bad request")
        comp, pn = self.companion, (int(n) if INT_RE.fullmatch(n) else 0)
        at = int(one("at")) if INT_RE.fullmatch(one("at")) and len(one("at")) <= 8 else None
        nid, ok = None, True
        try:
            if a == "add":
                nid = comp.add_note(self.books_dir, b, pn, one("text"), one("quote"), book["pages"], at=at)
                ok = nid is not None
            elif a in ("del", "edit"):
                ok = bool(comp.NOTE_ID_RE.fullmatch(one("id")))
                if ok and a == "del":
                    ok = comp.delete_note(self.books_dir, b, one("id"))
                elif ok:
                    ok = comp.edit_note(self.books_dir, b, one("id"), one("text"))
            else:
                comp.set_mark(self.books_dir, b, pn, a == "mark", book["pages"])
        except comp.NotesFull:
            if js:
                return self._json_reply({"ok": 0, "error": "this book already has %d notes, the most it can keep"
                                                           % comp.MAX_NOTES})
            return self._redirect("/notes/%s/%d?e=2" % (b, pn))
        except comp.NotesUnreadable:
            if js:
                return self._json_reply({"ok": 0, "error": "notes.json cannot be read (fix or delete it)"})
            return self.send_error(500, "notes.json cannot be read (fix or delete it)")
        except OSError:
            if js:
                return self._json_reply({"ok": 0, "error": "could not save"})
            return self.send_error(500, "could not save")
        if js:
            if ok:
                return self._json_reply({"ok": 1, "id": nid or one("id")})
            return self._json_reply({"ok": 0, "error": "nothing to save" if a == "add" else "that note is gone"})
        if a == "add" and not ok and 1 <= pn <= book["pages"]:
            # nothing was saved (no text and no passage, or the book is full of notes): say so on the form
            return self._redirect("/notes/%s/%d?e=1" % (b, pn))
        if one("back") == "book" or not 1 <= pn <= book["pages"]:
            self._redirect("/notes/%s" % b)
        else:
            self._redirect("/notes/%s/%d" % (b, pn))

    def _json_reply(self, data):
        """An answer for reader.js, which reads it with eval (old browsers have no JSON object): plain
        ASCII JSON, sent as text so no browser runs it as a script of its own."""
        self._send(json.dumps(data).encode("ascii"), "text/plain; charset=us-ascii")

    def _post_base(self, form):
        b = (form.get("b") or [""])[0]
        n = (form.get("n") or [""])[0].strip()
        book = self._books().get(b) if valid_id(b) else None
        if book is None:
            return self.send_error(400, "Bad request")
        if INT_RE.fullmatch(n):
            try:
                self.companion.set_base(self.books_dir, b, int(n), book["pages"])
            except OSError:
                return self.send_error(500, "could not save")
        self._redirect("/stats/%s" % b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--root", help="the project folder (default: the folder above --dir)")
    ap.add_argument("--bind", action="append", default=None,
                    help="address to listen on (repeatable); `tailscale` = this machine's Tailscale address")
    ap.add_argument("--port", type=int, default=8777)
    ap.add_argument("--guests", action="store_true",
                    help="also answer devices shared in from other Tailscale accounts (a separate copy for a friend)")
    ap.add_argument("--admin-tailnet", action="store_true",
                    help="let your own Tailscale devices use the control panel too")
    a = ap.parse_args()
    state = os.path.abspath(a.state)
    site = os.path.abspath(a.dir)
    os.makedirs(os.path.dirname(state), exist_ok=True)

    root = os.path.abspath(a.root) if a.root else os.path.dirname(site)
    books = os.path.join(root, "books")
    comp, adm, arc = load_module(root, "companion"), load_module(root, "admin"), load_module(root, "archive")
    try:
        off = load_module(root, "offline")
    except (OSError, ImportError, SyntaxError):
        off = None             # an older copy without it: no "keep a copy" buttons
    try:
        wds = load_module(root, "words")
    except (OSError, ImportError, SyntaxError):
        wds = None             # no word highlighting
    try:
        ppl = load_module(root, "people")
    except (OSError, ImportError, SyntaxError):
        ppl = None             # no name cards
    try:
        scn = load_module(root, "scenes")
    except (OSError, ImportError, SyntaxError):
        scn = None             # no moving maps
    try:
        xtr = load_module(root, "extras")
    except (OSError, ImportError, SyntaxError):
        xtr = None             # no cards for works, foods, money

    Handler.root = root
    Handler.admin_tailnet = bool(a.admin_tailnet)
    Handler.guests = bool(a.guests)

    audio = os.path.join(os.path.dirname(state), "audio")
    modern = os.path.join(os.path.dirname(state), "modern")
    pdir = os.path.join(os.path.dirname(state), "people")
    sdir = os.path.join(os.path.dirname(state), "scenes")
    xdir = os.path.join(os.path.dirname(state), "extras")
    wdir = os.path.join(os.path.dirname(state), "works")

    class H(Handler):
        state_file = state
        audio_dir = audio if os.path.isdir(audio) else None
        modern_dir = modern if os.path.isdir(modern) else None
        site_dir = site
        books_dir = books
        companion = comp
        admin = adm
        archive = arc
        offline = off
        words = wds
        people = ppl
        people_dir = pdir if os.path.isdir(pdir) else None
        scenes = scn
        scenes_dir = sdir if os.path.isdir(sdir) else None
        extras = xtr
        extras_dir = xdir if os.path.isdir(xdir) else None
        works_dir = wdir if os.path.isdir(wdir) else None

    handler = functools.partial(H, directory=site)
    binds = a.bind or ["127.0.0.1"]
    servers = {}

    def listen(addr):
        srv = ThreadingHTTPServer((addr, a.port), handler)
        servers[addr] = srv
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print("serving %s on %s:%d (state: %s)" % (a.dir, addr, a.port, state), flush=True)

    for addr in dict.fromkeys(b for b in binds if b != "tailscale"):
        listen(addr)                 # a plain address that cannot be bound is an error (the port is taken ...)
    if "tailscale" in binds:
        def follow_tailnet():
            # Tailscale may come up after this program (a server that just booted) and its address may change
            said = None
            while True:
                ips = tailnet_info()[0]
                for ip in ips:
                    if ip not in servers:
                        try:
                            listen(ip)
                        except OSError as e:
                            msg = "could not listen on %s:%d yet (%s)" % (ip, a.port, e)
                            if msg != said:
                                print(msg, flush=True)
                                said = msg
                if not ips and said != "wait":
                    print("waiting for Tailscale (no tailnet address yet)...", flush=True)
                    said = "wait"
                time.sleep(30 if any(in_tailnet(k) for k in servers) else 10)
        threading.Thread(target=follow_tailnet, daemon=True).start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
