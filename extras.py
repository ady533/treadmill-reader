"""Extra cards in a book's text: the works it quotes, the foods, the money and the customs a modern reader can't
picture (Ady, 11 Dec 2026: "these texts should ideally be downloaded and linkeable"; foods with "illustration,
comparison, nutritional value, confidence intervals"; "how much this might have cost. how long franklin might've
had to save for it"). Stdlib only; loaded by serve.py by path.

Data: <state dir>/extras/<book-id>.json (a symlink to ~/data/treadmill/extras; made by
~/data/treadmill/scenes-work/tools/extras_build.py from the research in ~/data/treadmill/notes and works):
  {"cards": {"<id>": {"name", "kind", "about", "facts": [[label, value]], "links": [{"t", "u", "k"}],
                      "pic": "<file in extras/<book>/pics>", "work": {"w": work id, "f": file no., "at": line},
                      "src": "how we know"}},
   "o": {"<page>": [["<phrase as written>", "<id>"], ...]}, "m": {...}}
Each phrase becomes a name card's twin, <b class="who pn nt">phrase<span class="tip">...</span></b>, so reader.js
and listen.js open it like a name card (hover, tap, placement) and words.py never counts its text. A phrase that
cannot be wrapped whole (a name card or a tag inside it) is wrapped as its longest piece that can; a word is never
split. The card is short; "More" opens the whole card as a page (/_x), "Read it" opens a quoted work at the
passage (/_work: our own page around the text, never the downloaded file as HTML).
Works texts: <state dir>/works/<book-id>/manifest.json + files (~/data/treadmill/works)."""
import html
import re

TAG = re.compile(r"(<[^>]*>)")
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,80}")
KINDS = {"food": "Food and drink", "money": "Money", "custom": "How things were", "place": "Place",
         "thing": "Thing", "book": "Book", "poem": "Poem", "pamphlet": "Pamphlet", "scripture": "Scripture",
         "periodical": "Periodical"}
SMALL = {"a", "an", "the", "of", "and", "or", "to", "in", "on", "at", "as", "with", "by", "for", "from", "had",
         "has", "have", "was", "were", "is", "it", "his", "her", "my", "our", "their", "that", "this", "which",
         "done", "be", "been", "i", "he", "she", "we", "they", "me", "him"}


def enc(s):
    """Text as the reader's pages write it (ASCII, numeric character references)."""
    return html.escape(str(s), quote=False).encode("ascii", "xmlcharrefreplace").decode("ascii")


def attr(s):
    return html.escape(str(s), quote=True).encode("ascii", "xmlcharrefreplace").decode("ascii")


def short(text, n=230):
    """At most about n characters, cut at the end of a sentence where one is near."""
    text = (text or "").strip()
    if len(text) <= n:
        return text, False
    cut = max(text.rfind(". ", 0, n), text.rfind("? ", 0, n), text.rfind("! ", 0, n))
    if cut < n * 0.45:
        cut = text.rfind(" ", 0, n - 1)
        return text[:max(cut, 1)].rstrip(",;:") + "…", True
    return text[:cut + 1], True


def safe_url(u):
    return isinstance(u, str) and re.match(r"https?://[^\s\"'<>]+$", u) is not None


def kind_line(card):
    k = card.get("kind") or ""
    return KINDS.get(k, k.capitalize())


def work_href(bid, w):
    """/_work link for a card's {"w", "f", "at"} (at = a line to open at)."""
    if not isinstance(w, dict) or not ID.fullmatch(str(w.get("w", ""))):
        return None
    f = w.get("f") if isinstance(w.get("f"), int) else 0
    at = w.get("at") if isinstance(w.get("at"), int) and w.get("at") > 0 else 0
    href = "/_work?b=%s&w=%s&f=%d" % (bid, w["w"], f)
    if at:
        href += "&at=%d#L%d" % (at, max(1, at - 3))
    return href


def tip(card, bid, cid):
    """The inside of one card, kept short: name, kind, a few sentences, the picture, three facts, the links."""
    out = ['<span class="tn">%s</span>' % enc(card.get("name", ""))]
    k = kind_line(card)
    if k:
        out.append('<span class="nk">%s</span>' % enc(k))
    about, cut = short(card.get("about", ""))
    if about:
        out.append(enc(about))
    pic = card.get("pic")
    if isinstance(pic, str) and ID.fullmatch(pic.rsplit(".svg", 1)[0]):
        out.append('<img class="np" src="/_xpic?b=%s&p=%s" width="240" height="160" alt="">'
                   % (bid, attr(pic.rsplit(".svg", 1)[0])))
    facts = [f for f in card.get("facts") or [] if isinstance(f, (list, tuple)) and len(f) == 2]
    for f in facts[:3]:
        out.append('<span class="nf"><span class="nfk">%s</span> %s</span>' % (enc(f[0]), enc(f[1])))
    links = []
    href = work_href(bid, card.get("work"))
    if href:
        links.append('<a href="%s" target="_blank" rel="noopener noreferrer">Read it</a>' % attr(href))
    if cut or len(facts) > 3 or card.get("links") or card.get("src"):
        links.append('<a href="/_x?b=%s&c=%s" target="_blank" rel="noopener noreferrer">More</a>' % (bid, cid))
    if links:
        out.append('<span class="nl">%s</span>' % " &middot; ".join(links))
    return "".join(out)


def card_html(shown, card, bid, cid, dot=False):
    if dot:     # Listen: the words stay plain words (a tap plays from there); a dot after them opens the card
        return ('<span class="ntx">%s</span><b class="who pn nt nd" role="button" aria-label="%s">'
                '<span class="tip">%s</span></b>' % (shown, attr(card.get("name", "")), tip(card, bid, cid)))
    return '<b class="who pn nt">%s<span class="tip">%s</span></b>' % (shown, tip(card, bid, cid))


def spans(fragment):
    """The text parts of a fragment outside links and cards: [(part index, text)]."""
    parts = TAG.split(fragment)
    out, depth = [], 0
    for j, part in enumerate(parts):
        if j % 2:
            low = part.lower()
            if re.match(r"<(a|b class=\"who)\b", low):
                depth += 1
            elif re.match(r"</(a|b)>", low) and depth > 0:
                depth -= 1
            continue
        if not depth and part.strip():
            out.append((j, part))
    return parts, out


def pattern(words):
    return re.compile(r"(?:\s|&nbsp;|&#160;)+".join(re.escape(enc(w)) for w in words))


def find(parts, texts, words, taken):
    """The first place `words` is written in one text part, whole words, not over a card already put in."""
    want = pattern(words)
    for j, part in texts:
        for mt in want.finditer(part):
            k, e = mt.start(), mt.end()
            before = part[k - 1] if k > 0 else " "
            after = part[e] if e < len(part) else " "
            if before.isalnum() or after.isalnum():
                continue
            a, b = k, e                   # the whole words around it, as people.py does: never split a word
            while a > 0 and not part[a - 1].isspace():
                a -= 1
            while b < len(part) and not part[b].isspace():
                b += 1
            if any(jj == j and a < bb and aa < b for jj, aa, bb in taken):
                continue
            return j, a, b
    return None


def piece(parts, texts, words, taken):
    """The longest run of the phrase's words that can be wrapped (punctuation at its ends may be left out, as it
    is often outside an <i>), first with a word that says something, then any two small words."""
    n = len(words)
    for need_real in (True, False):
        for size in range(n - 1, 0 if need_real else 1, -1):
            for i in range(0, n - size + 1):
                sub = list(words[i:i + size])
                real = any(re.sub(r"\W", "", w).lower() not in SMALL and len(re.sub(r"\W", "", w)) >= 3 for w in sub)
                if real != need_real:
                    continue
                for cand in (sub, sub[:-1] + [sub[-1].rstrip(".,;:!?’'\"")]):
                    cand = [w for w in cand if w]
                    if cand:
                        hit = find(parts, texts, cand, taken)
                        if hit:
                            return hit
    return None


def apply(fragment, mentions, cards, bid, dot=False):
    """Cards for mentions [[phrase as written, card id], ...] on one page of the reader
    (dot: the Listen page's form, where the card opens from a dot after the phrase, see card_html)."""
    if not mentions or not cards:
        return fragment
    parts, texts = spans(fragment)
    taken, hits = [], []
    for m in mentions:
        if not isinstance(m, (list, tuple)) or len(m) < 2:
            continue
        phrase, cid = m[0], m[1]
        card = cards.get(cid)
        if not card or not isinstance(phrase, str) or not ID.fullmatch(str(cid)):
            continue
        words = phrase.split()
        hit = find(parts, texts, words, taken)
        if hit is None:                   # a name card or a tag inside it: its longest piece that can be wrapped,
            hit = piece(parts, texts, words, taken)          # a piece with a real word in it before one without
        if hit is None:
            continue
        taken.append(hit)
        hits.append((hit, card, cid))
    for (j, a, b), card, cid in sorted(hits, key=lambda h: (h[0][0], h[0][1]), reverse=True):
        part = parts[j]
        parts[j] = part[:a] + card_html(part[a:b], card, bid, cid, dot) + part[b:]
    return "".join(parts)


# ------------------------------------------------------------------ pages of their own (opened in a new tab)
CSS = ("body{margin:0;padding:18px 20px 60px;font:20px/1.5 Georgia,serif;color:#1c1c1c;background:#fbf8f1}"
       "main{max-width:42em;margin:0 auto}h1{font-size:1.35em;margin:0 0 4px}.k{color:#776;font:15px Arial,sans-serif;"
       "text-transform:uppercase;letter-spacing:.05em}table{border-collapse:collapse;margin:14px 0;width:100%%}"
       "td{border-top:1px solid #ddd;padding:6px 8px;vertical-align:top}td:first-child{color:#665;width:38%%}"
       "img{display:block;width:100%%;max-width:600px;height:auto;margin:14px 0;border:1px solid #ccc}"
       "a{color:#0645ad}.s{font-size:.8em;color:#555;white-space:pre-wrap}pre{font:18px/1.45 Georgia,serif;"
       "white-space:pre-wrap;margin:0}.ln{color:#999;font:12px Arial,sans-serif;display:inline-block;width:4.5em;"
       "user-select:none}.hit{background:#fff3b0}.nav{margin:16px 0;font:16px Arial,sans-serif}"
       "%s")
DARK = ("body{color:#eee;background:#141414}td{border-color:#333}td:first-child,.k{color:#aaa}a{color:#8ab4f8}"
        ".s{color:#aaa}.hit{background:#4a4220}img{border-color:#333}")


def doc(title, body, dark=False):
    return ("<!DOCTYPE html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,"
            "initial-scale=1\"><title>%s</title><style>%s</style></head><body><main>%s</main></body></html>"
            % (enc(title), CSS % (DARK if dark else ""), body))


def card_page(card, bid, cid, dark=False):
    """The whole card: all of the text, the picture large, every fact and link, and how we know."""
    b = ['<p class="k">%s</p><h1>%s</h1>' % (enc(kind_line(card)), enc(card.get("name", "")))]
    if card.get("about"):
        b.append("<p>%s</p>" % enc(card["about"]))
    pic = card.get("pic")
    if isinstance(pic, str) and ID.fullmatch(pic.rsplit(".svg", 1)[0]):
        b.append('<img src="/_xpic?b=%s&p=%s" alt="">' % (bid, attr(pic.rsplit(".svg", 1)[0])))
    facts = [f for f in card.get("facts") or [] if isinstance(f, (list, tuple)) and len(f) == 2]
    if facts:
        b.append("<table>%s</table>" % "".join("<tr><td>%s</td><td>%s</td></tr>" % (enc(k), enc(v)) for k, v in facts))
    links = []
    href = work_href(bid, card.get("work"))
    if href:
        links.append('<li><a href="%s">Read it here</a></li>' % attr(href))
    for L in card.get("links") or []:
        if isinstance(L, dict) and safe_url(L.get("u")):
            links.append('<li><a href="%s" target="_blank" rel="noopener noreferrer">%s</a>%s</li>'
                         % (attr(L["u"]), enc(L.get("t") or L["u"]), " (%s)" % enc(L["k"]) if L.get("k") else ""))
    if links:
        b.append("<h2>Links</h2><ul>%s</ul>" % "".join(links))
    if card.get("src"):
        b.append('<h2>How we know</h2><p class="s">%s</p>' % enc(card["src"]))
    return doc(card.get("name", ""), "".join(b), dark)


def work_page(work, f, lines, start, at, bid, dark=False, clean=False):
    """A window of a downloaded text, ours around it: lines start.. (1-based), line `at` marked.
    clean: True when `lines` are the machine-cleaned copy, "raw" when the scan text is shown but a cleaned copy
    exists. Runs of blank lines show as one (every line keeps its #L anchor)."""
    fi = work["files"][f]
    rawq = "&raw=1" if clean == "raw" else ""
    title = work.get("title", "")
    head = '<p class="k">%s</p><h1>%s</h1>' % (enc(", ".join(str(x) for x in (work.get("author"), work.get("year")) if x)),
                                              enc(title))
    meta = []
    here = "/_work?b=%s&w=%s&f=%d&from=%d" % (bid, work["id"], f, start)
    if clean is True:
        meta.append('Corrected by machine (Claude) line for line from the scan text, not proofread;'
                    ' a word in [brackets] is a guess where the scan is unreadable'
                    ' &middot; <a href="%s&raw=1">show the scan text</a>' % here)
    elif clean == "raw":
        meta.append('This is the scan text as it came &middot; <a href="%s">show the corrected text</a>' % here)
    if fi.get("edition"):
        meta.append(enc(fi["edition"]))
    if fi.get("licence"):
        meta.append(enc(fi["licence"]))
    if safe_url(fi.get("source_url")):
        meta.append('<a href="%s" target="_blank" rel="noopener noreferrer">source</a>' % attr(fi["source_url"]))
    meta.append('<a href="/_workfile?b=%s&w=%s&f=%d">download the file</a>' % (bid, work["id"], f))
    if safe_url(work.get("read_online")):
        meta.append('<a href="%s" target="_blank" rel="noopener noreferrer">read online</a>' % attr(work["read_online"]))
    span = 400
    end = min(len(lines), start - 1 + span)
    nav = []
    if start > 1:
        nav.append('<a href="/_work?b=%s&w=%s&f=%d&from=%d%s">&larr; earlier</a>' % (bid, work["id"], f, max(1, start - span), rawq))
    nav.append("lines %d-%d of %d" % (start, end, len(lines)))
    if end < len(lines):
        nav.append('<a href="/_work?b=%s&w=%s&f=%d&from=%d%s">later &rarr;</a>' % (bid, work["id"], f, end + 1, rawq))
    nav = '<p class="nav">%s</p>' % " &middot; ".join(nav)
    rows = []
    for i in range(start, end + 1):
        t = lines[i - 1].rstrip("\r\n")
        if not t.strip() and i > start and not lines[i - 2].strip() and i != at:
            rows.append('<span id="L%d"></span>' % i)       # a run of blank lines shows as one
            continue
        rows.append('<span id="L%d"%s><span class="ln">%d</span>%s</span>\n'
                    % (i, ' class="hit"' if i == at else "", i, enc(t)))
    body = head + '<p class="s">%s</p>' % " &middot; ".join(meta) + nav + "<pre>%s</pre>" % "".join(rows) + nav
    return doc(title, body, dark)
