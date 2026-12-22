"""Move the treadmill reader to an always-on server, and keep it there (the laptop's side of it).
Loaded by ./treadmill by path; stdlib only; needs ssh and rsync here and on the server.

  treadmill ship [[USER@]HOST] [--dest DIR] [--dry-run] [--no-service] [--no-tailnet] [--no-admin-tailnet]
  treadmill pull
  treadmill remote COMMAND...

HOST is how ssh reaches the server (its Tailscale name, e.g. ady-server). DIR is a folder in the server's
home directory (default: treadmill). `ship` with no HOST repeats the last one (saved in .treadmill/ship.json).
A target that starts with / or ./ is a folder on this machine instead (to try things out).

What `ship` does, in order:
  1. checks the server (python3, rsync, curl; reports cloudflared / tailscale / systemd)
  2. copies the code, assets, built site/ and the books (EPUBs, library.json) - this laptop is the master of these
  3. the FIRST time only: copies your bookmarks and reading list (.treadmill/state.json) and every books/<id>/
     folder (reading log, notes, Claude conversations). From then on the SERVER owns them and `ship` never
     touches them; `pull` brings them back here.
  4. sets the reader up there as a systemd user service (`treadmill service install` on the server): it
     starts at boot, restarts if it crashes, and listens on the server's Tailscale address (and 127.0.0.1
     for the Cloudflare tunnel); it is restarted only when its own code changed
  5. checks that this machine can open it, and prints the addresses
The server's library.json entries that this laptop does not have (a book added from the server's control
panel) are kept; `pull` copies such books here.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

CODE_FILES = ["treadmill", "serve.py", "build.py", "companion.py", "admin.py", "archive.py", "ship.py",
              "fetch_substack.py", "fetch_article.py", "fetch_equilibria.py", "tts.py", "offline.py", "words.py", "people.py"]
RESTART_IF = ("serve.py", "companion.py", "admin.py", "archive.py", "offline.py", "words.py", "people.py")     # the reader loads these once, at start
EXCLUDES = [".DS_Store", "__pycache__", "*.pyc", ".git", ".tmp-*", ".old-*", ".upload-*", "*.tmp"]
HOST_RE = re.compile(r"(?:[A-Za-z0-9_][A-Za-z0-9._-]*@)?[A-Za-z0-9][A-Za-z0-9.-]*")      # never starts with "-" (an ssh option)
DEST_RE = re.compile(r"(?:~/)?[A-Za-z0-9._][A-Za-z0-9._/-]*")
ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
MIN_PYTHON = (3, 8)


class Fail(Exception):
    pass


def die(msg):
    print("error: " + msg, file=sys.stderr)
    sys.exit(1)


def say(msg=""):
    print(msg, flush=True)


class Server:
    """The place the reader is moved to: a host reached with ssh, or (for trying things out) a local folder."""

    def __init__(self, spec, dest):
        self.raw = spec
        self.local = spec[:1] in ("/", ".", "~")
        if self.local:
            self.spec = "this machine"
            self.dest = str(Path(spec).expanduser().resolve())
        else:
            if not HOST_RE.fullmatch(spec):
                die("that does not look like a host: %r (use a Tailscale name or user@name)" % spec)
            if not DEST_RE.fullmatch(dest) or ".." in dest.split("/"):
                die("--dest must be a plain folder name in the server's home directory, e.g. treadmill")
            self.spec, self.dest = spec, (dest[2:] if dest.startswith("~/") else dest)
        self.ctl = None

    def __enter__(self):
        if not self.local:                         # one ssh connection for everything (one password prompt)
            self.ctl = tempfile.mkdtemp(prefix="tm-", dir="/tmp")
        return self

    def __exit__(self, *exc):
        if self.ctl:
            subprocess.run(["ssh", "-o", "ControlPath=%s/c" % self.ctl, "-O", "exit", self.spec],
                           capture_output=True)
            shutil.rmtree(self.ctl, ignore_errors=True)

    def ssh_opts(self):
        return ["-o", "ControlMaster=auto", "-o", "ControlPath=%s/c" % self.ctl, "-o", "ControlPersist=120",
                "-o", "ServerAliveInterval=15", "-o", "ConnectTimeout=15"]

    def sh(self, script, show=False, check=True):
        """Run a /bin/sh script on the server (sent on stdin, so the server's login shell does not matter)."""
        if self.local:
            argv, cwd = ["sh", "-s"], str(Path.home())
        else:
            argv, cwd = ["ssh"] + self.ssh_opts() + [self.spec, "sh", "-s"], None
        r = subprocess.run(argv, input=script, text=True, cwd=cwd,
                           stdout=None if show else subprocess.PIPE, stderr=None if show else subprocess.PIPE)
        if check and r.returncode:
            if r.returncode == 255 and not self.local:
                raise Fail(unreachable(self.spec, r.stderr))
            raise Fail("on the server: %s" % ((r.stderr or "") + (r.stdout or "")).strip()[-600:])
        return r

    def at(self, rel=""):
        """rsync's name for a path below the server's folder."""
        path = self.dest + ("/" + rel if rel else "")
        return path if self.local else "%s:%s" % (self.spec, path)

    def rsync(self, srcs, rel, *opts, dry=False, delete=False, pull=False):
        """rsync srcs (local paths) to the server's `rel`, or (pull) the server's `rel` to the one local path in srcs.
        Returns the changed names (rsync -i)."""
        cmd = ["rsync", "-az", "-i"] + (["-n"] if dry else []) + (["--delete"] if delete else [])
        for e in EXCLUDES:
            cmd += ["--exclude", e]
        if not self.local:
            cmd += ["-e", "ssh " + " ".join(shlex.quote(o) for o in self.ssh_opts())]
        cmd += list(opts)
        srcs = [str(s) for s in srcs]
        cmd += [self.at(rel), srcs[0]] if pull else srcs + [self.at(rel)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            if r.returncode == 255 and not self.local:
                raise Fail(unreachable(self.spec, r.stderr))
            raise Fail("rsync failed (%d): %s" % (r.returncode, (r.stderr or r.stdout).strip()[-600:]))
        return [l for l in r.stdout.splitlines() if l.strip()]


def unreachable(host, err):
    name = host.split("@")[-1].split(".")[0].lower()
    hint = ""
    try:
        exe = shutil.which("tailscale") or "/usr/local/bin/tailscale"
        d = json.loads(subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=8).stdout)
        peers = {(p.get("DNSName") or "").split(".")[0].lower(): p for p in (d.get("Peer") or {}).values()}
        if name in peers:
            hint = "\nTailscale lists %s as %s." % (name, "online - so check that ssh is running on it" if peers[name].get("Online")
                                                    else "OFFLINE (the machine is off, asleep or not connected)")
        else:
            hint = "\nTailscale does not list a machine called %r ('tailscale status' shows the names)." % name
    except (OSError, ValueError, subprocess.SubprocessError):
        hint = "\n(is Tailscale running on this laptop?)"
    return "could not reach %s over ssh:\n%s%s" % (host, (err or "").strip(), hint)


def load_cfg(root):
    try:
        d = json.loads((root / ".treadmill" / "ship.json").read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cfg(root, target, dest):
    (root / ".treadmill").mkdir(exist_ok=True)
    (root / ".treadmill" / "ship.json").write_text(json.dumps({"target": target, "dest": dest}) + "\n")


def slash(path):
    """A directory path for rsync: the trailing slash means 'its contents' (Path() would drop it)."""
    return str(path) + "/"


def write_json(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)


def parse(args, valued=("--dest",), flags=("--dry-run", "--no-service", "--no-tailnet", "--no-admin-tailnet")):
    opts, target, i = {}, None, 0
    while i < len(args):
        a = args[i]
        if a in valued and i + 1 < len(args):
            opts[a] = args[i + 1]
            i += 2
        elif a in flags:
            opts[a] = True
            i += 1
        elif not a.startswith("--") and target is None:
            target = a
            i += 1
        else:
            die("unknown option %r - see: ./treadmill help" % a)
    return target, opts


def need_local_tools():
    for tool in ("rsync", "ssh"):
        if not shutil.which(tool):
            die("%s is not installed on this machine" % tool)


def book_dirs(root):
    return sorted(p.parent.name for p in (root / "site").glob("*/book.json") if ID_RE.fullmatch(p.parent.name))


def data_dirs(root):
    return sorted(p.name for p in (root / "books").iterdir() if p.is_dir() and ID_RE.fullmatch(p.name))


def preflight(srv):
    script = "\n".join([
        'echo "os=$(uname -s)"',
        'for c in python3 rsync curl cloudflared tailscale claude systemctl; do p=$(command -v $c 2>/dev/null) && echo "$c=$p"; done',
        "python3 -c 'import sys; print(\"pyver=%d.%d\" % sys.version_info[:2])' 2>/dev/null",
        "test -d %s && echo dest_exists=1" % shlex.quote(srv.dest),
        "test -f %s/.treadmill/shipped && echo shipped=1" % shlex.quote(srv.dest),
        "true"])
    out = srv.sh(script).stdout
    info = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
    problems = []
    if "python3" not in info:
        problems.append("python3 is not installed on the server")
    else:
        try:
            if tuple(int(x) for x in info.get("pyver", "0.0").split(".")) < MIN_PYTHON:
                problems.append("the server's python3 is %s; 3.%d or newer is needed" % (info.get("pyver"), MIN_PYTHON[1]))
        except ValueError:
            pass
    if "rsync" not in info:
        problems.append("rsync is not installed on the server (Debian/Ubuntu: sudo apt install rsync)")
    if "curl" not in info:
        problems.append("curl is not installed on the server (the treadmill command uses it; sudo apt install curl)")
    return info, problems


def merged_library(srv, root):
    """books/library.json for the server: this laptop's entries on top of whatever the server already has."""
    local = json.loads((root / "books" / "library.json").read_text()) if (root / "books" / "library.json").exists() else {}
    try:
        remote = json.loads(srv.sh("cat %s/books/library.json 2>/dev/null || echo '{}'" % shlex.quote(srv.dest)).stdout or "{}")
        if not isinstance(remote, dict):
            remote = {}
    except ValueError:
        remote = {}
    only = sorted(k for k in remote if k not in local)
    merged = dict(remote)
    merged.update(local)
    return merged, only, merged == remote


def reach(urls):
    for u in urls:
        try:
            with urllib.request.urlopen(u + "_probe.gif", timeout=6) as r:
                if r.status == 200:
                    return u
        except OSError:
            continue
    return None


def ship(root, args):
    need_local_tools()
    target, opts = parse(args)
    cfg = load_cfg(root)
    target = target or cfg.get("target")
    dest = opts.get("--dest") or cfg.get("dest") or "treadmill"
    if not target:
        die("usage: ./treadmill ship [USER@]HOST   (HOST: the server's Tailscale name, e.g. ady-server)")
    dry = bool(opts.get("--dry-run"))
    with Server(target, dest) as srv:
        try:
            _ship(root, srv, opts, dry)
        except Fail as e:
            die(str(e))


def _ship(root, srv, opts, dry):
    say("checking %s%s ..." % (srv.spec, "" if srv.local else " (folder ~/%s)" % srv.dest))
    info, problems = preflight(srv)
    if problems:
        die("; ".join(problems))
    fresh = "shipped" not in info
    say("  %s, python %s%s%s" % (info.get("os", "?"), info.get("pyver", "?"),
                                 ", systemd" if "systemctl" in info else ", NO systemd",
                                 ", cloudflared" if "cloudflared" in info else ", no cloudflared (needed only for the public link)"))
    say("  %s" % ("first time here: your bookmarks, notes and reading record are copied too" if fresh else
                  "already set up here: bookmarks, notes and reading record on the server are left alone"))
    if not dry:
        srv.sh("mkdir -p %s" % " ".join(shlex.quote(srv.dest + "/" + d) for d in ("site", "books", "assets", ".treadmill")))
        save_cfg(root, srv.raw, opts.get("--dest") or load_cfg(root).get("dest") or "treadmill")
    nothing_there = dry and "dest_exists" not in info
    if nothing_there:
        say("  (dry run, and the folder does not exist yet: everything would be copied)")

    changed = []

    def push(label, srcs, rel, *o, delete=False):
        if nothing_there:
            return
        out = srv.rsync(srcs, rel, *o, dry=dry, delete=delete)
        n = sum(1 for l in out if l[:2] in (">f", "<f", "*d", "cL", ".L"))
        changed.extend(l.split(None, 1)[1] for l in out if l[:2] in (">f", "<f") and " " in l)
        if n:
            say("  %-22s %d file%s %s" % (label, n, "" if n == 1 else "s", "would change" if dry else "updated"))

    say("copying ...")
    push("code", [root / f for f in CODE_FILES], "")
    push("assets", [slash(root / "assets")], "assets", delete=True)
    push("shared site files", [slash(root / "site")], "site", "--exclude", "/*/")
    for bid in book_dirs(root):
        push("site/" + bid[:15], [slash(root / "site" / bid)], "site/" + bid, delete=True)
    push("books (EPUBs ...)", [slash(root / "books")], "books", "--exclude", "/*/", "--exclude", "/library.json")
    lib, only, same = merged_library(srv, root) if not nothing_there else ({}, [], True)
    if not nothing_there and not same:
        tmp = Path(tempfile.mkdtemp(prefix="tmlib-")) / "library.json"
        write_json(tmp, lib)
        try:
            push("library.json", [tmp], "books/library.json")
        finally:
            shutil.rmtree(tmp.parent, ignore_errors=True)
    if only:
        say("  kept on the server (not on this laptop yet): %s - './treadmill pull' copies them here" % ", ".join(only))
    if fresh:
        state = root / ".treadmill" / "state.json"
        if state.exists():
            push("bookmarks", [state], ".treadmill/state.json")
        for bid in data_dirs(root):
            push("books/" + bid[:14], [slash(root / "books" / bid)], "books/" + bid)
        if not dry:
            srv.sh("date > %s/.treadmill/shipped" % shlex.quote(srv.dest))
    if dry:
        say("dry run: nothing was changed on the server.")
        return

    urls, needs = [], []
    if opts.get("--no-service"):
        say("service: skipped (--no-service). Start the reader there with: ./treadmill remote local")
    elif srv.local:
        say("service: skipped (this is a folder on this machine, not a server)")
    elif "systemctl" not in info:
        say("service: this server has no systemd. Start the reader there after each boot with './treadmill remote local'"
            " (or from cron: @reboot cd ~/%s && ./treadmill local)" % srv.dest)
    else:
        flags = "".join(" " + f for f in ("--no-tailnet", "--no-admin-tailnet") if opts.get(f))
        if any(os.path.basename(c) in RESTART_IF for c in changed):
            flags += " --restart"
        say("setting up the service ...")
        r = srv.sh("cd %s && %s -I treadmill service install%s 2>&1" % (shlex.quote(srv.dest), shlex.quote(info["python3"]), flags),
                   check=False)
        for line in (r.stdout or "").splitlines():
            say("  " + line)
            if line.startswith("NEEDS:"):
                needs.append(line[6:].strip())
            if line.startswith("tailnet: "):
                urls = re.findall(r"http://\S+/", line)
        if r.returncode:
            die("the service could not be set up on the server (see above)")
    if urls:
        ok = reach(urls)
        say("")
        say("reachable from this laptop: %s" % ("yes - " + ok if ok else
            "NOT YET. Is Tailscale on here (and on the server)? Try opening %s in a browser." % urls[0]))
    say("")
    if urls:
        say("done. Open it on any of your Tailscale devices (laptop, phone):")
        for u in urls:
            say("  " + u)
        say("  control panel: %sadmin   (only from your own Tailscale devices)" % urls[0])
    else:
        say("done. The files are there; the reader is not running as a service (see above).")
    for n in needs:
        say("")
        say("ONE MORE STEP, on the server:  %s" % n)
    if fresh:
        say("")
        say("from here on:")
        say("  ./treadmill ship          after you change anything here (new book, new code)")
        say("  ./treadmill remote on 3   public link for the treadmill for 3 hours (Cloudflare starts on the server)")
        say("  ./treadmill remote off    stop the public link (the reader stays up)")
        say("  ./treadmill pull          copy bookmarks, notes and reading record back here as a backup")
        say("The server now owns your bookmarks and notes; read and take notes there, not on this laptop's reader.")


def pull(root, args):
    need_local_tools()
    target, opts = parse(args)
    cfg = load_cfg(root)
    target = target or cfg.get("target")
    dest = opts.get("--dest") or cfg.get("dest") or "treadmill"
    if not target:
        die("nothing to pull from yet - run ./treadmill ship HOST first")
    with Server(target, dest) as srv:
        try:
            _pull(root, srv)
        except Fail as e:
            die(str(e))


def _pull(root, srv):
    say("pulling from %s ..." % srv.spec)
    d = shlex.quote(srv.dest)
    local_lib_f = root / "books" / "library.json"
    local = json.loads(local_lib_f.read_text()) if local_lib_f.exists() else {}
    try:
        remote = json.loads(srv.sh("cat %s/books/library.json 2>/dev/null || echo '{}'" % d).stdout or "{}")
    except ValueError:
        remote = {}
    new = [b for b in remote if b not in local and ID_RE.fullmatch(b) and isinstance(remote[b], dict)]
    for bid in new:                                  # books added on the server (its control panel)
        files = ["books/%s.epub" % bid] + ["books/" + remote[bid][k] for k in ("cast", "modern")
                                           if isinstance(remote[bid].get(k), str) and re.fullmatch(r"[A-Za-z0-9._-]+", remote[bid][k])]
        for rel in files:
            srv.rsync([root / rel], rel, pull=True)
        (root / "site" / bid).mkdir(parents=True, exist_ok=True)
        srv.rsync([slash(root / "site" / bid)], "site/" + bid + "/", pull=True)
        local[bid] = remote[bid]
        say("  new book: %s" % bid)
    if new:
        write_json(local_lib_f, local)
    (root / ".treadmill").mkdir(exist_ok=True)
    n = len(srv.rsync([root / ".treadmill" / "state.json"], ".treadmill/state.json", "--update", pull=True))
    if srv.sh("test -f %s/.treadmill/archive-sorted.json && echo yes" % d, check=False).stdout.strip() == "yes":
        n += len(srv.rsync([root / ".treadmill" / "archive-sorted.json"], ".treadmill/archive-sorted.json", "--update", pull=True))
    ids = [i for i in srv.sh("for x in %s/books/*/; do [ -d \"$x\" ] && basename \"$x\"; done; true" % d).stdout.split()
           if ID_RE.fullmatch(i)]
    for bid in ids:
        (root / "books" / bid).mkdir(parents=True, exist_ok=True)
        n += len(srv.rsync([slash(root / "books" / bid)], "books/%s/" % bid, "--update", pull=True))
    say("done: %d file%s newer on the server copied here (anything newer here was left alone)%s" % (
        n, "" if n == 1 else "s", "; %d new book%s" % (len(new), "" if len(new) == 1 else "s") if new else ""))


def remote(root, args):
    need_local_tools()
    if not args:
        die("usage: ./treadmill remote COMMAND...   e.g.  remote on 3 | remote link | remote off | remote status")
    cfg = load_cfg(root)
    if not cfg.get("target"):
        die("no server yet - run ./treadmill ship HOST first")
    with Server(cfg["target"], cfg.get("dest") or "treadmill") as srv:
        try:
            r = srv.sh("cd %s && python3 -u -I treadmill %s" % (shlex.quote(srv.dest), " ".join(shlex.quote(a) for a in args)),
                       show=True, check=False)
        except Fail as e:
            die(str(e))
    sys.exit(r.returncode)


def run(root, cmd, args):
    root = Path(root)
    {"ship": ship, "pull": pull, "remote": remote}[cmd](root, args)
