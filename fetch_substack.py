#!/usr/bin/env python3
"""Package one Substack post - its text, images, links and the reader comments - as a small
EPUB for build.py (which needs --web to keep the images and links; ./treadmill sets that from
books/library.json).

usage: python3 -I fetch_substack.py POST-URL [OUTDIR]       (default OUTDIR: books)
       e.g. python3 -I fetch_substack.py https://aleximas.substack.com/p/what-will-be-scarce

Makes OUTDIR/<post-slug>.epub. It reads the publication's public JSON API (the post, and its
comment tree), downloads the post's images (made at most 640 px wide with macOS `sips`, or
ImageMagick on a server, when one is there; the full-size original is kept for a "tap to enlarge" link) and writes it all out as
plain XHTML. Free posts only. Personal reading copy: the text belongs to its author and the
comments to their writers.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from datetime import date
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

UA = "Mozilla/5.0 (compatible; treadmill-reader/1.0; personal reading copy)"
MAX_W = 640          # widest picture shown in the page (the original stays one tap away)
MAX_FULL = 1600      # the enlarged version is the original, made no wider than this
MAX_DEPTH = 4        # replies deeper than this are drawn at this indent (their "replying to" line says whose)


def http_get(url, tries=3):
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:            # noqa: BLE001 - report the last one
            last = e
    sys.exit("could not fetch %s: %s" % (url, last))


# ------------------------------------------------------------------ pictures
def sniff(data):
    """(extension, width, height) of a PNG / JPEG / GIF, from its header; None for anything else."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        return "png", int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif", int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            size = int.from_bytes(data[i + 2:i + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                return "jpg", int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
            i += 2 + size
    return None


def sips(*args):
    return subprocess.run(["sips"] + list(args), capture_output=True, text=True)


def _tool():
    """The program that resizes pictures: macOS sips, else ImageMagick; None when there is neither (pictures then
    stay as they are)."""
    if shutil.which("sips"):
        return "sips"
    return next((t for t in ("magick", "convert") if shutil.which(t)), None)


def resample(src, dst, width):
    """dst = src made at most `width` px wide (never enlarged)."""
    if _tool() == "sips":
        return sips("--resampleWidth", str(width), str(src), "--out", str(dst))
    return subprocess.run([_tool(), str(src), "-resize", "%dx>" % width, str(dst)], capture_output=True, text=True)


def to_png(src, dst):
    if _tool() == "sips":
        return sips("-s", "format", "png", str(src), "--out", str(dst))
    return subprocess.run([_tool(), str(src), str(dst)], capture_output=True, text=True)


def make_images(url, n, work):
    """Download picture n. Returns {"show": (name, bytes, w, h), "full": (name, bytes) or None}."""
    data = http_get(url)
    info = sniff(data)
    if info is None:                       # e.g. WebP: old browsers cannot show it, so convert
        if not _tool():
            sys.exit("picture %s is not PNG/JPEG/GIF and neither `sips` nor ImageMagick is available to convert it" % url)
        src, dst = work / ("in%d" % n), work / ("conv%d.png" % n)
        src.write_bytes(data)
        r = to_png(src, dst)
        if r.returncode or not dst.exists():
            sys.exit("could not convert %s: %s" % (url, r.stderr.strip()))
        data = dst.read_bytes()
        info = sniff(data)
    ext, w, h = info
    full = None
    if w > MAX_FULL and _tool():     # huge originals: keep them detailed but not enormous
        big, dst = work / ("orig%d.%s" % (n, ext)), work / ("cap%d.%s" % (n, ext))
        big.write_bytes(data)
        r = resample(big, dst, MAX_FULL)
        capped = sniff(dst.read_bytes()) if dst.exists() else None
        if r.returncode == 0 and capped and capped[1] <= MAX_FULL:
            data, (ext, w, h) = dst.read_bytes(), capped
    if w > MAX_W and _tool():
        src, dst = work / ("big%d.%s" % (n, ext)), work / ("small%d.%s" % (n, ext))
        src.write_bytes(data)
        r = resample(src, dst, MAX_W)
        small = sniff(dst.read_bytes()) if dst.exists() else None
        if r.returncode == 0 and small and small[1] <= MAX_W:
            full = ("fig%d-full.%s" % (n, ext), data)
            data, (ext, w, h) = dst.read_bytes(), small
    return {"show": ("fig%d.%s" % (n, ext), data, w, h), "full": full}


# -------------------------------------------------------------- text helpers
def clean_url(href, host):
    """A link worth keeping: http(s) only, tracking parameters (utm_*) removed. None otherwise."""
    href = (href or "").strip()
    if href.startswith("/") and not href.startswith("//"):
        href = "https://" + host + href
    parts = urlsplit(href)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                       if not k.lower().startswith("utm_")])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def typography(text):
    """The author's TeX-style quotes and dashes (``like this'' and ---) as real punctuation."""
    return (text.replace("``", "\u201c").replace("\u2019\u2019", "\u201d").replace("''", "\u201d")
                .replace("---", "\u2014"))


XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def esc(text):
    return escape(XML_BAD.sub("", text), quote=False)


def attr(text):
    return escape(XML_BAD.sub("", text), quote=True)


def tex_to_text(tex):
    """The little formulas Substack renders with LaTeX, as plain text (Y = k0(P) / (1 - AMPC(sL)))."""
    greek = {"alpha": "\u03b1", "beta": "\u03b2", "gamma": "\u03b3", "delta": "\u03b4", "epsilon": "\u03b5",
             "kappa": "\u03ba", "lambda": "\u03bb", "mu": "\u03bc", "pi": "\u03c0", "rho": "\u03c1",
             "sigma": "\u03c3", "theta": "\u03b8", "omega": "\u03c9", "phi": "\u03c6", "tau": "\u03c4",
             "times": "\u00d7", "cdot": "\u00b7", "le": "\u2264", "ge": "\u2265", "infty": "\u221e"}

    def group(x):                                                # (x) unless x is one plain term
        x = x.strip()
        return x if re.fullmatch(r"[\w\u0370-\u03ff]+(?:_\w+)?(?:\([^()]*\))?", x) else "(%s)" % x

    t = re.sub(r"\\([A-Za-z]+)", lambda m: greek.get(m.group(1), m.group(0)), tex.strip())
    for _ in range(5):                                           # \frac{a}{b} -> a / (b)
        t = re.sub(r"\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
                   lambda m: "%s / %s" % (group(m.group(1)), group(m.group(2))), t)
        t = re.sub(r"\\(?:mathrm|text|mathbf|mathit|operatorname)\s*\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"\\([A-Za-z]+)", r"\1", t)
    t = re.sub(r"_\{([^{}]*)\}", r"_\1", t)
    t = re.sub(r"\^\{([^{}]*)\}", r"^\1", t)
    t = t.replace("{", "").replace("}", "")
    return " ".join(t.split())


# ------------------------------------------------------------- article HTML
class Article(HTMLParser):
    """Substack's post HTML -> plain XHTML: paragraphs, headings, quotes, lists, links, footnotes,
    figures (pictures downloaded), tweets (as a quotation) and formulas (as text)."""

    SKIP = {"script", "style", "button", "svg", "noscript", "iframe", "form"}

    def __init__(self, host, picture):
        super().__init__(convert_charrefs=True)
        self.host, self.picture = host, picture      # picture(url) -> dict from make_images
        self.out = []                                # active output buffer
        self.bufs = []                               # buffers waiting underneath
        self.text = []
        self.skip = 0
        self.special = None                          # a div handled as a unit
        self.sections = []                           # (id, text) of the sub-headings
        self.footnotes = []                          # (n, html)
        self.figures = 0
        self.head = None                             # [tag, id, start index] while inside a heading
        self.links = 0
        self.pictures = []                           # (name, bytes) to put in the EPUB

    # -- plumbing
    def flush(self):
        if self.text:
            t = "".join(self.text)
            self.text = []
            if not self.skip:
                self.out.append(esc(typography(t)))

    def push(self):
        self.bufs.append(self.out)
        self.out = []

    def pop(self):
        html, self.out = "".join(self.out), self.bufs.pop()
        return html

    def handle_data(self, data):
        if self.special is not None and not self.special.get("text"):
            return
        self.text.append(data)

    # -- specials: a div that is turned into something else as a whole
    def begin_special(self, kind, a):
        self.special = {"kind": kind, "depth": 1, "attrs": a}
        if kind == "figure":
            self.special.update(img=None, src=None, w=None, caption=None, in_cap=False)
        elif kind == "footnote":
            self.special.update(n=None, skipping=False, text=True)
            self.push()

    def special_start(self, tag, a):
        sp = self.special
        if tag == "div":
            sp["depth"] += 1
        if sp["kind"] == "figure":
            if tag == "img" and not sp["img"]:
                sp["img"] = a
                try:
                    meta = json.loads(a.get("data-attrs", "{}"))
                except ValueError:
                    meta = {}
                sp["src"] = meta.get("src") or a.get("src")
            elif tag == "figcaption":
                sp["in_cap"] = True
                sp["text"] = True
                self.push()
            elif sp["in_cap"]:
                self.start(tag, a, from_special=True)
        elif sp["kind"] == "footnote":
            if tag == "a" and "footnote-number" in a.get("class", ""):
                m = re.search(r"footnote-(\d+)", a.get("id", ""))
                sp["n"] = int(m.group(1)) if m else len(self.footnotes) + 1
                sp["skipping"] = True
                self.flush()
                sp["text"] = False
            elif not sp["skipping"]:
                self.start(tag, a, from_special=True)

    def special_end(self, tag):
        sp = self.special
        self.flush()
        if sp["kind"] == "figure" and tag == "figcaption":
            sp["caption"] = self.pop().strip()
            sp["in_cap"] = False
            sp["text"] = False
        elif sp["kind"] == "figure" and sp["in_cap"]:
            self.end(tag, from_special=True)
        elif sp["kind"] == "footnote":
            if sp["skipping"] and tag == "a":
                sp["skipping"] = False
                sp["text"] = True
            elif not sp["skipping"] and tag != "div":
                self.end(tag, from_special=True)
        if tag == "div":
            sp["depth"] -= 1
            if sp["depth"] == 0:
                self.finish_special()

    def finish_special(self):
        sp, self.special = self.special, None
        kind, a = sp["kind"], sp["attrs"]
        if kind == "figure":
            if not sp["src"]:
                return
            self.figures += 1
            pic = self.picture(sp["src"])
            name, data, w, h = pic["show"]
            self.pictures.append((name, data))
            caption = sp["caption"] or ""
            alt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", caption)).strip() or "Figure %d" % self.figures
            img = '<img src="images/%s" width="%d" height="%d" alt="%s"/>' % (name, w, h, attr(unescape(alt)))
            if pic["full"]:
                fname, fdata = pic["full"]
                self.pictures.append((fname, fdata))
                img = '<a href="images/%s">%s</a>' % (fname, img)
            self.out.append("<figure>%s%s</figure>" % (
                img, "<figcaption>%s</figcaption>" % caption if caption else ""))
        elif kind == "footnote":
            body = self.pop()
            body = body.replace("<p></p>", "").strip()
            self.footnotes.append((sp["n"] or len(self.footnotes) + 1, body))
        elif kind == "tweet":
            self.out.append(self.tweet(a))
        elif kind == "latex":
            try:
                expr = json.loads(a.get("data-attrs", "{}")).get("persistentExpression", "")
            except ValueError:
                expr = ""
            if expr.strip():
                self.out.append('<p style="text-align:center"><em>%s</em></p>' % esc(tex_to_text(expr)))

    def tweet(self, a):
        try:
            d = json.loads(a.get("data-attrs", "{}"))
        except ValueError:
            return ""
        url = clean_url(re.sub(r"\?.*$", "", d.get("url", "")), self.host)
        who = "<strong>%s</strong> (@%s) on X" % (esc(d.get("name", "")), esc(d.get("username", "")))
        when = ""
        if d.get("date"):
            when = ", " + nice_date(d["date"])
        text = typography(d.get("full_text", "")).strip()
        if text and text[-1] not in ".!?\"')\u201d\u2019":
            text += "\u2026"                                 # the embed carries a shortened text
        paras = "".join("<p>%s</p>" % esc(p.strip()) for p in re.split(r"\n\s*\n|\n", text) if p.strip())
        q = d.get("quoted_tweet")
        quoted = ""
        if q:
            quoted = "<p><em>Quoting %s (@%s):</em> %s</p>" % (
                esc(q.get("name", "")), esc(q.get("username", "")),
                esc(" ".join(typography(q.get("full_text", "")).split())))
        link = '<p><a href="%s">The post on X</a></p>' % attr(url) if url else ""
        self.links += 1 if url else 0
        return "<blockquote><p>%s%s:</p>%s%s%s</blockquote>" % (who, esc(when), paras, quoted, link)

    # -- tags
    def handle_starttag(self, tag, attrs):
        self.flush()
        a = dict(attrs)
        cls = a.get("class", "")
        if self.special is not None:
            self.special_start(tag, a)
            return
        if tag in self.SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "div":
            if "captioned-image-container" in cls:
                self.begin_special("figure", a)
            elif "twitter-embed" in cls:
                self.begin_special("tweet", a)
            elif "latex-rendered" in cls:
                self.begin_special("latex", a)
            elif cls.split()[:1] == ["footnote"] or "footnote" in cls.split():
                self.begin_special("footnote", a)
            return
        self.start(tag, a)

    def start(self, tag, a, from_special=False):
        if tag in ("p", "blockquote", "ul", "ol", "li", "em", "strong", "sup", "sub", "code", "hr", "br"):
            self.out.append({"hr": "<hr/>", "br": "<br/>"}.get(tag, "<%s>" % tag))
        elif tag == "i":
            self.out.append("<em>")
        elif tag == "b":
            self.out.append("<strong>")
        elif re.fullmatch(r"h[1-6]", tag):
            self.head = [int(tag[1]), len(self.out)]
            self.out.append("")
        elif tag == "a":
            href = a.get("href", "")
            if "footnote-anchor" in a.get("class", ""):
                self.out.append('<sup><a id="%s" href="%s">' % (attr(a.get("id", "")), attr(href)))
            elif href.startswith("#"):
                self.out.append("<a href=\"%s\">" % attr(href))
            else:
                url = clean_url(href, self.host)
                if url:
                    self.links += 1
                    self.out.append('<a href="%s">' % attr(url))
                else:
                    self.out.append("<a>")                   # a link we cannot keep: marker, removed below
        # anything else (span, section, div...) is transparent

    def handle_endtag(self, tag):
        self.flush()
        if self.special is not None:
            self.special_end(tag)
            return
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        self.end(tag)

    def end(self, tag, from_special=False):
        if tag in ("p", "blockquote", "ul", "ol", "li", "em", "strong", "sup", "sub", "code"):
            self.out.append("</%s>" % tag)
        elif tag == "i":
            self.out.append("</em>")
        elif tag == "b":
            self.out.append("</strong>")
        elif re.fullmatch(r"h[1-6]", tag) and self.head:
            level, at = self.head
            self.head = None
            inner = "".join(self.out[at + 1:])
            plain = " ".join(re.sub(r"<[^>]+>", "", inner).split())
            plain = unescape(plain)
            if not plain:
                del self.out[at:]
                return
            tagname, idattr = ("h2", ' id="s%d"' % (len(self.sections) + 1)) if level <= 3 else ("h3", "")
            if tagname == "h2":
                self.sections.append(("s%d" % (len(self.sections) + 1), plain))
            self.out[at:] = ["<%s%s>%s</%s>" % (tagname, idattr, inner, tagname)]
        elif tag == "a":
            self.out.append("</a></sup>" if self._in_footnote_anchor() else "</a>")

    def _in_footnote_anchor(self):
        # the opening tag for a footnote anchor was written as <sup><a ...>: find the latest <a
        for chunk in reversed(self.out):
            if chunk.startswith("<sup><a "):
                return True
            if chunk.startswith("<a ") or chunk == "<a>":
                return False
        return False

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in ("br", "hr", "img", "source", "meta", "link", "input"):
            self.handle_endtag(tag)
        elif self.special is not None and tag == "div":
            pass

    def result(self):
        self.flush()
        html = "".join(self.out)
        html = re.sub(r"<a>(.*?)</a>", r"\1", html, flags=re.S)        # links dropped: text stays
        html = re.sub(r"<p>\s*</p>", "", html)
        return html


def nice_date(iso):
    y, m, d = (int(x) for x in iso[:10].split("-"))
    return "%s %d, %d" % (["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m - 1], d, y)


# ----------------------------------------------------------------- comments
def inline(node, host, counter):
    """Rich-text (ProseMirror) inline nodes of a comment -> XHTML."""
    kind = node.get("type")
    if kind == "text":
        s = esc(node.get("text", ""))
        for mark in node.get("marks", []) or []:
            t = mark.get("type")
            if t == "link":
                url = clean_url((mark.get("attrs") or {}).get("href"), host)
                if url:
                    s = '<a href="%s">%s</a>' % (attr(url), s)
                    counter["links"] += 1
            elif t in ("bold", "strong"):
                s = "<strong>%s</strong>" % s
            elif t in ("italic", "em"):
                s = "<em>%s</em>" % s
            elif t == "code":
                s = "<code>%s</code>" % s
            elif t not in ("strike", "underline"):
                raise ValueError("mark " + str(t))
        return s
    if kind in ("hard_break", "hardBreak"):
        return "<br/>"
    if kind == "mention":
        return esc("@" + ((node.get("attrs") or {}).get("label") or (node.get("attrs") or {}).get("name") or ""))
    raise ValueError("inline " + str(kind))


def comment_paragraphs(c, host, counter):
    """The comment's text as a list of XHTML paragraph bodies."""
    body_json = c.get("body_json")
    if isinstance(body_json, str):
        try:
            body_json = json.loads(body_json)
        except ValueError:
            body_json = None
    out = []
    try:
        if not isinstance(body_json, dict):
            raise ValueError("no body_json")
        for node in body_json.get("content", []):
            kind = node.get("type")
            if kind == "paragraph":
                html = "".join(inline(n, host, counter) for n in node.get("content", []) or [])
                if html.strip():
                    out.append(html)
            elif kind in ("bulletList", "orderedList"):
                for k, item in enumerate(node.get("content", []), 1):
                    for p in item.get("content", []):
                        html = "".join(inline(n, host, counter) for n in p.get("content", []) or [])
                        out.append(("%d. " % k if kind == "orderedList" else "\u2022 ") + html)
            elif kind == "blockquote":
                for p in node.get("content", []):
                    html = "".join(inline(n, host, counter) for n in p.get("content", []) or [])
                    out.append("<em>%s</em>" % html if html else "")
            else:
                raise ValueError("block " + str(kind))
    except ValueError as e:
        body = c.get("body") or ""
        if body.strip():
            print("  note: comment %s uses %s; kept as plain text" % (c.get("id"), e))
        out = [esc(p.strip()) for p in re.split(r"\n\s*\n|\n", body) if p.strip()]
        if not out:                              # a deleted comment still holds its replies in place
            out = ["[deleted]"]
    return out or [""]


def flatten(comments, parent=None, depth=0, acc=None):
    acc = [] if acc is None else acc
    for c in comments:
        acc.append((depth, parent, c))
        flatten(c.get("children") or [], c, depth + 1, acc)
    return acc


def comments_xhtml(comments, host):
    flat = flatten(comments)
    counter = {"links": 0}
    chunks = []
    for depth, parent, c in flat:
        name = c.get("name") or "Someone"
        meta = []
        if parent is not None:
            meta.append("replying to " + (parent.get("name") or "someone"))
        if c.get("date"):
            meta.append(nice_date(c["date"]))
        likes = c.get("reaction_count") or 0
        if likes:
            meta.append("%d like%s" % (likes, "" if likes == 1 else "s"))
        is_author = bool((c.get("metadata") or {}).get("is_author")) if isinstance(c.get("metadata"), dict) else False
        head = "<strong>%s</strong>%s <em>%s</em>" % (esc(name), " (the author)" if is_author else "", esc(" \u00b7 ".join(meta)))
        paras = comment_paragraphs(c, host, counter)
        cls = ' class="cm-%d"' % min(depth, MAX_DEPTH)
        chunks.append("<p%s>%s<br/>%s</p>" % (cls, head, paras[0]))
        chunks.extend("<p%s>%s</p>" % (cls, p) for p in paras[1:])
    return "\n".join(chunks), len(flat), counter["links"]


# --------------------------------------------------------------------- EPUB
def build_epub(path, ident, meta, docs, nav_entries, images):
    """docs: [(file, label, body)]; nav_entries: [(file#frag, label, [(file#frag, label)])]; images: {name: bytes}."""
    ns = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'

    def doc(label, body):
        return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html %s>\n<head><title>%s</title></head>\n'
                '<body>\n%s\n</body>\n</html>\n' % (ns, esc(label), body))

    toc = []
    for href, label, subs in nav_entries:
        entry = '<li><a href="%s">%s</a>' % (attr(href), esc(label))
        if subs:
            entry += "<ol>" + "".join('<li><a href="%s">%s</a></li>' % (attr(h), esc(t)) for h, t in subs) + "</ol>"
        toc.append(entry + "</li>")
    nav = doc("Contents", '<nav epub:type="toc"><h1>Contents</h1><ol>%s</ol></nav>' % "".join(toc))

    mime = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif"}
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine = []
    for n, (fname, _label, _body) in enumerate(docs):
        manifest.append('<item id="d%d" href="%s" media-type="application/xhtml+xml"/>' % (n, fname))
        spine.append('<itemref idref="d%d"/>' % n)
    for n, name in enumerate(sorted(images)):
        manifest.append('<item id="img%d" href="images/%s" media-type="%s"/>' % (n, name, mime[name.rsplit(".", 1)[1]]))
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">\n'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
           '<dc:identifier id="id">%s</dc:identifier>\n<dc:title>%s</dc:title>\n<dc:creator>%s</dc:creator>\n'
           '<dc:language>en</dc:language>\n<dc:date>%s</dc:date>\n<dc:source>%s</dc:source>\n<dc:rights>%s</dc:rights>\n'
           '</metadata>\n<manifest>\n%s\n</manifest>\n<spine>\n%s\n</spine>\n</package>\n' % (
               esc(ident), esc(meta["title"]), esc(meta["author"]), esc(meta["date"]), esc(meta["source"]),
               esc(meta["rights"]), "\n".join(manifest), "\n".join(spine)))
    container = ('<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
                 '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
                 '</rootfiles>\n</container>\n')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", nav, compress_type=zipfile.ZIP_DEFLATED)
        for fname, label, body in docs:
            z.writestr("OEBPS/" + fname, doc(label, body), compress_type=zipfile.ZIP_DEFLATED)
        for name, data in images.items():
            z.writestr("OEBPS/images/" + name, data, compress_type=zipfile.ZIP_STORED)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    m = re.fullmatch(r"https?://([A-Za-z0-9.-]+)/p/([A-Za-z0-9-]+)/?(?:[?#].*)?", args[0])
    if not m:
        sys.exit("expected a post address like https://NAME.substack.com/p/SLUG, got %r" % args[0])
    host, slug = m.group(1).lower(), m.group(2).lower()
    out = Path(args[1]) if len(args) > 1 else Path("books")
    out.mkdir(parents=True, exist_ok=True)
    base = "https://" + host

    post = json.loads(http_get("%s/api/v1/posts/%s" % (base, slug)))
    if post.get("audience") != "everyone" or not post.get("body_html"):
        sys.exit("this post is not free to read (audience: %s): only free posts can be saved" % post.get("audience"))
    title = post["title"].strip()
    author = ", ".join(b["name"] for b in post.get("publishedBylines", [])) or host
    print("post:     %s - %s (%s words)" % (title, author, post.get("wordcount")))

    work = Path(tempfile.mkdtemp(prefix="substack-"))
    try:
        counter = [0]

        def picture(url):
            counter[0] += 1
            return make_images(url, counter[0], work)

        art = Article(host, picture)
        art.feed(post["body_html"])
        art.close()
        body = art.result()
        print("article:  %d figures, %d links, %d sections, %d footnotes" % (
            art.figures, art.links, len(art.sections), len(art.footnotes)))
        if art.footnotes:
            notes = ['<h2 id="notes">Notes</h2>']
            for n, html in sorted(art.footnotes):
                html = re.sub(r"^<p>", '<p id="footnote-%d"><a href="#footnote-anchor-%d">%d.</a> ' % (n, n, n), html, count=1)
                if 'id="footnote-%d"' % n not in html:
                    html = '<p id="footnote-%d"><a href="#footnote-anchor-%d">%d.</a> %s</p>' % (n, n, n, html)
                notes.append(html)
            body += "\n" + "\n".join(notes)

        cdata = json.loads(http_get("%s/api/v1/post/%d/comments?token=&all_comments=true&sort=best_first" % (base, post["id"])))
        comments_html, n_comments, c_links = comments_xhtml(cdata.get("comments", []), host)
        want = post.get("comment_count")
        print("comments: %d (the post says %s), %d links" % (n_comments, want, c_links))

        published = nice_date(post["post_date"])
        fetched = date.today()
        fetched_s = nice_date(fetched.isoformat())
        source = post.get("canonical_url") or "%s/p/%s" % (base, slug)
        rights = ("\u00a9 %s. Saved from %s on %s for personal reading; comments belong to their writers." % (
            author, source, fetched_s))
        sub = (post.get("subtitle") or "").strip()
        title_body = ("<h1>%s</h1>\n%s<p>%s</p>\n<p>Published %s on Substack.</p>\n<p><a href=\"%s\">The original post</a></p>\n<p>%s</p>\n<hr/>"
                      % (esc(title), "<p><em>%s</em></p>\n" % esc(sub) if sub else "", esc(author), esc(published),
                         attr(source), esc(rights)))
        intro = ("<p>%d comments (replies are indented under what they answer; the best-liked comments come first). "
                 "As they stood on %s.</p>\n" % (n_comments, fetched_s))
        docs = [("title.xhtml", title, title_body),
                ("post.xhtml", title, body),
                ("comments.xhtml", "Comments", '<h1 id="comments">Comments (%d)</h1>\n%s%s' % (n_comments, intro, comments_html))]
        subs = [("post.xhtml#" + i, t) for i, t in art.sections]
        if art.footnotes:
            subs.append(("post.xhtml#notes", "Notes"))
        nav_entries = [("post.xhtml", title, subs), ("comments.xhtml#comments", "Comments (%d)" % n_comments, [])]
        images = dict(art.pictures)
        meta = {"title": title, "author": author, "date": post["post_date"][:10], "source": source, "rights": rights}
        epub = out / (slug[:48] + ".epub")
        build_epub(epub, "substack-" + slug, meta, docs, nav_entries, images)
        print("wrote %s  %d bytes, %d picture files" % (epub, epub.stat().st_size, len(images)))
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
