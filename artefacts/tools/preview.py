"""Render a picture (a scenes SVG) to PNG the way the reader shows it, to look at (in the book's work folder):
  ../.venv/bin/python -I preview.py pics/x.svg maps-work/x.png [width height] [layer,layer,...]
Layers named in the SVG's first-line comment <!-- later: ... --> are hidden unless listed; a listed layer
that starts visible is shown. "-name" in the list hides a layer. Animations are frozen at 1.2 s."""
import os
import re
import sys
from playwright.sync_api import sync_playwright


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    svg_path, out = sys.argv[1], sys.argv[2]
    here = os.path.realpath(os.getcwd())
    if not out.endswith(".png") or not os.path.realpath(out).startswith(here + os.sep):
        sys.exit("write the .png inside this folder (%s)" % here)   # the headless jobs may only write here
    w = int(sys.argv[3]) if len(sys.argv) > 3 else 400
    h = int(sys.argv[4]) if len(sys.argv) > 4 else 240
    want = [x for x in (sys.argv[5].split(",") if len(sys.argv) > 5 else []) if x]
    svg = open(svg_path, encoding="utf-8").read()
    later = re.match(r"\s*<!--\s*later:([^>]*?)-->", svg)
    hidden = set(later.group(1).split()) if later else set()
    for x in want:
        if x.startswith("-"):
            hidden.add(x[1:])
        else:
            hidden.discard(x)
    css = ",".join('[data-layer="%s"]' % x for x in sorted(hidden) if re.fullmatch(r"[A-Za-z0-9_-]+", x))
    doc = ("<!DOCTYPE html><html><head><meta charset='utf-8'><style>html,body{margin:0;height:100%%;"
           "background:#f6efdc}svg{display:block;width:100%%;height:100%%;overflow:hidden}%s</style></head>"
           "<body>%s</body></html>" % ((css + "{opacity:0 !important}") if css else "", svg))
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": w, "height": h}, java_script_enabled=False)
        pg.set_content(doc)
        pg.wait_for_timeout(1200)
        pg.screenshot(path=out)
        b.close()
    print("%s (%dx%d, hidden: %s)" % (out, w, h, ", ".join(sorted(hidden)) or "none"))


if __name__ == "__main__":
    main()
