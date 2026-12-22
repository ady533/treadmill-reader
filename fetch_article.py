#!/usr/bin/env python3
"""Package one article from an ordinary web page - its text, pictures and links - as a small EPUB
for build.py (which needs --web to keep the pictures and links; ./treadmill sets that from
books/library.json).

usage: python3 -I fetch_article.py ARTICLE-URL [OUTDIR]       (default OUTDIR: books)
       e.g. python3 -I fetch_article.py https://www.quantamagazine.org/which-computational-universe-do-we-live-in-20220418/

Makes OUTDIR/<name taken from the address>.epub. It downloads the page, finds the article's text
(the block of the page with most of its paragraphs; menus, share buttons, "related" boxes, comment
sections and the like are left out), the title, author and date (from the page's own metadata) and
the pictures in it (made at most 640 px wide, like fetch_substack.py does; the bigger original is one
tap away). Reader comments are NOT saved, and neither is anything that only appears when the page's
scripts run (such pages end with "could not find the article"). Free, public pages only. Personal
reading copy: the text and pictures belong to their authors.

Safety: the program only goes to public internet addresses (the control panel can run it for anyone
on your tailnet). The name is looked up and checked at the moment of connecting - for the page, for
every redirect and for every picture - so a name that points at this machine or any other private
address, or that changes its answer between two lookups, is refused. It also stops after 5 minutes,
reads at most 12 MB of page and 25 MB per picture (150 MB in all) and ignores proxies in the
environment. Set TREADMILL_ALLOW_PRIVATE=1 to switch the address check off.
"""
import http.client
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

sys.setrecursionlimit(5000)         # pages are nested at most MAX_DEPTH deep; walking them needs a few frames per level

MAX_PAGE = 12 * 1024 * 1024         # the page itself
MAX_PICTURE = 25 * 1024 * 1024      # one picture
MAX_PICTURE_TOTAL = 150 * 1024 * 1024
MAX_PIXELS = 60000000               # a picture bigger than this (width x height) is refused before it is resized
MAX_PICTURES = 60                   # a page with more is cut off here (said in the summary)
MIN_TEXT = 400                      # fewer characters of text than this is not an article
MAX_DEPTH = 300                     # deeper nesting is flattened (stops runaway pages)
MAX_NODES = 500000                  # more elements than this is not an article
DEADLINE = int(os.environ.get("FA_DEADLINE", "300"))     # seconds for the whole job
RESERVED = {"stats", "notes", "admin", "shelf", "img", "archive"}   # URL parts the reader itself uses; cannot be book ids


def _load_substack():
    """fetch_substack.py next to this file: its picture, EPUB and text helpers are used as they are."""
    here = Path(__file__).resolve().with_name("fetch_substack.py")
    spec = importlib.util.spec_from_file_location("fetch_substack", str(here))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FS = _load_substack()
UA = FS.UA

SURROGATES = re.compile("[\ud800-\udfff]")


def sane(s):
    """Text that can be written out: lone surrogates (which JSON allows) become U+FFFD."""
    return SURROGATES.sub("\ufffd", s) if isinstance(s, str) else s


def one_line(s, n=200):
    """Anything that came from the web, as one short line (so it can be printed safely)."""
    return " ".join(sane(str(s)).split())[:n]


def esc(text):
    return FS.esc(sane(text))


def attr(text):
    return FS.attr(sane(text))


class Fail(Exception):
    """Something the person should be told, in one sentence."""

    def __init__(self, msg=""):
        super().__init__(one_line(msg, 300))


class Deadline(BaseException):
    """The job took too long (not an Exception: nothing along the way may swallow it)."""


# ----------------------------------------------------------------- fetching
def web_address(url):
    """The address with control characters removed and non-ASCII characters / spaces percent-encoded (the
    name as IDNA); the #fragment is dropped."""
    url = "".join(c for c in url.strip() if c >= " " and c != "\x7f")
    try:
        p = urlsplit(url)
        host, port = p.hostname, p.port
    except ValueError:
        raise Fail("not a web address: %s" % one_line(url, 100))
    if p.scheme.lower() not in ("http", "https") or not host:
        raise Fail("not a web address: %s" % one_line(url, 100))
    netloc = p.netloc
    if not netloc.isascii():
        try:
            netloc = host.encode("idna").decode("ascii") + (":%d" % port if port else "")
        except UnicodeError:
            raise Fail("not a web address: %s" % one_line(url, 100))
        if "@" in p.netloc:
            raise Fail("addresses with a login name in them are not accepted")
    path = quote(p.path, safe="/%:@!$&'()*+,;=~-._")
    query = quote(p.query, safe="%/:?@!$&'()*+,;=~-._[]")
    return urlunsplit((p.scheme.lower(), netloc, path, query, ""))


def check_url(url):
    """Only ordinary web addresses. (Whether the name leads to the public internet is decided when the
    connection is made: see _guarded_connection.)"""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise Fail("not a web address: %s" % one_line(url, 100))
    if parts.scheme not in ("http", "https") or not host:
        raise Fail("not a web address: %s" % one_line(url, 100))
    if parts.username or parts.password:
        raise Fail("addresses with a login name in them are not accepted")
    if "%" in host:
        raise Fail("not a web address: %s" % one_line(url, 100))
    if port not in (None, 80, 443):
        raise Fail("only the normal web ports are used: %s" % one_line(url, 100))
    if os.environ.get("TREADMILL_ALLOW_PRIVATE") == "1":
        return
    try:
        infos = socket.getaddrinfo(host, port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise Fail("cannot look up %s (%s)" % (one_line(host, 100), one_line(e, 100)))
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise Fail("%s points at a private address (%s); only public web addresses are fetched "
                       "(TREADMILL_ALLOW_PRIVATE=1 switches this off)" % (one_line(host, 100), info[4][0]))


def _guarded_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None, **_):
    """socket.create_connection that looks the name up ONCE and refuses a non-public address at the very
    moment of connecting (so the check cannot be sidestepped by a name whose answer changes)."""
    host, port = address
    err = None
    for fam, typ, proto, _name, sa in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        if os.environ.get("TREADMILL_ALLOW_PRIVATE") != "1" and not ipaddress.ip_address(sa[0].split("%")[0]).is_global:
            raise Fail("%s points at a private address (%s)" % (one_line(host, 100), sa[0]))
        sock = socket.socket(fam, typ, proto)
        try:
            sock.settimeout(timeout)
            sock.connect(sa)
            return sock
        except OSError as e:
            err = e
            sock.close()
    raise err or OSError("no address for %s" % host)


class _HTTPConn(http.client.HTTPConnection):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._create_connection = _guarded_connection


class _HTTPSConn(http.client.HTTPSConnection):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._create_connection = _guarded_connection


class _HTTP(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPConn, req)


class _HTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSConn, req, context=self._context)


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(web_address(urljoin(req.full_url, newurl)))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _HTTP, _HTTPS, _Redirect)


def get(url, limit, tries=3, referer=None):
    """(bytes, headers, final address) of a public web address; at most `limit` bytes."""
    url = web_address(url)
    last = None
    for attempt in range(tries):
        check_url(url)
        try:
            headers = {"User-Agent": FS.UA, "Accept": "*/*", "Accept-Language": "en"}
            if referer:
                headers["Referer"] = referer
            with OPENER.open(urllib.request.Request(url, headers=headers), timeout=30) as r:
                data = r.read(limit + 1)
                if len(data) > limit:
                    raise Fail("%s is larger than %d MB" % (one_line(url, 100), limit // (1024 * 1024)))
                return data, r.headers, r.geturl()
        except Fail:
            raise
        except urllib.error.HTTPError as e:
            last = "HTTP %d" % e.code
            if e.code in (401, 403, 404, 410, 451):
                break
            if attempt < tries - 1:
                time.sleep(2 * (attempt + 1) if e.code == 429 or e.code >= 500 else 1)
        except Exception as e:                 # noqa: BLE001 - report the last one
            last = one_line(e, 150)
            if attempt < tries - 1:
                time.sleep(1)
    raise Fail("could not fetch %s: %s" % (one_line(url, 150), last))


def decode(data, headers):
    """The page text: the charset the server or the page names (Latin-1 means Windows-1252, as in browsers),
    else UTF-8, else Windows-1252."""
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", "replace")
    names = []
    m = re.search(r"charset=\"?([\w.:-]+)", headers.get("Content-Type", ""), re.I)
    if m:
        names.append(m.group(1))
    m = re.search(rb"<meta[^>]+charset=[\"']?([\w.:-]+)", data[:8192], re.I)
    if m:
        names.append(m.group(1).decode("ascii", "replace"))
    for raw in names:
        name = raw.strip().lower()
        if name in ("iso-8859-1", "iso8859-1", "latin1", "latin-1", "us-ascii", "ascii"):
            name = "cp1252"
        try:
            return data.decode(name)
        except LookupError:
            continue
        except UnicodeDecodeError:
            text = data.decode(name, "replace")
            if text.count("\ufffd") * 200 < len(text):      # a few bad bytes in an otherwise right charset
                return text
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


# --------------------------------------------------------------- a small tree
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
BLOCKY = frozenset("address article aside blockquote details div dl fieldset figure footer form h1 h2 h3 h4 h5 h6 "
                   "header hr main nav ol p pre section table ul".split())
NO_TEXT = frozenset("script style noscript template svg head".split())
BLOCK_KINDS = frozenset("""p div section article aside main header blockquote ul ol li pre table figure hr dl dt dd
    details summary fieldset address figcaption center tbody thead tfoot tr td th caption form h1 h2 h3 h4 h5 h6""".split())
INLINE_RUN = frozenset("""a abbr b bdi bdo big cite code data del dfn em font i ins kbd mark q s samp small span strike
    strong sub sup time tt u var wbr br img label math""".split())
# a tag that opens: which open tags it closes first (looking up to the boundary only)
AUTOCLOSE = {"dt": ("dt", "dd"), "dd": ("dt", "dd"), "tr": ("tr",), "td": ("td", "th"), "th": ("td", "th")}
BOUNDARY = {"dt": ("dl",), "dd": ("dl",), "tr": ("table", "tbody", "thead", "tfoot"), "td": ("tr", "table"),
            "th": ("tr", "table")}


class Node:
    __slots__ = ("tag", "attrs", "kids", "parent", "order", "skip", "blk")

    def __init__(self, tag, attrs, parent, order):
        self.tag, self.attrs, self.kids, self.parent, self.order = tag, attrs, [], parent, order
        self.skip = self.blk = None


class Tree(HTMLParser):
    """HTML as a tree of Nodes (text between them is kept as plain strings). Forgiving: stray end
    tags are ignored, <p>, <li>, <dt>/<dd>, <tr>/<td> close themselves."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None, 0)
        self.stack = [self.root]
        self.count = 0

    def _new(self, tag, attrs):
        self.count += 1
        if self.count > MAX_NODES:
            raise Fail("that page has too many elements to read")
        node = Node(tag, {k: (sane(v) if v is not None else "") for k, v in attrs}, self.stack[-1], self.count)
        self.stack[-1].kids.append(node)
        return node

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            self._new(tag, attrs)
            return
        if tag in BLOCKY and self.stack[-1].tag == "p":
            self.stack.pop()
        if tag == "li":
            for i in range(len(self.stack) - 1, 0, -1):
                t = self.stack[i].tag
                if t == "li":
                    del self.stack[i:]
                    break
                if t in ("ul", "ol"):
                    break
        elif tag in AUTOCLOSE:
            for i in range(len(self.stack) - 1, 0, -1):
                t = self.stack[i].tag
                if t in BOUNDARY[tag]:
                    break
                if t in AUTOCLOSE[tag]:
                    del self.stack[i:]
                    break
        node = self._new(tag, attrs)
        if len(self.stack) < MAX_DEPTH:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._new(tag, attrs)              # <div/> style: an empty element

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        kids = self.stack[-1].kids
        if kids and isinstance(kids[-1], str):
            kids[-1] += sane(data)
        else:
            kids.append(sane(data))


# Whole class names (never part of one) that mark page furniture.
SKIP_TAGS = frozenset("script style noscript template svg iframe button nav footer select input textarea "
                      "canvas video audio object embed dialog head menu".split())
SKIP_CLASSES = frozenset("""hide-on-print no-print noprint print-hidden
    related related-list related-posts related-articles related-content more-stories
    share sharing share-buttons social social-share social-links sharedaddy
    newsletter subscribe subscription advert advertisement ad ads promo
    comments comment-form comment-respond comments-area commentlist comment-list comment-content comment-body
    respond responses wp-block-comments wp-block-comment-template disqus disqus_thread
    sidebar screen-reader-text sr-only visually-hidden skip-link breadcrumb breadcrumbs
    cookie cookies author-bio byline-bio tag-list
    mw-editsection mw-editsection-bracket headerlink anchorjs-link footnote-backref reversefootnote mw-cite-backlink
    navbox hatnote infobox toc mw-toc toc-container table-of-contents
    pullquote pull-quote c-pullquote wp-block-pullquote
    entry-meta post-meta article-meta post-footer entry-footer article-footer""".split())
SKIP_IDS = frozenset("comments respond disqus_thread sidebar related-posts comment-section share-buttons toc "
                     "cookie-banner newsletter".split())
FORM_TEXT = 1500            # a <form> holding more text than this is the page itself (old ASP.NET pages), not a widget


def skipped(node):
    """True for the things that are page furniture, hidden, or not text (cached on the node)."""
    if node.skip is None:
        node.skip = _skipped(node)
    return node.skip


def _skipped(node):
    if node.tag in SKIP_TAGS:
        return True
    a = node.attrs
    # (React/Next.js streaming pages put the real text in <div hidden id="S:2"> and script moves it into place)
    if ("hidden" in a and not re.match(r"S:\d+$", a.get("id", ""))) or a.get("aria-hidden") == "true":
        return True
    if re.search(r"display\s*:\s*none", a.get("style", ""), re.I):
        return True
    tokens = a.get("class", "").lower().split()
    if any(t in SKIP_CLASSES for t in tokens):
        return True
    if "comment" in tokens and node.tag in ("li", "div", "section", "article"):      # one reader comment
        return True
    if node.tag == "sup" and "reference" in tokens:                                   # citation marker [1]
        return True
    if node.tag == "form":
        return raw_length(node) < FORM_TEXT
    return node.tag in ("div", "section", "aside", "ul", "ol") and a.get("id", "").lower() in SKIP_IDS


def raw_length(node):
    n = 0
    stack = [node]
    while stack:
        cur = stack.pop()
        for k in cur.kids:
            if isinstance(k, str):
                n += len(k.strip())
            elif k.tag not in NO_TEXT:
                stack.append(k)
    return n


def math_text(node):
    """Formula as plain text: its TeX (alttext or annotation) turned into text, else its own text."""
    tex = node.attrs.get("alttext", "")
    if not tex:
        for ann in find_all(node, "annotation"):
            tex = squash("".join(k for k in ann.kids if isinstance(k, str)))
            break
    if tex.strip():
        tex = tex.strip()
        m = re.match(r"\{\\(?:displaystyle|textstyle|scriptstyle)\s*(.*)\}$", tex, re.S)
        return squash(FS.tex_to_text(m.group(1) if m else tex))
    return squash(plain_text(node, math=False))


def plain_text(node, math=True):
    out = []

    def walk(n):
        for k in n.kids:
            if isinstance(k, str):
                out.append(k)
            elif k.tag in NO_TEXT or skipped(k):
                continue
            elif k.tag == "math" and math:
                out.append(math_text(k))
            elif k.tag == "br" or k.tag in BLOCK_KINDS:
                out.append(" ")
                walk(k)
                out.append(" ")
            else:
                walk(k)

    walk(node)
    return "".join(out)


def text_of(node):
    """All the text under a node (not what scripts, styles and hidden things hold); words from neighbouring
    blocks, cells and lines stay apart."""
    return node if isinstance(node, str) else plain_text(node)


def squash(s):
    return " ".join(s.split())


def find_all(node, tag):
    out = []

    def walk(n):
        for k in n.kids:
            if not isinstance(k, str):
                if k.tag == tag:
                    out.append(k)
                walk(k)

    walk(node)
    return out


def find_live(node, tag):
    """Like find_all, but never inside page furniture, <noscript> and the like."""
    out = []

    def walk(n):
        for k in n.kids:
            if isinstance(k, str) or k.tag in NO_TEXT or skipped(k):
                continue
            if k.tag == tag:
                out.append(k)
            walk(k)

    walk(node)
    return out


def has_blocky(node):
    """True when something block-like (or a picture) sits anywhere below the node (cached)."""
    if node.blk is None:
        node.blk = any(not isinstance(k, str) and (k.tag in BLOCK_KINDS or k.tag == "img" or has_blocky(k))
                       for k in node.kids)
    return node.blk


def link_density(node):
    total = len(squash(text_of(node)))
    if not total:
        return 1.0
    linked = sum(len(squash(text_of(a))) for a in find_all(node, "a"))
    return min(1.0, linked / total)


# ----------------------------------------------------- finding the article
def paragraph_scores(body):
    """(direct, total) per node: the text of the paragraphs it holds itself (<p>s, and runs of text and inline
    elements such as 'line<br><br>line' pages use) / of every paragraph below it, each counted by its length
    less its links. Page furniture is not entered."""
    direct, total = {}, {}

    def run_score(nodes):
        txt = squash("".join(x if isinstance(x, str) else text_of(x) for x in nodes))
        if len(txt) < 80:
            return 0
        linked = 0
        for x in nodes:
            if not isinstance(x, str):
                for a in ([x] if x.tag == "a" else []) + find_all(x, "a"):
                    linked += len(squash(text_of(a)))
        return int(len(txt) * (1 - min(1.0, linked / len(txt))))

    def walk(n):
        d = t = 0
        run = []

        def end_run():
            nonlocal d, t, run
            if run:
                s = run_score(run)
                d += s
                t += s
                run = []

        for k in n.kids:
            if isinstance(k, str):
                run.append(k)
            elif k.tag in NO_TEXT or skipped(k):
                continue
            elif k.tag == "p":
                end_run()
                txt = squash(text_of(k))
                s = 0 if len(txt) < 25 else int(len(txt) * (1 - link_density(k)))
                d += s
                t += s
            elif k.tag in INLINE_RUN and not has_blocky(k):
                run.append(k)
            else:
                end_run()
                t += walk(k)
        end_run()
        direct[n.order], total[n.order] = d, t
        return t

    walk(body)
    return direct, total


def pick_root(body):
    """The node that holds the article: start from the block with the most paragraph text, then look at it and
    the blocks around it up to the page's own <article>/<main>, and take the lowest one that still holds most
    (70 %) of the text found up there - so an article split over several blocks is taken whole, and the
    comments, menus and feeds around it are not."""
    direct, total = paragraph_scores(body)
    best, best_score = None, 0

    def walk(n):
        nonlocal best, best_score
        if direct.get(n.order, 0) > best_score:
            best, best_score = n, direct[n.order]
        for k in n.kids:
            if not isinstance(k, str) and k.tag not in NO_TEXT and not skipped(k):
                walk(k)

    walk(body)
    if best is None:
        return None
    chain, n = [best], best.parent
    while n is not None and n is not body and n.tag not in ("body", "html", "#root"):
        chain.append(n)
        if n.tag in ("article", "main") or n.attrs.get("role") == "main":
            break
        n = n.parent
    top = max(total.get(a.order, 0) for a in chain)
    for a in chain:
        if total.get(a.order, 0) >= 0.7 * top:
            return a
    return chain[-1]


# ------------------------------------------------------------------ metadata
def meta_tags(tree):
    out = {}
    for m in find_all(tree.root, "meta"):
        key = (m.attrs.get("property") or m.attrs.get("name") or m.attrs.get("itemprop") or "").lower()
        if key and m.attrs.get("content") and key not in out:
            out[key] = squash(m.attrs["content"])
    return out


def meta_all(tree, key):
    return [squash(m.attrs["content"]) for m in find_all(tree.root, "meta")
            if (m.attrs.get("name") or m.attrs.get("property") or "").lower() == key and m.attrs.get("content")]


def json_ld(tree):
    """The page's schema.org objects, flattened into one list, and a map from their @id."""
    found, byid = [], {}
    for s in find_all(tree.root, "script"):
        if "ld+json" not in s.attrs.get("type", "").lower():
            continue
        try:
            data = json.loads("".join(k for k in s.kids if isinstance(k, str)))
        except (ValueError, RecursionError):
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                found.append(d)
                if isinstance(d.get("@id"), str):
                    byid[d["@id"]] = d
                if isinstance(d.get("@graph"), list):
                    stack.extend(d["@graph"])
    return found, byid


def names_of(value, byid, depth=0):
    if depth > 4:
        return []
    if isinstance(value, str):
        return [squash(unescape_once(value))] if value.strip() else []
    if isinstance(value, dict):
        if value.get("name"):
            return names_of(value["name"], byid, depth + 1)
        ref = value.get("@id")
        if isinstance(ref, str) and ref in byid and byid[ref] is not value:
            return names_of(byid[ref], byid, depth + 1)
        return []
    if isinstance(value, list):
        return [n for v in value[:20] for n in names_of(v, byid, depth + 1)]
    return []


unescape_once = unescape


def strip_site(title, site):
    """'Headline | Site' -> 'Headline'."""
    parts = re.split(r"\s+[|\u2013\u2014-]\s+", title)
    if len(parts) > 1 and len(parts[0]) >= 3:
        tail, name = (re.sub(r"[^a-z0-9]", "", s.lower()) for s in (parts[-1], site))
        if tail and name and (tail in name or name in tail):
            return " - ".join(parts[:-1])
    return title


def iso_date(text):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", text or "")
    return "%s-%s-%s" % m.groups() if m and 1 <= int(m.group(2)) <= 12 and 1 <= int(m.group(3)) <= 31 else None


def page_facts(tree, url):
    metas = meta_tags(tree)
    ld, byid = json_ld(tree)
    host = urlsplit(url).hostname or ""
    site = one_line(metas.get("og:site_name") or re.sub(r"^www\.", "", host), 100)

    def pick(*keys):
        for d in ld:
            for k in keys:
                if d.get(k):
                    return d[k]
        return None

    authors = names_of(pick("author", "creator"), byid)
    for key in ("citation_author", "dc.creator", "parsely-author"):
        if not authors:
            authors = meta_all(tree, key)
    if not authors and metas.get("author"):
        authors = [metas["author"]]
    if not authors and metas.get("article:author") and not metas["article:author"].startswith("http"):
        authors = [metas["article:author"]]
    authors = [one_line(a, 100) for a in authors[:8] if a]
    when = iso_date(str(pick("datePublished", "dateCreated") or ""))
    for key in ("article:published_time", "citation_publication_date", "citation_date", "dc.date", "date", "datepublished"):
        when = when or iso_date(metas.get(key))
    if not when:
        for t in find_all(tree.root, "time"):
            when = iso_date(t.attrs.get("datetime", ""))
            if when:
                break
    titles = find_all(tree.root, "title")
    raw_title = metas.get("og:title") or (squash(text_of(titles[0])) if titles else "")
    canonical = None
    for l in find_all(tree.root, "link"):
        if "canonical" in l.attrs.get("rel", "").lower().split() and l.attrs.get("href"):
            try:
                canonical = web_address(urljoin(url, l.attrs["href"]))
            except Fail:
                canonical = None
            break
    same = lambda h: re.sub(r"^www\.", "", (h or "").lower())            # noqa: E731
    if canonical and same(urlsplit(canonical).hostname) != same(host):
        canonical = None
    return {"site": site, "authors": authors, "date": when,
            "meta_title": one_line(strip_site(squash(raw_title), site), 300),
            "subtitle": one_line(metas.get("og:description") or metas.get("description") or "", 600),
            "canonical": canonical or url}


def pick_title(tree, facts):
    """(title text, the <h1> node it came from or None): the first <h1> that agrees with the page's own
    title, else the page's title."""
    want = re.sub(r"\W+", " ", facts["meta_title"]).strip().lower()
    h1s = [h for h in find_live(tree.root, "h1") if squash(text_of(h))]
    for h in h1s:
        got = re.sub(r"\W+", " ", squash(text_of(h))).strip().lower()
        if got and want and (got == want or (got in want and len(got) >= 0.6 * len(want))
                             or (want in got and len(want) >= 0.6 * len(got))):
            return one_line(text_of(h), 300), h
    if facts["meta_title"]:
        return facts["meta_title"], None
    if h1s:
        return one_line(text_of(h1s[0]), 300), h1s[0]
    return "Untitled article", None


def clean_source(url):
    """The address to record as the source: no #fragment, no tracking parameters."""
    url = FS.clean_url(url, "") or url
    parts = urlsplit(url)
    query = "&".join(q for q in parts.query.split("&") if q.split("=")[0].lower() not in
                     ("fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "igshid"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


# ------------------------------------------------------- tree -> XHTML
HEADINGS = frozenset("h1 h2 h3 h4 h5 h6".split())
INLINE_TAG = {"em": "em", "i": "em", "dfn": "em", "var": "em", "strong": "strong", "b": "strong",
              "sup": "sup", "sub": "sub", "code": "code", "kbd": "code", "samp": "code", "tt": "code"}
FURNITURE_LINKS = frozenset(["\u00b6", "#", "\u21a9", "\u21a9\ufe0e", "^", "[edit]", "edit", "[return]", "[back]",
                             "\u23ce", "\u00a7", "\u2191", "[top]", "back to top"])
BOILERPLATE = re.compile(r"(?:advertisement|ad|sponsored(?: content)?|story continues below advertisement|"
                         r"supported by|share this(?: article| story)?|read more\b.*|continue reading\b.*|"
                         r"sign up for\b.*|subscribe (?:to|now)\b.*|related(?: articles| stories| posts)?:?|"
                         r"more from\b.*|advertisement\s*story continues below)", re.I)
DECORATIVE = re.compile(r"(?:^|[\s/_.-])(?:avatar|gravatar|logo|icon|sprite|emoji|badge|spacer|pixel|tracking)"
                        r"(?:$|[\s/_.\-0-9])", re.I)


def srcset_best(value):
    """[(address, width)] of a srcset. An address runs to the next blank, so it may hold commas (CDN resizing
    paths do); a comma ends a candidate only after its descriptor or at the very end of the address."""
    out, s, pos = [], value or "", 0
    cand = re.compile(r"[\s,]*(\S+)")
    while True:
        m = cand.match(s, pos)
        if not m:
            break
        url, pos, w = m.group(1), m.end(), 0
        if url.endswith(","):
            url = url.rstrip(",")
        else:
            end = s.find(",", pos)
            end = len(s) if end < 0 else end
            desc = s[pos:end].split()
            if desc and desc[0].endswith("w") and desc[0][:-1].isdigit():
                w = int(desc[0][:-1])
            pos = end
        if url:
            out.append((url, w))
    return out


def pick_src(a):
    """The address of the picture to download: the lazy-loading attribute or src, unless a srcset offers a
    bigger one (the smallest of at least 1200 px wide, else the widest)."""
    plain = [a[k] for k in ("data-src", "data-lazy-src", "data-original", "src") if a.get(k) and not a[k].startswith("data:")]
    src = plain[0] if plain else None
    cands = [(u, w) for u, w in srcset_best(a.get("srcset") or a.get("data-srcset")) if not u.startswith("data:")]
    if cands:
        big = sorted((w, u) for u, w in cands if w >= 1200)
        wide = max(cands, key=lambda c: c[1])
        pick = (big[0][1], big[0][0]) if big else wide
        if src is None or pick[1] >= 300:
            src = pick[0]
    return src


def raw_text(node):
    """Text with its line breaks and spacing (for <pre>); <br> is a line break."""
    out = []

    def walk(n):
        for k in n.kids:
            if isinstance(k, str):
                out.append(k)
            elif k.tag == "br":
                out.append("\n")
            elif k.tag not in NO_TEXT and not skipped(k):
                walk(k)

    walk(node)
    return "".join(out)


def table_rows(table):
    rows = []
    for k in table.kids:
        if isinstance(k, str):
            continue
        if k.tag == "tr":
            rows.append(k)
        elif k.tag in ("thead", "tbody", "tfoot"):
            rows.extend(r for r in k.kids if not isinstance(r, str) and r.tag == "tr")
    return rows


class Convert:
    """The article node -> plain XHTML (paragraphs, headings, quotes, lists, pictures with captions,
    links) in the shape fetch_substack.py's EPUBs have."""

    def __init__(self, base, picture, title):
        self.base, self.picture_fn = base, picture
        self.host = urlsplit(base).hostname or ""
        self.title = re.sub(r"\W+", " ", title).strip().lower()
        self.out, self.buf, self.open = [], [], []        # blocks so far / the paragraph being written / its open inline tags
        self.sections = []
        self.links = self.figures = self.words = self.chars = 0
        self.pictures = []
        self.title_dropped = False
        self.skip_nodes = set()                            # pictures and captions already dealt with
        self.min_w = 100                                   # narrower pictures are icons
        self.top_level = 2
        self.tex = False                                   # TeX-style quotes (``like this'') in the page's text
        self.pseudo = False                                # no real headings: a short bold line is a section title

    def fix(self, s):
        """Text as it should be shown: TeX-style quotes and dashes (``like this'' and ---) as real punctuation."""
        return FS.typography(s).replace("`", "\u2018") if self.tex else s

    # -- paragraphs
    def flush(self):
        html = "".join(self.buf)
        closers = "".join("</%s>" % t for t, _ in reversed(self.open))
        self.buf = [o for _, o in self.open]               # a paragraph cut in two by a block carries on in the same tags
        html = re.sub(r"^(?:\s|<br/>)+|(?:\s|<br/>)+$", "", re.sub(r"\s+", " ", html))
        plain = squash(re.sub(r"<[^>]+>", "", html))
        if plain and not (len(plain) <= 100 and BOILERPLATE.fullmatch(plain)):
            self.words += len(plain.split())
            self.chars += len(plain)
            self.out.append("<p>%s%s</p>" % (html, closers))

    def text(self, s):
        if s.strip() or (self.buf and s):
            self.buf.append(esc(self.fix(s)))

    def br(self):
        """A line break; two in a row end the paragraph."""
        idx = [i for i, x in enumerate(self.buf) if x.strip()]
        if idx and self.buf[idx[-1]] == "<br/>":
            del self.buf[idx[-1]:]
            self.flush()
        else:
            self.buf.append("<br/>")

    def push(self, tag, html):
        self.open.append((tag, html))
        self.buf.append(html)

    def pop(self):
        tag, _ = self.open.pop()
        self.buf.append("</%s>" % tag)

    def inline_flat(self, node):
        """The inline content of a node as one run of XHTML, however it is wrapped: for captions and list
        items. Blocks inside only separate words; pictures are left out."""
        out = []

        def walk(n):
            for k in n.kids:
                if isinstance(k, str):
                    out.append(esc(self.fix(k)))
                elif skipped(k) or k.tag in NO_TEXT or k.tag == "img":
                    continue
                elif k.tag == "math":
                    out.append(esc(math_text(k)))
                elif k.tag == "br" or k.tag in BLOCK_KINDS:
                    out.append(" ")
                    walk(k)
                    out.append(" ")
                elif k.tag == "a":
                    if squash(text_of(k)) in FURNITURE_LINKS:
                        continue
                    url = self.link(k)
                    out.append('<a href="%s">' % attr(url) if url else "")
                    walk(k)
                    out.append("</a>" if url else "")
                elif k.tag in INLINE_TAG:
                    out.append("<%s>" % INLINE_TAG[k.tag])
                    walk(k)
                    out.append("</%s>" % INLINE_TAG[k.tag])
                else:
                    walk(k)

        walk(node)
        html = re.sub(r"\s+", " ", "".join(out)).strip()
        return html if squash(re.sub(r"<[^>]+>", "", html)) else ""

    def link(self, node):
        """The address of an <a> worth keeping (http/https, tracking parameters removed), or None."""
        href = node.attrs.get("href", "").strip()
        if not href or href.startswith("#") or not squash(text_of(node)):
            return None
        try:
            url = FS.clean_url(urljoin(self.base, href), self.host)
        except ValueError:
            return None
        if url:
            self.links += 1
        return url

    # -- containers
    def container(self, node):
        for kid in node.kids:
            if isinstance(kid, str):
                self.text(kid)
                continue
            if skipped(kid) or kid.tag in NO_TEXT or kid.order in self.skip_nodes:
                continue
            t = kid.tag
            if t in HEADINGS:
                self.flush()
                self.heading(kid)
            elif t == "p":
                self.flush()
                bold = self.pseudo_heading(kid) if self.pseudo else None
                if bold:
                    self.heading(kid, plain=bold, level=self.top_level)
                else:
                    self.inline_children(kid)
                    self.flush()
            elif t == "blockquote":
                self.flush()
                self.out.append("<blockquote>")
                self.container(kid)
                self.flush()
                self.out.append("</blockquote>")
            elif t in ("ul", "ol"):
                self.flush()
                self.listing(kid)
            elif t == "pre":
                self.flush()
                self.pre(kid)
            elif t == "hr":
                self.flush()
                self.out.append("<hr/>")
            elif t == "figure":
                self.flush()
                self.figure(kid)
            elif t == "img":
                self.flush()
                self.add_picture(kid, None)
            elif t == "table":
                self.flush()
                self.table(kid)
            elif t == "br":
                self.br()
            elif t in BLOCK_KINDS or has_blocky(kid):
                self.flush()
                self.container(kid)
                self.flush()
            else:
                self.inline_node(kid)

    def pseudo_heading(self, node):
        """A paragraph that is nothing but one short bold phrase (old pages use these as headings): its text, else None."""
        kids = [k for k in node.kids if not (isinstance(k, str) and not k.strip())]
        if len(kids) != 1 or isinstance(kids[0], str) or kids[0].tag not in ("strong", "b"):
            return None
        plain = squash(text_of(kids[0]))
        if 2 <= len(plain) <= 90 and not plain.endswith((".", ":", ",", ";", "?", "!")) and \
                not find_live(kids[0], "a") and not find_live(kids[0], "img"):
            return plain
        return None

    def heading(self, node, plain=None, level=None):
        plain = plain or squash(text_of(node))
        plain = self.fix(re.sub(r"\s*(?:\[edit\]|\u00b6|#)$", "", plain).strip())
        if not plain:
            return
        norm = re.sub(r"\W+", " ", plain).strip().lower()
        if not self.title_dropped and norm == self.title:
            self.title_dropped = True              # the headline is on the title page already
            return
        if (level if level is not None else int(node.tag[1])) <= self.top_level:
            ident = "s%d" % (len(self.sections) + 1)
            self.sections.append((ident, plain))
            self.out.append('<h2 id="%s">%s</h2>' % (ident, esc(plain)))
        else:
            self.out.append("<h3>%s</h3>" % esc(plain))

    def listing(self, node):
        tag = node.tag
        self.out.append("<%s>" % tag)

        def items(n):
            for k in n.kids:
                if isinstance(k, str) or skipped(k):
                    continue
                if k.tag in ("li", "ul", "ol"):
                    yield k
                else:
                    yield from items(k)

        for kid in items(node):
            if kid.tag in ("ul", "ol"):                # a list directly inside a list: a sub-list of the item before
                self.out.append("<li>")
                self.listing(kid)
                self.out.append("</li>")
            elif has_blocky(kid):
                self.out.append("<li>")
                self.container(kid)
                self.flush()
                self.out.append("</li>")
            else:
                html = self.inline_flat(kid)
                if html:
                    self.words += len(squash(re.sub(r"<[^>]+>", "", html)).split())
                    self.chars += len(squash(re.sub(r"<[^>]+>", "", html)))
                    self.out.append("<li>%s</li>" % html)
        self.out.append("</%s>" % tag)

    def pre(self, node):
        """Code or verse: one paragraph per 30 lines, line breaks kept, indentation as non-breaking spaces."""
        lines = raw_text(node).replace("\r", "").strip("\n").split("\n")[:3000]
        if not any(l.strip() for l in lines):
            return
        for i in range(0, len(lines), 30):
            shown = []
            for ln in lines[i:i + 30]:
                ln = ln.rstrip().replace("\t", "    ")
                lead = len(ln) - len(ln.lstrip(" "))
                shown.append("\u00a0" * lead + esc(ln.lstrip(" ")))
            self.words += sum(len(l.split()) for l in lines[i:i + 30])
            self.chars += sum(len(l) for l in lines[i:i + 30])
            self.out.append("<p><code>%s</code></p>" % "<br/>".join(shown))

    def table(self, node):
        rows = table_rows(node)
        if any(len(squash(text_of(c))) > 600 for r in rows for c in r.kids if not isinstance(c, str)):
            self.container(node)                   # a page laid out with a table: the table is the page
            self.flush()
            return
        for cap in [k for k in node.kids if not isinstance(k, str) and k.tag == "caption"][:1]:
            line = squash(text_of(cap))
            if line:
                self.out.append("<p><strong>%s</strong></p>" % esc(self.fix(line)))
        for tr in rows[:1000]:
            cells = [squash(text_of(c)) for c in tr.kids if not isinstance(c, str) and c.tag in ("td", "th")]
            line = self.fix(" | ".join(c for c in cells if c))
            if line:
                self.words += len(line.split())
                self.chars += len(line)
                self.out.append("<p>%s</p>" % esc(line))
        if len(rows) > 1000:
            self.out.append("<p><em>(the table goes on; only its first 1000 rows are kept)</em></p>")

    # -- inline
    def inline_children(self, node):
        for kid in node.kids:
            if isinstance(kid, str):
                self.text(kid)
            elif not skipped(kid) and kid.tag not in NO_TEXT and kid.order not in self.skip_nodes:
                self.inline_node(kid)

    def inline_node(self, node):
        t = node.tag
        if t == "br":
            self.br()
        elif t == "img":
            cls = node.attrs.get("class", "").lower()
            if ("math-fallback" in cls or "latex" in cls) and node.attrs.get("alt", "").strip():
                self.buf.append(esc(squash(FS.tex_to_text(re.sub(r"^\{\\displaystyle\s*|\}$", "", node.attrs["alt"].strip())))))
            else:
                self.flush()
                self.add_picture(node, None)
        elif t == "math":
            self.buf.append(esc(math_text(node)))
        elif t == "a":
            if squash(text_of(node)) in FURNITURE_LINKS:
                return
            url = self.link(node)
            if url:
                self.push("a", '<a href="%s">' % attr(url))
            self.inline_children(node)
            if url:
                self.pop()
        elif t in INLINE_TAG:
            self.push(INLINE_TAG[t], "<%s>" % INLINE_TAG[t])
            self.inline_children(node)
            self.pop()
        elif has_blocky(node):
            self.flush()
            self.container(node)
            self.flush()
        else:
            self.inline_children(node)

    # -- pictures
    def figure(self, node):
        imgs = [i for i in find_live(node, "img") if i.order not in self.skip_nodes]
        caps = find_live(node, "figcaption")
        caption = self.inline_flat(caps[0]) if caps else ""
        made = []
        for n, i in enumerate(imgs):
            html = self.add_picture(i, caption if n == len(imgs) - 1 else "", emit=False)
            if html:
                made.append(html)
        self.out.extend(made)
        # whatever else the figure holds (code, a table, a quotation, text): after its pictures
        self.skip_nodes.update(i.order for i in imgs)
        self.skip_nodes.update(c.order for c in caps)
        self.container(node)
        self.flush()
        if caption and not made:
            self.out.append("<p><em>%s</em></p>" % caption)

    def add_picture(self, img, caption, emit=True):
        a = img.attrs
        if DECORATIVE.search(a.get("class", "") + " " + (a.get("src", "").rsplit("/", 1)[-1])):
            return None
        src = pick_src(a)
        if not src:
            return None
        for dim, least in (("width", self.min_w), ("height", self.min_w // 2)):
            digits = re.fullmatch(r"\s*(\d+)\s*(?:px)?", a.get(dim, ""))
            if digits and 0 < int(digits.group(1)) < least:     # (0 means "not given": Next.js writes height="0")
                return None                                     # an icon, a spacer, a tracking pixel
        try:
            url = urljoin(self.base, src.strip())
            if urlsplit(url).scheme not in ("http", "https"):
                return None
        except ValueError:
            return None
        pic = self.picture_fn(url)
        if pic is None:
            return None
        name, data, w, h = pic["show"]
        if w < self.min_w or h < self.min_w // 2:
            return None
        self.figures += 1
        self.pictures.append((name, data))
        alt = re.sub(r"\s+", " ", a.get("alt", "")).strip()
        if not alt and caption:
            alt = squash(re.sub(r"<[^>]+>", "", caption))
        tag = '<img src="images/%s" width="%d" height="%d" alt="%s"/>' % (
            name, w, h, attr(alt or "Figure %d" % self.figures))
        if pic["full"]:
            fname, fdata = pic["full"]
            self.pictures.append((fname, fdata))
            tag = '<a href="images/%s">%s</a>' % (fname, tag)
        html = "<figure>%s%s</figure>" % (tag, "<figcaption>%s</figcaption>" % caption if caption else "")
        if emit:
            self.out.append(html)
        return html

    def run(self, root):
        # the highest heading level in the article is a section; everything below it a sub-heading
        levels = [int(h.tag[1]) for k in HEADINGS for h in find_live(root, k)
                  if re.sub(r"\W+", " ", squash(text_of(h))).strip().lower() != self.title]
        self.top_level = min(levels) if levels else 2
        self.pseudo = not levels or levels == [1]          # no real section headings: bold lines stand in for them
        self.container(root)
        self.flush()
        return "\n".join(self.out)


# --------------------------------------------------------------------- main
def slug_for(url, title):
    segments = [s for s in urlsplit(url).path.split("/") if s]
    last = re.sub(r"\.(?:html?|php|aspx?)$", "", segments[-1]) if segments else ""
    if re.fullmatch(r"[A-Za-z0-9]+", last):
        last = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", last)       # YouAndYourResearch -> You-And-Your-Research
    slug = re.sub(r"[^a-z0-9]+", "-", last.lower()).strip("-")
    slug = re.sub(r"-(?:20\d{6}|\d{4}-\d{2}-\d{2})$", "", slug)             # a date at the end of the name
    if len(slug) < 3:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return (slug or "article")[:48].strip("-")


def saved_from(epub):
    """The address an EPUB made by this program was saved from (its dc:source), else None."""
    try:
        with zipfile.ZipFile(str(epub)) as z:
            opf = z.read("OEBPS/content.opf").decode("utf-8", "replace")
    except Exception:                          # noqa: BLE001 - any unreadable file counts as "not ours"
        return None
    m = re.search(r"<dc:source>(.*?)</dc:source>", opf, re.S)
    return unescape_once(m.group(1)) if m else None


def choose_file(out, slug, source, host):
    """OUTDIR/<slug>.epub, or with the site's name or a number added when another article already has that name
    (re-saving the same address overwrites its file)."""
    label = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^www\.", "", host.lower()).split(".")[0]).strip("-")
    for name in [slug, "%s-%s" % (slug, label)] + ["%s-%d" % (slug, n) for n in range(2, 10)]:
        name = name[:48].strip("-")
        if name in RESERVED:
            continue
        path = out / (name + ".epub")
        if not path.exists() or saved_from(path) == source:
            return path
    raise Fail("too many saved articles with the same name; move some of them away")


def nav_label(text):
    """build.py treats a contents entry called exactly Contents / Cover / Title page as the book's own front matter."""
    return text + " (section)" if text.strip().lower() in ("contents", "cover", "title page") else text


def lede_candidates(tree, title_node, root):
    """Pictures that come before the text inside the block that holds both the headline and the text (an
    article's lead image, above or below its headline), in page order."""
    if root is None:
        return []
    anchor = title_node
    if anchor is None:
        h1s = [h for h in find_live(tree.root, "h1") if squash(text_of(h))]
        anchor = h1s[0] if h1s else None
    if anchor is None:
        return []
    above = set()
    n = root.parent
    while n is not None:
        above.add(id(n))
        n = n.parent
    top = anchor.parent
    while top is not None and id(top) not in above:
        top = top.parent
    if top is None:
        return []
    inside = set()
    stack = [root]
    while stack:
        cur = stack.pop()
        inside.add(cur.order)
        stack.extend(k for k in cur.kids if not isinstance(k, str))
    if anchor.order in inside:
        return []                                  # the headline is part of the article block: its pictures come in the flow
    found = []

    def walk(n):
        for k in n.kids:
            if isinstance(k, str) or skipped(k) or k.tag in NO_TEXT or k.order in inside:
                continue
            if k.tag in ("figure", "img") and k.order < root.order:
                found.append(k)
                continue
            walk(k)

    walk(top)
    return found[:3]


def main():
    args, opts, argv, i = [], {}, sys.argv[1:], 0
    while i < len(argv):
        if argv[i] in ("--title", "--author") and i + 1 < len(argv):
            opts[argv[i][2:]] = one_line(argv[i + 1], 300)
            i += 2
        elif argv[i].startswith("--"):
            sys.exit("unknown option %s" % one_line(argv[i], 40))
        else:
            args.append(argv[i])
            i += 1
    if not args:
        sys.exit(__doc__)
    out = Path(args[1]) if len(args) > 1 else Path("books")

    def late(signum, frame):
        raise Deadline()

    try:
        signal.signal(signal.SIGALRM, late)
        signal.alarm(DEADLINE)
    except (AttributeError, ValueError):       # no SIGALRM here (Windows): the per-read time limits still apply
        pass
    try:
        run(args[0], out, opts.get("title"), opts.get("author"))
    except Fail as e:
        sys.exit(str(e))
    except Deadline:
        sys.exit("gave up: this took more than %d seconds" % DEADLINE)
    except RecursionError:
        sys.exit("that page is nested too deeply to read")
    except MemoryError:
        sys.exit("that page is too big to read")
    except Exception as e:                     # noqa: BLE001 - one line instead of a traceback (FA_DEBUG=1 shows it)
        if os.environ.get("FA_DEBUG"):
            raise
        sys.exit("could not read that page (%s: %s)" % (type(e).__name__, one_line(e, 150)))


def run(url, out, title_override=None, author_override=None):
    url = web_address(url)
    data, headers, final = get(url, MAX_PAGE)
    if "html" not in headers.get("Content-Type", "html").lower():
        raise Fail("that address is not a web page (%s)" % one_line(headers.get("Content-Type"), 60))
    final = web_address(final)
    check_url(final)
    page_text = decode(data, headers)
    tex = page_text.count("``") >= 3 and page_text.count("''") >= 3       # an old page written with TeX-style quotes
    tree = Tree()
    tree.feed(page_text)
    tree.close()
    del page_text
    bodies = find_all(tree.root, "body")
    body = bodies[0] if bodies else tree.root
    for b in find_all(tree.root, "base"):
        if b.attrs.get("href"):
            try:
                final_base = web_address(urljoin(final, b.attrs["href"]))
            except Fail:
                final_base = final
            break
    else:
        final_base = final

    facts = page_facts(tree, final)
    title, title_node = pick_title(tree, facts)
    if title_override:
        title = title_override
    elif tex:
        title = one_line(FS.typography(title).replace("`", "\u2018"), 300)
    root = pick_root(body)
    if root is None or len(squash(text_of(root))) < MIN_TEXT:
        raise Fail("could not find the article text on that page (it may need a login, or be built by scripts "
                   "after the page loads)")
    author = author_override or " and ".join(n.replace(",", "") for n in facts["authors"]) or facts["site"].replace(",", "")
    print("article:  %s - %s (%s)" % (one_line(title), one_line(author), one_line(facts["site"])))

    work = Path(tempfile.mkdtemp(prefix="article-"))
    try:
        counter, cache, left_out, fetched = [0], {}, [], [0]

        def picture_bytes(u, tries=3):
            data = get(u, MAX_PICTURE, tries, referer=final)[0]
            fetched[0] += len(data)
            if fetched[0] > MAX_PICTURE_TOTAL:
                raise Fail("the pictures on this page are larger than %d MB together" % (MAX_PICTURE_TOTAL // (1024 * 1024)))
            info = FS.sniff(data)
            if info and info[1] * info[2] > MAX_PIXELS:
                raise Fail("picture is %d x %d pixels" % (info[1], info[2]))
            return data

        FS.http_get = picture_bytes                  # pictures: public addresses only, size-capped

        def picture(pic_url):
            if pic_url in cache:
                return cache[pic_url]
            if counter[0] >= MAX_PICTURES:
                left_out.append(pic_url)
                return None
            counter[0] += 1
            try:
                got = FS.make_images(pic_url, counter[0], work)
            except (Fail, SystemExit) as e:
                why = str(e) if isinstance(e, Fail) else (str(e.code) if isinstance(e.code, str) else "unusable")
                print("  note: picture left out (%s): %s" % (one_line(pic_url, 100), one_line(why, 150)))
                got = None
            cache[pic_url] = got
            return got

        conv = Convert(final_base, picture, title)
        conv.tex = tex
        conv.min_w = 300                             # a lead picture is a real picture, not an avatar or a logo
        for cand in lede_candidates(tree, title_node, root):
            before = len(conv.out)
            if cand.tag == "figure":
                conv.figure(cand)
            else:
                conv.add_picture(cand, None)
            if len(conv.out) > before:
                break
        conv.min_w = 100
        conv.skip_nodes.clear()
        body_html = conv.run(root)
        if conv.chars < 300:
            raise Fail("could not find the article text on that page (only %d characters came out)" % conv.chars)
        print("text:     %d words, %d figures, %d links, %d sections" % (conv.words, conv.figures, conv.links, len(conv.sections)))
        if left_out:
            print("  note: %d pictures after the first %d were left out" % (len(left_out), MAX_PICTURES))

        today = date.today()
        fetched_s = FS.nice_date(today.isoformat())
        published = FS.nice_date(facts["date"]) if facts["date"] else None
        source = clean_source(facts["canonical"])
        rights = ("Saved from %s on %s for personal reading. The text and pictures belong to their authors and to %s."
                  % (source, fetched_s, facts["site"]))
        sub = facts["subtitle"].strip()
        norm = lambda s: re.sub(r"\W+", " ", s).strip().lower()           # noqa: E731
        first_text = norm(re.sub(r"<[^>]+>", " ", body_html)[:1500])
        if sub and (norm(sub) in norm(title) or sub.endswith(("\u2026", "...")) or norm(sub)[:60] in first_text):
            sub = ""                                  # an automatic excerpt of the text itself
        title_body = ("<h1>%s</h1>\n%s<p>%s</p>\n<p>%s</p>\n<p><a href=\"%s\">The original article</a></p>\n<p>%s</p>\n<hr/>"
                      % (esc(title), "<p><em>%s</em></p>\n" % esc(sub) if sub else "", esc(author),
                         esc(("Published %s in %s." % (published, facts["site"])) if published else "From %s." % facts["site"]),
                         attr(source), esc(rights)))
        docs = [("title.xhtml", title, title_body), ("post.xhtml", title, body_html)]
        nav_entries = [("post.xhtml", nav_label(title), [("post.xhtml#" + i, nav_label(t)) for i, t in conv.sections])]
        meta = {"title": title, "author": author, "date": facts["date"] or today.isoformat(), "source": source,
                "rights": rights}
        out.mkdir(parents=True, exist_ok=True)
        epub = choose_file(out, slug_for(final, title), source, urlsplit(final).hostname or "")
        FS.build_epub(epub, "web-" + epub.stem, meta, docs, nav_entries, dict(conv.pictures))
        print("wrote %s  %d bytes, %d picture files" % (epub, epub.stat().st_size, len(dict(conv.pictures))))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
