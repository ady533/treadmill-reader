#!/usr/bin/env python3
"""Package Eliezer Yudkowsky's *Inadequate Equilibria*, with its supplemental chapter
*Hero Licensing* as the last chapter, as one small EPUB for build.py.

Both are published free online at https://equilibriabook.com under CC BY-NC-SA 4.0
(share with credit, non-commercial, same licence). This makes personal, reformatted
reading copies: it makes ONE request to the site's public JSON API, keeps the chapter
text, and drops the site's own navigation.

usage: python3 -I fetch_equilibria.py [OUTDIR]      (default OUTDIR: books)
"""
import json
import re
import sys
import urllib.request
import zipfile
from html import escape
from pathlib import Path

API = "https://equilibriabook.com/wp-json/wp/v2/pages?per_page=100&_fields=id,slug,title,content"
AUTHOR = "Eliezer Yudkowsky"

# (slug, label prefix) in reading order. The supplemental chapter comes last, as on the site.
CHAPTERS = [
    ("inadequacy-and-modesty", "Chapter 1. "),
    ("an-equilibrium-of-no-free-energy", "Chapter 2. "),
    ("molochs-toolbox", "Chapter 3. "),
    ("living-in-an-inadequate-world", "Chapter 4. "),
    ("blind-empiricism", "Chapter 5. "),
    ("against-modest-epistemology", "Chapter 6. "),
    ("status-regulation-and-anxious-underconfidence", "Chapter 7. "),
    ("conclusion", "Conclusion: "),
    ("hero-licensing", "Supplement: "),
]
# Hero Licensing opens with a blurb written for its stand-alone posting ("I expect most readers
# to know me either as MIRI's co-founder..."): as a chapter of the book it is left out.
DROP_FIRST_PARAGRAPH = {"hero-licensing"}


def fetch():
    req = urllib.request.Request(API, headers={"User-Agent": "treadmill-reader/1.0 (personal reading copy)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return {p["slug"]: p for p in json.load(r)}


def strip_tags(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()


def clean(html, prefix, drop_first_paragraph=False):
    """Chapter HTML from the site -> plain chapter body."""
    cut = html.find('<div class="chapter-nav')          # prev / next links at the end
    if cut != -1:
        html = html[:cut]
    # speaker labels ("Person:") in the dialogue chapter are small caps on the site; stage
    # directions use the bare lowercase name
    def span(m):
        t = m.group(1)
        if t.endswith(":"):
            return "<b>%s</b>" % t
        return t[:1].upper() + t[1:] if re.fullmatch(r"[a-z0-9-]+", t) else t
    html = re.sub(r'<span class="dialogue">(.*?)</span>', span, html)
    html = html.replace("&nbsp;", "&#160;")
    # one footnote on the site (chapter 5, note 5) has no id, so the link to it could not resolve
    count = [0]

    def footnote(m):
        count[0] += 1
        tag = m.group(0)
        return tag if " id=" in tag else tag.replace("<li", '<li id="footnote-%d-definition"' % count[0], 1)
    html = re.sub(r'<li\b[^>]*class="footnote-definition"[^>]*>', footnote, html)
    # chapter title: "Chapter 3. Moloch's Toolbox"
    html = re.sub(r'<h1 class="chapter-title">(.*?)</h1>',
                  lambda m: "<h1>%s%s</h1>" % (prefix, re.sub(r"\s*<br\s*/?>\s*", " ", m.group(1)).strip()),
                  html, count=1, flags=re.S)
    if drop_first_paragraph:
        html = re.sub(r"(</h1>\s*)<p>.*?</p>\s*", r"\1", html, count=1, flags=re.S)
    return html.strip()


def build_epub(path, ident, title, subtitle, rights, chapters):
    """chapters: [(file, label, body_html)] -> a minimal EPUB 3."""
    ns = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'

    def doc(label, body):
        return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html %s>\n<head><title>%s</title></head>\n'
                '<body>\n%s\n</body>\n</html>\n' % (ns, escape(label), body))

    title_body = "<h1>%s</h1>\n<p>%s</p>\n<p>%s</p>\n<p>%s</p>" % (
        escape(title), escape(subtitle), escape(AUTHOR), escape(rights))
    docs = [("title.xhtml", title, title_body)] + chapters

    toc = []
    for fname, label, body in chapters:
        entry = '<li><a href="%s">%s</a>' % (fname, escape(label))
        subs = re.findall(r'<h2[^>]*\bid="([^"]+)"[^>]*>(.*?)</h2>', body, re.S)
        if subs:
            def name(t):
                t = strip_tags(t)                      # "iii." alone -> "Section iii"
                return "Section " + t.rstrip(".") if re.fullmatch(r"[ivxlc]+\.?", t) else t
            entry += "<ol>" + "".join('<li><a href="%s#%s">%s</a></li>' % (fname, i, escape(name(t)))
                                      for i, t in subs) + "</ol>"
        toc.append(entry + "</li>")
    nav = doc("Contents", '<nav epub:type="toc"><h1>Contents</h1><ol>%s</ol></nav>' % "".join(toc))

    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine = []
    for n, (fname, _label, _body) in enumerate(docs):
        manifest.append('<item id="d%d" href="%s" media-type="application/xhtml+xml"/>' % (n, fname))
        spine.append('<itemref idref="d%d"/>' % n)
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n'
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">\n'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
           '<dc:identifier id="id">%s</dc:identifier>\n<dc:title>%s</dc:title>\n<dc:creator>%s</dc:creator>\n'
           '<dc:language>en</dc:language>\n<dc:rights>%s</dc:rights>\n</metadata>\n'
           '<manifest>\n%s\n</manifest>\n<spine>\n%s\n</spine>\n</package>\n' % (
               ident, escape(title), escape(AUTHOR), escape(rights), "\n".join(manifest), "\n".join(spine)))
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


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("books")
    out.mkdir(parents=True, exist_ok=True)
    pages = fetch()
    rights = ("Text by Eliezer Yudkowsky / MIRI, from equilibriabook.com, CC BY-NC-SA 4.0. "
              "Reformatted for personal reading.")

    chapters = []
    for n, (slug, prefix) in enumerate(CHAPTERS, 1):
        html = clean(pages[slug]["content"]["rendered"], prefix, slug in DROP_FIRST_PARAGRAPH)
        label = strip_tags(re.search(r"<h1>(.*?)</h1>", html, re.S).group(1))
        chapters.append(("ch%02d.xhtml" % n, label, html))
    build_epub(out / "inadequate-equilibria.epub", "inadequate-equilibria",
               "Inadequate Equilibria", "Where and How Civilizations Get Stuck", rights, chapters)
    f = out / "inadequate-equilibria.epub"
    print("%s  %d bytes, %d chapters" % (f, f.stat().st_size, len(chapters)))


if __name__ == "__main__":
    main()
