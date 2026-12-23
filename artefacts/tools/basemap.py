"""Draw a base map for the moving maps from Natural Earth (land, lakes, big rivers), in the reader's format:
  ../.venv/bin/python -I basemap.py <map-id> [maps-work/<map-id>.labels.json]      (in the book's work folder)
The map's box and projection come from this folder's maps.json (add one with addmap.py). Writes
<install>/.treadmill/scenes/<book>/<map-id>.json, with margins past the box (60% of its width each side, 25% of its
height above and below, drawn coarser) so a camera near the edge never sees a straight cut of land.

labels.json (optional): [{"t": "North Sea", "lon": 3.5, "lat": 56, "cls": "sea|land|region|water|river|town",
"show": [min_km, max_km] (the camera widths it shows at), "rot": -12}, ...]. Places that matter to the story are
put on by the scenes, not here: label seas, regions and big rivers only.

Data, downloaded once into <work>/naturalearth/ (about 25 MB) the first time it is needed:
  Natural Earth 1:10m and 1:50m land, lakes and rivers (public domain, naturalearthdata.com), from the
  nvkelso/natural-earth-vector repository on GitHub.
A map under 250 km across also gets every named river from OpenStreetMap (the Overpass API; data (c) OpenStreetMap
contributors, ODbL: credit it if you share the map), cached in maps-work/<map-id>.osm.json. There are no streets:
a town plan has to be drawn by hand (Franklin's Philadelphia and London were)."""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402
import mapgeo as G  # noqa: E402
import numpy as np  # noqa: E402

NE_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
NE_DIR = os.path.join(paths.WORK, "naturalearth")
UA = {"User-Agent": "treadmill-reader-basemap/1.0"}


def natural_earth(name):
    """One Natural Earth GeoJSON file, downloaded the first time."""
    path = os.path.join(NE_DIR, name)
    if not os.path.exists(path):
        os.makedirs(NE_DIR, exist_ok=True)
        print("downloading %s ..." % name, flush=True)
        req = urllib.request.Request(NE_URL + name, headers=UA)
        with urllib.request.urlopen(req, timeout=300) as r:
            blob = r.read(60 * 1024 * 1024)
        json.loads(blob)
        with open(path + ".part", "wb") as f:
            f.write(blob)
        os.replace(path + ".part", path)
    with open(path, encoding="utf-8") as f:
        return [x for x in json.load(f)["features"] if x.get("geometry")]


def osm_rivers(here, mid, s, w, n, e):
    """Named rivers in the box from OpenStreetMap, as lines; cached in maps-work/."""
    cache = os.path.join(here, "maps-work", mid + ".osm.json")
    if not os.path.exists(cache):
        q = '[out:json][timeout:180];way["waterway"="river"]["name"](%.4f,%.4f,%.4f,%.4f);out geom;' % (s, w, n, e)
        req = urllib.request.Request("https://overpass-api.de/api/interpreter",
                                     urllib.parse.urlencode({"data": q}).encode(), headers=UA)
        blob = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=240) as r:
                    blob = r.read(80 * 1024 * 1024)
                json.loads(blob)
                break
            except Exception as ex:                       # a busy server: wait and try again, else go without
                print("overpass:", ex)
                blob = None
                time.sleep(20 * (attempt + 1))
        if blob is None:
            print("NO OpenStreetMap rivers this time (the server did not answer); the map is drawn without them. "
                  "Run basemap.py again later to add them.")
            return []
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        open(cache, "wb").write(blob)
    out = []
    for el in json.load(open(cache)).get("elements", []):
        g = el.get("geometry") or []
        if len(g) >= 2:
            out.append(G.LineString([(p["lon"], p["lat"]) for p in g]))
    return out


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    book, here = paths.book_here()
    maps = json.load(open(os.path.join(here, "maps.json")))
    mid = sys.argv[1]
    if not re.fullmatch(r"[a-z0-9-]{1,30}", mid) or mid not in maps:
        sys.exit("no map %r in maps.json (add it with addmap.py)" % mid)
    labels_in = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else []
    P = G.Proj(maps[mid])
    W, S, E, N = P.bbox
    mx, my = 0.6 * (E - W) + 0.05, 0.25 * (N - S) + 0.05
    EXT = G.box(W - mx, max(S - my, -85), E + mx, min(N + my, 85))
    x0, y0 = P.xy(W - mx, min(N + my, 85))
    x1, y1 = P.xy(E + mx, max(S - my, -85))
    FRAME = G.box(x0, y0, x1, y1)
    size = max(P.size)
    res = "50m" if size > 2500 else "10m"
    core_t = max(size / 600.0, 0.05)                  # km: fine inside the box, coarse in the margin
    TF = G.tol_fn([(0, 0, P.size[0], P.size[1], core_t)], core_t * 4)

    land = G.unary_union([G.shape(f["geometry"]) for f in natural_earth("ne_%s_land.geojson" % res)
                          if G.shape(f["geometry"]).intersects(EXT)]).intersection(EXT)
    lakes = G.unary_union([G.shape(f["geometry"]) for f in natural_earth("ne_%s_lakes.geojson" % res)
                           if G.shape(f["geometry"]).intersects(EXT)]).intersection(EXT)
    landk = P.geom(land).intersection(FRAME)
    lakek = P.geom(lakes).intersection(FRAME)
    tiny = (core_t * 3) ** 2

    def keep(p):
        c = p.representative_point()
        return tiny if TF(np.array([[c.x, c.y]]))[0] <= core_t else tiny * 30
    layers = [{"cls": "land", "d": G.poly_d(G.simplify_polys(landk, TF, keep), 2 if size < 400 else 1)}]
    lk = G.simplify_polys(lakek, TF, keep)
    if not lk.is_empty:
        layers.append({"cls": "water", "d": G.poly_d(lk, 2 if size < 400 else 1)})
    by_w = {}
    for f in natural_earth("ne_10m_rivers_lake_centerlines.geojson"):
        rank = f["properties"].get("scalerank") or 99
        g = G.shape(f["geometry"])
        if rank > 8 or not g.intersects(EXT):
            continue
        w = 3 if rank <= 3 else (2 if rank <= 6 else 1)
        for l in G.simplify_lines(P.geom(g.intersection(EXT)).intersection(FRAME), TF):
            by_w.setdefault(w, []).append(l)
    if size < 250:
        n_osm = 0
        for l in osm_rivers(here, mid, max(S - my, -85), W - mx, min(N + my, 85), E + mx):
            if l.intersects(EXT):
                for q in G.simplify_lines(P.geom(l.intersection(EXT)).intersection(FRAME), TF):
                    by_w.setdefault(1 if size > 80 else 2, []).append(q)
                    n_osm += 1
        print("OpenStreetMap rivers: %d pieces" % n_osm)
    for w in sorted(by_w):
        d = G.line_d(G.unary_union(by_w[w]), 2 if size < 400 else 1, core_t)
        if d:
            layers.append({"cls": "river", "w": w, "d": d})
    labels = []
    for L in labels_in:
        x, y = P.xy(L["lon"], L["lat"])
        d = {"t": L["t"], "x": round(x, 1), "y": round(y, 1), "cls": L.get("cls", "land"),
             "show": L.get("show") or [0, 1e9]}
        if L.get("rot"):
            d["rot"] = L["rot"]
        labels.append(d)
    p, n = G.write_map(os.path.join(paths.STATE, "scenes", book), mid, P, layers, labels)
    print("%s: %d bytes; layers %s; Natural Earth %s; tolerance %.2f km" %
          (p, n, ", ".join("%s%s" % (L["cls"], L.get("w", "")) for L in layers), res, core_t))


if __name__ == "__main__":
    main()
