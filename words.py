"""The words of a reader page, numbered one way for everyone (stdlib only; loaded by path).

serve.py wraps every word of the page text it shows on the Listen page in <span class="w"> (wrap()),
and tts.py times every word against the audio (tokens()), so word number i means the same word in
both. A word is a run of non-space characters between tags; &nbsp; counts as a space. Each word also
says whether it is read aloud: the same parts are left out as in tts.py's SpeechParser (footnote numbers
<sup>, a play's modern column td.m and its both-columns copy tr.b). The text of a name card (span.tip,
e.g. the people cards serve.py adds) is not a word at all, so adding or changing cards never shifts the
numbering.
"""
import re
from html import unescape

TAG = re.compile(r"(<[^>]*>)")
TAG_PARTS = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)([^>]*)>")
CLASS = re.compile(r"""\bclass\s*=\s*["']([^"']*)["']""")
SKIP_TAGS = {"sup", "script", "style", "svg", "nav"}
VOID = {"br", "hr", "img", "meta", "link", "input", "area", "base", "col", "param", "source", "wbr"}
SPACE = re.compile(r"(\s+)")


def scan(fragment):
    """(kind, text, spoken) for every piece of the fragment, in order: kind "tag", "space" or "word"."""
    fragment = fragment.replace("&nbsp;", " ").replace("&#160;", " ")
    stack, skip, hide = [], 0, 0
    for part in TAG.split(fragment):
        if not part:
            continue
        if part.startswith("<"):
            m = TAG_PARTS.match(part)
            if m:
                close, tag, rest = m.group(1), m.group(2).lower(), m.group(3)
                if close:
                    for i in range(len(stack) - 1, -1, -1):
                        if stack[i][0] == tag:
                            skip -= sum(1 for _, sk, _ in stack[i:] if sk)
                            hide -= sum(1 for _, _, hd in stack[i:] if hd)
                            del stack[i:]
                            break
                elif tag not in VOID and not rest.rstrip().endswith("/"):
                    c = CLASS.search(rest)
                    cls = " %s " % (c.group(1) if c else "")
                    sk = (tag in SKIP_TAGS or " tip " in cls or (tag == "td" and " m " in cls)
                          or (tag == "tr" and " b " in cls))
                    hd = " tip " in cls
                    stack.append((tag, sk, hd))
                    skip += 1 if sk else 0
                    hide += 1 if hd else 0
            yield ("tag", part, False)
            continue
        if hide:
            yield ("tag", part, False)              # card text: shown as it is, never a word
            continue
        for piece in SPACE.split(part):
            if not piece:
                continue
            if piece.isspace():
                yield ("space", piece, False)
            else:
                yield ("word", piece, skip == 0)


def tokens(fragment):
    """[(word as written, read aloud?)] - word i is the i-th <span class="w"> of wrap(fragment)."""
    return [(t, sp) for kind, t, sp in scan(fragment) if kind == "word"]


def wrap(fragment):
    return "".join('<span class="w">%s</span>' % t if kind == "word" else t for kind, t, _ in scan(fragment))


def norm(word):
    """A word for matching: lower case letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", unescape(word).lower())


def parts(word):
    """The matchable pieces of one written word ("grammar-schools" -> grammar, schools)."""
    return [p for p in (norm(x) for x in re.split(r"[-‐-―/]+|&#821[12];|&mdash;|&ndash;", word)) if p]
