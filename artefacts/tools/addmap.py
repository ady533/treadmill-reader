"""Add a base map's entry to this book's maps.json (run in the book's work folder):
  python3 -I addmap.py <map-id> <west> <south> <east> <north> ["what it is for"]
  python3 -I addmap.py --from-plan        every map listed in plan.json (made by the planning job)
Bounds are in degrees (longitude first; west of Greenwich and south of the equator are negative). This only writes
the box and projection; the map itself (land, water, rivers, labels) is drawn by basemap.py. Keep a box no bigger
than the scenes need: a few km for a town, a few hundred km for a country."""
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402


def entry(b, latc=None, what=""):
    latc = float(latc if latc is not None else (b[1] + b[3]) / 2)
    return {"ll_box": b, "proj": {"lon0": b[0], "lat0": b[3], "latc": latc},
            "size_km": [round((b[2] - b[0]) * 111.32 * math.cos(math.radians(latc)), 3),
                        round((b[3] - b[1]) * 111.32, 3)],
            "what": what}


def ok(mid, b):
    return (re.fullmatch(r"[a-z0-9-]{1,30}", mid or "") and isinstance(b, list) and len(b) == 4
            and all(isinstance(v, (int, float)) for v in b) and -180 <= b[0] < b[2] <= 180 and -85 <= b[1] < b[3] <= 85)


def main():
    book, here = paths.book_here()
    path = os.path.join(here, "maps.json")
    cur = json.load(open(path)) if os.path.exists(path) else {}
    a = sys.argv[1:]
    if a == ["--from-plan"]:
        plan = json.load(open(os.path.join(here, "plan.json")))
        for m in plan.get("maps") or []:
            if ok(m.get("id"), m.get("bounds")):
                cur[m["id"]] = entry(m["bounds"], m.get("latc"), m.get("what", ""))
                print("map %s: %s" % (m["id"], m["bounds"]))
            else:
                print("left out (bad id or bounds): %r" % m)
    elif len(a) in (5, 6):
        try:
            b = [float(x) for x in a[1:5]]
        except ValueError:
            sys.exit(__doc__)
        if not ok(a[0], b):
            sys.exit("map id: lower-case letters, digits and -; bounds: west < east, south < north, in degrees")
        cur[a[0]] = entry(b, None, a[5] if len(a) == 6 else "")
        print("map %s: %s, %.0f x %.0f km" % (a[0], b, cur[a[0]]["size_km"][0], cur[a[0]]["size_km"][1]))
    else:
        sys.exit(__doc__)
    paths.write_json(path, cur, indent=1)


if __name__ == "__main__":
    main()
