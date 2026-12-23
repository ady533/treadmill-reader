"""Name cards: a card on every person named in the text (tap or hover the name). In the book's work folder:

  1. Write names/people.json, the who's who (by hand, or the "names" job of job.py):
       {"people": {"<id>": {"name": "Josiah Franklin",
                            "about": "One or two plain sentences: who they are and why they matter here.",
                            "aka": ["Josiah", "Josiah Franklin"],     every way the text writes the name
                            "pages": [9, 10, 11],                     the pages they are on (leave out: every page)
                            "refs": [["Peter Folger", "peter-folger"]]   optional: words in "about" that open
                           }}}                                          another person's card
     ids: lower-case letters, digits and -. Two people who share a name form ("Thomas") must have "pages" that
     do not overlap on that form, or the draft cannot tell them apart and asks you (names/flags.txt).
  2. python3 -I names.py draft [--first] [--force]
       finds every name form on the pages of its people and pins it: names/mentions.json
       {"o": {"<page>": [["Josiah", "josiah-franklin", 1], ...]}, "m": {...}}  ([name as written, id, the n-th time
       that name is written on the page]). --first: only the first time each person is named on a page.
       What it could not decide goes to names/flags.txt: fix people.json and draft again, or edit mentions.json
       (it will not overwrite an edited mentions.json without --force).
  3. python3 -I names.py check       every mention lands where it says, with the reader's own code
  4. python3 -I names.py install     -> <install>/.treadmill/people/<book>.json (live at once)
     python3 -I names.py remove      takes the book's name cards out of the reader again"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402

P = paths.module("people")
BOOK, HERE = paths.book_here()
REG_PATH = os.path.join(HERE, "names", "people.json")
MENT_PATH = os.path.join(HERE, "names", "mentions.json")
FLAGS = os.path.join(HERE, "names", "flags.txt")
DEST = os.path.join(paths.STATE, "people", BOOK + ".json")
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,80}")


def registry():
    try:
        reg = json.load(open(REG_PATH, encoding="utf-8"))["people"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        sys.exit("names/people.json: %s" % e)
    errs = []
    for pid, p in reg.items():
        if not ID.fullmatch(pid):
            errs.append("bad id %r" % pid)
        if not isinstance(p, dict) or not p.get("name") or not p.get("about"):
            errs.append("%s: needs a name and an about" % pid)
            continue
        if not all(isinstance(a, str) and a.strip() for a in p.get("aka") or []):
            errs.append("%s: aka must be a list of names" % pid)
        if p.get("pages") is not None and not all(isinstance(n, int) for n in p["pages"]):
            errs.append("%s: pages must be a list of page numbers" % pid)
        for r in p.get("refs") or []:
            if not (isinstance(r, list) and len(r) == 2 and r[1] in reg and r[0] in p["about"]):
                errs.append("%s: ref %r: [words in its about, id of another person]" % (pid, r))
    if errs:
        sys.exit("names/people.json:\n  " + "\n  ".join(errs))
    return reg


def on_page(p, n):
    return p.get("pages") is None or n in p["pages"]


def draft(first, force):
    reg = registry()
    if os.path.exists(MENT_PATH) and os.path.exists(MENT_PATH + ".made") and not force:
        if os.path.getmtime(MENT_PATH) > os.path.getmtime(MENT_PATH + ".made") + 1:
            sys.exit("names/mentions.json was edited since the last draft; use --force to draft it again anyway")
    forms = {}
    for pid, p in reg.items():
        for a in p.get("aka") or [p["name"]]:
            forms.setdefault(a.strip(), []).append(pid)
    out, flags, total = {"o": {}, "m": {}}, [], 0
    for n in paths.pages(BOOK):
        for ver in ("o", "m"):
            frag = paths.fragment(BOOK, n, ver)
            if frag is None:
                continue
            taken, found, seen = [], [], set()
            for a in sorted(forms, key=len, reverse=True):          # longest name forms first
                for k, o in enumerate(P.occurrences(frag, a), 1):
                    if any(o[0] == t[0] and o[1] < t[2] and t[1] < o[2] for t in taken):
                        continue                                    # inside a longer name already found
                    taken.append(o)
                    cands = [pid for pid in forms[a] if on_page(reg[pid], n)]
                    if len(cands) == 1:
                        found.append((o[0], o[1], [a, cands[0], k]))
                    elif len(cands) > 1:
                        flags.append("p%d %s: %r could be %s - left out" % (n, ver, a, " or ".join(cands)))
            found.sort()
            ments = []
            for _, _, m in found:
                if first and m[1] in seen:
                    continue
                seen.add(m[1])
                ments.append(m)
            if ments:
                out[ver][str(n)] = ments
                total += len(ments)
    paths.write_json(MENT_PATH, out, ensure_ascii=False, indent=0)
    open(MENT_PATH + ".made", "w").write("")
    with open(FLAGS, "w", encoding="utf-8") as f:
        f.write("\n".join(flags) + ("\n" if flags else ""))
    print("draft: %d name tags on %d pages -> %s; %d to look at in %s" % (
        total, len(set(out["o"]) | set(out["m"])), MENT_PATH, len(flags), FLAGS))


def mentions():
    try:
        d = json.load(open(MENT_PATH, encoding="utf-8"))
    except (OSError, ValueError) as e:
        sys.exit("names/mentions.json: %s (run: python3 -I names.py draft)" % e)
    return d


def check(quiet=False):
    reg, d, errs, total = registry(), mentions(), [], 0
    for ver in ("o", "m"):
        for pg, ments in sorted((d.get(ver) or {}).items(), key=lambda kv: int(kv[0])):
            frag = paths.fragment(BOOK, int(pg), ver)
            if frag is None:
                errs.append("p%s %s: there is no such page" % (pg, ver))
                continue
            for x in ments:
                if not (isinstance(x, list) and len(x) in (2, 3) and isinstance(x[0], str) and x[1] in reg):
                    errs.append("p%s %s: bad entry %r (unknown id?)" % (pg, ver, x))
            good = [x for x in ments if isinstance(x, list) and len(x) in (2, 3) and x[1] in reg]
            got = P.apply(frag, good, reg).count('class="who pn"')
            total += got
            if got != len(good):
                for k in range(1, len(good) + 1):
                    if P.apply(frag, good[:k], reg).count('class="who pn"') < k:
                        errs.append("p%s %s: %r is not found there (as a whole word, the n-th time)" % (pg, ver, good[k - 1]))
                        break
    if not quiet:
        print("OK: %d name tags land" % total if not errs else "%d problem(s):\n  %s" % (len(errs), "\n  ".join(errs)))
    return errs


def install():
    if check(quiet=True):
        check()
        sys.exit("nothing installed: fix the problems above")
    reg, d = registry(), mentions()
    used = {x[1] for v in ("o", "m") for ms in (d.get(v) or {}).values() for x in ms}
    people = {}
    for k, v in reg.items():
        if k in used:
            people[k] = {"name": v["name"], "about": v["about"]}
            if v.get("refs"):
                people[k]["refs"] = v["refs"]
    data = {"what": "name cards for %s, made by names.py" % BOOK, "people": people,
            "o": d.get("o") or {}, "m": d.get("m") or {}}
    paths.write_json(DEST, data, ensure_ascii=False)
    print("installed %d people, %d tags -> %s" % (len(people), sum(len(ms) for v in ("o", "m")
                                                                    for ms in data[v].values()), DEST))


def main():
    a = sys.argv[1:]
    if a[:1] == ["draft"]:
        draft("--first" in a, "--force" in a)
    elif a == ["check"]:
        sys.exit(1 if check() else 0)
    elif a == ["install"]:
        install()
    elif a == ["remove"]:
        if os.path.exists(DEST):
            os.remove(DEST)
            print("removed", DEST)
        else:
            print("nothing installed for", BOOK)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
