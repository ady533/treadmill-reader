"""The control panel of the treadmill reader (stdlib only): a web page that does what the
./treadmill commands do. Loaded by serve.py by path.

THIS IS NOT FOR THE PUBLIC. The reader is also reachable through a public tunnel, so serve.py
answers every /admin request only when it came from the machine itself (loopback address, a
127.0.0.1 / localhost Host header, no proxy headers) - or, when started with --admin-tailnet, from
one of your own Tailscale devices (see Handler._is_local) - and, for anything that changes something,
only when the page's own script made the request (same Origin + a custom header that a web page
on another site cannot send). This module trusts that check and validates every value again:
commands come from a fixed list, ids / hours / addresses are matched against strict patterns, and
programs are started with an argument list (never through a shell).
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import zipfile

ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
RESERVED = {"stats", "notes", "admin", "shelf", "img", "archive", "listen"}          # URL parts the reader itself uses
URL_RE = re.compile(r"https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}/p/[A-Za-z0-9-]+/?(?:\?[A-Za-z0-9=&_%.-]*)?")
ARTICLE_RE = re.compile(r"https?://[A-Za-z0-9.-]+\.[A-Za-z]{2,}/[A-Za-z0-9._~:/?#@!$&'()*+,;=%\[\]-]*")
MAX_UPLOAD = 200 * 1024 * 1024
MAX_TEXT = 600

_jobs = {}
_lock = threading.Lock()


def valid_book_id(s):
    return isinstance(s, str) and len(s) <= 48 and ID_RE.fullmatch(s) is not None and s not in RESERVED


def _text(v, n=MAX_TEXT):
    return v.strip()[:n] if isinstance(v, str) else ""


def _public_host(url):
    """The host of a Substack-style address, refused when it is an IP address or a private name."""
    host = re.match(r"https?://([^/?#]+)", url).group(1).lower()
    if re.fullmatch(r"[0-9.]+", host) or host.endswith((".local", ".internal", ".localhost", ".lan")) \
            or host in ("localhost",):
        return None
    return host


def argv_for(root, spec, books):
    """The ./treadmill command line for a request from the control panel, or an error string."""
    cli = [sys.executable, "-I", os.path.join(root, "treadmill")]
    cmd = spec.get("cmd")
    if cmd == "on":
        hours = spec.get("hours", 3)
        if isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0.1 <= hours <= 24:
            return "hours must be between 0.1 and 24"
        return cli + ["on", "%g" % hours]
    if cmd == "tunnel-off":
        return cli + ["off", "tunnel"]
    if cmd == "off":
        return cli + ["off"]
    if cmd == "restart":
        return cli + ["restart"]
    if cmd == "link":
        return cli + ["link"]
    if cmd == "newlinks":
        return cli + ["link", "--new"]
    if cmd == "rebuild":
        bid = spec.get("id")
        if bid in (None, ""):
            return cli + ["rebuild"]
        if bid not in books:
            return "unknown book"
        return cli + ["rebuild", bid]
    if cmd == "chat":
        bid = spec.get("id")
        if bid not in books:
            return "unknown book"
        return cli + ["chat", bid] + (["--continue"] if spec.get("continue") else [])
    if cmd == "archive-sort":
        return cli + ["archive", "sort"]
    if cmd == "backfill":
        return cli + ["backfill"] + (["--force"] if spec.get("force") else [])
    if cmd == "substack":
        url = _text(spec.get("url"), 300)
        if not URL_RE.fullmatch(url) or not _public_host(url):
            return "that does not look like a post address (https://NAME.substack.com/p/slug)"
        out = cli + ["substack", url]
        note = _text(spec.get("note"))
        if note:
            out += ["--note", note]
        return out
    if cmd == "article":
        url = spec.get("url")
        url = url.strip() if isinstance(url, str) else ""
        if len(url) > 2000:
            return "that web address is too long (over 2000 characters); delete the part after the ? and try again"
        if not ARTICLE_RE.fullmatch(url) or not _public_host(url):
            return ("that does not look like a web address of an article (http:// or https:// followed by a site and a path; "
                    "letters outside A-Z must be written as %-codes)")
        out = cli + ["article", url]
        for key in ("title", "author", "note"):
            val = _text(spec.get(key))
            if val:
                out += ["--" + key, val]
        return out
    return "unknown command"


def start_job(root, argv, label):
    """Run argv in the background (its own session, so restarting the server cannot kill it).
    Returns the job id; job_info(id) follows its output."""
    jid = os.urandom(6).hex()
    d = os.path.join(root, ".treadmill", "jobs")
    os.makedirs(d, exist_ok=True)
    log = os.path.join(d, jid + ".log")
    f = open(log, "wb")
    f.write(("$ %s\n" % label).encode("utf-8"))
    f.flush()
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                         cwd=root, start_new_session=True)
    f.close()
    with _lock:
        _jobs[jid] = {"p": p, "log": log, "t": time.time(), "label": label}
        for old in sorted(_jobs, key=lambda k: _jobs[k]["t"])[:-20]:      # remember the last 20 only
            _jobs.pop(old, None)
    return jid


def job_info(jid):
    with _lock:
        j = _jobs.get(jid)
    if j is None:
        return None
    code = j["p"].poll()
    try:
        with open(j["log"], "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 20000))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        text = ""
    return {"id": jid, "label": j["label"], "done": code is not None, "code": code, "log": text}


def save_upload(root, rfile, length, name, books_dir):
    """Stream an uploaded EPUB into books/ (checked to be a zip with an EPUB container).
    Returns (path, None) or (None, error)."""
    if not 0 < length <= MAX_UPLOAD:
        return None, "the file is empty or larger than %d MB" % (MAX_UPLOAD // (1024 * 1024))
    os.makedirs(books_dir, exist_ok=True)
    tmp = os.path.join(books_dir, ".upload-%s.tmp" % os.urandom(4).hex())
    try:
        left = length
        with open(tmp, "wb") as f:
            while left > 0:
                chunk = rfile.read(min(65536, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            raise ValueError("the upload stopped early")
        try:
            with zipfile.ZipFile(tmp) as z:
                if "META-INF/container.xml" not in z.namelist():
                    raise ValueError("that is not an EPUB (no META-INF/container.xml)")
        except zipfile.BadZipFile:
            raise ValueError("that is not an EPUB (not a zip file)")
        return tmp, None
    except (ValueError, OSError) as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return None, str(e)


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow,noarchive"><meta name="referrer" content="no-referrer">
<title>Control panel</title>
<script src="/_state.js"></script>
<script>/* the reader's own Theme (Theme button) wins over the computer's light/dark setting */
try{var t=YC_STATE.t;document.documentElement.className=t==="dark"?"t-dark":(t?"t-light":"")}catch(e){}</script>
<style>
:root{--bg:#fbfaf7;--fg:#1d1d1b;--mut:#6b6a64;--card:#fff;--line:#d9d6cc;--acc:#1f5fb0;--ok:#1b7f3b;--bad:#b3261e;--btn:#f0eee7}
@media (prefers-color-scheme:dark){:root{--bg:#141414;--fg:#ececea;--mut:#9a9a94;--card:#1c1c1c;--line:#333;--acc:#8ab4f8;--ok:#6fcf8b;--bad:#f2867d;--btn:#262626}}
html.t-dark{--bg:#141414;--fg:#ececea;--mut:#9a9a94;--card:#1c1c1c;--line:#333;--acc:#8ab4f8;--ok:#6fcf8b;--bad:#f2867d;--btn:#262626}
html.t-light{--bg:#fbfaf7;--fg:#1d1d1b;--mut:#6b6a64;--card:#fff;--line:#d9d6cc;--acc:#1f5fb0;--ok:#1b7f3b;--bad:#b3261e;--btn:#f0eee7}
a,a:visited{color:var(--acc)}a:hover{text-decoration:underline}
html.t-dark button.primary{color:#111}@media (prefers-color-scheme:dark){html:not(.t-light) button.primary{color:#111}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:880px;margin:0 auto;padding:20px 16px 60px}h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:0 0 10px}
.sub{color:var(--mut);margin:0 0 18px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:0 0 14px}
.row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:8px 0}.row.top{align-items:flex-start}
button,.btn{font:inherit;padding:7px 13px;border:1px solid var(--line);border-radius:8px;background:var(--btn);color:var(--fg);cursor:pointer;text-decoration:none;display:inline-block}
button:hover,.btn:hover{border-color:var(--acc)}button.primary{background:var(--acc);border-color:var(--acc);color:#fff}button.danger{color:var(--bad)}button:disabled{opacity:.5;cursor:default}
input[type=text],input[type=number],input[type=url],input[type=file]{font:inherit;padding:6px 9px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--fg);min-width:0}
input[type=text],input[type=url]{flex:1 1 220px}input[type=number]{width:72px}label{color:var(--mut);font-size:13px}
.pill{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12px;border:1px solid var(--line)}.on{color:var(--ok);border-color:var(--ok)}.off{color:var(--mut)}
table{width:100%;border-collapse:collapse}td,th{padding:7px 6px;border-top:1px solid var(--line);text-align:left;vertical-align:middle}th{border-top:0;color:var(--mut);font-weight:500;font-size:12px}
td.act{text-align:right;white-space:nowrap}td.act button,td.act a{padding:4px 9px;font-size:13px;margin-left:4px}
code,pre{font:12.5px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace}pre{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px;margin:8px 0 0;max-height:300px;overflow:auto;white-space:pre-wrap;word-break:break-word}
.link{font-size:17px;font-weight:600}.mut{color:var(--mut)}.copy{font-size:12px;padding:2px 8px}.note{font-size:13px;color:var(--mut);margin:6px 0 0}
</style></head><body><main>
<h1>Control panel</h1>
<p class="sub">Private: this page answers only the machine the reader runs on and, if switched on, your own Tailscale devices - never the public tunnel. It runs the same commands as <code>./treadmill</code>.</p>

<section class="card" id="st"><h2>Reader and tunnel</h2>
 <div class="row"><span>Reader</span><span class="pill on" id="p-srv">running</span>
  <span>Public tunnel</span><span class="pill off" id="p-tun">off</span><span class="mut" id="left"></span></div>
 <div id="tail" class="row top"></div>
 <div id="links" class="row top"></div>
 <div class="row">
  <label>Hours <input type="number" id="hours" value="3" min="0.1" max="24" step="0.5"></label>
  <button class="primary" id="b-on">Go public</button>
  <button id="b-links">New short links</button>
  <button id="b-tunoff">Stop the tunnel</button>
 </div>
 <div class="row">
  <button id="b-restart">Restart the reader</button>
  <button class="danger" id="b-off">Stop everything</button>
 </div>
 <p class="note">"Go public" starts the Cloudflare tunnel (a new address each time) and keeps it up for the hours you set; running it again extends the timer. "Stop the tunnel" keeps the reader running. <span id="n-off">"Stop everything" also stops this page: start again with <code>./treadmill local</code>.</span></p>
</section>

<section class="card"><h2>Books</h2>
 <table id="books"><thead><tr><th>Book</th><th>Read</th><th>Time</th><th></th></tr></thead><tbody></tbody></table>
 <div class="row"><button id="b-rebuild">Rebuild all books</button><button id="b-backfill">Mark pages up to each bookmark as read</button></div>
 <p class="note">"Chat" opens Terminal in the book's folder (<code>books/&lt;id&gt;/</code>) and starts Claude Code there, with the book's text, your notes and your reading record next to it. (On a server there is no Terminal to open: it shows the command to run in an ssh session instead.)</p>
</section>

<section class="card"><h2>Archive</h2>
 <div class="mut" id="arch">...</div>
 <div class="row"><a class="btn" href="/archive" target="_blank">Open the archive</a><button class="primary" id="b-asort">Sort the archive with Claude</button></div>
 <p class="note">Books you move to the archive (Bookshelf page, "Move to the archive") leave the reading list and the bookshelf and wait there. Claude sorts them into categories only when you press the button (it runs the <code>claude</code> command on this machine, so Claude Code must be installed and logged in here); the result is the "Sorted by Claude" view of the archive.</p>
</section>

<section class="card"><h2>Add a book</h2>
 <div class="row"><input type="file" id="f-file" accept=".epub"></div>
 <div class="row"><input type="text" id="f-title" placeholder="Title (optional)"><input type="text" id="f-author" placeholder="Author (optional)"></div>
 <div class="row"><input type="text" id="f-note" placeholder="Note under the contents (optional)"></div>
 <div class="row"><label><input type="checkbox" id="f-web"> an article saved from the web (keep pictures and links)</label><button class="primary" id="b-upload">Add this EPUB</button></div>
 <hr style="border:0;border-top:1px solid var(--line);margin:14px 0">
 <div class="row"><input type="url" id="s-url" placeholder="https://name.substack.com/p/post-slug"><button class="primary" id="b-sub">Add a Substack post</button></div>
 <p class="note">A Substack post is saved with its pictures, links and all comments. New books land on the bookshelf, not on the reading list.</p>
 <div class="row"><input type="url" id="a-url" placeholder="https://www.example.org/an-article"><button class="primary" id="b-art">Add an article from the web</button></div>
 <p class="note">Any ordinary article page: its text, pictures and links are saved (comments are not). Menus, share buttons and "related" boxes are left out. The Title / Author / Note boxes above are used if filled in. Only public web addresses work; a page that shows its text only after scripts run does not.</p>
</section>

<section class="card" id="out" hidden><h2>Output</h2><div class="mut" id="job"></div><pre id="log"></pre></section>
</main>
<script>
"use strict";
var $=function(i){return document.getElementById(i)};
var HDR={"X-Treadmill-Admin":"1"};
function call(method,path,body,raw){
  var o={method:method,headers:Object.assign({},HDR),cache:"no-store"};
  if(body!==undefined){if(raw){o.body=body;o.headers["Content-Type"]="application/octet-stream"}else{o.body=JSON.stringify(body);o.headers["Content-Type"]="application/json"}}
  return fetch(path,o).then(function(r){return r.text().then(function(t){var j;try{j=JSON.parse(t)}catch(e){j={error:t.slice(0,200)}}if(!r.ok&&!j.error)j.error="HTTP "+r.status;return j})});
}
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
var job=null,timer=null;
function show(j){$("out").hidden=false;$("job").textContent=(j.label||"")+(j.done?(j.code===0?"  - done":"  - finished with code "+j.code):"  - running...");$("log").textContent=j.log||"";$("log").scrollTop=1e9}
function follow(id){job=id;clearTimeout(timer);(function tick(){call("GET","/admin/api/job?id="+id).then(function(j){if(j.error){$("job").textContent=j.error;return}show(j);if(!j.done){timer=setTimeout(tick,900)}else{refresh()}}).catch(function(){$("job").textContent="The reader stopped answering (it may have been stopped).";});})()}
function run(spec,confirmMsg){if(confirmMsg&&!confirm(confirmMsg))return;call("POST","/admin/api/run",spec).then(function(j){if(j.error){$("out").hidden=false;$("job").textContent=j.error;$("log").textContent="";return}follow(j.id)})}
/* copy a link: the clipboard API only exists on https / localhost pages, and this panel is often opened as
   http://<tailnet address> - so fall back to the older copy command, and failing that show it selected */
function copy(t,b){
  function done(){var o=b.getAttribute("data-l")||b.textContent;b.setAttribute("data-l",o);b.textContent="Copied";setTimeout(function(){b.textContent=o},1200)}
  function old(){var a=document.createElement("textarea"),ok=false;a.value=t;a.setAttribute("readonly","");a.style.position="fixed";a.style.top="-1000px";
    document.body.appendChild(a);a.focus();a.select();try{a.setSelectionRange(0,t.length)}catch(e){}try{ok=document.execCommand("copy")}catch(e){}
    document.body.removeChild(a);if(ok){done()}else{window.prompt("Copy this (Cmd+C / Ctrl+C):",t)}}
  if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(t).then(done,old)}else{old()}
}
function refresh(){return call("GET","/admin/api/status").then(function(s){
  if(s.error){return}
  var t=s.cli&&s.cli.tunnel;$("p-tun").textContent=t?"on":"off";$("p-tun").className="pill "+(t?"on":"off");
  $("left").textContent=t&&s.cli.left_min!=null?"auto-off in "+s.cli.left_min+" min":"";
  var h="";if(t&&s.cli.url){h+='<div><a class="link" href="'+esc(s.cli.url)+'/" target="_blank" rel="noreferrer">'+esc(s.cli.url)+'/</a> <button class="copy" data-c="'+esc(s.cli.url)+'/">Copy</button></div>';
   (s.cli.short||[]).forEach(function(l){h+='<div><span class="link">'+esc(l)+'</span> <button class="copy" data-c="'+esc(l)+'">Copy</button></div>'});
   if(!(s.cli.short||[]).length)h+='<div class="mut">No short link yet - use "New short links".</div>'}
  var th="";(s.cli&&s.cli.tailnet||[]).forEach(function(u){th+='<div><a class="link" href="'+esc(u)+'" target="_blank" rel="noreferrer">'+esc(u)+'</a> <span class="mut">on your tailnet</span> <button class="copy" data-c="'+esc(u)+'">Copy</button></div>'});$("tail").innerHTML=th;
  var ar=s.archive||{count:0};$("arch").textContent=ar.count+(ar.count===1?" book":" books")+" in the archive; "+(ar.sorted_at?"last sorted "+new Date(ar.sorted_at*1000).toLocaleString():"not sorted yet");
  var mg=!!(s.cli&&s.cli.managed);$("b-off").hidden=mg;$("n-off").hidden=mg;
  $("links").innerHTML=h;Array.prototype.forEach.call(document.querySelectorAll("button.copy"),function(b){b.onclick=function(){copy(b.getAttribute("data-c"),b)}});
  var rows="";(s.books||[]).forEach(function(b){var id=esc(b.id);
   rows+='<tr><td><b>'+esc(b.title)+'</b><div class="mut">'+esc(b.authors)+(b.reading?' &middot; reading now':'')+(b.archived?' &middot; archived':'')+'</div></td><td style="white-space:nowrap">'+b.read+' / '+b.pages+'</td><td style="white-space:nowrap">'+esc(b.time)+'</td><td class="act">'
   +'<a class="btn" href="/'+id+'/">Open</a><a class="btn" href="/stats/'+id+'">Stats</a><a class="btn" href="/notes/'+id+'">Notes</a>'
   +'<button data-chat="'+id+'">Chat</button><button data-chat2="'+id+'">Resume chat</button><button data-rb="'+id+'">Rebuild</button></td></tr>'});
  document.querySelector("#books tbody").innerHTML=rows;
  Array.prototype.forEach.call(document.querySelectorAll("[data-chat]"),function(b){b.onclick=function(){run({cmd:"chat",id:b.getAttribute("data-chat")})}});
  Array.prototype.forEach.call(document.querySelectorAll("[data-chat2]"),function(b){b.onclick=function(){run({cmd:"chat",id:b.getAttribute("data-chat2"),"continue":true})}});
  Array.prototype.forEach.call(document.querySelectorAll("[data-rb]"),function(b){b.onclick=function(){run({cmd:"rebuild",id:b.getAttribute("data-rb")})}});
 }).catch(function(){})}
$("b-on").onclick=function(){run({cmd:"on",hours:parseFloat($("hours").value)||3})};
$("b-links").onclick=function(){run({cmd:"newlinks"})};
$("b-tunoff").onclick=function(){run({cmd:"tunnel-off"},"Stop the public tunnel? Reading keeps working.")};
$("b-restart").onclick=function(){run({cmd:"restart"},"Restart the reader? This page reloads in a few seconds.");setTimeout(function(){location.reload()},4000)};
$("b-off").onclick=function(){run({cmd:"off"},"Stop the reader and the tunnel? This page will stop working until you run ./treadmill local.")};
$("b-rebuild").onclick=function(){run({cmd:"rebuild"})};
$("b-asort").onclick=function(){run({cmd:"archive-sort"},"Ask Claude to sort the archive into categories now? This uses your Claude account and takes about a minute.")};
$("b-backfill").onclick=function(){run({cmd:"backfill"},"For every book that has no reading record yet, count the pages up to its bookmark as read once. Books that already have one are left alone.")};
$("b-sub").onclick=function(){var u=$("s-url").value.trim();if(!u)return;run({cmd:"substack",url:u,note:$("f-note").value})};
$("b-art").onclick=function(){var u=$("a-url").value.trim();if(!u)return;run({cmd:"article",url:u,title:$("f-title").value,author:$("f-author").value,note:$("f-note").value})};
$("b-upload").onclick=function(){var f=$("f-file").files[0];if(!f){alert("Choose an .epub file first.");return}
  var q="name="+encodeURIComponent(f.name)+"&title="+encodeURIComponent($("f-title").value)+"&author="+encodeURIComponent($("f-author").value)+"&note="+encodeURIComponent($("f-note").value)+"&web="+($("f-web").checked?1:0);
  $("out").hidden=false;$("job").textContent="Uploading "+f.name+"...";$("log").textContent="";
  call("POST","/admin/api/upload?"+q,f,true).then(function(j){if(j.error){$("job").textContent=j.error;return}follow(j.id)})};
refresh();setInterval(function(){if(!document.hidden)refresh()},6000);
</script></body></html>
"""
