"""Run Claude Code headless (claude -p) on one artefact job for a book, fenced in. Run it from anywhere:

  python3 -I ~/treadmill/artefacts/tools/job.py <book> plan                 read the book, write PLAN.md + plan.json
  python3 -I ~/treadmill/artefacts/tools/job.py <book> map <map-id>         label and draw one base map (in maps.json)
  python3 -I ~/treadmill/artefacts/tools/job.py <book> write <from> <to> [--file a1] [--brief "..."]
                                                         scenes and pictures for pages from-to -> parts/a1.json
  python3 -I ~/treadmill/artefacts/tools/job.py <book> names [<from> <to>]  the who's who -> names/people.json
  python3 -I ~/treadmill/artefacts/tools/job.py <book> cards [<from> <to>]  extra cards -> cards/cards.json
  python3 -I ~/treadmill/artefacts/tools/job.py <book> all                  plan, then every map and every chunk of
                                                         the plan (--parallel N at a time, default 2), then merge.py
Options: --model M (default opus), --budget USD (stop a job past that many dollars of API usage), --dry-run (print
what would run, run nothing). The book's work folder must exist (newbook.py). Each job's output goes to
<work>/<book>/logs/<job>.jsonl (every step); the end prints its cost, anything the fence refused and the reply.

THE FENCE. Book text and web pages are untrusted: a page can say "ignore your instructions and ...". So every job
runs with --restricted (no Bash or other code tools unless named below; file tools only inside the book's work
folder and the artefacts folder; user and project settings ignored), --strict-mcp-config (no MCP servers),
--permission-mode dontAsk (whatever is not allowed below is refused, never asked) and allow rules that let it write
ONLY its own output files and run ONLY the one or two checking commands its job needs. Installing into the reader
(merge.py, names.py install, cards.py install) is never done by a job, except merge.py at the end of "all", which
runs here, not inside Claude. If your claude has no --restricted, job.py refuses to run."""
import concurrent.futures
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402

PROMPTS = os.path.join(paths.ARTEFACTS, "prompts")
HOME = os.path.expanduser("~")


def find_claude():
    c = os.environ.get("TREADMILL_CLAUDE") or shutil.which("claude") or os.path.join(HOME, ".local", "bin", "claude")
    if not os.path.isfile(c):
        sys.exit("cannot find Claude Code (claude); install it, or set TREADMILL_CLAUDE to its path")
    try:
        h = subprocess.run([c, "--help"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        sys.exit("cannot run %s: %s" % (c, e))
    for need in ("--restricted", "--permission-mode", "dontAsk", "--strict-mcp-config", "--allowedTools", "--tools"):
        if need not in h:
            sys.exit("this Claude Code (%s) has no %s, which the fence needs: update it (claude update)" % (c, need))
    return c


def rules(d, kind, f=""):
    """The command-line fence for one job (see the top of this file)."""
    py = paths.VENV_PY
    allow = ["Read", "Glob", "Grep", "WebSearch", "WebFetch"]

    def w(path):                      # an Edit rule covers Write too; "//" starts an absolute path
        return ["Edit(/%s)" % path]
    bash = []
    if kind == "plan":
        allow += w(d + "/PLAN.md") + w(d + "/plan.json")
    elif kind == "map":
        allow += w(d + "/maps-work/**")
        bash = ["%s -I basemap.py" % py, "%s -I mapshot.py" % py]
    elif kind == "write":
        allow += w("%s/parts/%s.json" % (d, f)) + w("%s/work-%s/**" % (d, f)) + w("%s/pics/%s-*.svg" % (d, f))
        bash = ["python3 -I check.py", "%s -I preview.py" % py]
    elif kind == "names":
        allow += w(d + "/names/people.json") + w(d + "/names/mentions.json")
        bash = ["python3 -I names.py draft", "python3 -I names.py check"]
    elif kind == "cards":
        allow += w(d + "/cards/cards.json") + w(d + "/cards/pics/**") + w(d + "/work-cards/**")
        bash = ["python3 -I cards.py check", "%s -I preview.py" % py]
    allow += ["Bash(%s:*)" % b for b in bash]
    deny = ["Read(/%s/.ssh/**)" % HOME, "Read(/%s/.claude/**)" % HOME, "Read(/%s/.config/**)" % HOME,
            "Read(/%s/**)" % paths.STATE]
    return ["--restricted", "--strict-mcp-config", "--permission-mode", "dontAsk", "--no-session-persistence",
            "--tools", "Read,Write,Edit,Glob,Grep,WebSearch,WebFetch" + (",Bash" if bash else ""),
            "--add-dir", paths.ARTEFACTS, "--allowedTools"] + allow + ["--disallowedTools"] + deny


def fill(name, **kw):
    s = open(os.path.join(PROMPTS, name), encoding="utf-8").read()
    kw.setdefault("ARTE", paths.ARTEFACTS)
    kw.setdefault("PY", paths.VENV_PY)
    for k, v in kw.items():
        s = s.replace("{" + k + "}", str(v))
    return s


def run(opts, d, name, prompt, kind, f=""):
    cmd = [opts["claude"], "-p", prompt, "--model", opts["model"], "--output-format", "stream-json",
           "--verbose"] + rules(d, kind, f)
    if opts.get("budget"):
        cmd += ["--max-budget-usd", str(opts["budget"])]
    if opts["dry"]:
        print("would run in %s (%s):\n  claude -p <prompts/%s> %s\n" % (d, name, kind + ".md",
                                                                      " ".join(cmd[3:])))
        return True
    os.makedirs(os.path.join(d, "logs"), exist_ok=True)
    log = os.path.join(d, "logs", name + ".jsonl")
    print("running %s (this can take a while; every step it takes goes to %s) ..." % (name, log), flush=True)
    with open(log, "w") as out:
        try:
            r = subprocess.run(cmd, cwd=d, stdout=out, stderr=subprocess.STDOUT, timeout=3 * 3600,
                               stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            print("%s: timed out after 3 hours" % name)
            return False
    res = None
    for line in open(log, encoding="utf-8", errors="replace"):
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("type") == "result":
            res = x
    if res is None:
        print("%s: claude ended with code %d and no result; the end of %s:\n%s"
              % (name, r.returncode, log, open(log, errors="replace").read()[-2000:]))
        return False
    print("%s: %s, %d turns, %.0f min, cost $%.2f (API prices; on a subscription it counts against your usage)"
          % (name, "error" if res.get("is_error") else "done", res.get("num_turns") or 0,
             (res.get("duration_ms") or 0) / 60000, res.get("total_cost_usd") or 0))
    if res.get("permission_denials"):
        print("refused by the fence (%d): %s" % (len(res["permission_denials"]), "; ".join(
            json.dumps(p.get("tool_input") or p)[:160] for p in res["permission_denials"][:8])))
    print((res.get("result") or "").strip()[-3000:])
    return r.returncode == 0 and not res.get("is_error")


def main():
    a = sys.argv[1:]
    opts = {"model": "opus", "dry": False, "budget": None, "parallel": 2}
    for flag, key, cast in (("--model", "model", str), ("--budget", "budget", float), ("--parallel", "parallel", int),
                            ("--file", "file", str), ("--brief", "brief", str)):
        if flag in a:
            i = a.index(flag)
            try:
                opts[key] = cast(a[i + 1])
            except (IndexError, ValueError):
                sys.exit(__doc__)
            del a[i:i + 2]
    if "--dry-run" in a:
        opts["dry"] = True
        a.remove("--dry-run")
    if len(a) < 2 or not paths.BOOK_ID.fullmatch(a[0]):
        sys.exit(__doc__)
    book, job = a[0], a[1]
    d = os.path.join(paths.WORK, book)
    if not os.path.isfile(os.path.join(d, "maps.json")):
        sys.exit("no work folder %s: run  python3 -I %s/newbook.py %s  first" % (d, paths.TOOLS, book))
    meta = json.load(open(os.path.join(paths.SITE, book, "book.json")))
    title, npages = meta.get("title") or book, meta.get("pages") or len(paths.pages(book))
    modern = any(n.endswith(".m.txt") for n in os.listdir(os.path.join(d, "text")))
    ver = ('Both versions exist: every anchor needs an "o" and an "m" phrase.' if modern else
           'This book has no modern-English version: give "o" phrases only (no "m").')
    opts["claude"] = "claude" if opts["dry"] and not shutil.which("claude") else find_claude()
    nums = [int(x) for x in a[2:4] if re.fullmatch(r"\d+", x)]
    fr, to = (nums + [1, npages])[:2] if len(nums) != 1 else (nums[0], nums[0])
    if job == "plan":
        ok = run(opts, d, "plan", fill("plan.md", BOOK=book, TITLE=title, PAGES=npages, VERSIONS=ver), "plan")
    elif job == "map" and len(a) == 3:
        maps = json.load(open(os.path.join(d, "maps.json")))
        if a[2] not in maps:
            sys.exit("no map %r in maps.json (add it with addmap.py)" % a[2])
        m = maps[a[2]]
        ok = run(opts, d, "map-" + a[2], fill("map.md", BOOK=book, MAP=a[2], BOUNDS=m["ll_box"],
                                              LATC=m["proj"]["latc"], WHAT=m.get("what", "")), "map")
    elif job == "write" and len(nums) == 2:
        f = opts.get("file") or "a1"
        if not re.fullmatch(r"[a-z][a-z0-9]{0,7}", f):
            sys.exit("--file: a short prefix such as a1 (lower-case letters and digits)")
        ok = run(opts, d, "write-" + f, fill("write.md", BOOK=book, TITLE=title, FROM=fr, TO=to, FILE=f,
                                             BRIEF=opts.get("brief") or "(none: use your judgement)", VERSIONS=ver),
                 "write", f)
    elif job in ("names", "cards"):
        ok = run(opts, d, job, fill(job + ".md", BOOK=book, TITLE=title, FROM=fr, TO=to, VERSIONS=ver), job)
    elif job == "all":
        ok = run_all(opts, d, book, title, npages, ver)
    else:
        sys.exit(__doc__)
    sys.exit(0 if ok else 1)


def run_all(opts, d, book, title, npages, ver):
    if not run(opts, d, "plan", fill("plan.md", BOOK=book, TITLE=title, PAGES=npages, VERSIONS=ver), "plan"):
        return False
    if opts["dry"]:
        plan = {"verdict": "(dry run)", "chunks": [{"from": 1, "to": npages, "brief": "(dry run)"}], "maps": []}
    else:
        try:
            plan = json.load(open(os.path.join(d, "plan.json")))
        except (OSError, ValueError):
            print("no plan.json: see logs/plan.json")
            return False
    print("plan: verdict %s; %d chunks, %d maps" % (plan.get("verdict"), len(plan.get("chunks") or []),
                                                   len(plan.get("maps") or [])))
    if plan.get("verdict") == "none" or not plan.get("chunks"):
        return True
    if not opts["dry"]:
        subprocess.run([sys.executable, "-I", "addmap.py", "--from-plan"], cwd=d, check=True)
    maps = json.load(open(os.path.join(d, "maps.json")))
    jobs = [("map-" + mid, fill("map.md", BOOK=book, MAP=mid, BOUNDS=m["ll_box"], LATC=m["proj"]["latc"],
                                WHAT=m.get("what", "")), "map", "")
            for mid, m in maps.items() if not os.path.exists(os.path.join(paths.STATE, "scenes", book, mid + ".json"))]
    for i, ch in enumerate([c for c in plan["chunks"] if isinstance(c, dict)][:8]):
        f = "a%d" % (i + 1)
        jobs.append(("write-" + f, fill("write.md", BOOK=book, TITLE=title, FROM=ch.get("from"), TO=ch.get("to"),
                                        FILE=f, BRIEF=ch.get("brief", ""), VERSIONS=ver), "write", f))
    with concurrent.futures.ThreadPoolExecutor(max(1, opts["parallel"])) as ex:
        res = list(ex.map(lambda j: run(opts, d, j[0], j[1], j[2], j[3]), jobs))
    if opts["dry"]:
        return True
    subprocess.run([sys.executable, "-I", "merge.py"], cwd=d)
    print("failed jobs: %s" % (", ".join(j[0] for j, r in zip(jobs, res) if not r) or "none"))
    return all(res)


if __name__ == "__main__":
    main()
