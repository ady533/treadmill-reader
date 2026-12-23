"""Check scene files (run in the book's work folder):
    python3 -I check.py parts/<file>.json [...]      (or: all = every file in parts/)
Each phrase must be found in the real page (original "o" and modern "m") by the reader's own code (scenes.py and
words.py of the install), exactly once (or give "nth"); icons, modes and maps must be known; coordinates must be
inside the map; pictures must exist and have the layers named; events must run forward through the text.
Prints OK or the problems."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402

S = paths.module("scenes")
W = paths.module("words")
BOOK, HERE = paths.book_here()
MAPS = json.load(open(os.path.join(HERE, "maps.json")))
ICONS = set(json.load(open(os.path.join(paths.TOOLS, "icons.json"))))
MODES = {"sail", "ship", "boat", "row", "walk", "ride", "coach", "swim"}

_cache = {}
def keys(n, ver):
    if (n, ver) not in _cache:
        frag = paths.fragment(BOOK, n, ver)
        _cache[(n, ver)] = None if frag is None else S.keys(W.tokens(frag))
    return _cache[(n, ver)]

def ll_ok(ll, box):
    return (isinstance(ll, list) and len(ll) == 2 and all(isinstance(v, (int, float)) for v in ll)
            and box[0] <= ll[0] <= box[2] and box[1] <= ll[1] <= box[3])

def check_anchor(where, ev, errs, last):
    if not isinstance(ev.get("p"), int):
        errs.append("%s: no page number p" % where); return last
    pos = {}
    for ver in ("o", "m"):
        ks = keys(ev["p"], ver)
        if ks is None:
            if ver == "m": continue           # no modern page: the original's phrase is used
            errs.append("%s: no page %d" % (where, ev["p"])); continue
        ph = ev.get(ver)
        if not isinstance(ph, str) or not ph.strip():
            errs.append("%s: no %r phrase" % (where, ver)); continue
        nth = int(ev.get("nth_" + ver) or ev.get("nth") or 1)
        c = S.count(ks, ph)
        if c == 0:
            errs.append("%s: %s phrase %r not found on page %d" % (where, ver, ph, ev["p"]))
        elif c > 1 and not (ev.get("nth_" + ver) or ev.get("nth")):
            errs.append("%s: %s phrase %r is on page %d %d times - make it longer or give nth" % (where, ver, ph, ev["p"], c))
        else:
            w = S.find(ks, ph, nth)
            pos[ver] = (ev["p"], w)
            if last.get(ver) and (ev["p"], w) < last[ver]:
                errs.append("%s: %s phrase comes before the previous event's in the text" % (where, ver))
    out = dict(last); out.update(pos)
    return out

PICS = os.path.join(HERE, "pics")
def pic_layers(pid):
    """The layers of picture pid (None when there is no such picture)."""
    path = os.path.join(PICS, pid + ".svg")
    if not re.fullmatch(r"[a-z0-9-]+", pid or "") or not os.path.exists(path):
        return None
    svg = open(path, encoding="utf-8").read()
    layers = set(re.findall(r'data-layer="([^"]+)"', svg))
    later = re.match(r"\s*<!--\s*later:([^>]*?)-->", svg)
    for x in (later.group(1).split() if later else []):
        if x not in layers:
            PIC_PROBLEMS.add("picture %s: the later: comment names %r, which no element has as data-layer" % (pid, x))
    return layers
PIC_PROBLEMS = set()

def check_board(name, sc, errs):
    kind = sc["kind"]
    last = {}
    if sc.get("start"): last = check_anchor(name + " start", sc["start"], errs, last)
    if kind == "table":
        cols = sc.get("columns") or []
        if not 2 <= len(cols) <= 5: errs.append("%s: a table needs 2-5 columns" % name)
        things = sc.get("rows") or []
        for r in things:
            if len(r.get("cells") or []) != len(cols): errs.append("%s: row %s has %d cells for %d columns" % (name, r.get("id"), len(r.get("cells") or []), len(cols)))
            for c in r.get("cells") or []:
                if not isinstance(c, str) or len(c) > 30: errs.append("%s: row %s: a cell must be a string of <= 30 characters: %r" % (name, r.get("id"), c))
    else:
        things = sc.get("items") or []
        for it in things:
            if not it.get("label") or len(it["label"]) > 40: errs.append("%s: item %s label missing or > 40 characters" % (name, it.get("id")))
            if len(it.get("note") or "") > 110: errs.append("%s: item %s note > 110 characters" % (name, it.get("id")))
            if len(it.get("value") or "") > 16: errs.append("%s: item %s value > 16 characters" % (name, it.get("id")))
            if it.get("icon") and it["icon"] not in ICONS: errs.append("%s: item %s unknown icon %r" % (name, it.get("id"), it["icon"]))
            if kind == "timeline" and not isinstance(it.get("t"), (int, float)): errs.append("%s: timeline item %s needs a year t" % (name, it.get("id")))
    ids = [x.get("id") for x in things]
    if not ids: errs.append("%s: no %s" % (name, "rows" if kind == "table" else "items"))
    if len(set(ids)) != len(ids) or not all(isinstance(i, str) and re.fullmatch(r"[a-z0-9-]+", i) for i in ids):
        errs.append("%s: ids must be unique, lower case letters, digits and -" % name)
    curpic = None              # a board's event may switch the panel to a picture ("pic": id) and back ("pic": "")
    for ei, ev in enumerate(sc.get("events") or []):
        where = "%s event %d" % (name, ei)
        last = check_anchor(where, ev, errs, last)
        if "pic" in ev:
            curpic = ev["pic"] or None
            if curpic and pic_layers(curpic) is None: errs.append("%s: no picture pics/%s.svg" % (where, curpic))
        layers = (pic_layers(curpic) or []) if curpic else []
        for k in (ev.get("show") or []) + (ev.get("hide") or []) + ([ev["focus"]] if ev.get("focus") else []):
            if k not in ids and k not in layers:
                errs.append("%s: shows/focuses %r, which is not an id of this scene%s" % (where, k, " nor a layer of picture " + curpic if curpic else ""))
        if not ev.get("cap"): errs.append("%s: no caption" % where)
        elif len(ev["cap"]) > 90: errs.append("%s: caption longer than 90 characters" % where)
    if not (sc.get("events") or []): errs.append("%s: no events" % name)
    if sc.get("end"): check_anchor(name + " end", sc["end"], errs, last)
    else: errs.append("%s: no end" % name)

def check(path):
    errs = []
    PIC_PROBLEMS.clear()
    try:
        d = json.load(open(path))
    except ValueError as e:
        return ["not valid JSON: %s" % e]
    for si, sc in enumerate(d.get("scenes") or []):
        name = "scene %d (%s)" % (si, sc.get("id"))
        kind = sc.get("kind", "map")
        if kind not in ("map", "list", "table", "timeline", "picture"):
            errs.append("%s: unknown kind %r" % (name, kind)); continue
        if kind in ("list", "table", "timeline"):
            check_board(name, sc, errs); continue
        if kind == "picture":            # no map: no places, route, shapes, at or cam
            if pic_layers(sc.get("pic")) is None: errs.append("%s: no picture pics/%s.svg" % (name, sc.get("pic")))
            for k in ("map", "places", "route", "shapes"):
                if sc.get(k): errs.append("%s: a picture scene has no %s" % (name, k))
            sc = dict(sc, places={}, route=[], shapes=[])
            box = None
        else:
            mp = MAPS.get(sc.get("map"))
            if not mp:
                errs.append("%s: unknown map %r (have: %s)" % (name, sc.get("map"), ", ".join(MAPS) or "none yet: see addmap.py")); continue
            box = mp["ll_box"]
        places = sc.get("places") or {}
        for pid, pl in places.items():
            if not re.fullmatch(r"[a-z0-9-]+", pid): errs.append("%s: bad place id %r" % (name, pid))
            if not ll_ok(pl.get("ll"), box): errs.append("%s: place %s ll %r not inside map %s %r" % (name, pid, pl.get("ll"), sc["map"], box))
            if not pl.get("name"): errs.append("%s: place %s has no name" % (name, pid))
        prev = None
        for li, leg in enumerate(sc.get("route") or []):
            if leg.get("mode") not in MODES: errs.append("%s: leg %d mode %r (one of %s)" % (name, li, leg.get("mode"), sorted(MODES)))
            pts = leg.get("pts") or []
            if len(pts) < 2: errs.append("%s: leg %d needs 2+ points" % (name, li))
            for p in pts:
                if not ll_ok(p, box): errs.append("%s: leg %d point %r outside map" % (name, li, p)); break
            if prev and pts and pts[0] != prev: errs.append("%s: leg %d does not start where leg %d ends" % (name, li, li - 1))
            prev = pts[-1] if pts else prev
        shape_ids = set()
        for sh in sc.get("shapes") or []:
            shape_ids.add(sh.get("id"))
            t = sh.get("type")
            if t == "circle":
                if not ll_ok(sh.get("ll"), box) or not isinstance(sh.get("r_km"), (int, float)): errs.append("%s: circle %s needs ll inside the map and r_km" % (name, sh.get("id")))
            elif t in ("poly", "line"):
                if len(sh.get("pts") or []) < 2 or not all(ll_ok(q, box) for q in sh["pts"]): errs.append("%s: %s %s needs 2+ pts inside the map" % (name, t, sh.get("id")))
            else:
                errs.append("%s: shape %s type must be circle, poly or line" % (name, sh.get("id")))
        curpic = sc.get("pic") if kind == "picture" else None
        last = {}
        if sc.get("start"): last = check_anchor(name + " start", sc["start"], errs, last)
        for ei, ev in enumerate(sc.get("events") or []):
            where = "%s event %d" % (name, ei)
            last = check_anchor(where, ev, errs, last)
            if box is None and (ev.get("at") is not None or ev.get("cam") is not None or ev.get("icon")):
                errs.append("%s: a picture scene's events have no at, cam or icon" % where); continue
            at = ev.get("at")
            if at is not None and not (isinstance(at, str) and at in places) and not ll_ok(at, box):
                errs.append("%s: at %r is neither a place id of this scene nor [lon, lat] inside the map" % (where, at))
            if ev.get("icon") and ev["icon"] not in ICONS: errs.append("%s: unknown icon %r" % (where, ev["icon"]))
            cam = ev.get("cam")
            if cam is not None and not (isinstance(cam, list) and len(cam) == 3 and ll_ok(cam[:2], box) and isinstance(cam[2], (int, float)) and cam[2] > 0):
                errs.append("%s: cam must be [lon, lat, width in km] inside the map" % where)
            if not ev.get("cap"): errs.append("%s: no caption" % where)
            elif len(ev["cap"]) > 90: errs.append("%s: caption longer than 90 characters" % where)
            if "pic" in ev:
                curpic = ev["pic"] or None
                if curpic and pic_layers(curpic) is None: errs.append("%s: no picture pics/%s.svg" % (where, curpic))
            for k in (ev.get("show") or []) + (ev.get("hide") or []) + ([ev["focus"]] if ev.get("focus") else []):
                layers = pic_layers(curpic) if curpic else None
                if k not in shape_ids and not (layers and k in layers):
                    errs.append("%s: shows/hides %r: not a shape of this scene%s" % (where, k, " nor a layer of picture " + curpic if curpic else ""))
        if not (sc.get("events") or []): errs.append("%s: no events" % name)
        if sc.get("end"): check_anchor(name + " end", sc["end"], errs, last)
        else: errs.append("%s: no end" % name)
    errs += sorted(PIC_PROBLEMS)
    return errs

if __name__ == "__main__":
    files = sys.argv[1:]
    if files == ["all"]:
        files = sorted(os.path.join(HERE, "parts", f) for f in os.listdir(os.path.join(HERE, "parts")) if f.endswith(".json"))
    bad = 0
    for f in files:
        e = check(f)
        print("%s: %s" % (f, "OK" if not e else "%d problem(s)" % len(e)))
        for x in e: print("   ", x)
        bad += bool(e)
    sys.exit(1 if bad else 0)
