"""Look at a base map (in the book's work folder):  ../.venv/bin/python -I mapshot.py <map-id> maps-work/x.png [width]
Draws <install>/.treadmill/scenes/<book>/<map-id>.json with its margins, the
map's box in red and every label at the size it has when the camera is the whole box. The .png must be written
inside this folder."""
import json
import os
import re
import sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402
from playwright.sync_api import sync_playwright

ST = {"land": "fill:#e8dcc0;stroke:#9a8a66;stroke-width:0.7", "water": "fill:#bcd3de", "built": "fill:#d6c7a5",
      "river": "fill:none;stroke:#7fa4b8", "street": "fill:none;stroke:#fff", "road": "fill:none;stroke:#b09a70"}


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    mid, out = sys.argv[1], sys.argv[2]
    pw = int(sys.argv[3]) if len(sys.argv) > 3 else 900
    here = os.path.realpath(os.getcwd())
    if not re.fullmatch(r"[a-z0-9-]{1,30}", mid):
        sys.exit("bad map id")
    if not out.endswith(".png") or not os.path.realpath(out).startswith(here + os.sep):
        sys.exit("write the .png inside this folder (%s)" % here)
    book, _ = paths.book_here()
    d = json.load(open(os.path.join(paths.STATE, "scenes", book, mid + ".json")))
    W, H = d["size_km"]
    mx, my = W * 0.35, H * 0.15
    VW, VH = W + 2 * mx, H + 2 * my
    ph = int(pw * VH / VW)
    g = "".join('<path d="%s" style="%s;%s" vector-effect="non-scaling-stroke"/>' %
                (L["d"], ST.get(L["cls"], "fill:#f0f"), "stroke-width:%s" % L["w"] if L.get("w") else "")
                for L in d["layers"])
    fs = W / pw * 13                                 # 13 px labels at this width
    for l in d["labels"]:
        on = l["show"][0] <= W <= l["show"][1]
        g += ('<text x="%s" y="%s" font-size="%s" text-anchor="middle" fill="%s" %s style="paint-order:stroke;'
              'stroke:#fff;stroke-width:%s">%s</text>' %
              (l["x"], l["y"], fs, "#222" if on else "#b44", 'transform="rotate(%s %s %s)"' % (l["rot"], l["x"], l["y"])
               if l.get("rot") else "", fs / 5, l["t"].replace("&", "&amp;").replace("<", "&lt;")))
    g += ('<rect width="%s" height="%s" fill="none" stroke="red" stroke-width="1.5" '
          'vector-effect="non-scaling-stroke"/>' % (W, H))
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s %s %s %s" width="%d" height="%d" '
           'style="background:#bcd3de;display:block">%s</svg>' % (-mx, -my, VW, VH, pw, ph, g))
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": pw, "height": ph}, java_script_enabled=False)
        pg.set_content("<body style='margin:0'>" + svg)
        pg.screenshot(path=out)
        b.close()
    print("%s: %dx%d px; red box = the map's bounds; red labels are hidden at this zoom" % (out, pw, ph))


if __name__ == "__main__":
    main()
