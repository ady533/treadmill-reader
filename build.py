#!/usr/bin/env python3
"""Convert an EPUB into small, script-optional HTML 4 pages for ancient browsers.

usage: python3 -I build.py BOOK.epub SITE/BOOK-ID [--id BOOK-ID] [--chars N]
                           [--title T] [--author A] [--note TEXT] [--web]

The reader serves a whole library: SITE/ holds one folder per book (SITE/BOOK-ID/
with index.html, pNNN.html and book.json) plus the shared style.css / reader.js
that are written into SITE/ (the parent of the book folder).

- Output is pure ASCII (non-ASCII becomes numeric character references), so it
  never depends on the browser guessing the charset right.
- No images, no external links, one CSS file, one tiny ES3 JS file (optional).
  With --web (an article saved from the web): pictures are kept (copied into BOOK/img/, and a link
  around a picture to a bigger file works), so are plain http(s) links, <figcaption>s, and
  <p class="cm-N"> paragraphs (reader comments, indented N levels).
- Each page is ~N characters; flip with big Prev/Next buttons.
"""
import argparse
import json
import re
import sys
import posixpath
import shutil
import unicodedata
import zipfile
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

TARGET = 2400
LIST_SPLIT = 3500   # lists with more text than this are cut into several blocks

VOID = {"br", "hr", "img", "meta", "link", "input", "image", "area", "base",
        "col", "param", "source", "wbr", "path"}
SKIP = {"head", "svg", "nav", "script", "style", "title", "figure"}
BLOCK_TOP = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "dl",
             "blockquote", "table", "pre"}
INNER = BLOCK_TOP | {"li", "dt", "dd", "tr", "td", "th", "tbody", "thead",
                     "tfoot", "caption"}
INLINE = {"em", "i", "strong", "b", "sup", "sub", "cite", "code", "tt",
          "small", "u"}
WRAP_FLAG_TAGS = {"p", "li", "blockquote"}
EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.I)
# a speaker cell: epub:type token exactly "z3998:persona" (not z3998:personal-name)
DRAMA_CELL = re.compile(r'epub:type="(?:[^"]*\s)?z3998:persona(?:\s[^"]*)?"')
TOKEN = re.compile(r"\x00([^\x01\x00]*)\x01([^\x00]*)\x00")
WEB_LINK = re.compile(r"^https?://[^\s]+$", re.I)
IMAGE_EXT = ("png", "jpg", "jpeg", "gif")
IMG_WEIGHT = 700    # a picture counts as this many characters of text when pages are filled


def sniff(data):
    """(width, height) of a PNG / JPEG / GIF from its header, or None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) > 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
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
                return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
            i += 2 + size
    return None


def web_href(url):
    """An http(s) address safe to put in an href: ASCII only, quotes and angle brackets escaped."""
    out = []
    for ch in url.strip():
        if 33 <= ord(ch) < 127 and ch not in '"<>\\^`{|}':
            out.append(ch)
        else:
            out.extend("%%%02X" % b for b in ch.encode("utf-8"))
    return "".join(out).replace("&", "&amp;")


def enc(s):
    """Escape for HTML and turn everything non-ASCII into numeric refs."""
    # glyphs old font stacks lack: the "return arrow" of endnote back-links (plain word instead)
    # and emoji-style variation selectors
    s = s.replace("\u21a9", "[back]").replace("\ufe0e", "").replace("\ufe0f", "")
    for bad in ("​", "﻿", "⁠"):
        s = s.replace(bad, "")
    for sp in (" ", " ", " ", " ", " "):
        s = s.replace(sp, " ")
    out = []
    for ch in s:
        o = ord(ch)
        if ch == "&":
            out.append("&amp;")
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        elif o == 0xA0:
            out.append("&nbsp;")
        elif 0x1D400 <= o <= 0x1D7FF:   # maths letters (astral plane) -> plain letters
            out.extend(c if ord(c) < 128 else "&#%d;" % ord(c) for c in unicodedata.normalize("NFKC", ch))
        elif o < 128:
            out.append(ch)
        else:
            out.append("&#%d;" % o)
    return "".join(out)


def load_cast(path):
    """books/<book>.cast.json -> {"groups", "characters", "by_name"} (names matched in lower case)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    by_name = {}
    for ch in data["characters"]:
        for n in list(ch["names"]) + list(ch.get("aliases", [])):
            by_name[n.strip().lower()] = ch
    data["by_name"] = by_name
    return data


def chip(cast, name, tip=True):
    """A character's name as a coloured chip with its symbol; with a card that appears on hover
    or tap ("who is this, in relation to the main characters"). None if the name is unknown."""
    ch = cast["by_name"].get(name.strip().lower())
    if not ch:
        return None
    label = enc(name.strip())
    card = ('<span class="tip"><span class="tn">%s</span>%s</span>' % (label, enc(ch["about"]))) if tip else ""
    return ('<b class="who" style="background:%s">%s&nbsp;%s%s</b>'
            % (ch["color"], ch["symbol"], label, card))


def same_text(original_html, modern):
    """True when the modern line adds nothing: the same words once case, punctuation, hyphens and
    markup are ignored ("To-morrow," == "Tomorrow")."""
    def words(t):
        t = unescape(re.sub(r"<[^>]+>", " ", t)).lower().replace("\u2019", "'")
        return re.sub(r"[^a-z0-9]+", "", t)
    return words(original_html) == words(modern)


def enc_inline(s):
    """Text with only the original's own inline tags (<i> stage directions, <b> names, <em>) kept."""
    return "".join(x if re.fullmatch(r"</?(?:i|b|em)>", x) else enc(x) for x in re.split(r"(</?(?:i|b|em)>)", s))


def anchor_name(docidx, raw_id):
    return "d%d_%s" % (docidx, re.sub(r"[^A-Za-z0-9_.:-]", "_", raw_id))


# ---------------------------------------------------------------- CSS classes
def parse_css(text):
    """Classes that mean italic / bold / sup / sub. Only plain selectors count
    (".x", "p.x", lists of those): "hgroup > p.x" or "p.x:first-child" style only part
    of the book, so they must not turn every ".x" into bold."""
    italic, bold, sup, sub = set(), set(), set(), set()
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^}]*)\}", text):
        names = set()
        for sel in m.group(1).split(","):
            sm = re.fullmatch(r"\s*[A-Za-z0-9]*\.([A-Za-z0-9_-]+)\s*", sel)
            if sm:
                names.add(sm.group(1))
        if not names:
            continue
        body = m.group(2).lower()
        fs = re.search(r"font-size:\s*([\d.]+)em", body)
        big = bool(fs and float(fs.group(1)) > 1.05)  # drop caps etc.
        for name in names:
            if re.search(r"font-style:\s*italic", body):
                italic.add(name)
            if re.search(r"font-weight:\s*(bold|[6-9]00)", body) and not big:
                bold.add(name)
            if re.search(r"vertical-align:\s*super", body):
                sup.add(name)
            if re.search(r"vertical-align:\s*sub\b", body):
                sub.add(name)
    return {"italic": italic, "bold": bold, "sup": sup, "sub": sub}


def class_wrap(classes, styles):
    """Return (open, close) tags implied by CSS classes."""
    o, c = "", ""
    for key, tag in (("sup", "sup"), ("sub", "sub"), ("bold", "b"), ("italic", "i")):
        if any(cl in styles[key] for cl in classes):
            o += "<%s>" % tag
            c = "</%s>" % tag + c
    return o, c


# ----------------------------------------------------------------- OPF / NAV
class OpfParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.manifest, self.spine = {}, []
        self.title, self.authors = "", []
        self._in = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "item" and "id" in a and "href" in a:
            self.manifest[a["id"]] = (a["href"], a.get("media-type", ""))
        elif tag == "itemref" and "idref" in a:
            self.spine.append(a["idref"])
        elif tag in ("dc:title", "dc:creator"):
            self._in = tag

    def handle_endtag(self, tag):
        self._in = None

    def handle_data(self, data):
        if self._in == "dc:title" and not self.title:
            self.title = data.strip()
        elif self._in == "dc:creator" and data.strip():
            self.authors.append(data.strip())


class NavParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_toc, self.depth, self.entries, self.cur = False, 0, [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "nav" and a.get("epub:type") == "toc":
            self.in_toc = True
        elif self.in_toc and tag == "ol":
            self.depth += 1
        elif self.in_toc and tag == "a":
            self.cur = {"href": a.get("href", ""), "text": "", "depth": self.depth - 1}

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_toc = False
        elif self.in_toc and tag == "ol":
            self.depth -= 1
        elif self.in_toc and tag == "a" and self.cur is not None:
            self.cur["text"] = " ".join(self.cur["text"].split())
            self.entries.append(self.cur)
            self.cur = None

    def handle_data(self, data):
        if self.cur is not None:
            self.cur["text"] += data


# ------------------------------------------------------------ chapter parser
class DocParser(HTMLParser):
    """XHTML chapter -> list of simple HTML 4 blocks."""

    def __init__(self, docpath, docidx, styles, drama=False, cast=None, modern=None, add_image=None):
        super().__init__(convert_charrefs=True)
        self.web = add_image is not None   # --web: keep pictures and http(s) links
        self.add_image = add_image         # (document path, src) -> (file name, width, height) or None
        self.skip_tags = SKIP - {"figure"} if self.web else SKIP
        self.modern = modern  # {row id: [modern lines]} - shown beside the original, line by line
        self.docname = posixpath.basename(docpath).rsplit(".", 1)[0]
        self.row_n = 0       # rows of a play are numbered per file: ids like act-1:007
        self.rows_dump = []  # every speech row (for extracting the text to translate)
        self.act_title = self.scene = ""   # latest Act / Scene headings, for the dump
        self.cast = cast     # character names become coloured chips (plays only)
        self.docpath, self.docidx, self.styles = docpath, docidx, styles
        self.drama = drama   # a play: speaker | speech tables become one paragraph per speech
        self.row = None      # the speech row being built (drama only)
        self.stack = []      # (tag, close_html, kind)
        self.skip = 0
        self.cur = None      # block being built
        self.implicit = False
        self.pending = []    # ids waiting for the next block
        self.heading = 0
        self.tr_bold = False
        self.blocks = []

    # -- web articles (--web)
    def picture(self, a):
        """An <img>: copied to img/, shown in a paragraph of its own (or inline, inside other text)."""
        got = self.add_image(self.docpath, a.get("src", ""))
        if not got:
            return
        name, w, h = got
        alt = enc(" ".join(unescape(a.get("alt", "")).split())).replace('"', "&quot;")
        self.ensure_block()
        if self.cur["chars"] == 0 and self.cur["parts"] and self.cur["parts"][0] == "<p>":
            self.cur["parts"][0] = '<p class="fig">'
        size = ' width="%d" height="%d"' % (w, h) if w and h else ""
        self.cur["parts"].append('<img src="img/%s"%s alt="%s" border="0">' % (name, size, alt))
        self.cur["chars"] += IMG_WEIGHT

    def link_to_picture(self, href):
        """File name under img/ when href points at a picture inside the EPUB, else None."""
        path = href.split("#")[0].split("?")[0]
        if path.rsplit(".", 1)[-1].lower() not in IMAGE_EXT:
            return None
        got = self.add_image(self.docpath, href)
        return got[0] if got else None

    @staticmethod
    def web_class(classes):
        """class attribute for <p class="cap"> (a caption) and <p class="cm-N"> (a comment, N levels in)."""
        for cl in classes:
            m = re.fullmatch(r"cm-(\d)", cl)
            if m:
                return ' class="cm cm%s"' % m.group(1)
            if cl == "cap":
                return ' class="cap"'
        return ""

    # -- block helpers
    def new_block(self, tag):
        self.cur = {"tag": tag, "parts": [], "ids": [], "chars": 0,
                    "level": int(tag[1]) if re.fullmatch(r"h[1-6]", tag) else 0,
                    "keep": tag == "hr"}

    def anchor(self, raw_id):
        self.cur["parts"].append('<a name="%s"></a>' % anchor_name(self.docidx, raw_id))
        self.cur["ids"].append(raw_id)

    def flush_pending(self):
        for i in self.pending:
            self.anchor(i)
        self.pending = []

    def close_block(self):
        c, self.cur, self.implicit = self.cur, None, False
        if c["chars"] == 0 and not c["keep"]:
            self.pending.extend(c["ids"])
            return
        blk = {"html": "".join(c["parts"]), "ids": c["ids"],
               "chars": c["chars"], "level": c["level"]}
        if blk["level"] in (2, 3):   # "Act I", "Scene II": remembered for the speech dump
            t = " ".join(unescape(re.sub(r"<[^>]+>", " ", blk["html"])).split())
            if blk["level"] == 2:
                self.act_title, self.scene = t, ""
            else:
                self.scene = t
        if self.cast:   # names in stage directions ("Enter <b>Ross</b>")
            blk["html"] = re.sub(r"<b>([^<]+)</b>", lambda m: chip(self.cast, unescape(m.group(1))) or m.group(0),
                                 blk["html"])
        self.blocks.extend(self.split_list(blk) if blk["chars"] > LIST_SPLIT else [blk])

    def split_list(self, blk):
        """A very long list (e.g. 100 endnotes) is one block and could never be paginated:
        cut it into runs of items, each wrapped in its own list tag (numbering kept)."""
        m = re.match(r"<(ol|ul)\b[^>]*>", blk["html"])
        if not m or not blk["html"].endswith("</%s>" % m.group(1)):
            return [blk]
        tag, inner = m.group(1), blk["html"][m.end():-len(m.group(1)) - 3]
        sm = re.search(r'\bstart="(\d+)"', m.group(0))
        number = int(sm.group(1)) if sm else 1
        items, depth, start, first, prev_end = [], 0, None, None, 0
        for t in re.finditer(r"</?li\b[^>]*>", inner):
            if t.group(0).startswith("</"):
                depth -= 1
                if depth == 0:
                    # anything between two items (an anchor, say) travels with the next item
                    items.append(inner[(start if first == start else prev_end):t.end()])
                    prev_end = t.end()
            else:
                if depth == 0:
                    start = t.start()
                    if first is None:
                        first = t.start()
                depth += 1
        if len(items) < 2 or depth != 0:
            return [blk]
        if inner[prev_end:].strip():              # ... and what follows the last item stays with it
            items[-1] += inner[prev_end:]
        lead = inner[:first]                       # anchors placed between <ol> and the first <li>
        rev = dict((anchor_name(self.docidx, i), i) for i in blk["ids"])
        out, run, run_chars = [], [], 0
        for n, item in enumerate(items):
            run.append(item)
            run_chars += len(unescape(re.sub(r"<[^>]+>", "", item)))
            if run_chars >= 1000 or n == len(items) - 1:
                body = (lead if not out else "") + "".join(run)
                open_tag = '<ol start="%d">' % number if tag == "ol" else "<ul>"
                names = re.findall(r'<a name="([^"]+)"></a>', body)
                out.append({"html": open_tag + body + "</%s>" % tag,
                            "ids": [rev[x] for x in names if x in rev],
                            "chars": run_chars, "level": 0})
                number += len(run)
                run, run_chars = [], 0
        return out

    def finish_row(self, close):
        """Record a speech row (for translating) and, when a modern rendering exists for it,
        turn it into: speaker chip, then one table row per line - original | modern."""
        parts, row = self.cur["parts"], self.row
        kind = {'<p class="sp">': "sp", '<p class="dir">': "dir"}.get(parts[0], "cont")
        at = min(row["speech_at"], len(parts))
        label = "".join(parts[1:at])
        lines = [x.strip() for x in re.split(r"<br>", "".join(parts[at:]))]
        lines = [x for x in lines if re.sub(r"<[^>]+>", "", x).strip()]
        rid = "%s:%03d" % (self.docname, row["n"])
        speaker = unescape(re.sub(r"<[^>]+>", " ", label)).strip()
        if kind == "cont":      # the rest of a speech: same speaker as the speech before it
            speaker = next((d["speaker"] for d in reversed(self.rows_dump) if d["kind"] == "sp"), "")
        self.rows_dump.append({
            "id": rid, "kind": kind, "scene": ("%s, %s" % (self.act_title, self.scene)).strip(", "),
            "speaker": " ".join(speaker.split()),
            "lines": [re.sub(r"(<i>)+", "<i>", re.sub(r"(</i>)+", "</i>",
                             unescape(re.sub(r'<a name="[^"]*"></a>', "", x)))) for x in lines]})
        mod = (self.modern or {}).get(rid)
        if kind == "dir" or not mod or not lines:
            return close
        if len(mod) != len(lines):   # lines do not match one to one: pair the whole speech in one cell
            lines, mod = ["<br>".join(lines)], ["<br>".join(mod)]
        same = [same_text(o, m) for o, m in zip(lines, mod)]
        mod = [enc_inline(m) for m in mod]
        label = re.sub(r"(<br>)+$", "", label.strip())
        if all(same):
            # the modern text would only repeat the original: show each line once, full width (tr.b).
            # The two-column version (tr.s) is in the page too, for the "Identical lines: Shown" switch
            table = "".join('<tr class="b"><td colspan="2">%s</td></tr>'
                            '<tr class="s"><td class="o">%s</td><td class="m">%s</td></tr>' % (o, o, m)
                            for o, m in zip(lines, mod))
        else:
            # unchanged lines keep an empty modern cell (so the two columns stay aligned); the text
            # stays in the page, hidden, until "Identical lines" is switched to Shown
            table = "".join('<tr><td class="o">%s</td><td class="m">%s</td></tr>' % (
                o, '<span class="same">%s</span>' % m if sm else m) for o, m, sm in zip(lines, mod, same))
        parts[:] = ['<div class="pair">%s<table class="pt" width="100%%" cellspacing="0" cellpadding="0">%s</table>'
                    % (label, table)]
        return "</div>"

    def decorate_label(self):
        """Replace the plain <b>Speaker</b> label of the current row by coloured chips."""
        parts, mark = self.cur["parts"], self.row["mark"]
        inner = "".join(parts[mark + 1:])
        anchors = "".join(re.findall(r'<a name="[^"]*"></a>', inner))
        names = [unescape(n).strip() for n in
                 re.split(r"<br>", re.sub(r'<a name="[^"]*"></a>', "", inner))]
        chips = [chip(self.cast, n) or "<b>%s</b>" % enc(n) for n in names if n]
        label = anchors + " &amp; ".join(chips)
        if self.row["together"]:       # the EPUB's CSS adds this mark; we cannot
            label += " (Together.)"
        parts[mark:] = [label + "<br>"]

    def close_implicit(self):
        if self.cur is not None and self.implicit:
            self.cur["parts"].append("</p>")
            self.close_block()

    def ensure_block(self):
        if self.cur is None:
            self.new_block("p")
            self.implicit = True
            self.cur["parts"].append("<p>")
            self.flush_pending()

    # -- tag handling
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = a.get("class", "").split()

        stack_tag = tag
        if self.web and not self.skip:
            if tag == "img":
                self.picture(a)
                return
            if tag == "figcaption":     # the caption under a picture: a small paragraph of its own
                tag, classes = "p", ["cap"]
            elif tag == "figure":
                self.close_implicit()
                self.stack.append((tag, "", "wrap"))
                return

        if tag in VOID and tag != "hr":
            if tag == "br" and not self.skip and self.cur is not None:
                self.cur["parts"].append("<br>")
            return
        if self.skip or tag in self.skip_tags:
            if tag in self.skip_tags:
                self.skip += 1
                self.stack.append((tag, "", "skip"))
            else:
                self.stack.append((tag, "", "inskip"))
            return
        if tag == "hr":
            self.close_implicit()
            if self.cur is None:
                self.new_block("hr")
                self.cur["parts"].append("<hr>")
                self.close_block()
            else:
                self.cur["parts"].append("<hr>")
            return

        if self.drama:
            row = self.row
            if row is not None and self.cur is not None:
                nested = row["depth"] > 0
                if tag == "table":                  # a table inside a speech: flattened to lines
                    row["depth"] += 1
                    self.stack.append((tag, "", "rowtable"))
                    return
                if tag in ("td", "th") and not nested:
                    row["cells"] += 1
                    if row["cells"] == 1:           # speaker label (empty for a stage direction)
                        row["mark"] = len(self.cur["parts"])
                        self.cur["parts"].append("<b>")
                        if a.get("id"):
                            self.anchor(a["id"])
                        self.stack.append((tag, "", "cell1"))
                    else:
                        if row["cells"] > 2:
                            self.cur["parts"].append(" ")
                        if a.get("id"):
                            self.anchor(a["id"])
                        self.stack.append((tag, "", "inline"))
                    return
                if (nested and tag in ("tbody", "thead", "tfoot", "tr", "td", "th")) or tag in (
                        "p", "blockquote", "ul", "ol", "li", "dl", "dt", "dd", "div", "pre",
                        "h1", "h2", "h3", "h4", "h5", "h6"):
                    # paragraphs, a quoted letter, lists...: lines inside the one speech paragraph
                    if self.cur["chars"] > row["label"] and tag not in ("td", "th"):
                        self.cur["parts"].append("<br>")
                    elif tag in ("td", "th"):
                        self.cur["parts"].append(" ")
                    if a.get("id"):
                        self.anchor(a["id"])
                    self.stack.append((tag, "", "inline"))
                    return
            elif row is None:
                if tag in ("table", "tbody", "thead", "tfoot"):
                    self.close_implicit()
                    if a.get("id"):
                        self.pending.append(a["id"])
                    self.stack.append((tag, "", "wrap"))
                    return
                if tag == "tr":
                    self.close_implicit()
                    self.new_block("p")
                    self.cur["parts"].append("<p>")
                    if a.get("id"):
                        self.pending.append(a["id"])
                    self.flush_pending()
                    self.row_n += 1
                    self.row = {"n": self.row_n, "speech_at": 1, "cells": 0, "mark": 0, "label": 0, "depth": 0, "plain": 0,
                                "together": "together" in classes}
                    self.stack.append((tag, "</p>", "block"))
                    return

        if tag in BLOCK_TOP or tag in INNER:
            if tag in BLOCK_TOP:
                self.close_implicit()
            if self.cur is None and tag in BLOCK_TOP:
                self.new_block(tag)
                kind = "block"
            elif self.cur is not None:
                kind = "inner"
            else:  # stray li/td outside any block: treat as a wrapper
                self.stack.append((tag, "", "wrap"))
                if a.get("id"):
                    self.pending.append(a["id"])
                return
            extra = ""
            if self.web and tag == "p":
                extra = self.web_class(classes)
            if tag == "table":
                extra = ' border="1" cellspacing="0" cellpadding="8" width="100%"'
            elif tag in ("td", "th"):
                for k in ("colspan", "rowspan"):
                    if a.get(k, "").isdigit():
                        extra += ' %s="%s"' % (k, a[k])
            elif tag == "tr":
                # a bold CSS class on the row means a header row
                self.tr_bold = any(cl in self.styles["bold"] for cl in classes)
            elif tag == "li" and a.get("value", "").isdigit():
                extra = ' value="%s"' % a["value"]
            elif tag == "ol" and a.get("start", "").isdigit():
                extra = ' start="%s"' % a["start"]
            out_tag = "th" if (tag == "td" and self.tr_bold) else tag
            o, c = ("", "")
            if tag in WRAP_FLAG_TAGS:
                o, c = class_wrap(classes, self.styles)
            if re.fullmatch(r"h[1-6]", tag):
                self.heading += 1
            self.cur["parts"].append("<%s%s>%s" % (out_tag, extra, o))
            if kind == "block":
                self.flush_pending()
            if a.get("id"):
                self.anchor(a["id"])
            self.stack.append((stack_tag, c + "</%s>" % out_tag, kind))
            return

        if tag in INLINE or tag in ("span", "a"):
            self.ensure_block()
            if a.get("id"):
                self.anchor(a["id"])
            o, c = class_wrap(classes, self.styles)
            if tag == "a":
                href = a.get("href", "")
                name = a.get("name")
                if name:
                    self.anchor(name)
                # links inside headings (back-to-contents) are dropped, but real
                # endnote references must stay clickable
                keep_link = (href and not EXTERNAL.match(href) and
                             (not self.heading or a.get("epub:type") == "noteref"))
                shown = self.link_to_picture(href) if (self.web and keep_link) else None
                if shown:                      # a link around a picture, to a bigger file
                    o = '<a href="img/%s">' % shown + o
                    c = c + "</a>"
                elif self.web and WEB_LINK.match(href) and not self.heading:
                    o = '<a href="%s" rel="noreferrer">' % web_href(href) + o
                    c = c + "</a>"
                elif keep_link:
                    href = href.replace('"', "%22")
                    o = '<a href="\x00%s\x01%s\x00">' % (self.docpath, href) + o
                    c = c + "</a>"
            elif tag in INLINE:
                o = "<%s>" % tag + o
                c = c + "</%s>" % tag
            self.cur["parts"].append(o)
            self.stack.append((tag, c, "inline"))
            return

        # div, section, aside, body, html, anything unknown: transparent
        if a.get("id"):
            self.pending.append(a["id"])
        self.stack.append((tag, "", "wrap"))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        idx = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                idx = i
                break
        if idx is None:
            return
        while len(self.stack) > idx:
            t, close, kind = self.stack.pop()
            if kind == "skip":
                self.skip -= 1
            elif kind == "cell1":
                if self.cur is not None and self.row is not None:
                    if self.cur["chars"] > 0:
                        if self.cast:
                            self.decorate_label()
                        else:
                            if self.row["together"]:   # the EPUB's CSS adds this mark; we cannot
                                self.cur["parts"].append(" (Together.)")
                            self.cur["parts"].append("</b><br>")
                        self.cur["parts"][0] = '<p class="sp">'
                    else:                          # no speaker: a stage direction
                        del self.cur["parts"][self.row["mark"]]
                        self.cur["parts"][0] = '<p class="dir">'
                    self.row["label"] = self.cur["chars"]
                    self.row["speech_at"] = len(self.cur["parts"])
            elif kind == "rowtable":
                if self.row is not None:
                    self.row["depth"] -= 1
            elif kind == "wrap":
                self.close_implicit()
            elif kind in ("inner", "inline"):
                if self.cur is not None:
                    self.cur["parts"].append(close)
                if kind == "inner" and re.fullmatch(r"h[1-6]", t):
                    self.heading -= 1
            elif kind == "block":
                if re.fullmatch(r"h[1-6]", t):
                    self.heading -= 1
                if t == "tr":
                    # an empty-speaker row with spoken (non-italic) text is the rest of a
                    # speech after a stage direction, not a stage direction
                    if self.row is not None and self.row["plain"] > 0 \
                            and self.cur["parts"][0] == '<p class="dir">':
                        self.cur["parts"][0] = "<p>"
                    if self.row is not None:
                        close = self.finish_row(close)
                    self.row = None
                self.cur["parts"].append(close)
                self.close_block()

    def handle_data(self, data):
        if self.skip:
            return
        txt = re.sub(r"[ \t\r\n\f]+", " ", data)
        if self.cur is None:
            if not txt.strip():
                return
            self.ensure_block()
        self.cur["parts"].append(enc(txt))
        if txt.strip():
            self.cur["chars"] += len(txt)
            if (self.row is not None and self.row["cells"] >= 2
                    and not any(t in ("i", "em") for t, _c, _k in self.stack)):
                self.row["plain"] += len(txt.strip())

    def finish(self):
        self.close_implicit()
        if self.cur is not None:
            self.close_block()
        if self.pending:
            self.new_block("p")
            self.cur["keep"] = False
            self.flush_pending()
            html = "".join(self.cur["parts"])
            ids = self.cur["ids"]
            self.cur = None
            self.blocks.append({"html": html, "ids": ids, "chars": 0, "level": 0})


# ------------------------------------------------------------------- build
def page_file(i, width):
    return "p%0*d.html" % (width, i + 1)


def main():
    ap = argparse.ArgumentParser(description="EPUB -> small HTML 4 pages", usage=__doc__.split("\n\n")[0][7:])
    ap.add_argument("epub")
    ap.add_argument("outdir", help="the book's folder, e.g. site/macbeth")
    ap.add_argument("--id", help="short id: lowercase letters, digits, hyphens (default: folder name)")
    ap.add_argument("--chars", type=int, default=TARGET, help="characters per page (default %d)" % TARGET)
    ap.add_argument("--title", help="override the title in the EPUB")
    ap.add_argument("--author", help="override the author(s) in the EPUB")
    ap.add_argument("--note", help="credit / licence line shown at the bottom of the contents page")
    ap.add_argument("--modern", help="a modern-English rendering of a play (JSON {\"rows\": {id: [lines]}}), shown beside the original")
    ap.add_argument("--units-out", help="write the speeches of a play (ids, speakers, lines) to this JSON file, for translating")
    ap.add_argument("--cast", help="a play's cast file (JSON): colours, symbols and who-is-who cards for the characters")
    ap.add_argument("--web", action="store_true", help="an article saved from the web: keep pictures and http(s) links, "
                    "captions and indented comments")
    args = ap.parse_args()
    epub, outdir = Path(args.epub), Path(args.outdir)
    target = args.chars
    book_id = args.id or outdir.resolve().name
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", book_id) or len(book_id) > 48:
        sys.exit("book id must be lowercase letters/digits/hyphens (max 48): %r" % book_id)
    assets = Path(__file__).resolve().parent / "assets"
    cast = load_cast(args.cast) if args.cast else None
    modern = json.loads(Path(args.modern).read_text(encoding="utf-8"))["rows"] if args.modern else None

    z = zipfile.ZipFile(epub)

    def read(name):
        return z.read(name).decode("utf-8", "replace")

    container = read("META-INF/container.xml")
    opf_path = re.search(r'full-path="([^"]+)"', container).group(1)
    opf_dir = posixpath.dirname(opf_path)
    opf = OpfParser()
    opf.feed(read(opf_path))

    def norm(base_dir, href):
        return posixpath.normpath(posixpath.join(base_dir, unquote(href)))

    styles = {"italic": set(), "bold": set(), "sup": set(), "sub": set()}
    for _id, (href, mt) in opf.manifest.items():
        if mt == "text/css":
            s = parse_css(read(norm(opf_dir, href)))
            for k in styles:
                styles[k] |= s[k]

    images = {}   # --web: file name under img/ -> bytes, collected while the documents are read

    def add_image(docpath, src):
        src = unquote(src.split("#")[0].split("?")[0])
        if not src or EXTERNAL.match(src) or src.rsplit(".", 1)[-1].lower() not in IMAGE_EXT:
            return None
        path = norm(posixpath.dirname(docpath), src)
        try:
            data = z.read(path)
        except KeyError:
            return None
        size = sniff(data)
        if size is None:
            return None
        name = re.sub(r"[^a-z0-9._-]+", "-", posixpath.basename(path).lower()).strip("-.") or "image"
        if images.get(name, data) != data:      # two different pictures with one name
            name = "%d-%s" % (len(images), name)
        images[name] = data
        return name, size[0], size[1]

    docs = []  # (path, parser)
    for n, idref in enumerate(opf.spine):
        href, _mt = opf.manifest[idref]
        path = norm(opf_dir, href)
        raw = read(path)
        p = DocParser(path, n, styles, drama=(DRAMA_CELL.search(raw) is not None and "<tr" in raw), cast=cast, modern=modern,
                      add_image=add_image if args.web else None)
        p.feed(raw)
        p.close()
        p.finish()
        docs.append((path, p))
    doc_index = {path: i for i, (path, _p) in enumerate(docs)}
    if args.units_out:
        units = [dict(u, doc=posixpath.basename(path)) for path, p in docs for u in p.rows_dump]
        Path(args.units_out).write_text(json.dumps(units, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("units:      %d speeches -> %s" % (len(units), args.units_out))

    # nav / table of contents
    nav_href = None
    for m in re.finditer(r"<item\b[^>]*>", read(opf_path)):
        tag = m.group(0)
        if 'properties="nav"' in tag or "properties='nav'" in tag:
            nav_href = re.search(r'href="([^"]+)"', tag).group(1)
    nav_entries = []
    nav_path = None
    if nav_href:
        nav_path = norm(opf_dir, nav_href)
        npz = NavParser()
        npz.feed(read(nav_path))
        nav_entries = npz.entries

    # the book's own "Contents" page is redundant with index.html
    contents_docs = set()
    for e in nav_entries:
        if e["text"].strip().lower() == "contents":
            contents_docs.add(norm(posixpath.dirname(nav_path), e["href"].split("#")[0]))

    nav_docs = set()
    for e in nav_entries:
        nav_docs.add(norm(posixpath.dirname(nav_path), e["href"].split("#")[0]))

    # ---------------------------------------------------------- paginate
    pages = []
    idmap, docstart = {}, {}
    waiting = []  # zero-text docs that should point at the next real doc

    def new_page():
        pages.append({"html": [], "chars": 0, "all_tiny": True, "doc": 0})
        return pages[-1]

    cur = None
    empty_docs = set()
    for di, (path, p) in enumerate(docs):
        total = sum(b["chars"] for b in p.blocks)
        if path in contents_docs:
            continue
        # image-only pages (ads etc.) can leave a stray heading behind; a doc
        # that is only headings and is not in the book's own nav is not content
        only_headings = all(b["level"] for b in p.blocks if b["chars"])
        if total == 0 or (only_headings and path not in nav_docs):
            empty_docs.add(path)
            waiting.append(path)
            continue
        tiny = total < 700
        if cur is None or not cur["all_tiny"]:
            cur = new_page()
        first = True
        for b in p.blocks:
            is_head = 1 <= b["level"] <= 3
            if cur["html"] and (cur["chars"] >= target or
                                (is_head and cur["chars"] >= target * 0.5)):
                cur = new_page()
            if first:
                docstart[path] = len(pages) - 1
                for w in waiting:
                    docstart[w] = len(pages) - 1
                waiting = []
                first = False
            if not cur["html"]:
                cur["first"] = (path, set(b["ids"]))
            cur["html"].append(b["html"])
            cur["chars"] += b["chars"]
            cur["doc"] = di
            if not tiny:
                cur["all_tiny"] = False
            for i in b["ids"]:
                idmap.setdefault((path, i), len(pages) - 1)
    n_pages = len(pages)
    width = max(3, len(str(n_pages)))

    # Labels from the table of contents. Usually every entry is a file of its own and the
    # label is simply the latest entry at or before the page. When one file holds several
    # entries (a play's scenes, chapters in one file), the label is the entry in effect at the
    # START of the page, plus its parents ("Act I - Scene III").
    def entry_target(e):
        tpath = norm(posixpath.dirname(nav_path), e["href"].split("#")[0])
        return tpath, unquote(e["href"].partition("#")[2])

    multi = len(set(entry_target(e)[0] for e in nav_entries)) < len(nav_entries)
    nav_marks = []   # (page index, depth, text, document, anchor), in contents order

    def build_nav_marks():
        for e in nav_entries:
            tpath, frag = entry_target(e)
            if frag and (tpath, frag) in idmap:
                pi = idmap[(tpath, frag)]
            elif tpath in docstart:
                pi = docstart[tpath]
            else:
                continue
            nav_marks.append((pi, e["depth"], e["text"], tpath, frag))
        nav_marks.sort(key=lambda m: m[0])   # stable: keeps contents order within a page

    def label_for(i):
        chain = {}
        for pi, depth, text, tpath, frag in nav_marks:
            if pi > i:
                break
            if multi and pi == i:                # only entries the page really starts with
                first = pages[i].get("first")
                if not first or first[0] != tpath or (frag and frag not in first[1]):
                    continue
            if multi and text.strip().lower() in (title.lower(), (opf.title or "").lower()):
                for d in [d for d in chain if d >= depth]:
                    del chain[d]                  # the book's own name is no help as a label,
                continue                          # but it does end whatever came before it
            chain[depth] = text
            for d in [d for d in chain if d > depth]:
                del chain[d]
            if not multi:
                chain = {depth: text}
        return " \u00b7 ".join(chain[d] for d in sorted(chain)) or opf.title

    build_nav_marks()
    unresolved = []

    def resolve_href(base_path, href):
        pathpart, _, frag = href.partition("#")
        target_path = norm(posixpath.dirname(base_path), pathpart) if pathpart else base_path
        frag = unquote(frag)
        if target_path in contents_docs:
            return "index.html"
        if frag and (target_path, frag) in idmap:
            return "%s#%s" % (page_file(idmap[(target_path, frag)], width),
                              anchor_name(doc_index[target_path], frag))
        if target_path in docstart:
            if frag:
                unresolved.append((base_path, href))   # chapter found, anchor missing
            return page_file(docstart[target_path], width)
        unresolved.append((base_path, href))
        return "index.html"

    def fix_links(html):
        return TOKEN.sub(lambda m: resolve_href(m.group(1), m.group(2)), html)

    # ----------------------------------------------------------- write out
    outdir.mkdir(parents=True, exist_ok=True)
    for old in outdir.glob("p*.html"):
        old.unlink()
    if args.web:
        shutil.rmtree(outdir / "img", ignore_errors=True)
        if images:
            (outdir / "img").mkdir()
            for name, data in images.items():
                (outdir / "img" / name).write_bytes(data)
    site_root = outdir.resolve().parent  # style.css / reader.js are shared by every book
    (site_root / "style.css").write_text((assets / "style.css").read_text())
    (site_root / "reader.js").write_text((assets / "reader.js").read_text())

    title = args.title or opf.title or "Book"

    def first_last(name):  # "Hall, Cate" -> "Cate Hall"
        bits = [x.strip() for x in name.split(",", 1)]
        return " ".join(reversed(bits)) if len(bits) == 2 else name

    authors = args.author or " and ".join(first_last(a) for a in opf.authors)
    DOCTYPE = ('<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">\n')
    # Shared files are referenced from the site root ("/style.css"): the reader is always
    # served from the root of its own address.
    HEAD = ('<meta http-equiv="Content-Type" content="text/html; charset=utf-8">\n'
            '<meta name="robots" content="noindex,nofollow,noarchive">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<link rel="stylesheet" type="text/css" href="/style.css">\n')
    if args.web:     # links leave the site: do not tell the other site which address this was
        HEAD = HEAD.replace('<meta name="viewport"', '<meta name="referrer" content="no-referrer">\n<meta name="viewport"')
    BOOKVAR = '<script type="text/javascript">var YC_BOOK="%s";</script>\n' % book_id

    # Reading pages fetch _state.js (a blocking request = one network round trip per page
    # turn) only until reader.js has copied the laptop's state into cookies and set the
    # "ycjdt_s" cookie; after that they start without it. The contents page always loads it
    # so "Continue" shows the laptop's latest bookmark.
    STATE_LOADER = ('<script type="text/javascript">if (document.cookie.indexOf("ycjdt_s=") < 0) '
                    '{ document.write(\'<script type="text/javascript" src="/_state.js"><\\/script>\'); }'
                    '</script>\n')

    def btn(label, href, cls=""):
        if href is None:
            return '<span class="btn off %s">%s</span>' % (cls, label)
        return '<a class="btn %s" href="%s">%s</a>' % (cls, href, label)

    def navbar(prev_href, next_href, mid=("Menu", "index.html")):
        return ('<table class="nav" width="100%%" cellspacing="0" cellpadding="0"><tr>'
                '<td width="33%%">%s</td><td width="34%%">%s</td><td width="33%%">%s</td>'
                '</tr></table>\n' % (
                    btn("&laquo; Prev", prev_href),
                    btn(mid[0], mid[1]),
                    btn("Next &raquo;" if next_href else "The End", next_href)))

    controls = ('<div class="jsonly"><table class="nav" width="100%" cellspacing="0" '
                'cellpadding="0"><tr>'
                '<td width="33%"><a class="btn" href="#" onclick="return YC.size(-1)">A-</a></td>'
                '<td width="34%"><a class="btn" href="#" onclick="return YC.size(1)">A+</a></td>'
                '<td width="33%"><a class="btn" href="#" onclick="return YC.theme()">Theme</a></td>'
                '</tr></table></div>\n')

    viewctl = ('<div class="jsonly"><table class="nav" width="100%" cellspacing="0" cellpadding="0">'
               '<tr><td><a class="btn" href="#" onclick="return YC.view()">Modern English: <span id="viewname">On</span></a></td></tr>'
               '<tr><td class="repcell"><a class="btn" href="#" onclick="return YC.rep()">Identical lines: <span id="repname">Hidden</span></a></td></tr>'
               '</table></div>\n<script type="text/javascript">YC.viewLabel();</script>\n') if modern else ""
    bodytag = '<body class="paired">' if modern else "<body>"
    castbtn = btn("Who&#8217;s who &raquo;", "cast.html", "big") if cast else ""
    castlink = ('<div class="castlink">%s</div>\n' % btn("Who&#8217;s who &raquo;", "cast.html")) if cast else ""
    # the reader's own pages for this book (bookmarks + notes, reading tracker): served by serve.py
    toolrow = ('<table class="nav" width="100%%" cellspacing="0" cellpadding="0"><tr>'
               '<td width="50%%">%s</td><td width="50%%">%s</td></tr></table>\n' % (
                   btn("Notes &amp; bookmarks", "/notes/" + book_id), btn("Reading stats", "/stats/" + book_id)))

    for i, pg in enumerate(pages):
        prev_h = page_file(i - 1, width) if i > 0 else None
        next_h = page_file(i + 1, width) if i < n_pages - 1 else None
        label = label_for(i)
        body = fix_links("\n".join(pg["html"]))
        links = ""
        if prev_h:
            links += '<link rel="prev" href="%s">\n' % prev_h
        if next_h:
            links += '<link rel="next" href="%s">\n' % next_h
        links += '<link rel="contents" href="index.html">\n'
        html = (DOCTYPE + "<html>\n<head>\n" + HEAD +
                "<title>%s - %d/%d</title>\n" % (enc(label), i + 1, n_pages) + links +
                BOOKVAR + STATE_LOADER +
                '<script type="text/javascript" src="/reader.js"></script>\n</head>\n' + bodytag + '\n'
                '<div id="wrap">\n' + navbar(prev_h, next_h) +
                '<div class="label">%s &middot; %d/%d</div>\n' % (enc(label), i + 1, n_pages) +
                '<div id="text">\n' + body + "\n</div>\n" +
                navbar(prev_h, next_h) + controls + viewctl + castlink +
                '<div class="label">%s &middot; %d/%d</div>\n</div>\n' % (enc(label), i + 1, n_pages) +
                '<script type="text/javascript">YC.save("%s",%d);</script>\n</body>\n</html>\n'
                % (page_file(i, width), i + 1))
        (outdir / page_file(i, width)).write_text(html, encoding="ascii")

    # index
    toc = []
    for e in nav_entries:
        tpath = norm(posixpath.dirname(nav_path), e["href"].split("#")[0])
        if (tpath in empty_docs or tpath in contents_docs
                or e["text"].strip().lower() in ("cover", "title page")):
            continue
        href = resolve_href(nav_path, e["href"])
        toc.append('<div class="toc d%d"><a href="%s">%s</a></div>' % (
            min(e["depth"], 2), href, enc(e["text"])))
    note = ('<div class="label">%s</div>\n' % enc(args.note)) if args.note else ""
    index = (DOCTYPE + "<html>\n<head>\n" + HEAD + "<title>%s</title>\n" % enc(title) +
             BOOKVAR +
             '<script type="text/javascript" src="/_state.js"></script>\n'
                '<script type="text/javascript" src="/reader.js"></script>\n</head>\n<body>\n'
             '<div id="wrap">\n<h1 class="booktitle">%s</h1>\n<div class="label">%s &middot; %d pages</div>\n'
             '<div id="resume"></div>\n%s%s%s%s%s<h2>Contents</h2>\n%s\n%s</div>\n'
             '<script type="text/javascript">YC.resume();</script>\n</body>\n</html>\n' % (
                 enc(title), enc(authors), n_pages,
                 btn("Start reading &raquo;", page_file(0, width), "big"),
                 btn("&laquo; Library", "/", "big"), castbtn + toolrow,
                 "<br>\n", controls, "\n".join(toc), note))
    (outdir / "index.html").write_text(index, encoding="ascii")
    if cast:
        rows = []
        for g in cast["groups"]:
            chars = [c for c in cast["characters"] if c["group"] == g["id"]]
            if not chars:
                continue
            rows.append("<h2>%s</h2>\n" % enc(g["title"]))
            for c in chars:
                shown = c.get("title") or c["names"][0]
                also = ""
                if len(c["names"]) > 1:
                    also = '<div class="by">In the play as: %s</div>' % enc(", ".join(c["names"]))
                rows.append('<div class="castrow"><a name="%s"></a><b class="who" style="background:%s">%s&nbsp;%s</b>'
                            '<p>%s</p>%s</div>\n' % (c["id"], c["color"], c["symbol"], enc(shown),
                                                      enc(c["about"]), also))
        page = (DOCTYPE + "<html>\n<head>\n" + HEAD + "<title>Who&#8217;s who - %s</title>\n" % enc(title) +
                BOOKVAR + STATE_LOADER +
                '<script type="text/javascript" src="/reader.js"></script>\n</head>\n<body>\n'
                '<div id="wrap">\n<h1 class="booktitle">Who&#8217;s who</h1>\n'
                '<div class="label">%s &middot; every name in the play is coloured like this; '
                'tap or hover a name for its card</div>\n%s%s%s</div>\n</body>\n</html>\n' % (
                    enc(title), btn("&laquo; Back to the play", "index.html", "big"), "".join(rows), controls))
        (outdir / "cast.html").write_text(page, encoding="ascii")
    meta = {"id": book_id, "title": title, "authors": authors, "pages": n_pages,
            "first": page_file(0, width)}
    if args.note:
        meta["note"] = args.note
    (outdir / "book.json").write_text(json.dumps(meta, ensure_ascii=True, indent=1) + "\n", encoding="ascii")

    # report
    total_chars = sum(pg["chars"] for pg in pages)
    print("title:      %s" % title)
    print("pages:      %d (avg %d chars, max %d)" % (
        n_pages, total_chars // max(1, n_pages), max(pg["chars"] for pg in pages)))
    print("toc items:  %d" % len(toc))
    print("empty docs: %s" % sorted(empty_docs))
    print("unresolved links: %d %s" % (len(unresolved), unresolved[:5]))


if __name__ == "__main__":
    main()
