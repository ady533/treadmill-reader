"""Moving maps for a book (stdlib only; loaded by serve.py by path, like people.py).

Data: <state dir>/scenes/<book-id>.json (a symlink to ~/data/treadmill/scenes; made with Claude - see
~/data/treadmill/scenes-work/<book-id>/SPEC.md for the format) and <state dir>/scenes/<book-id>/<map>.json,
the base maps (land, rivers, streets, labels) in kilometres.

A scene's events are pinned to phrases of the text ("o" original, "m" modern English). They are found
here, in the page text exactly as the Listen page shows it, as runs of words numbered the way words.py
numbers them - so event word index i is the i-th <span class="w"> of that page, the same word the voice
highlight uses. A phrase that is not found (the page changed) is left out, never guessed.
"""
import re
from html import unescape

TAG = re.compile(r"(<[^>]*>)")


def norm(word):
    return re.sub(r"[^a-z0-9]", "", unescape(word).lower().replace("’", "").replace("'", ""))


def keys(tokens):
    """[(normalised word, index of the token)] for the tokens that have letters or digits."""
    out = []
    for i, t in enumerate(tokens):
        k = norm(t[0] if isinstance(t, (list, tuple)) else t)
        if k:
            out.append((k, i))
    return out


def find(ks, phrase, nth=1):
    """Index of the first token of the nth time `phrase` is written (words compared lower case, letters and
    digits only), or -1."""
    want = [w for w in (norm(x) for x in phrase.split()) if w]
    if not want:
        return -1
    seen = 0
    for j in range(len(ks) - len(want) + 1):
        if all(ks[j + q][0] == want[q] for q in range(len(want))):
            seen += 1
            if seen == nth:
                return ks[j][1]
    return -1


def count(ks, phrase):
    want = [w for w in (norm(x) for x in phrase.split()) if w]
    return sum(1 for j in range(len(ks) - len(want) + 1)
               if want and all(ks[j + q][0] == want[q] for q in range(len(want))))


def anchors(data, page_tokens, ver):
    """Where every event (and every scene's start / end) of the book is, in this version.
    page_tokens(n) -> (tokens of page n as served, the version actually served "o"/"m"), or None.
    Returns {"pages": {"<n>": word count}, "at": [[scene index, event index (-1 start, -2 end), page, word]]}"""
    cache, pages, at = {}, {}, []

    def toks(n):
        if n not in cache:
            r = page_tokens(n)
            cache[n] = (keys(r[0]), len(r[0]), r[1]) if r else None
        return cache[n]

    for si, sc in enumerate(data.get("scenes") or []):
        marks = [(-1, sc.get("start"))] + list(enumerate(sc.get("events") or [])) + [(-2, sc.get("end"))]
        for ei, ev in marks:
            if not isinstance(ev, dict) or not isinstance(ev.get("p"), int):
                continue
            t = toks(ev["p"])
            if not t:
                continue
            ks, total, used = t
            phrase = ev.get(used) or (ev.get("o") if used == "m" else None)
            if not isinstance(phrase, str):
                continue
            w = find(ks, phrase, int(ev.get("nth_" + (used if ev.get(used) else "o")) or ev.get("nth") or 1))
            if w < 0:
                continue
            if ei == -2:                                 # the map goes once the phrase has been said
                pos = [k[1] for k in ks]
                j = pos.index(w) + len([x for x in phrase.split() if norm(x)]) - 1
                w = pos[min(j, len(pos) - 1)]
            pages[str(ev["p"])] = total
            at.append([si, ei, ev["p"], w])
    return {"pages": pages, "at": at}


def mark(fragment, at, scan):
    """The fragment with <i class="ys-a" data-a="..."></i> just before word i for every i in `at`
    ({word index: data}); words numbered by words.py's scan (passed in), the text otherwise unchanged."""
    if not at:
        return fragment
    frag = fragment.replace("&nbsp;", "\u00a0").replace("&#160;", "\u00a0")
    out, i = [], 0
    for kind, text, _ in scan(frag):
        if kind == "word":
            if i in at:
                out.append('<i class="ys-a" data-a="%s"></i>' % at[i])
            i += 1
        out.append(text)
    return "".join(out).replace("\u00a0", "&nbsp;")
