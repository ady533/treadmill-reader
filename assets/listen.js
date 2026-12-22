/* The Listen page (/listen/<book-id>): plays a book page by page. ES3 on purpose, like reader.js.

   serve.py writes  var YC_AU = { b: book id, n: page to start at, pages: count, w: digits in a page's
   file name, title, by, ready: { "<page>": [seconds, hash], ... } }  (seconds 0 = a page with nothing to
   say, e.g. a picture: skipped).

   - ONE <audio> element plays every page: when a page ends its src changes to the next page and it plays
     on. (A new page load would need another tap to play on an iPhone; one element keeps playing, also
     with the screen locked.)
   - Where the listening is goes to the server (/_spot: page + second, every 10 s while playing, at a
     pause, after a seek; v = this page load, q = a counter, so late beacons are dropped). The server moves
     the bookmark with it, keeps it for every device (YC_AU.s = the second to start at), remembers where
     you were when you last touched the screen, and keeps the spot you jumped away from whenever a
     report is not a natural continuation (a stray tap, a scrub, a footnote) - see serve.py _move_spot.
   - Playback speed is per browser (cookie "rate").
   - Original / Modern English (books with a modern version: YC_AU.vers): YC_AU.ready_o / ready_m hold
     both versions' pages ([seconds, hash, "m" when the modern audio is used]); switching swaps the
     audio in place at the same place in the page, roughly, and keeps playing; the choice is kept on
     the server per book (/_ver).
   - Sleep timer: N minutes (then the page that is playing is finished - an iPhone page cannot fade the
     volume, and a page ends on a pause anyway), or the end of this page / section / the next section /
     the part this section belongs to (from the book's contents, YC_AU.toc). It is checked where the
     next page would start (the "ended" handler), so it holds even when timers are slowed down with the
     screen off. On stopping, the spot moves to the start of the next page.
   - A page whose audio is not made yet: the page waits, asks the server again every 20 seconds, and
     plays on by itself when it is ready (tts.py makes the pages after your bookmark first).
   - Pace: "by bits" (the default: each sentence read at the speed that keeps bits per second level) or
     "even" (the older, steady reading, kept by tts.py for pages it re-paced: [.., even hash, even seconds]
     in the ready maps). Switching swaps the audio in place, like Original / Modern. Per browser (cookie).
   - Voice: the usual one, or the Irish one for the pages that have it (irish.py; YC_AU.ie_o / ie_m hold
     [seconds, hash] of those pages; every other page is read by the usual voice, so nothing stops where
     the Irish pages end). The shamrock in the player bar, the Voice button or the v key switches, at the
     word being said. Per browser (cookie "voice"). It goes before "even" pace: the Irish voice has no even reading.
   - Keys (like YouTube): v voice, j / l back / on 15 s, k or space play-pause, z / x 10 s, left / right 5 s,
     s / d speed -/+ 0.1, r 1x <-> the other speed (at 1x: up to the speed r last left, 2x at first; at any
     other speed: down to 1x, and that speed is the one r goes back to; cookie "rfast"). Not with Ctrl / Alt /
     Cmd held, nor while typing. Going back past the start of a
     page goes on into the end of the page before (also from the lock screen). They are listed once, in KEYS,
     which also feeds the keyboard guide (reader.js YC.keys: the ? key or a Keys link where a keyboard is
     likely) and the small pop-up that names a key as it is pressed.
   - Speed on a touch screen: - and + either side of the speed (on the Speed button's row, and in the player
     bar) move it by 0.1, like s / d; a tap on the speed itself steps through RATES.
   - Speed set from outside (a speed extension) is kept and used for the following pages too.
   - Lock screen / headphones: next / previous track = on / back 15 s; the lock screen shows position.
   - Follow-along view (browsers with classList, querySelectorAll and requestAnimationFrame; cookie
     "fa"): the text of the page before, this page and the page after; the paragraph being read is
     bright, its neighbours dimmer, the rest faint; the word being said is highlighted (times from
     /_words, made by tts.py with Whisper; until a page has them, the place is estimated from the time).
     The text scrolls with the voice until you scroll yourself ("Follow the voice" brings it back);
     tapping a word plays from there - also a word of the page before or after, which becomes the page
     that plays. A player bar stays at the bottom of the screen.
   - Coming back to a paused tab follows your place only if it moved since this tab last heard it, so a
     page you opened on purpose (a link, "Go back to") stays.
   - Footnotes and cross-references in the text open in a card on this page (the sound plays on, your
     place stays), with a "Go to page N" button; web links open in a new tab.
   - What a paragraph's links lead to (footnotes, names inside cards, More, Read it) is fetched as the
     text comes up, the paragraph being read first, so a tap shows it with no wait (see ahead()).
   - Without JavaScript (or <audio>) the page still has the plain MP3 link and Prev / Next links. */
var YL = (function () {
  var d = document, A = (typeof YC_AU !== "undefined") ? YC_AU : null;
  var au = d.getElementById("au");
  /* tell the server what this browser can do (the treadmill's own browser is old): logged with its
     User-Agent by serve.py /_diag; a few lines per visit */
  var diagN = 0;
  function diag(q) {
    if (diagN++ > 12) { return; }
    try { (new Image()).src = "/_diag?" + q + "&_=" + new Date().getTime(); } catch (e) {}
  }
  try {
    diag("k=caps&audio=" + (au && au.canPlayType ? (au.canPlayType("audio/mpeg") || "no-mp3") : "no-audio-element") +
         "&raf=" + (window.requestAnimationFrame ? 1 : 0) + "&cl=" + (d.documentElement.classList ? 1 : 0) +
         "&qsa=" + (d.querySelectorAll ? 1 : 0) + "&json=" + (window.JSON ? 1 : 0) + "&ael=" + (d.addEventListener ? 1 : 0) +
         "&ms=" + (window.navigator && navigator.mediaSession ? 1 : 0) + "&w=" + (window.innerWidth || 0) + "x" + (window.innerHeight || 0));
  } catch (e) {}
  var P = "ycjdt_", RATES = [1, 1.25, 1.5, 1.75, 2];
  /* no player here: every button is a plain link (Play opens the page's MP3 in the browser's own player) */
  var noop = { go: function () { return true; }, toggle: function () { return true; },
               skip: function () { return false; }, rate: function () { return false; },
               ver: function () { return true; }, sleepMenu: function () { return false; }, follow: function () { return false; },
               pace: function () { return false; }, voice: function () { return false; }, closeCard: function () { return false; },
               slower: function () { return false; }, faster: function () { return false; } };
  if (!A || !au || !au.canPlayType || !au.play) { return noop; }
  if (!au.canPlayType("audio/mpeg")) {
    try { d.getElementById("au-msg").innerHTML = "This browser cannot play MP3 audio."; } catch (e) {}
    return noop;
  }
  var n = A.n, ready = A.ready || {}, seekTo = -1, rate = 1, lastAt = -1, ver = A.ver === "m" ? "m" : "o";
  var pace = (A.pace && cookie("pace") === "even") ? "even" : "bits";
  var voice = (A.ie && cookie("voice") === "ie") ? "ie" : "usual";
  var visit = (new Date().getTime()).toString(36) + Math.floor(Math.random() * 1000000).toString(36), seq = 0;
  var lastTap = 0;
  var seen = null;             /* your place on the server ("page:second") as this tab last heard it */
  var wanted = false;          /* the listener pressed Play and has not paused since */
  var waiting = null;          /* the timer while a page's audio is not made yet */

  function el(id) { return d.getElementById(id); }
  function cookie(name) {
    try {
      var parts = d.cookie.split(";"), i, kv, k = P + name + "=";
      for (i = 0; i < parts.length; i++) {
        kv = parts[i].replace(/^\s+/, "");
        if (kv.indexOf(k) === 0) { return decodeURIComponent(kv.substring(k.length)); }
      }
    } catch (e) {}
    return null;
  }
  function put(name, value) {
    try {
      var exp = new Date();
      exp.setTime(exp.getTime() + 365 * 24 * 3600 * 1000);
      d.cookie = P + name + "=" + encodeURIComponent(value) + "; expires=" + exp.toUTCString() + "; path=/";
    } catch (e) {}
  }
  function on(node, ev, fn) {
    if (node.addEventListener) { node.addEventListener(ev, fn, false); }
    else if (node.attachEvent) { node.attachEvent("on" + ev, fn); }
  }
  function file(k) { var s = String(k); while (s.length < A.w) { s = "0" + s; } return "p" + s; }
  function has(k) { return ready.hasOwnProperty(String(k)); }
  /* [seconds, hash] of page k in the Irish voice, or null when it has none */
  function irish(k) { var m = A["ie_" + ver]; return (m && has(k) && m[String(k)]) || null; }
  function ieOf(k) { return voice === "ie" ? irish(k) : null; }
  function evenOf(k) { var e = ready[String(k)]; return (pace === "even" && !ieOf(k) && e && e.length > 4) ? e : null; }
  function secs(k) {
    var e;
    if (!has(k)) { return -1; }
    e = ieOf(k);
    if (e) { return e[0]; }
    e = evenOf(k);
    return e ? e[4] : ready[String(k)][0];
  }
  function src(k) {
    var e = ready[String(k)], ev = evenOf(k), ie = ieOf(k);
    return "/_audio/" + A.b + "/" + (e[2] ? "m/" : "") + (ie ? "ie/" : "") + file(k) + ".mp3?v=" + (ie ? ie[1] : ev ? ev[3] : e[1]);
  }
  function paintVoice() {
    var a = el("au-voice"), b = el("fa-voice"), none = voice === "ie" && !irish(n);
    if (a) { a.innerHTML = voice === "ie" ? ("&#9752; Voice: Irish" + (none ? " &middot; this page: usual only" : "")) : "&#9752; Voice: usual"; }
    if (b) {
      b.className = voice === "ie" ? (none ? "on none" : "on") : "";
      b.title = (voice === "ie" ? "Irish voice on" + (none ? " (not made for this page)" : "") : "Irish voice off") + " (v)";
    }
  }
  function paintPace() {
    var a = el("au-pace");
    if (!a) { return; }
    a.innerHTML = pace === "even" ? ("Pace: even (old)" + (has(n) && !evenOf(n) ? " &middot; this page: by bits only" : ""))
                                  : "Pace: by bits";
  }
  function say(html) { var m = el("au-msg"); if (m) { m.innerHTML = html; } }
  function clock(t) { t = Math.floor(t); var s = t % 60; return Math.floor(t / 60) + ":" + (s < 10 ? "0" : "") + s; }
  function get(url, done) {
    var x;
    try {
      x = new XMLHttpRequest();
      x.open("GET", url, true);
      x.onreadystatechange = function () {
        if (x.readyState === 4) { done(x.status === 200 ? x.responseText : null); }
      };
      x.send(null);
    } catch (e) { done(null); }
  }

  function paintPlay() {
    var a = el("au-play");
    if (a) { a.innerHTML = au.paused ? "&#9654; Play" : "&#10074;&#10074; Pause"; a.href = "#"; }
  }
  /* a speed as people write it: 1.3, not 1.3000000000000003 */
  function fmt(r) { return String(Math.round(r * 100) / 100); }
  function paintRate() {
    var a = el("au-rate"), b = el("fa-rate");
    if (a) { a.innerHTML = (el("au-faster") ? '<span class="aucap">Speed</span>' : "Speed ") + fmt(rate) + "&times;"; }
    if (b) { b.innerHTML = fmt(rate) + "&times;"; }
  }
  /* any speed 0.5-4 (keys move it by 0.1, the Speed button steps through RATES) */
  function setRate(r) {
    r = Math.round(Math.max(0.5, Math.min(4, r)) * 100) / 100;
    rate = r;
    try { au.defaultPlaybackRate = r; au.playbackRate = r; } catch (e) {}
    put("rate", String(r));
    paintRate();
    position();
  }
  /* s / d, and the - / + beside the speed: 0.1 slower or faster. What happened, in words (for the key pop-up) */
  function stepRate(by) {
    var was = rate;
    setRate(rate + by);
    return (rate === was ? (by < 0 ? "slowest" : "fastest") : (by < 0 ? "slower" : "faster")) + " \u00b7 " + fmt(rate) + "\u00d7";
  }
  /* the Speed button's row (serve.py: -30 s | Speed | +30 s) gets a - and a + either side of the speed */
  function speedSteps() {
    var a = el("au-rate"), td = a && a.parentNode, tr = td && td.parentNode, cells, i, W = [23, 16, 22, 16, 23];
    function cell(id, html, fn, title) {
      var c = d.createElement("td");
      c.innerHTML = '<a class="btn au-step" id="' + id + '" href="#" title="' + title + '" onclick="return YL.' + fn + '()">' + html + '</a>';
      return c;
    }
    if (!tr || tr.nodeName !== "TR" || el("au-slower")) { return; }
    tr.insertBefore(cell("au-slower", "&minus;", "slower", "Slower by 0.1 (s)"), td);
    tr.insertBefore(cell("au-faster", "+", "faster", "Faster by 0.1 (d)"), td.nextSibling);
    cells = tr.getElementsByTagName("td");
    if (cells.length !== W.length) { return; }
    for (i = 0; i < cells.length; i++) { cells[i].setAttribute("width", W[i] + "%"); }
    tr.parentNode.parentNode.className += " auspeed";       /* (tr > tbody > table) */
  }
  /* r: 1x and back. At 1x it goes to the speed it last left (2x the first time); at any other speed it
     goes to 1x and keeps that speed to come back to. */
  function fastToggle() {
    var f;
    if (Math.abs(rate - 1) < 0.001) {
      f = parseFloat(cookie("rfast"));
      setRate(f >= 0.5 && f <= 4 && Math.abs(f - 1) >= 0.001 ? f : 2);
    } else {
      put("rfast", String(rate));
      setRate(1);
    }
    return (Math.abs(rate - 1) < 0.001 ? "normal speed" : "fast") + " \u00b7 " + fmt(rate) + "\u00d7";
  }
  /* the lock screen's progress bar */
  var posAt = 0;
  function position(force) {
    var now = new Date().getTime();
    if (!force && now - posAt < 1000) { return; }
    posAt = now;
    try {
      if (navigator.mediaSession && navigator.mediaSession.setPositionState && au.duration && isFinite(au.duration)) {
        navigator.mediaSession.setPositionState({ duration: au.duration, playbackRate: au.playbackRate || 1,
                                                  position: Math.min(au.currentTime || 0, au.duration) });
      }
    } catch (e) {}
  }
  function where() {
    var w = el("au-where"), r = el("au-read"), p = el("au-prev"), nx = el("au-next");
    if (w) { w.innerHTML = "Page " + n + " of " + A.pages; }
    if (r) { r.href = "/" + A.b + "/" + file(n) + ".html"; }
    if (p) { p.href = "/listen/" + A.b + "?n=" + Math.max(1, n - 1); }
    if (nx) { nx.href = "/listen/" + A.b + "?n=" + Math.min(A.pages, n + 1); }
    try { d.title = "Listen - page " + n + " - " + A.title; } catch (e) {}
    /* the address carries no page: reopening this tab later (another device may have moved on since)
       starts where you are then, not where this tab happened to be */
    try { if (window.history && history.replaceState) { history.replaceState(null, "", "/listen/" + A.b); } } catch (e2) {}
    var none = el("au-none");
    if (none) { none.style.display = "none"; }
    paintPace();
    paintVoice();
  }
  /* the text of pages, kept once fetched (by version and page) */
  var texts = {}, textAsk = {};
  function textKey(k) { return ver + ":" + k; }
  function pageText(k, done) {          /* done(html, or null); at once when the page is here already */
    var key = textKey(k);
    if (texts[key] !== undefined) { done(texts[key]); return; }
    if (textAsk[key]) { textAsk[key].push(done); return; }
    textAsk[key] = [done];
    get("/_ptext?b=" + A.b + "&n=" + k + "&ver=" + ver, function (t) {
      var list = textAsk[key], i;
      delete textAsk[key];
      if (t !== null) { texts[key] = t; }
      for (i = 0; i < list.length; i++) { list[i](t); }
    });
  }
  /* ---- links in the text are fetched ahead, so that a tap on one shows it at once ------------------
     A footnote's page and a named person's card are kept here (reader.js: YC.person); "More", "Read it"
     and picture links open in a new tab, so they are only fetched into the browser's own cache (serve.py
     lets it keep them 10 minutes: asked again after 9). Web links are left alone. A few at a time, so the
     sound is not held up. */
  var queue = [], fetched = {}, busy = 0;
  function jobsIn(root) {
    var out = [], list, i, a, h, p;
    function pageJob(p) { return { k: "t" + textKey(p), run: function (done) { pageText(p, done); } }; }
    function cardJob(id) { return { k: "p" + id, run: function (done) { YC.person(A.b, id, done); } }; }
    function linkJob(h) { return { k: h, again: 540000, run: function (done) { get(h, done); } }; }
    list = root.querySelectorAll("a, .whoref");
    for (i = 0; i < list.length; i++) {
      a = list[i];
      p = a.getAttribute("data-p");
      h = a.getAttribute("href") || "";
      if (a.nodeName !== "A") {
        if (p && window.YC && YC.person) { out.push(cardJob(p)); }
      } else if (p) {
        out.push(pageJob(parseInt(p, 10)));
      } else if (h.indexOf("/_x?") === 0 || h.indexOf("/_work?") === 0 || h.indexOf("/" + A.b + "/img/") === 0) {
        out.push(linkJob(h));
      }
    }
    return out;
  }
  /* fetch what the links under `root` lead to; first: before anything still waiting */
  function ahead(root, first) {
    var jobs;
    if (!root || !root.querySelectorAll || !d.documentElement.classList) { return; }   /* (not on old browsers) */
    jobs = jobsIn(root);
    queue = first ? jobs.concat(queue) : queue.concat(jobs);
    pump();
  }
  function send(j) {
    fetched[j.k] = now();
    busy++;
    j.run(function (got) {
      busy--;
      if (got === null) { delete fetched[j.k]; }       /* failed: try again when it is next asked for */
      setTimeout(pump, 0);
    });
  }
  function pump() {
    var j, at;
    while (busy < 3 && queue.length) {
      j = queue.shift();
      at = fetched[j.k];
      if (!at || (j.again && now() - at > j.again)) { send(j); }
    }
  }
  function showText(k) {
    if (FA && FA.on && FA.cached(k)) { FA.show(k); return; }   /* (FA: not there yet at start-up) */
    var asked = ver;
    pageText(k, function (t) {
      var box = el("text");
      if (box && t !== null && k === n && asked === ver) {
        box.innerHTML = t;
        FA.attach(k);                    /* (fetches ahead itself when following along) */
        if (!FA.on) { ahead(box, true); }
      }
    });
  }
  /* ---- footnotes and cross-references: shown in a card over the page ---- */
  var card = null, cardLink = null;
  function closeCard() {
    if (card) { card.parentNode.removeChild(card); }
    card = null;
    cardLink = null;
    return false;
  }
  /* the paragraph (list item...) of the named place in page text `html` - or its first paragraph */
  function cited(html, name) {
    var box = d.createElement("div"), at = null, links, i, a, t;
    box.innerHTML = html;
    if (name) { at = box.querySelector('[data-n="' + name + '"], [id="' + name + '"]'); }
    while (at && at.parentNode !== box && !/^(LI|P|DD|DIV|TD|H[1-6]|BLOCKQUOTE)$/.test(at.nodeName)) { at = at.parentNode; }
    while (at && !/\S/.test(at.textContent)) { at = at.nextElementSibling; }      /* a bare anchor: what follows */
    if (!at) { at = box.querySelector("p, li, h1, h2, h3, dd"); }
    if (!at) { return ""; }
    links = at.querySelectorAll("a[data-p]");
    for (i = 0; i < links.length; i++) {             /* the ways back to the text: "[back]", the note's own number */
      a = links[i];
      t = a.textContent.replace(/\s+/g, "");
      if (/^\[?back\]?$/i.test(t)) { a.parentNode.removeChild(a); }
      else if (/^[\[(]?([0-9]{1,3}|\*)[\])]?\.?$/.test(t)) {
        while (a.firstChild) { a.parentNode.insertBefore(a.firstChild, a); }
        a.parentNode.removeChild(a);
      }
    }
    return at.innerHTML;
  }
  function openCard(link) {
    var p = parseInt(link.getAttribute("data-p"), 10), name = link.getAttribute("data-a"), again = link === cardLink, mine;
    closeCard();
    if (again) { return; }                           /* the same number again: put it away */
    cardLink = link;
    mine = card = d.createElement("div");
    card.id = "au-card";
    card.className = "rot-fixed";
    card.innerHTML = '<div id="au-cardtext">&hellip;</div><div id="au-cardbar">' +
      '<a class="btn small" href="#" onclick="return YL.closeCard()">Close</a> ' +
      (p === n ? "" : '<a class="btn small" href="/listen/' + A.b + '?n=' + p + '">Go to page ' + p + ' &raquo;</a>') + '</div>';
    (el("rot") || d.body).appendChild(card);
    pageText(p, function (t) {
      var out = el("au-cardtext");
      if (mine !== card || !out) { return; }
      out.innerHTML = (t !== null && cited(t, name)) || "Could not load it.";
      ahead(out, true);
    });
  }
  on(d, "click", function (e) {
    var t;
    e = e || window.event;
    if (e.ctrlKey || e.metaKey || e.shiftKey || !d.querySelectorAll) { return; }   /* a new tab, as asked */
    for (t = e.target || e.srcElement; t && t !== d; t = t.parentNode) {
      if (t.nodeName === "A" && t.getAttribute("data-p")) {
        if (e.preventDefault) { e.preventDefault(); } else { e.returnValue = false; }
        openCard(t);
        return;
      }
    }
  });
  on(d, "keydown", function (e) { if ((e || window.event).keyCode === 27) { closeCard(); } });

  function media() {
    try {
      if (!window.navigator || !navigator.mediaSession || !window.MediaMetadata) { return; }
      navigator.mediaSession.metadata = new MediaMetadata({ title: A.title + " - page " + n, artist: A.by,
                                                            album: "Page " + n + " of " + A.pages });
    } catch (e) {}
  }
  /* tell the server where the listening is. kind: "h" playing, "pause", "x" a tap; last: the page is closing */
  function report(kind, last) {
    var t = 0, q;
    /* a seek is about to land (resuming, or switching Original/Modern): the position would read 0 for a
       moment, which the server would take for a jump; the "seeked" handler reports once it is there */
    if (pending() && kind !== "x") { return; }
    try { t = Math.floor(au.currentTime || 0); } catch (e) {}
    if (!au.getAttribute("src")) { t = 0; }
    seq++;
    q = "/_spot?b=" + encodeURIComponent(A.b) + "&n=" + n + "&s=" + t + "&k=" + kind + "&p=" + (au.paused ? 0 : 1) +
        "&t=" + (kind === "x" ? 1 : 0) + "&v=" + visit + "&q=" + seq + "&w=" + ver + (ieOf(n) ? "i" : pace === "even" ? "e" : "");
    if (kind !== "x") { put("p_" + A.b, file(n) + ".html|" + n); seen = n + ":" + t; }
    try {
      if (last && window.navigator && navigator.sendBeacon) { navigator.sendBeacon(q); }
      else { (new Image()).src = q + "&_=" + new Date().getTime(); }
    } catch (e2) {}
  }
  /* the screen (or a lock-screen button) was touched: remember where you were at that moment */
  function tapped() {
    var now = new Date().getTime();
    if (now - lastTap < 4000) { return; }
    lastTap = now;
    report("x");
  }
  function stopWaiting() { if (waiting) { clearTimeout(waiting); waiting = null; } }
  /* seekTo: a spot to go to once the audio knows its length (resuming, a tap on another page, Original /
     Modern). It is only on its way while the audio has no metadata yet: once it has, the seek has landed or
     was missed (the audio was ready before this script ran, 11 Dec), and the real position counts. */
  function pending() { return seekTo > 0 && !(au.readyState >= 1); }
  function landSeek() {
    if (seekTo > 0) {
      if (au.duration && isFinite(au.duration) && seekTo > au.duration - 0.5) { seekTo = Math.max(0, au.duration - 0.5); }
      try { au.currentTime = seekTo; } catch (e) {}
      seekTo = -1;
    }
  }
  /* go to second t of the page that is loaded: at once, or - no metadata yet - where the waiting seek lands */
  function seekHere(t) {
    if (pending()) { seekTo = t > 0 ? t : -1; return; }
    seekTo = -1;
    try { au.currentTime = t; } catch (e) {}
  }

  /* make page k the current one; play it if `play` */
  function load(k, play) {
    stopWaiting();
    n = k;
    where();
    lastAt = -1;
    if (!has(k)) {
      try { au.pause(); } catch (e0) {}
      au.removeAttribute("src");
      try { au.load(); } catch (e1) {}
      say('The audio of page ' + k + ' is not made yet. It will play by itself when it is ready ' +
          '(<a href="/' + A.b + '/' + file(k) + '.html">read it instead</a>).');
      paintPlay();
      wait(k);
      return;
    }
    say("");
    au.src = src(k);
    try { au.load(); } catch (e2) {}
    FA.times(k);
    try { au.defaultPlaybackRate = rate; au.playbackRate = rate; } catch (e3) {}
    media();
    if (play) { start(); }
    paintPlay();
  }
  function start() {
    var p;
    wanted = true;
    try {
      p = au.play();
      if (p && p.then) {
        p.then(null, function (err) {
          if (err && err.name === "AbortError") { return; }     /* another page was loaded meanwhile */
          wanted = false; paintPlay(); say("Tap Play to listen.");
        });
      }
    } catch (e) {}
  }
  /* the next page with something to say from k on (step +1 / -1); empty pages are skipped */
  function skipEmpty(k, step) {
    while (k >= 1 && k <= A.pages && has(k) && secs(k) === 0) { k += step; }
    return k;
  }
  function refresh(done) {
    var asked = ver;
    get("/_audio.json?b=" + A.b + "&ver=" + ver + "&_=" + new Date().getTime(), function (t) {
      var r = null;
      try { r = t ? eval("(" + t + ")") : null; } catch (e) { r = null; }
      if (r && r.ready && asked === ver) {
        ready = r.ready;
        A["ready_" + ver] = r.ready;
        if (r.ie) { A["ie_" + ver] = r.ie; }
        var s = el("au-stat");
        if (s && r.line) { s.innerHTML = String(r.line).replace(/&/g, "&amp;").replace(/</g, "&lt;"); }
      }
      if (done) { done(); }
    });
  }
  /* page k has no audio yet: look again every 20 seconds, play on when it is there */
  function wait(k) {
    stopWaiting();
    waiting = setTimeout(function () {
      waiting = null;
      refresh(function () {
        if (k !== n) { return; }
        if (sleepDue()) { sleepEnd(); return; }
        if (has(k) && secs(k) === 0) { k = skipEmpty(k, 1); if (k > A.pages) { theEnd(); return; } n = k; showText(k); }
        if (has(k)) { load(k, wanted); } else { wait(k); }
      });
    }, 20000);
  }
  function theEnd() {
    wanted = false;
    say("That was the last page.");
    paintPlay();
  }
  function next() {
    var k = skipEmpty(n + 1, 1);
    seekTo = -1;                                   /* a spot on the page that ended never carries over */
    if (sleepDue()) { sleepEnd(); return; }
    if (k > A.pages) { theEnd(); return; }
    if (has(k)) { load(k, true); showText(k); return; }
    refresh(function () {                          /* maybe it was made while this page played */
      k = skipEmpty(n + 1, 1);
      if (k > A.pages) { theEnd(); return; }
      load(k, has(k));
      showText(k);
    });
  }

  on(au, "ended", function () { next(); });
  var told = {};
  function tell(k, q) { if (!told[k]) { told[k] = 1; diag("k=" + k + (q || "")); } }
  on(au, "play", function () { tell("play"); });
  on(au, "playing", function () { tell("playing", "&t=" + Math.floor(au.currentTime || 0)); });
  on(au, "error", function () { tell("auerr", "&code=" + (au.error ? au.error.code : "?") + "&src=" + encodeURIComponent(String(au.currentSrc || "").substring(0, 80))); });
  on(au, "stalled", function () { tell("stalled"); });
  on(au, "play", function () { wanted = true; paintPlay(); say(""); report("h"); FA.run(); });
  on(au, "playing", function () { paintPlay(); FA.run(); });
  on(au, "ratechange", function () {                 /* a speed extension, or the browser's own menu */
    var r = au.playbackRate;
    if (r > 0 && Math.abs(r - rate) > 0.001) { setRate(r); }
  });
  on(au, "pause", function () {
    if (!au.ended && au.getAttribute("src")) {       /* not: the end of a page, or a page with no audio yet */
      wanted = false;
      report("pause");
    }
    paintPlay();
    FA.tick();
  });
  on(au, "loadedmetadata", function () {
    landSeek();
    try { au.defaultPlaybackRate = rate; au.playbackRate = rate; } catch (e2) {}
    position(true);
  });
  on(au, "timeupdate", function () {
    var t = Math.floor(au.currentTime || 0);
    sleepTime();
    position();
    if (au.paused) { FA.tick(); }
    if (!au.paused && t !== lastAt && t % 10 === 0) { lastAt = t; report("h"); }
  });
  on(au, "seeked", function () { if (!au.paused) { report("h"); } FA.tick(); position(true); });
  on(d, "touchstart", tapped);
  on(d, "mousedown", tapped);
  on(d, "keydown", tapped);
  on(au, "error", function () {
    if (au.getAttribute("src")) { say("Could not load the audio of page " + n + ". Tap Play to try again."); wanted = false; paintPlay(); }
  });

  /* The keys (like YouTube). c: keyCode, k: the keycap, t: a word or two for the drawn key, d: the guide's
     legend (keys with the same d share a line), g: colour group, run: does it and says what happened.
     Keys without run are only described (the browser scrolls, follow-along notices). */
  function skipBy(s) { return function () { YL.skip(s); return (s < 0 ? "back " : "forward ") + Math.abs(s) + " s"; }; }
  function playPause() {
    YL.toggle();
    return !au.getAttribute("src") ? "play (the audio is on its way)" : (au.paused ? "pause" : "play");
  }
  var KEYS = [
    { c: 32, k: "Space", t: "play / pause", d: "play or pause", g: "play", run: playPause },
    { c: 75, k: "K", t: "play / pause", d: "play or pause", g: "play", run: playPause },
    { c: 74, k: "J", t: "back 15&nbsp;s", d: "back / forward 15 seconds", o: " / ", g: "move", run: skipBy(-15) },
    { c: 76, k: "L", t: "forward 15&nbsp;s", d: "back / forward 15 seconds", g: "move", run: skipBy(15) },
    { c: 90, k: "Z", t: "back 10&nbsp;s", d: "back / forward 10 seconds", o: " / ", g: "move", run: skipBy(-10) },
    { c: 88, k: "X", t: "forward 10&nbsp;s", d: "back / forward 10 seconds", g: "move", run: skipBy(10) },
    { c: 37, k: "&larr;", t: "back 5&nbsp;s", d: "back / forward 5 seconds", o: " / ", g: "move", run: skipBy(-5) },
    { c: 39, k: "&rarr;", t: "forward 5&nbsp;s", d: "back / forward 5 seconds", g: "move", run: skipBy(5) },
    { c: 83, k: "S", t: "slower", d: "slower / faster, by 0.1&times; a press", o: " / ", g: "speed", run: function () { return stepRate(-0.1); } },
    { c: 68, k: "D", t: "faster", d: "slower / faster, by 0.1&times; a press", g: "speed", run: function () { return stepRate(0.1); } },
    { c: 82, k: "R", t: "normal / fast", d: "normal speed (1&times;), then back to your faster speed", g: "speed", run: fastToggle }
  ];
  if (A.ie) {
    KEYS.push({ c: 86, k: "V", t: "voice", d: "the Irish voice, and back to the usual one (on the pages that have it)", g: "voice",
                run: function () { YL.voice(); return voice === "ie" ? "Irish voice" : "usual voice"; } });
  }

  /* start-up: speed, and where in this page this browser stopped last time */
  (function () {
    var r = parseFloat(cookie("rate"));
    if (r >= 0.5 && r <= 4) { rate = Math.round(r * 100) / 100; }
    speedSteps();
    paintRate();
    if (A.s > 3) {                                   /* where the server says this page got to (any device) */
      seekTo = A.s - 2;
      if (has(n) && ready[String(n)][0] > 0) { seekTo = seekTo * secs(n) / ready[String(n)][0]; }   /* another voice or pace is longer/shorter */
      say("Picks up at " + clock(seekTo) + " into this page.");
    }
    if (has(n) && secs(n) === 0) { var k = skipEmpty(n, 1); if (k <= A.pages) { n = k; showText(k); } }
    if (has(n)) {
      if (au.getAttribute("src") !== src(n)) { au.src = src(n); }
      else if (au.readyState >= 1) { landSeek(); }   /* its metadata came before this script: no event to wait for */
      try { au.defaultPlaybackRate = rate; au.playbackRate = rate; } catch (e) {}
      where();
      media();
    } else {
      load(n, false);
    }
    paintPlay();
    try {
      if (window.navigator && navigator.mediaSession && navigator.mediaSession.setActionHandler) {
        navigator.mediaSession.setActionHandler("play", function () { tapped(); start(); });
        navigator.mediaSession.setActionHandler("pause", function () { tapped(); au.pause(); });
        /* next / previous track (lock screen, headphones, car): 15 seconds on / back, not a page */
        navigator.mediaSession.setActionHandler("nexttrack", function () { tapped(); YL.skip(15); });
        navigator.mediaSession.setActionHandler("previoustrack", function () { tapped(); YL.skip(-15); });
        navigator.mediaSession.setActionHandler("seekbackward", function (x) { tapped(); YL.skip(-((x && x.seekOffset) || 15)); });
        navigator.mediaSession.setActionHandler("seekforward", function (x) { tapped(); YL.skip((x && x.seekOffset) || 15); });
        try {
          navigator.mediaSession.setActionHandler("seekto", function (x) {
            tapped();
            if (x && x.seekTime >= 0) { seekHere(x.seekTime); }
          });
        } catch (e6) {}
      }
    } catch (e4) {}
    if (window.addEventListener) {
      window.addEventListener("pagehide", function () {
        try { if (!au.paused) { report("h", true); } } catch (e) {}
      }, false);
    }
    /* coming back to this tab while it is paused: if you got further somewhere else (reading, or listening
       on another device), go there */
    var syncing = false;
    function catchUp(first) {            /* first === true: as the page opens, only note where your place is */
      if (syncing || !au.paused || wanted || (first !== true && d.visibilityState && d.visibilityState !== "visible")) { return; }
      syncing = true;
      get("/_audio.json?b=" + A.b + "&ver=" + ver + "&_=" + new Date().getTime(), function (t) {
        var r = null, sp, here = 0, to, key, was;
        syncing = false;
        try { r = t ? JSON.parse(t) : null; } catch (e) { r = null; }
        if (!r || !r.spot || !(r.spot.n >= 1) || !au.paused || wanted) { return; }
        if (r.ready) { ready = r.ready; A["ready_" + ver] = r.ready; if (r.ie) { A["ie_" + ver] = r.ie; } }
        sp = r.spot;
        key = sp.n + ":" + (sp.s || 0);
        was = seen;
        seen = key;
        if (was === null || key === was) { return; }          /* nothing moved: stay on the page that is open */
        try { here = au.currentTime || 0; } catch (e2) {}
        to = sp.s || 0;
        if (sp.ver && sp.ver !== ver && has(sp.n)) { to = 0; }          /* seconds of the other version */
        else if (sp.d > 0 && secs(sp.n) > 0) { to = to * secs(sp.n) / sp.d; }   /* heard there in another voice */
        if (sp.n === n && Math.abs(to - here) < 20) { return; }
        load(sp.n, false);
        showText(sp.n);
        if (to > 3) { seekTo = to - 2; try { if (au.readyState >= 1) { au.currentTime = seekTo; seekTo = -1; } } catch (e3) {} }
        say("Caught up: page " + sp.n + (to > 3 ? ", " + clock(to) : "") + " - where you got to on another device or reading.");
      });
    }
    on(d, "visibilitychange", catchUp);
    on(window, "pageshow", catchUp);
    on(window, "focus", catchUp);
    catchUp(true);
    on(d, "keydown", function (e) {
      var k, t, i, said;
      e = e || window.event;
      if (e.ctrlKey || e.metaKey || e.altKey) { return; }
      t = e.target || e.srcElement;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) { return; }
      k = e.keyCode || e.which;
      for (i = 0; i < KEYS.length; i++) { if (KEYS[i].c === k && KEYS[i].run) { break; } }
      if (i === KEYS.length) { return; }
      said = KEYS[i].run();
      if (e.preventDefault) { e.preventDefault(); } else { e.returnValue = false; }
      if (e.stopPropagation) { e.stopPropagation(); }
      try { if (window.YC && YC.keys) { YC.keys.did(k, said); } } catch (e2) {}
    });
  }());

  /* ---- follow-along ------------------------------------------------------------------------------ */
  var FA = (function () {
    var me = { on: false };
    var spans = [], blocks = [], blockOf = [], times = null, est = null, cur = -1, curBlock = null;
    var follow = true, running = false, page = 0, timesFor = 0;
    var wtimes = {};              /* "version:page:audio" -> word times */
    var BLOCK_SEL = "p, li, h1, h2, h3, h4, h5, h6, dt, dd, tr, pre, .pair";
    var ok = !!(d.querySelectorAll && d.documentElement.classList && window.requestAnimationFrame &&
                d.body && d.body.getBoundingClientRect && window.JSON);
    function noop() {}
    if (!ok) {
      me.attach = me.show = me.times = me.tick = me.run = me.toggle = me.resume = noop;
      me.sameWord = function () { return -1; };
      me.cached = function () { return false; };
      me.word = function () { return -1; };
      return me;
    }
    me.on = cookie("fa") !== "0";
    var box = el("text"), prev = null, nxt = null, bar = null, back = null, prog = null;

    /* the page's number; the space after "p." goes on a narrow phone (style.css) */
    function pageLabel(k) { return 'p.<span class="fa-gap"> </span>' + k; }
    function build() {
      var h, b, keysLink = false;
      try { keysLink = !!(window.YC && YC.keys && YC.keys.likely()); } catch (e) {}
      prev = d.createElement("div"); prev.id = "fa-prev"; prev.className = "fa-side";
      nxt = d.createElement("div"); nxt.id = "fa-next"; nxt.className = "fa-side";
      box.parentNode.insertBefore(prev, box);
      box.parentNode.insertBefore(nxt, box.nextSibling);
      h = box.previousSibling;
      while (h && h.nodeType !== 1) { h = h.previousSibling; }
      bar = d.createElement("div");
      bar.id = "fa-bar";
      bar.className = "rot-fixed";
      bar.innerHTML = '<div id="fa-prog"><div id="fa-fill"></div></div><table width="100%" cellspacing="0" cellpadding="0"><tr>' +
        '<td><a href="#" onclick="return YL.skip(-15)">&#8630; 15</a></td>' +
        '<td><a href="#" id="fa-play" onclick="return YL.toggle()">&#9654;</a></td>' +
        '<td><a href="#" onclick="return YL.skip(15)">15 &#8631;</a></td>' +
        '<td><a href="#" id="fa-slower" title="Slower by 0.1 (s)" onclick="return YL.slower()">&minus;</a></td>' +
        '<td><a href="#" id="fa-rate" title="Tap: 1, 1.25, 1.5, 1.75, 2 times" onclick="return YL.rate()">' + fmt(rate) + '&times;</a></td>' +
        '<td><a href="#" id="fa-faster" title="Faster by 0.1 (d)" onclick="return YL.faster()">+</a></td>' +
        (A.ie ? '<td><a href="#" id="fa-voice" onclick="return YL.voice()">&#9752;&#65038;</a></td>' : '') +
        '<td><a href="#" id="fa-where" onclick="return YL.top()">' + pageLabel(n) + '</a></td>' +
        (keysLink ? '<td class="fa-kc"><a href="#" id="fa-keys" title="Keyboard keys (?)" onclick="return YC.keys.open()">&#9000;<span class="fa-kw"> Keys</span></a></td>' : '') +
        '</tr></table>';
      (el("rot") || d.body).appendChild(bar);
      prog = el("fa-fill");
      paintVoice();
      back = d.createElement("a");
      back.id = "fa-back"; back.href = "#"; back.className = "rot-fixed"; back.innerHTML = "&#8595; Follow the voice";
      back.onclick = function () { me.resume(); return false; };
      (el("rot") || d.body).appendChild(back);
      b = d.body;
      b.className += " fa";
      /* the reader scrolling by hand: stop following until asked */
      on(window, "wheel", function () { stopFollow(); });
      on(window, "touchmove", function () { stopFollow(); });
      on(d, "keydown", function (e) { var k = e.keyCode; if (k === 33 || k === 34 || k === 38 || k === 40 || k === 36 || k === 35) { stopFollow(); } });
      /* tap a word - of this page, the one before or the one after: play from there */
      on(box, "click", tap);
      on(prev, "click", tap);
      on(nxt, "click", tap);
    }
    function tap(e) {
      var t = e.target, up, root = null, list, i, k, at;
      if (!t || !t.classList || !t.classList.contains("w")) { return; }
      for (up = t.parentNode; up && !root; up = up.parentNode) {
        if (up.classList && up.classList.contains("who")) { return; }     /* a name: its card opens instead */
        if (up.nodeName === "A" && up.getAttribute("href")) { return; }    /* a link: it does its own thing */
        if (up === box || up === prev || up === nxt) { root = up; }
      }
      if (!root) { return; }
      k = root === box ? page : parseInt(root.getAttribute("data-page"), 10);
      list = Array.prototype.slice.call(root.querySelectorAll("span.w"));
      i = list.indexOf(t);
      if (i < 0 || !(k >= 1)) { return; }
      follow = true; back.style.display = "none";
      if (root !== box || k !== n || !au.getAttribute("src")) { jump(k, i, t, list); return; }
      at = timeOf(i);
      if (at >= 0) {
        seekHere(Math.max(0, at - 0.15));
        if (au.paused) { start(); }
        me.tick();
      }
    }
    /* play page k, which is not the one loaded, from its word i; the tapped word stays where it is */
    function jump(k, i, node, list) {
      var at = wordTime(k, i, list), y = along(node), now, sc;
      stopWaiting();
      seekTo = at > 0.15 ? at - 0.15 : -1;
      wanted = true;
      load(k, true);                       /* (a page with no audio yet: waits, then plays) */
      showText(k);
      now = box.querySelectorAll("span.w")[i];
      if (page === k && now) {
        sc = (window.YC && YC.scroller) ? YC.scroller() : null;
        if (sc) { sc.scrollTop += along(now) - y; } else { window.scrollBy(0, along(now) - y); }
      }
    }
    /* how far down the screen a word is, measured along the page (also when it is turned) */
    function along(node) {
      var sc = (window.YC && YC.scroller) ? YC.scroller() : null, y = 0;
      while (node && node !== sc) { y += node.offsetTop || 0; node = node.offsetParent; }
      return y - (sc ? sc.scrollTop : (window.pageYOffset || d.documentElement.scrollTop));
    }
    /* the second of word i of a page that is not loaded: its timed one, else guessed from word lengths */
    function wordTime(k, i, list) {
      var t = untimed(k) ? null : wtimes[timesKey(k)], j, total = 0, before = 0, dur = secs(k);
      if (t && t.length === list.length) {
        for (j = i; j < t.length; j++) { if (t[j] >= 0) { return t[j] / 100; } }
        return -1;
      }
      if (!(dur > 0)) { return -1; }
      for (j = 0; j < list.length; j++) {
        if (j === i) { before = total; }
        total += list[j].textContent.length + 1;
      }
      return dur * before / total;
    }
    /* the evenly paced reading has no word times: they belong to the bits-paced one */
    function untimed(k) { return pace === "even" && !ieOf(k); }
    /* other: of the voice that is not playing (me.sameWord) */
    function timesKey(k, other) {
      var ie = other ? (ieOf(k) ? null : irish(k)) : ieOf(k);
      return ver + ":" + k + ":" + (ie ? ie[1] : has(k) ? ready[String(k)][1] : "");
    }
    function fetchTimes(k, done, other) {
      var key = timesKey(k, other), ie = other ? !ieOf(k) : !!ieOf(k);
      if ((other ? !irish(k) : untimed(k)) || k < 1 || k > A.pages) { done(null); return; }
      if (wtimes[key]) { done(wtimes[key]); return; }
      get("/_words?b=" + A.b + "&n=" + k + "&ver=" + ver + (ie ? "&voice=ie" : ""), function (t) {
        var r = null;
        try { r = t ? JSON.parse(t) : null; } catch (e) { r = null; }
        if (r && r.t) { wtimes[key] = r.t; }
        done(r && r.t ? r.t : null);
      });
    }
    function stopFollow() {
      if (!follow || au.paused) { return; }
      follow = false;
      back.style.display = "block";
    }
    function blocksIn(root) {
      var all = root.querySelectorAll(BLOCK_SEL), out = [], i;
      for (i = 0; i < all.length; i++) {
        if (!all[i].querySelector(BLOCK_SEL)) { out.push(all[i]); }     /* innermost only */
      }
      return out;
    }
    function blockFor(node, root) {
      while (node && node !== root) {
        if (node.nodeType === 1 && blocks.indexOf(node) >= 0) { return node; }
        node = node.parentNode;
      }
      return null;
    }
    function fetchText(k, done) {
      if (k < 1 || k > A.pages) { done(""); return; }
      pageText(k, function (t) { done(t || ""); });
    }
    function label(k) { return '<div class="fa-pg">page ' + k + '</div>'; }
    function side(node, k, at) {
      fetchText(k, function (t) {
        if (at !== page) { return; }
        node.setAttribute("data-page", k);
        node.innerHTML = t ? label(k) + t : "";
        relayout();
        ahead(node);
      });
    }
    function sides(k) {
      side(prev, k - 1, k);
      side(nxt, k + 1, k);
      /* ready for a tap on either: the page beyond it, and the neighbour's word times */
      fetchText(k - 2, noop);
      fetchText(k + 2, noop);
      fetchTimes(k - 1, noop);
      fetchTimes(k + 1, noop);
    }
    function relayout() {
      var i, j, all;
      all = blocksIn(prev).concat(blocksIn(box)).concat(blocksIn(nxt));
      for (i = 0; i < all.length; i++) {
        all[i].classList.add("fa-blk");
        all[i].classList.remove("fa-cur");
        all[i].classList.remove("fa-near");
      }
      blocks = all;
      blockOf = [];
      for (j = 0; j < spans.length; j++) { blockOf.push(blockFor(spans[j], box)); }
      curBlock = null;
      cur = -1;
      me.tick();
    }
    /* where each word is in the page's sound, guessed from its length, until real times arrive */
    function estimate() {
      var i, total = 0, acc = [];
      for (i = 0; i < spans.length; i++) { acc.push(total); total += spans[i].textContent.length + 1; }
      est = { acc: acc, total: total };
    }
    function timeOf(i) {
      var dur = au.duration;
      if (times && times[i] >= 0) { return times[i] / 100; }
      if (times) {                                       /* a word that is not read aloud: the next one that is */
        for (var k = i; k < times.length; k++) { if (times[k] >= 0) { return times[k] / 100; } }
        return -1;
      }
      if (est && dur && isFinite(dur)) { return dur * est.acc[i] / est.total; }
      return -1;
    }
    function indexAt(t) {
      var lo = 0, hi, mid, c, best = -1;
      if (times) {
        c = t * 100; hi = times.length - 1;
        while (lo <= hi) {                               /* the last word that has started by now */
          mid = (lo + hi) >> 1;
          var m = mid;
          while (m >= lo && times[m] < 0) { m--; }
          if (m < lo) { lo = mid + 1; continue; }
          if (times[m] <= c) { best = m; lo = mid + 1; } else { hi = m - 1; }
        }
        return best;
      }
      if (!est || !au.duration || !isFinite(au.duration)) { return -1; }
      c = est.total * t / au.duration; hi = est.acc.length - 1;
      while (lo <= hi) { mid = (lo + hi) >> 1; if (est.acc[mid] <= c) { best = mid; lo = mid + 1; } else { hi = mid - 1; } }
      return best;
    }
    function mark(b, on) {
      var i = blocks.indexOf(b);
      if (i < 0) { return; }
      b.classList[on ? "add" : "remove"]("fa-cur");
      if (blocks[i - 1]) { blocks[i - 1].classList[on ? "add" : "remove"]("fa-near"); }
      if (blocks[i + 1]) { blocks[i + 1].classList[on ? "add" : "remove"]("fa-near"); }
    }
    /* scroll so the word being said sits a third of the way down - in the turned box when the
       reader is rotated (reader.js), else the window; measured along the page, not the screen */
    function scrollTo(node) {
      var sc = (window.YC && YC.scroller) ? YC.scroller() : null, top, h, y = 0, n2 = node, to;
      /* a name card being read stays put: one tapped open, or one a mouse has open (reader.js) */
      if (!follow || !node || d.querySelector(".who.open, .who.peek")) { return; }
      while (n2 && n2 !== sc) { y += n2.offsetTop || 0; n2 = n2.offsetParent; }
      if (sc) { top = sc.scrollTop; h = sc.clientHeight; }
      else { top = window.pageYOffset || d.documentElement.scrollTop; h = window.innerHeight || d.documentElement.clientHeight; }
      if (window.YS && YS.inset) { h = Math.max(h * 0.4, h - YS.inset()); }   /* a moving map covers the bottom */
      if (y > top + h * 0.15 && y < top + h * 0.62) { return; }
      to = Math.max(0, y - h * 0.33);
      if (sc) { try { sc.scrollTo({ top: to, behavior: "smooth" }); } catch (e) { sc.scrollTop = to; } }
      else { try { window.scrollTo({ top: to, behavior: "smooth" }); } catch (e2) { window.scrollTo(0, to); } }
    }
    me.cached = function (k) { return texts[textKey(k)] !== undefined; };
    /* the word being said (its number on the page that is playing), or -1 when not known (scenes.js) */
    me.word = function () { return (me.on && page === n) ? cur : -1; };
    /* the text of page k is in the box (rendered by the server, or just fetched) */
    me.attach = function (k) {
      if (!me.on) { return; }
      page = k;
      texts[textKey(k)] = box.innerHTML;
      spans = Array.prototype.slice.call(box.querySelectorAll("span.w"));
      estimate();
      ahead(box, true);
      sides(k);
      relayout();
      me.times(k);
    };
    /* page k from the cache (the next page was fetched already: no wait, no flash) */
    me.show = function (k) {
      box.innerHTML = texts[textKey(k)];
      me.attach(k);
    };
    me.times = function (k) {
      if (!me.on) { return; }
      times = null;
      timesFor = k;
      fetchTimes(k, function (t) {
        if (t && k === timesFor && k === page && t.length === spans.length) { times = t; me.tick(); }
      });
      fetchTimes(k, noop, true);             /* the other voice's, so that a switch finds its word at once */
    };
    /* about to switch voice: the second where the other voice says the word being said now, or -1 */
    me.sameWord = function () {
      var t = wtimes[timesKey(n, true)], i;
      if (!me.on || page !== n || cur < 0 || untimed(n) || !times || !t || t.length !== times.length) { return -1; }
      for (i = cur; i >= 0; i--) { if (t[i] >= 0) { return Math.max(0, t[i] / 100 - 0.15); } }
      return -1;
    };
    me.tick = function () {
      var i, b, f = el("fa-play"), w = el("fa-where");
      if (!me.on) { return; }
      if (f) { f.innerHTML = au.paused ? "&#9654;" : "&#10074;&#10074;"; }
      if (w && w.ycN !== n) { w.ycN = n; w.innerHTML = pageLabel(n); }
      if (prog && au.duration && isFinite(au.duration)) { prog.style.width = (100 * (au.currentTime || 0) / au.duration) + "%"; }
      if (page !== n) { return; }
      i = indexAt(pending() ? seekTo : au.currentTime || 0);   /* a seek on its way counts as there */
      if (i === cur) { return; }
      if (cur >= 0 && spans[cur]) { spans[cur].classList.remove("fa-now"); }
      cur = i;
      if (i < 0) { return; }
      spans[i].classList.add("fa-now");
      b = blockOf[i];
      if (b !== curBlock) {
        if (curBlock) { mark(curBlock, false); }
        curBlock = b;
        if (b) {
          mark(b, true);
          ahead(blocks[blocks.indexOf(b) + 1], true);      /* this paragraph's links first, then the next's */
          ahead(b, true);
        }
      }
      scrollTo(spans[i]);
    };
    me.run = function () {
      if (!me.on || running) { return; }
      running = true;
      var loop = function () {
        if (au.paused || !me.on) { running = false; me.tick(); return; }
        me.tick();
        window.requestAnimationFrame(loop);
      };
      window.requestAnimationFrame(loop);
    };
    me.resume = function () {
      follow = true;
      back.style.display = "none";
      cur = -1;
      me.tick();
    };
    me.toggle = function () {
      put("fa", me.on ? "0" : "1");
      window.location.reload();
    };
    if (me.on && box) {
      build();
      me.attach(n);
    } else {
      ahead(box);
    }
    diag("k=fa&on=" + (me.on ? 1 : 0));
    var tb = el("au-fa");
    if (tb) { tb.innerHTML = "&#9776; Follow along: " + (me.on ? "on" : "off"); }
    return me;
  }());

  /* ---- the keyboard guide (reader.js YC.keys): this page's keys, and a way in where a keyboard is likely ---- */
  (function () {
    var list = KEYS.slice(0), b, a;
    try {
      if (!window.YC || !YC.keys || !YC.keys.use) { return; }       /* (a reader.js from before the guide) */
      if (FA.on) {
        list.push({ c: 38, k: "&uarr;", t: "scroll", g: "scroll", o: " / ",
                    d: "scroll up / down; the text stops following the voice until you tap &ldquo;Follow the voice&rdquo;" });
        list.push({ c: 40, k: "&darr;", t: "scroll", g: "scroll",
                    d: "scroll up / down; the text stops following the voice until you tap &ldquo;Follow the voice&rdquo;" });
      }
      list.push({ c: 27, k: "Esc", t: "close", d: "close this guide, or a footnote&rsquo;s card", g: "help" });
      YC.keys.use({
        title: "Keys for listening", keys: list, pop: true,
        phone: (FA.on ? "<li>Tap any word to play from there.</li>" : "") +
               "<li><b>&minus;</b> and <b>+</b> beside the speed: slower or faster by 0.1&times;. A tap on the speed " +
               "itself: 1&times;, 1.25&times;, 1.5&times;, 1.75&times;, 2&times;.</li>" +
               (FA.on ? "<li>In the bar at the bottom, <b>&#8630; 15</b> and <b>15 &#8631;</b> go back or forward 15 seconds" +
                        (A.ie ? ", <b>&#9752;</b> switches the voice" : "") + " and the page number (<b>p.</b>) goes back to the top.</li>" : "") +
               "<li>Lock-screen and headphone buttons go back or forward 15 seconds.</li>"
      });
      if (YC.keys.likely() && !el("au-keys")) {
        a = el("au-fa");
        if (a && a.parentNode) {
          b = d.createElement("a");
          b.className = "btn"; b.id = "au-keys"; b.href = "#"; b.innerHTML = "&#9000; Keyboard keys";
          b.onclick = function () { return YC.keys.open(); };
          a.parentNode.insertBefore(b, a.nextSibling);
        }
      }
    } catch (e) {}
  }());

  /* ---- sleep timer ------------------------------------------------------------------------------- */
  var TOC = A.toc || [];        /* [[page, depth, title, starts mid-page], ...] */
  var sleep = null;             /* {until: ms} - minutes; {page: N} - stop after page N; with a label */
  var sleepTicker = null;

  function now() { return new Date().getTime(); }
  /* the minutes have run out: from here on, finish the page that is playing */
  function sleepTime() {
    if (sleep && sleep.until && !sleep.page && now() >= sleep.until) {
      sleep.page = n;
      sleep.label = "finishing this page";
      paintSleep();
    }
  }
  function sleepDue() { sleepTime(); return !!(sleep && sleep.page && n >= sleep.page); }
  function sleepEnd() {
    var k = skipEmpty(n + 1, 1), last = n;
    sleep = null;
    wanted = false;
    if (sleepTicker) { clearInterval(sleepTicker); sleepTicker = null; }
    if (k <= A.pages) { load(k, false); showText(k); report("pause"); }
    paintSleep();
    paintPlay();
    say("Sleep timer: stopped after page " + last + ". Sleep well.");
  }
  function hm(t) {
    t = Math.round(t / 60);
    return t < 60 ? t + " min" : Math.floor(t / 60) + " h " + (t % 60 < 10 ? "0" : "") + (t % 60) + " min";
  }
  /* seconds from here to the end of page `stop` (a page with no audio yet counts as 2.5 minutes) */
  function toEnd(stop) {
    var t = 0, k;
    try { t = Math.max(0, secs(n) - (au.currentTime || 0)); } catch (e) {}
    for (k = n + 1; k <= stop; k++) { t += has(k) ? secs(k) : 150; }
    return t;
  }
  /* the last page of the section that starts at contents entry i (a section that starts part-way down a
     page: that page too, so the section before it is heard to its end) */
  function lastPageBefore(i) { return i < 0 ? A.pages : (TOC[i][3] ? TOC[i][0] : TOC[i][0] - 1); }
  function entryAt() { var i, c = -1; for (i = 0; i < TOC.length; i++) { if (TOC[i][0] <= n) { c = i; } } return c; }
  function nextEntry(from, page, depth) {
    var j;
    for (j = from + 1; j < TOC.length; j++) {
      if (TOC[j][0] > page && (depth < 0 || TOC[j][1] <= depth)) { return j; }
    }
    return -1;
  }
  function choices() {
    var out = [], c = entryAt(), j, j2, a = -1, i, jp, here;
    function add(label, page) {
      var k;
      page = Math.max(n, Math.min(A.pages, page));
      for (k = 0; k < out.length; k++) {
        if (out[k].page === page) {          /* the same stop: keep the most telling name */
          if (k === 0 && page === n) { out[k].label = label; }
          return;
        }
      }
      out.push({ label: label, page: page });
    }
    add("End of this page", n);
    here = c >= 0 ? TOC[c][2] : "the opening pages";
    j = nextEntry(c, n, -1);
    add("End of &ldquo;" + here + "&rdquo;", lastPageBefore(j));
    /* the next one at the same level (the next chapter, not a part's title page in between) */
    if (j >= 0) {
      var m = j, d = c >= 0 ? TOC[c][1] : TOC[j][1];
      while (m < TOC.length && TOC[m][1] !== d) { m++; }
      if (m < TOC.length) {
        j2 = nextEntry(m, TOC[m][0], d);
        add("End of the next one, &ldquo;" + TOC[m][2] + "&rdquo;", lastPageBefore(j2));
      }
    }
    if (c >= 0) {
      for (i = c; i >= 0; i--) { if (TOC[i][1] < TOC[c][1]) { a = i; break; } }
      if (a >= 0) {
        jp = nextEntry(c, n, TOC[a][1]);
        add("End of &ldquo;" + TOC[a][2] + "&rdquo;", lastPageBefore(jp));
      }
    }
    return out;
  }
  function paintSleep() {
    var a = el("au-sleep"), left;
    if (!a) { return; }
    if (!sleep) { a.innerHTML = "&#9790; Sleep timer: off"; return; }
    if (sleep.page) { a.innerHTML = "&#9790; Sleep: " + sleep.label + " (page " + sleep.page + ")"; return; }
    left = Math.max(0, Math.ceil((sleep.until - now()) / 1000));
    a.innerHTML = "&#9790; Sleep in " + Math.floor(left / 60) + ":" + (left % 60 < 10 ? "0" : "") + (left % 60);
  }
  function sleepSet(s) {
    sleep = s;
    if (sleepTicker) { clearInterval(sleepTicker); sleepTicker = null; }
    if (sleep && sleep.until) { sleepTicker = setInterval(function () { sleepTime(); paintSleep(); }, 1000); }
    var box = el("au-sleepbox");
    if (box) { box.innerHTML = ""; }
    paintSleep();
    if (sleep && au.paused && au.getAttribute("src")) { start(); }     /* setting a timer means: play */
  }

  function paintVer() {
    var o = el("au-vo"), m = el("au-vm");
    if (o) { o.innerHTML = (ver === "o" ? "&#10003; " : "") + "Original"; o.href = "/listen/" + A.b + "?n=" + n + "&ver=o"; }
    if (m) { m.innerHTML = (ver === "m" ? "&#10003; " : "") + "Modern English"; m.href = "/listen/" + A.b + "?n=" + n + "&ver=m"; }
  }

  return {
    /* Pace: by bits <-> even (the older reading), in place, at the same point of the page */
    pace: function () {
      var t = 0, d0, d1, playing;
      if (!A.pace) { return false; }
      try { t = au.currentTime || 0; } catch (e) {}
      d0 = secs(n);
      playing = !au.paused || wanted;
      pace = pace === "even" ? "bits" : "even";
      put("pace", pace);
      paintPace();
      FA.times(n);
      if (!has(n)) { return false; }
      d1 = secs(n);
      seekTo = (d0 > 0 && d1 > 0 && t > 1) ? t * d1 / d0 : -1;
      au.src = src(n);
      try { au.load(); } catch (e2) {}
      try { au.defaultPlaybackRate = rate; au.playbackRate = rate; } catch (e3) {}
      if (playing) { start(); }
      paintPlay();
      return false;
    },
    /* the usual voice <-> the Irish one, at the word being said (or, not knowing it, the same point of the page) */
    voice: function () {
      var t = 0, at, d0, d1, playing;
      if (!A.ie) { return false; }
      if (!irish(n)) {                               /* nothing to swap on this page: from the next one that has it */
        voice = voice === "ie" ? "usual" : "ie";
        put("voice", voice);
        paintVoice();
        say(voice === "ie" ? "This page has no Irish reading: the usual voice reads it." : "");
        return false;
      }
      try { t = pending() ? seekTo : (au.currentTime || 0); } catch (e) {}
      at = pending() ? -1 : FA.sameWord();
      d0 = secs(n);
      playing = !au.paused || wanted;
      voice = voice === "ie" ? "usual" : "ie";
      put("voice", voice);
      paintVoice();
      paintPace();
      d1 = secs(n);
      seekTo = at > 0 ? at : (d0 > 0 && d1 > 0 && t > 1) ? t * d1 / d0 : -1;
      say("");
      au.src = src(n);
      try { au.load(); } catch (e2) {}
      FA.times(n);
      try { au.defaultPlaybackRate = rate; au.playbackRate = rate; } catch (e3) {}
      if (playing) { start(); }
      paintPlay();
      return false;
    },
    /* Original <-> Modern English, in place */
    ver: function (v) {
      var t = 0, d0, d1, playing;
      if ((v !== "o" && v !== "m") || v === ver || !A.vers) { return false; }
      try { t = au.currentTime || 0; } catch (e) {}
      d0 = secs(n);
      playing = !au.paused || wanted;
      ver = v;
      ready = A["ready_" + v] || {};
      paintVer();
      try { (new Image()).src = "/_ver?b=" + encodeURIComponent(A.b) + "&v=" + v + "&_=" + now(); } catch (e2) {}
      showText(n);
      if (!has(n)) { load(n, false); wanted = playing; return false; }   /* plays by itself once it is made */
      stopWaiting();
      say("");
      where();
      d1 = secs(n);
      seekTo = (d0 > 0 && d1 > 0 && t > 1) ? t * d1 / d0 : -1;
      au.src = src(n);
      try { au.load(); } catch (e3) {}
      try { au.defaultPlaybackRate = rate; au.playbackRate = rate; } catch (e4) {}
      media();
      if (playing) { start(); }
      paintPlay();
      return false;
    },
    sleepMenu: function () {
      var box = el("au-sleepbox"), html = "", mins = [10, 20, 30, 45, 60, 90], i, c;
      if (!box) { return false; }
      if (box.innerHTML) { box.innerHTML = ""; return false; }          /* tap again: close */
      html = '<table class="nav" width="100%" cellspacing="0" cellpadding="0"><tr>';
      for (i = 0; i < mins.length; i++) {
        if (i === 3) { html += '</tr><tr>'; }
        html += '<td width="33%"><a class="btn" href="#" onclick="return YL.sleepFor(' + mins[i] + ')">' + mins[i] + ' min</a></td>';
      }
      html += '</tr></table>';
      c = choices();
      for (i = 0; i < c.length; i++) {
        html += '<a class="btn sleepto" href="#" onclick="return YL.sleepAt(' + c[i].page + ', ' + i + ')">' + c[i].label +
                ' <span class="aunote">(page ' + c[i].page + ', about ' + hm(toEnd(c[i].page)) + ')</span></a>';
      }
      if (sleep) { html += '<a class="btn" href="#" onclick="return YL.sleepOff()">Turn the timer off</a>'; }
      html += '<div class="small">When it stops, the spot moves to the next page. Where you set it stays under ' +
              '&ldquo;your last tap&rdquo; below, in case you fall asleep first.</div>';
      box.innerHTML = html;
      YL._choices = c;
      return false;
    },
    sleepFor: function (m) { sleepSet({ until: now() + m * 60000, label: m + " min" }); return false; },
    sleepAt: function (page, i) {
      var c = YL._choices && YL._choices[i];
      sleepSet({ page: page, label: c ? String(c.label).replace(/^End of /, "end of ").replace(/ the next one, /, " ") : "end of page " + page });
      return false;
    },
    sleepOff: function () { sleepSet(null); return false; },
    _choices: null,
    go: function (step) {
      var k = n + step, playing = !au.paused || wanted;
      if (k < 1 || k > A.pages) { return false; }
      k = skipEmpty(k, step);
      if (k < 1 || k > A.pages) { return false; }
      seekTo = -1;
      load(k, playing && has(k));
      showText(k);
      return false;
    },
    toggle: function () {
      if (!au.getAttribute("src")) {
        if (has(n)) { load(n, true); } else { wanted = true; say("Waiting for the audio of page " + n + " to be made..."); }
        return false;
      }
      if (au.paused) { start(); } else { au.pause(); }
      return false;
    },
    skip: function (s) {
      try {
        var t = (pending() ? seekTo : (au.currentTime || 0)) + s, dur = au.duration, k = skipEmpty(n - 1, -1);
        if (t < 0 && s < 0 && k >= 1 && has(k)) {
          /* back past the start of the page: on into the end of the page before (empty pages skipped),
             the way it would sound in one long recording - also at the start of a chapter */
          seekTo = secs(k) + t > 0.5 ? secs(k) + t : -1;
          load(k, !au.paused || wanted);
          showText(k);
        } else {
          if (t < 0) { t = 0; }
          if (dur && !isNaN(dur) && t > dur - 0.5) { t = dur - 0.5; }
          seekHere(t);
        }
      } catch (e) {}
      FA.tick();
      return false;
    },
    rate: function () {
      var i, r = RATES[0];
      for (i = 0; i < RATES.length; i++) { if (RATES[i] > rate + 0.001) { r = RATES[i]; break; } }
      setRate(r);
      return false;
    },
    slower: function () { stepRate(-0.1); return false; },
    faster: function () { stepRate(0.1); return false; },
    follow: function () { FA.toggle(); return false; },
    closeCard: closeCard,
    top: function () {
      var sc = (window.YC && YC.scroller) ? YC.scroller() : null;
      if (sc) { sc.scrollTop = 0; } else { window.scrollTo(0, 0); }
      return false;
    },
    resume: function () { FA.resume(); return false; },
    /* where the listening is, for the moving maps (scenes.js) */
    now: function () {
      return { n: n, ver: ver, t: au.currentTime || 0, d: au.duration, w: FA.word(), paused: au.paused };
    }
  };
}());
