"""Helpers for basemap.py: a simple projection to kilometres, SVG path text, and simplification with a tolerance
that can vary from place to place (Douglas-Peucker). Needs numpy and shapely (the venv from setup.sh)."""
import json
import math
import os

import numpy as np
from shapely.geometry import Polygon, MultiPolygon, LineString, GeometryCollection, box, shape  # noqa: F401
from shapely.geometry.polygon import orient
from shapely.ops import unary_union, transform  # noqa: F401
from shapely.validation import make_valid


class Proj:
    """Equirectangular, in km, with x east and y south from the box's north-west corner."""
    def __init__(self, entry):
        self.lon0 = entry["proj"]["lon0"]
        self.lat0 = entry["proj"]["lat0"]
        self.latc = entry["proj"]["latc"]
        self.kx = 111.32 * math.cos(math.radians(self.latc))
        self.ky = 111.32
        self.bbox = entry["ll_box"]
        self.size = entry["size_km"]

    def xy(self, lon, lat):
        return ((lon - self.lon0) * self.kx, (self.lat0 - lat) * self.ky)

    def geom(self, g):
        return transform(lambda x, y, z=None: ((x - self.lon0) * self.kx, (self.lat0 - y) * self.ky), g)


def polys(g):
    if g is None or g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, (MultiPolygon, GeometryCollection)):
        out = []
        for p in g.geoms:
            out += polys(p)
        return out
    return []


def lines(g):
    if g is None or g.is_empty:
        return []
    if isinstance(g, LineString):
        return [g]
    if hasattr(g, "geoms"):
        out = []
        for p in g.geoms:
            out += lines(p)
        return out
    return []


def fmt(v, nd):
    s = f"{v:.{nd}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def ring_d(coords, nd, close=True):
    pts = list(coords)
    if close and len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    out, last = [], None
    for x, y in pts:
        p = (fmt(x, nd), fmt(y, nd))
        if p == last:
            continue
        out.append(("M" if not out else "L") + p[0] + " " + p[1])
        last = p
    if close:
        out.append("Z")
    return "".join(out)


def poly_d(g, nd, min_area=0.0):
    parts = []
    for p in polys(g):
        if p.area < min_area:
            continue
        parts.append(ring_d(p.exterior.coords, nd))
        for r in p.interiors:
            if Polygon(r).area >= min_area:
                parts.append(ring_d(r.coords, nd))
    return "".join(parts)


def line_d(g, nd, min_len=0.0):
    return "".join(ring_d(l.coords, nd, close=False) for l in lines(g) if l.length >= min_len)


def write_map(out_dir, mid, proj, layers, labels):
    doc = {"id": mid, "proj": {"lon0": proj.lon0, "lat0": proj.lat0, "latc": proj.latc},
           "size_km": proj.size, "layers": layers, "labels": labels}
    os.makedirs(out_dir, exist_ok=True)
    p = os.path.join(out_dir, mid + ".json")
    with open(p + ".part", "w") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.replace(p + ".part", p)
    return p, os.path.getsize(p)


# ---- simplification with a per-vertex tolerance (fine inside the box, coarse in the margins)
def _dp(pts, tol):
    n = len(pts)
    if n < 3:
        return np.ones(n, bool)
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i, j = stack.pop()
        if j <= i + 1:
            continue
        a, b = pts[i], pts[j]
        seg = pts[i + 1:j]
        d = b - a
        L = np.hypot(*d)
        if L == 0:
            dist = np.hypot(*(seg - a).T)
        else:
            dist = np.abs(d[0] * (seg[:, 1] - a[1]) - d[1] * (seg[:, 0] - a[0])) / L
        k = int(np.argmax(dist))
        if dist[k] > tol[i + 1:j].min():
            m = i + 1 + k
            keep[m] = True
            stack.append((i, m))
            stack.append((m, j))
    return keep


def tol_fn(focus, default):
    """focus: [(xmin, ymin, xmax, ymax, tolerance)] in km; elsewhere `default`."""
    def f(pts):
        t = np.full(len(pts), default, float)
        for x0, y0, x1, y1, tv in focus:
            inside = (pts[:, 0] >= x0) & (pts[:, 0] <= x1) & (pts[:, 1] >= y0) & (pts[:, 1] <= y1)
            t[inside] = np.minimum(t[inside], tv)
        return t
    return f


def simplify_ring(coords, tf):
    pts = np.asarray(coords, float)[:, :2]
    if len(pts) and (pts[0] == pts[-1]).all():
        pts = pts[:-1]
    if len(pts) < 4:
        return None
    tol = tf(pts)
    far = int(np.argmax(np.hypot(*(pts - pts[0]).T)))
    a, ta = pts[:far + 1], tol[:far + 1]
    b, tb = np.vstack([pts[far:], pts[:1]]), np.concatenate([tol[far:], tol[:1]])
    out = np.vstack([a[_dp(a, ta)], b[_dp(b, tb)][1:-1]])
    return out if len(out) >= 3 else None


def simplify_polys(g, tf, min_area_fn=None):
    res = []
    for p in polys(g):
        ext = simplify_ring(p.exterior.coords, tf)
        if ext is None:
            continue
        holes = [h for h in (simplify_ring(r.coords, tf) for r in p.interiors) if h is not None]
        q = Polygon(ext, holes)
        if not q.is_valid:
            q = make_valid(q)
        res.extend(polys(q))
    out = []
    for p in polys(unary_union(res)):
        if min_area_fn and p.area < min_area_fn(p):
            continue
        holes = [r for r in p.interiors if not (min_area_fn and Polygon(r).area < min_area_fn(Polygon(r)))]
        out.append(orient(Polygon(p.exterior, holes), 1.0))
    return MultiPolygon(out) if out else MultiPolygon()


def simplify_lines(g, tf):
    out = []
    for l in lines(g):
        pts = np.asarray(l.coords, float)[:, :2]
        if len(pts) < 2:
            continue
        q = pts[_dp(pts, tf(pts))]
        if len(q) >= 2:
            out.append(LineString(q))
    return out
