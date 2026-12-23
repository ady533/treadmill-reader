"""Still pictures of the moving maps and boards, for old browsers that cannot run them (optional):
    ../.venv/bin/python -I stills.py            (every page a scene covers; in the book's work folder)
    ../.venv/bin/python -I stills.py 20 21      (some pages)
Writes <install>/.treadmill/scenes/<book>/stills/pNNN.png (light theme, 600 px wide): this page's part of the
scene, all in view. The reader puts it at the top of the reading page; browsers that can run the live panel swap
it for that. Run it after merge.py.

It starts its OWN copy of the reader (the install's code, a throwaway state folder and an empty books/ folder, a
free port on 127.0.0.1) and never opens your real reader: loading a reading page there would move your bookmark
and add visits to your reading log."""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402
from playwright.sync_api import sync_playwright

BOOK, _HERE = paths.book_here()
CODE = paths.INSTALL
LIVE_STATE = paths.STATE
OUT = os.path.join(os.path.realpath(os.path.join(LIVE_STATE, "scenes")), BOOK, "stills")


def main():
    tmp = tempfile.mkdtemp(prefix="treadmill-stills-")
    st = os.path.join(tmp, "state")
    os.mkdir(st)
    for name in ("audio", "modern", "people", "scenes"):
        if os.path.exists(os.path.join(LIVE_STATE, name)):
            os.symlink(os.path.realpath(os.path.join(LIVE_STATE, name)), os.path.join(st, name))
    json.dump({"z": "2", "t": "light", "p": {}, "archive": []}, open(os.path.join(st, "state.json"), "w"))
    # its own project folder too: the code linked in, an empty books/ - so the page visits it makes are
    # not written into your reading log (books/<id>/track.log)
    root = os.path.join(tmp, "root")
    os.mkdir(root)
    for name in os.listdir(CODE):
        if name not in ("books", ".treadmill", ".git", "__pycache__", "artefacts-work"):
            os.symlink(os.path.join(CODE, name), os.path.join(root, name))
    os.mkdir(os.path.join(root, "books"))
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    srv = subprocess.Popen([sys.executable, "-I", os.path.join(root, "serve.py"),
                            "--dir", os.path.join(CODE, "site"), "--state", os.path.join(st, "state.json"),
                            "--root", root, "--bind", "127.0.0.1", "--port", str(port)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = "http://127.0.0.1:%d" % port
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/_probe.gif", timeout=1); break
            except OSError:
                time.sleep(0.2)
        info = json.load(urllib.request.urlopen(base + "/_scenes?b=%s&ver=o" % BOOK))
        pages = sorted(set(int(k) for k in info["pages"]))
        if sys.argv[1:]:
            pages = [int(x) for x in sys.argv[1:]]
        os.makedirs(OUT, exist_ok=True)
        keep = set()
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 640, "height": 900}, device_scale_factor=1)
            ctx.add_cookies([{"name": "ycjdt_t", "value": "light", "url": base}])
            for n in pages:
                pg = ctx.new_page()
                pg.goto(base + "/%s/p%03d.html?ys_still=1" % (BOOK, n))
                try:
                    pg.wait_for_function("window.YS_STILL_DONE", timeout=15000)
                except Exception:
                    print("p%03d: timed out" % n); pg.close(); continue
                if pg.evaluate("window.YS_STILL_DONE") != "ok":
                    print("p%03d: no scene events on this page" % n); pg.close(); continue
                pg.evaluate("() => { var c = document.getElementById('ys-x'); if (c) c.style.display = 'none'; }")
                path = os.path.join(OUT, "p%03d.png" % n)
                pg.locator("#ys").screenshot(path=path + ".tmp.png")
                os.replace(path + ".tmp.png", path)
                keep.add("p%03d.png" % n)
                print("p%03d: %s" % (n, path))
                pg.close()
            b.close()
        if not sys.argv[1:]:                     # a full run: pictures of pages no longer in a scene go
            for f in os.listdir(OUT):
                if f.endswith(".png") and f not in keep:
                    os.remove(os.path.join(OUT, f))
    finally:
        srv.terminate()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
