"""Install a book's scenes into the reader (run in the book's work folder):
  python3 -I merge.py                 every parts/*.json that check.py passes (a failing file is left out and
                                      named), in page order -> <install>/.treadmill/scenes/<book>.json
  python3 -I merge.py parts/a2.json   only those files: their scenes replace the installed ones with the same ids,
                                      every other installed scene stays as it is
  python3 -I merge.py --drop <scene-id> [...]   also take those scenes out of the installed file (move their part
                                      file away too, or the next full merge puts them back)
The map projections come from maps.json. The pictures the scenes use (pics/<id>.svg) are checked (no scripts,
links or outside files) and written next to the base maps as pic-<id>.json, which the reader fetches like a map.
The reader picks the new file up at once; nothing restarts."""
import importlib.util, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402
spec = importlib.util.spec_from_file_location("check", os.path.join(paths.TOOLS, "check.py"))
C = importlib.util.module_from_spec(spec); spec.loader.exec_module(C)
BOOK, HERE = C.BOOK, C.HERE
DEST = os.path.join(paths.STATE, "scenes")
OUT = os.path.join(DEST, BOOK + ".json")
PICS = os.path.join(HERE, "pics")
BAD = re.compile(r"<\s*script|\bon[a-z]+\s*=|javascript:|<\s*foreignObject|<\s*image\b|<\s*iframe|<\s*object|<\s*embed|"
                 r"@import|url\(\s*['\"]?\s*(?:https?:|//|data:)|(?:xlink:)?href\s*=\s*['\"]\s*(?:https?:|//|data:)", re.I)

def picture(pid):
    """(json-able dict, version) of pics/<pid>.svg, or (None, why)."""
    path = os.path.join(PICS, pid + ".svg")
    if not re.fullmatch(r"[a-z0-9-]{1,36}", pid) or not os.path.exists(path):
        return None, "no such picture"
    svg = open(path, encoding="utf-8").read()
    if len(svg.encode("utf-8")) > 60000:
        return None, "bigger than 60 KB"
    m = BAD.search(svg)
    if m:
        return None, "unsafe content %r" % m.group(0)
    svg = re.sub(r"<\?xml[^>]*\?>\s*|<!DOCTYPE[^>]*>\s*", "", svg).strip()
    if not svg.lstrip().startswith(("<svg", "<!--")):
        return None, "does not start with <svg"
    later = re.match(r"\s*<!--\s*later:([^>]*?)-->", svg)
    layers = sorted(set(re.findall(r'data-layer="([A-Za-z0-9_-]+)"', svg)))
    return {"svg": svg, "layers": layers, "later": later.group(1).split() if later else []}, int(os.path.getmtime(path))

scenes, skipped = [], []
ARGS, DROP = sys.argv[1:], set()
while "--drop" in ARGS:
    i = ARGS.index("--drop"); DROP.add(ARGS[i + 1]); del ARGS[i:i + 2]
ONLY = ARGS or ([] if not DROP else ["-"])   # merge.py parts/sX.json ...: put in just these files' scenes, keep the rest installed
files = [os.path.basename(a) for a in ONLY if a != "-"] if ONLY else sorted(os.listdir(os.path.join(HERE, "parts")))
for f in files:
    if not f.endswith(".json"):
        continue
    path = os.path.join(HERE, "parts", f)
    errs = C.check(path)
    if errs:
        skipped.append((f, errs)); continue
    scenes += json.load(open(path))["scenes"]
if ONLY:
    if skipped:
        sys.exit("nothing installed: %s" % "; ".join("%s: %s" % (f, e[:2]) for f, e in skipped))
    ids = {sc["id"] for sc in scenes}
    try:
        installed = json.load(open(OUT))["scenes"]
    except (OSError, ValueError, KeyError):
        installed = []
    scenes += [sc for sc in installed if sc["id"] not in ids]
gone = [sc["id"] for sc in scenes if sc["id"] in DROP]
scenes = [sc for sc in scenes if sc["id"] not in DROP]
if DROP:
    print("dropped: %s" % (", ".join(gone) or "none of %s was installed" % ", ".join(sorted(DROP))))
scenes.sort(key=lambda sc: (sc.get("start") or sc["events"][0])["p"])
os.makedirs(os.path.join(DEST, BOOK), exist_ok=True)
written, badpics = {}, []
for sc in scenes:
    ids = ([sc["pic"]] if sc.get("kind") == "picture" and sc.get("pic") else []) + [e["pic"] for e in sc.get("events") or [] if e.get("pic")]
    picv = {}
    for pid in ids:
        if pid not in written:
            data, v = picture(pid)
            if data is None:
                badpics.append((pid, v)); written[pid] = None; continue
            tmp = os.path.join(DEST, BOOK, "pic-%s.json.part" % pid)
            json.dump(data, open(tmp, "w"), ensure_ascii=True, separators=(",", ":"))
            os.replace(tmp, os.path.join(DEST, BOOK, "pic-%s.json" % pid))
            written[pid] = v
        if written[pid]:
            picv[pid] = written[pid]
    if picv:
        sc["picv"] = picv
    else:
        sc.pop("picv", None)
def where(a, ver):
    """(page, word) of an anchor in version ver (the original's phrase where there is no modern page)."""
    ks = C.keys(a["p"], ver)
    if ks is None:
        return where(a, "o") if ver == "m" else (a["p"], 0)
    ph = a.get(ver) or a.get("o")
    return (a["p"], C.S.find(ks, ph, int(a.get("nth_" + ver) or a.get("nth") or 1)) or 0)
for ver in ("o", "m"):                      # scenes must not overlap: the reader shows one at a time
    spans = sorted((where(sc.get("start") or sc["events"][0], ver), where(sc["end"], ver), sc["id"]) for sc in scenes)
    for a, b in zip(spans, spans[1:]):
        if b[0] <= a[1]:
            print("OVERLAP (%s): %s ends at p%d word %d, after %s starts at p%d word %d" % (ver, a[2], a[1][0], a[1][1], b[2], b[0][0], b[0][1]))
maps = json.load(open(os.path.join(HERE, "maps.json")))
projs = {k: dict(v["proj"], size_km=v["size_km"]) for k, v in maps.items()}
tmp = OUT + ".part"
json.dump({"scenes": scenes, "projs": projs}, open(tmp, "w"), ensure_ascii=True, separators=(",", ":"))
os.replace(tmp, OUT)
print("installed %d scenes into %s: %s" % (len(scenes), OUT, ", ".join("%s (p%s)" % (sc["id"], (sc.get("start") or sc["events"][0])["p"]) for sc in scenes)))
print("pictures: %s" % (", ".join(k for k, v in written.items() if v) or "none"))
for pid, why in badpics:
    print("PICTURE LEFT OUT %s: %s" % (pid, why))
for f, e in skipped:
    print("LEFT OUT %s: %d problem(s), e.g. %s" % (f, len(e), e[0]))
