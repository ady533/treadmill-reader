"""Name cards for the people of a book (stdlib only; loaded by serve.py by path).

Data: <state dir>/people/<book-id>.json (a symlink to ~/data/treadmill/people; made with Claude - see
~/data/treadmill/people-work/):
  {"people": {"<id>": {"name": ..., "about": ...}, ...},
   "o": {"<page>": [["<name as written>", "<id>"], ...]},     the original pages, mentions in order
   "m": {"<page>": [...]}}                                    the modern-English pages
Each mention becomes <b class="who pn">name<span class="tip"><span class="tn">Full Name</span>about</span></b>
(the cards reader.js and style.css already show for a play's cast: hover, or tap on a phone). A person's
"refs": [[words in their about, id of the person meant], ...] makes those words tappable inside the card
(span.whoref): reader.js then shows that person's card in its place (or, on hover with a mouse, beside it).
A card ends with "Also named in": the people whose own cards have such a ref to this one. A mention is
looked for after the one before it, inside one stretch of text, as a whole word; one that is not found
(the page changed) is skipped. Card text is never a "word" (words.py), so highlighting is unaffected.
"""
import html
import re

TAG = re.compile(r"(<[^>]*>)")


def enc(s):
    """Text as the reader's pages write it (ASCII, numeric character references)."""
    return html.escape(s, quote=False).encode("ascii", "xmlcharrefreplace").decode("ascii")


def tip(person, people=None, pid=None):
    """The inside of a person's card; the others it names (refs) are marked to be tapped, and the others
    whose cards name this one (pid) are listed under it."""
    about = enc(person.get("about", ""))
    found = []
    for ref in sorted(person.get("refs") or [], key=lambda r: -len(r[0])):      # longest first
        words, other = enc(ref[0]), ref[1]
        if not words or other not in (people or {}) or not re.fullmatch(r"[a-z0-9-]+", other):
            continue
        for mt in re.finditer(r"(?<!\w)%s(?!\w)" % re.escape(words), about):
            if not any(mt.start() < e and a < mt.end() for a, e, _ in found):
                found.append((mt.start(), mt.end(), other))
                break
    for a, e, other in sorted(found, reverse=True):
        about = '%s%s%s' % (about[:a], whoref(other, about[a:e]), about[e:])
    here = {other for _, _, other in found}
    also = [whoref(k, enc(q.get("name", ""))) for k, q in (people or {}).items()
            if pid and k != pid and k not in here and re.fullmatch(r"[a-z0-9-]+", k)
            and any(r[1] == pid for r in q.get("refs") or [])]
    if also:
        about += '<span class="also">Also named in: %s</span>' % ", ".join(also)
    return '<span class="tn">%s</span>%s' % (enc(person.get("name", "")), about)


def whoref(pid, shown):
    return '<span class="whoref" data-p="%s">%s</span>' % (pid, shown)


def card(shown, person, people=None, pid=None):
    return '<b class="who pn">%s<span class="tip">%s</span></b>' % (shown, tip(person, people, pid))


def occurrences(fragment, surface):
    """Where `surface` is written in the fragment, as a whole word, outside links and cards: [(part, start,
    end)] in reading order (parts = TAG.split(fragment): text at even places, tags at odd ones)."""
    parts = TAG.split(fragment)
    want = re.compile(r"(?:\s|&nbsp;|&#160;)+".join(re.escape(enc(w)) for w in surface.split()))
    out, depth = [], 0
    for j, part in enumerate(parts):
        if j % 2:
            low = part.lower()
            if re.match(r"<(a|b class=\"who)\b", low):
                depth += 1
            elif re.match(r"</(a|b)>", low) and depth > 0:
                depth -= 1
            continue
        if depth:
            continue
        for mt in want.finditer(part):
            k, e = mt.start(), mt.end()
            before = part[k - 1] if k > 0 else " "
            after = part[e] if e < len(part) else " "
            if not (before.isalnum() or after.isalnum()):
                out.append((j, k, e))
    return out


def apply(fragment, mentions, people):
    """Cards for mentions [name as written, person id, n]: the n-th time that name is written on the page
    (n counts every time, tagged or not, so leaving one out never moves another). An entry without n takes
    the next time after the entry before it."""
    if not mentions:
        return fragment
    parts = TAG.split(fragment)
    cache, targets, last = {}, [], (-1, -1)
    for m in mentions:
        surface, pid = m[0], m[1]
        person = people.get(pid)
        if not person or not surface:
            continue
        if surface not in cache:
            cache[surface] = occurrences(fragment, surface)
        occ = cache[surface]
        if len(m) > 2 and isinstance(m[2], int):
            hit = occ[m[2] - 1] if 1 <= m[2] <= len(occ) else None
        else:
            hit = next((o for o in occ if (o[0], o[1]) > last), None)
        if hit is None:
            continue
        targets.append((hit, person, pid))
        last = (hit[0], hit[1])
    # cards go in from the end of the page backwards, so earlier places stay where they were
    done = []
    for (j, k, e), person, pid in sorted(targets, key=lambda t: (t[0][0], t[0][1]), reverse=True):
        part = parts[j]
        # take in the whole word around it ("Bradford," "Keimer&#8217;s"): a word is never split by a
        # card, so the reader's word numbering (words.py) stays the same with or without cards
        a, b = k, e
        while a > 0 and not part[a - 1].isspace():
            a -= 1
        while b < len(part) and not part[b].isspace():
            b += 1
        if any(jj == j and a < bb and aa < b for jj, aa, bb in done):
            continue                                  # one card per word
        parts[j] = part[:a] + card(part[a:b], person, people, pid) + part[b:]
        done.append((j, a, b))
    return "".join(parts)
