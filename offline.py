"""A copy to keep of the books on the reading list (stdlib only). Loaded by serve.py by path.

  GET /_download/reading-now.zip         the text: per book the original EPUB and the whole book as one
                                         HTML file (opens in any browser, offline), with its pictures
  GET /_download/reading-now-audio.zip   the same plus the audio made so far: one MP3 per chapter
                                         (the book's contents; 20-page parts for a book without one),
                                         tagged with title / book / track number

A zip is built into <state dir>/downloads/ and reused until something in it would change (the
reading list, a book rebuilt, more audio made), then sent with byte ranges so a phone can resume it.
"""
import html as H
import json
import os
import re
import threading
import time
import zipfile

PAGE_RE = re.compile(r"p([0-9]{3,4})\.html")
TOC_RE = re.compile(r'<div class="toc d([0-9])"><a href="(p[0-9]{3,4})\.html(?:#[^"]*)?">(.*?)</a>', re.S)
_lock = threading.Lock()
PART = 20     # pages per audio part for a book with no contents


def safe_name(s, n=70):
    s = H.unescape(re.sub(r"<[^>]+>", "", s)).replace("\u2019", "'").replace("\u2018", "'").replace(":", " -")
    s = re.sub(r"[^\w ,.'()&-]+", " ", s, flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s[:n].rstrip(" .") or "untitled")


def pages_of(site, bid):
    out = []
    try:
        for name in os.listdir(os.path.join(site, bid)):
            m = PAGE_RE.fullmatch(name)
            if m:
                out.append((int(m.group(1)), name))
    except OSError:
        pass
    return sorted(out)


def page_inner(src):
    """The inside of <div id="text"> of a reading page."""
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


def toc(site, bid, npages):
    """[(first page, title)] - the book's contents, one entry per starting page (the most specific
    title wins), or 20-page parts when the book has none."""
    try:
        with open(os.path.join(site, bid, "index.html"), encoding="ascii", errors="replace") as f:
            src = f.read()
    except OSError:
        src = ""
    starts = {}
    for _, page, title in TOC_RE.findall(src):
        n = int(page[1:])
        t = re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", "", title))).strip()
        if t and 1 <= n <= npages:
            starts[n] = t
    if not starts:
        return [(a, "Pages %d-%d" % (a, min(npages, a + PART - 1))) for a in range(1, npages + 1, PART)]
    out = sorted(starts.items())
    if out[0][0] > 1:
        out.insert(0, (1, "Opening pages"))
    return out


# ---------------------------------------------------------------- the text as one file
EXTRA_CSS = """
body { font-size: 20px; }
.pg { font-family: Arial, Helvetica, sans-serif; font-size: 14px; color: #888888; text-align: right;
      border-top: 1px solid #cccccc; margin: 1.6em 0 0.6em 0; padding-top: 4px; }
.toc a { color: #0645ad; }
@media (prefers-color-scheme: dark) {
  body { background: #000000; color: #e8e8e8; }
  #text a, .toc a { color: #8ab4f8; }
  .pg { border-color: #444444; }
}
"""


def book_html(site, bid, meta, css):
    pages = pages_of(site, bid)
    w = max(3, len(meta.get("first", "p001.html")) - 6)
    parts = []
    for n, name in pages:
        try:
            with open(os.path.join(site, bid, name), encoding="ascii", errors="replace") as f:
                inner = page_inner(f.read())
        except OSError:
            continue
        # links between pages become links inside this one file; the cast page is not included
        inner = re.sub(r'href="p[0-9]{3,4}\.html#', 'href="#', inner)
        inner = re.sub(r'href="(p[0-9]{3,4})\.html"', lambda m: 'href="#p%d"' % int(m.group(1)[1:]), inner)
        inner = re.sub(r'href="cast\.html"', 'href="#top"', inner)
        parts.append('<div class="pg"><a name="p%d" id="p%d"></a>page %d</div>\n%s' % (n, n, n, inner))
    contents = "".join('<div class="toc d0"><a href="#p%d">%s</a></div>\n' % (n, H.escape(t))
                       for n, t in toc(site, bid, len(pages)) if not t.startswith("Pages "))
    return ('<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>%s</title>\n'
            '<style type="text/css">\n%s\n%s</style>\n</head>\n<body>\n<div id="wrap"><a name="top"></a>\n'
            '<h1 class="booktitle">%s</h1>\n<div class="label">%s &middot; %d pages (page numbers as in the reader)</div>\n'
            '%s<div id="text">\n%s</div>\n</div>\n</body>\n</html>\n'
            % (H.escape(meta["title"]), css, EXTRA_CSS, H.escape(meta["title"]), H.escape(meta.get("authors", "")),
               len(pages), ("<h2>Contents</h2>\n" + contents) if contents else "", "\n".join(parts))).encode("utf-8")


# ---------------------------------------------------------------- audio
def id3(fields):
    """An ID3v2.3 tag with text frames (UTF-16)."""
    body = b""
    for fid, text in fields:
        data = b"\x01" + str(text).encode("utf-16") + b"\x00\x00"
        body += fid.encode("ascii") + len(data).to_bytes(4, "big") + b"\x00\x00" + data
    size = len(body)
    syncsafe = bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
    return b"ID3\x03\x00\x00" + syncsafe + body


def manifest(audio_dir, bid):
    try:
        with open(os.path.join(audio_dir, bid, "manifest.json"), encoding="utf-8") as f:
            pages = json.load(f).get("pages")
        return {int(k): e for k, e in pages.items() if str(k).isdigit() and isinstance(e, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def audio_parts(audio_dir, bid, npages, w, chapters):
    """[(chapter number, title, [mp3 path, ...], seconds)] - chapters with at least one page of audio; and the pages
    that have none yet."""
    man = manifest(audio_dir, bid)
    out, missing = [], []
    bounds = [a for a, _ in chapters] + [npages + 1]
    for i, (a, title) in enumerate(chapters):      # numbered by place in the contents: names stay put as audio is added
        files, secs = [], 0.0
        for n in range(a, bounds[i + 1]):
            e = man.get(n)
            path = os.path.join(audio_dir, bid, "p%0*d.mp3" % (w, n))
            if e and isinstance(e.get("d"), (int, float)) and e["d"] == 0:
                continue                                   # nothing to say on this page
            if e and os.path.isfile(path):
                files.append(path)
                secs += float(e["d"])
            else:
                missing.append(n)
        if files:
            out.append((i + 1, title, files, secs))
    return out, missing


def ranges(nums):
    out, start, prev = [], None, None
    for n in nums:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append((start, prev))
            start = prev = n
    if start is not None:
        out.append((start, prev))
    return ", ".join("%d" % a if a == b else "%d-%d" % (a, b) for a, b in out)


def hm(secs):
    secs = int(secs)
    return "%d h %02d min" % (secs // 3600, (secs % 3600) // 60) if secs >= 3600 else "%d min" % max(1, secs // 60)


# ---------------------------------------------------------------- the zip
def signature(root, site, audio_dir, books, ids, with_audio):
    """Everything the zip depends on (so an unchanged one is reused)."""
    sig = [with_audio, ids]
    for bid in ids:
        for p in (os.path.join(site, bid, "book.json"), os.path.join(site, bid, "index.html"),
                  os.path.join(root, "books", bid + ".epub")):
            try:
                st = os.stat(p)
                sig.append([p, st.st_mtime_ns, st.st_size])
            except OSError:
                sig.append([p, None])
        if with_audio and audio_dir:
            try:
                st = os.stat(os.path.join(audio_dir, bid, "manifest.json"))
                sig.append([bid, st.st_mtime_ns])
            except OSError:
                sig.append([bid, None])
    sig.append(os.path.getmtime(__file__))
    return sig


def build(root, site, audio_dir, state_dir, books, ids, marks, with_audio):
    """Path of an up-to-date zip of the books `ids` (built now if needed)."""
    out_dir = os.path.join(state_dir, "downloads")
    os.makedirs(out_dir, exist_ok=True)
    name = "reading-now-audio.zip" if with_audio else "reading-now.zip"
    path = os.path.join(out_dir, name)
    sig = signature(root, site, audio_dir, books, ids, with_audio)
    with _lock:
        try:
            with open(path + ".json", encoding="utf-8") as f:
                if json.load(f) == json.loads(json.dumps(sig)) and os.path.isfile(path):
                    return path
        except (OSError, ValueError):
            pass
        try:
            with open(os.path.join(site, "style.css"), encoding="utf-8") as f:
                css = f.read()
        except OSError:
            css = ""
        day = time.strftime("%Y-%m-%d")
        top = "Reading now %s/" % day
        tmp = path + ".tmp"
        readme = ["The books on your reading list on %s, to keep." % day, "",
                  "Each book has a folder with:",
                  "  - <title>.html  the whole book in one file; opens in any browser, also with no internet",
                  "    (on an iPhone: tap it in the Files app). Page numbers match the reader.",
                  "  - <title>.epub  the original book, for Apple Books or any e-reader (Files: Share > Books)."]
        if with_audio:
            readme += ["  - audio/        the book read aloud, one MP3 per chapter (as much as is made so far);",
                       "                  plays in the Files app, a music player or VLC, in track order."]
        readme.append("")
        with zipfile.ZipFile(tmp, "w", allowZip64=True) as zf:
            for bid in ids:
                meta = books[bid]
                title = safe_name(meta["title"])
                folder = top + title + "/"
                pages = pages_of(site, bid)
                w = max(3, len(meta.get("first", "p001.html")) - 6)
                zf.writestr(folder + title + ".html", book_html(site, bid, meta, css), zipfile.ZIP_DEFLATED)
                epub = os.path.join(root, "books", bid + ".epub")
                if os.path.isfile(epub):
                    zf.write(epub, folder + title + ".epub", zipfile.ZIP_STORED)
                img = os.path.join(site, bid, "img")
                if os.path.isdir(img):
                    for f in sorted(os.listdir(img)):
                        if not f.startswith(".") and os.path.isfile(os.path.join(img, f)):
                            zf.write(os.path.join(img, f), folder + "img/" + f, zipfile.ZIP_STORED)
                line = "%s (%s): %d pages" % (meta["title"], meta.get("authors", ""), len(pages))
                mark = marks.get(bid)
                if mark:
                    line += ", your bookmark: page %s" % mark.partition("|")[2]
                readme.append(line)
                if not with_audio:
                    continue
                parts, missing = audio_parts(audio_dir, bid, len(pages), w, toc(site, bid, len(pages))) if audio_dir else ([], [n for n, _ in pages])
                nch = len(toc(site, bid, len(pages)))
                tw = 3 if nch > 99 else 2
                total = 0.0
                for i, ptitle, files, secs in parts:
                    zi = zipfile.ZipInfo(folder + "audio/%0*d %s.mp3" % (tw, i, safe_name(ptitle, 60)),
                                         time.localtime()[:6])
                    zi.compress_type = zipfile.ZIP_STORED
                    with zf.open(zi, "w") as out:
                        out.write(id3([("TIT2", ptitle), ("TALB", meta["title"]), ("TPE1", meta.get("authors", "")),
                                       ("TRCK", "%d/%d" % (i, nch))]))
                        for fp in files:
                            with open(fp, "rb") as f:
                                while True:
                                    chunk = f.read(1 << 20)
                                    if not chunk:
                                        break
                                    out.write(chunk)
                    total += secs
                if missing:
                    readme.append("    audio: %s so far; not made yet for pages %s" % (hm(total), ranges(missing)))
                else:
                    readme.append("    audio: the whole book, %s" % hm(total))
            zf.writestr(top + "README.txt", "\n".join(readme) + "\n", zipfile.ZIP_DEFLATED)
        os.replace(tmp, path)
        with open(path + ".json", "w", encoding="utf-8") as f:
            json.dump(sig, f)
        return path


def estimate(root, site, audio_dir, ids):
    """(text bytes, audio bytes) roughly, for the buttons."""
    text = audio = 0
    for bid in ids:
        try:
            text += os.path.getsize(os.path.join(root, "books", bid + ".epub"))
        except OSError:
            pass
        try:
            text += sum(os.path.getsize(os.path.join(site, bid, n)) for _, n in pages_of(site, bid)) // 2
        except OSError:
            pass
        if audio_dir:
            for e in manifest(audio_dir, bid).values():
                if isinstance(e.get("s"), int):
                    audio += e["s"]
    return text, audio
