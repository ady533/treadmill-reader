/* ES3 on purpose: var, function expressions, no arrow fns, no let/const, no JSON.
   Everything is optional - the pages work with no JS at all (Prev/Next are plain links).

   Pages of a book set  var YC_BOOK = "book-id"  before loading this file.
   Cookies are shared by every book on this address (path "/"). The laptop keeps the settings in
   YC_STATE (from /_state.js): { z, t, p: { "<book-id>": "p012.html|12" }, reading: [...] }.
   - Theme (t) is ONE setting for the whole library and every device: the laptop's copy wins
     wherever it is known (home, shelf and contents pages have it at once; reading pages start
     from their cookie and pick up a change made elsewhere a moment after loading).
   - Bookmarks (p) are per book; the laptop's copy wins on the contents page.
   - Font size (z) is per browser (a treadmill wants a bigger one than a laptop); the laptop's
     saved size only seeds a browser that has none yet. */
var YC = (function () {
  var d = document, de = d.documentElement, P = "ycjdt_";
  var THEMES = ["light", "sepia", "dark"];
  var MAXZ = 4;
  var BOOK = (typeof YC_BOOK !== "undefined" && /^[a-z0-9-]+$/.test(String(YC_BOOK))) ? String(YC_BOOK) : "";

  /* The tab icon. Browsers ask for /favicon.ico by themselves, but one that was ever told "not found"
     does not ask again (until it is restarted, or a hard refresh), and this reader had no icon until
     13 Dec 2026. So name it at an address nobody has asked for yet; change the v when the icon changes. */
  try {
    var ic = d.createElement("link");
    ic.rel = "icon";
    ic.href = "/favicon.ico?v=1";
    d.getElementsByTagName("head")[0].appendChild(ic);
  } catch (e0) {}

  /* This browser's cookie for `name`, or null. */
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

  /* What the laptop remembers (YC_STATE comes from /_state.js, only present when
     served by serve.py and only loaded when needed - see below), or null. */
  function state(name) {
    try {
      if (typeof YC_STATE !== "undefined" && YC_STATE[name]) { return String(YC_STATE[name]); }
    } catch (e) {}
    return null;
  }

  /* The laptop's bookmark for the book of this page, or null. */
  function stateMark() {
    try {
      if (BOOK && typeof YC_STATE !== "undefined" && YC_STATE.p && YC_STATE.p[BOOK]) {
        return String(YC_STATE.p[BOOK]);
      }
    } catch (e) {}
    return null;
  }

  /* Cookie first (this browser, this session); if there is none - e.g. the public
     tunnel address changed since last time - fall back to the laptop's state. */
  function get(name) {
    var v = cookie(name);
    return v !== null ? v : state(name);
  }

  /* Cookies live at the site root so every book shares size and theme. */
  function put(name, value) {
    try {
      var exp = new Date();
      exp.setTime(exp.getTime() + 365 * 24 * 3600 * 1000);
      d.cookie = P + name + "=" + encodeURIComponent(value) +
                 "; expires=" + exp.toUTCString() + "; path=/";
    } catch (e) {}
  }

  /* Tell the laptop (image beacon: works in any browser, ignored if there is no backend). */
  function beacon(query) {
    try {
      var b = new Image();
      b.src = "/_save?" + query + "&_=" + new Date().getTime();
    } catch (e) {}
  }

  function set(name, value) {
    put(name, value);
    beacon(name + "=" + encodeURIComponent(value));
  }

  /* Reading pages only fetch /_state.js (a blocking request, one network round trip per
     page turn) while the "s" cookie is missing. When it did load, copy what it says into
     cookies and set "s", so every following page starts without waiting for the laptop. */
  (function () {
    var v, m;
    try {
      if (typeof YC_STATE === "undefined") { return; }
      v = state("z");
      if (v !== null && cookie("z") === null) { put("z", v); }
      v = state("t");                                  /* the library-wide theme always wins */
      if (v !== null && cookie("t") !== v) { put("t", v); }
      m = stateMark();
      if (m !== null && cookie("p_" + BOOK) === null) { put("p_" + BOOK, m); }
      put("s", "1");
    } catch (e) {}
  }());

  var z = parseInt(get("z"), 10);
  if (isNaN(z) || z < 0 || z > MAXZ) { z = 2; }
  var th = state("t") || cookie("t");
  if (th !== "sepia" && th !== "dark") { th = "light"; }

  /* Plays with a modern rendering: Modern On (both columns), Off (the original only) or Only (the
     modern text alone). A per-browser choice (cookie "v"); without JavaScript both columns show. */
  var VIEWS = ["both", "orig", "mod"];
  var VIEWNAMES = { both: "On", orig: "Off", mod: "Only" };
  var view = cookie("v");
  if (view !== "orig" && view !== "mod") { view = "both"; }
  /* "Identical lines": whether the modern column repeats the lines it leaves unchanged (cookie "r") */
  var rep = cookie("r") === "1";

  function viewLabel() {
    var el = d.getElementById("viewname"), el2 = d.getElementById("repname");
    if (el) { el.innerHTML = VIEWNAMES[view]; }
    if (el2) { el2.innerHTML = rep ? "Shown" : "Hidden"; }
  }

  /* Rotate the reader a quarter turn either way (for a screen turned on its side: no system settings).
     Per browser (cookie "o": 0 / 90 / 270). The page's content moves into #rot (turned, fixed to the window)
     > #rot-scroll (which scrolls); things that must stay put (the Listen page's player bar) carry class
     "rot-fixed" and go straight into #rot. Switching is in place: nothing reloads, audio keeps playing. */
  var rot = cookie("o");
  if (rot !== "90" && rot !== "270") { rot = "0"; }
  var canTurn = !!(de.style && ("transform" in de.style || "webkitTransform" in de.style) && d.addEventListener);
  if (!canTurn) { rot = "0"; }

  function rotWrap() {
    var box, sc, kids, i, b = d.body;
    if (!b || d.getElementById("rot")) { return; }
    box = d.createElement("div"); box.id = "rot";
    sc = d.createElement("div"); sc.id = "rot-scroll"; sc.setAttribute("tabindex", "-1");
    kids = [];
    for (i = 0; i < b.childNodes.length; i++) { kids.push(b.childNodes[i]); }
    for (i = 0; i < kids.length; i++) {
      if (kids[i].nodeType === 1 && (" " + kids[i].className + " ").indexOf(" rot-fixed ") !== -1) { box.appendChild(kids[i]); }
      else if (kids[i].nodeType !== 1 || kids[i].tagName !== "SCRIPT") { sc.appendChild(kids[i]); }
    }
    box.insertBefore(sc, box.firstChild);
    b.appendChild(box);
  }
  function rotLabel() {
    var links = d.getElementsByTagName("a"), i;
    for (i = 0; i < links.length; i++) {
      if (links[i].className.indexOf("yc-rot") !== -1) {
        links[i].innerHTML = rot === "90" ? "Rotate &#8635;" : (rot === "270" ? "Rotate &#8634;" : "Rotate");
      }
    }
  }
  /* a Rotate button next to every Theme button (static pages included: no rebuild needed) */
  function rotButtons() {
    var links = d.getElementsByTagName("a"), i, a, td, tr, cell, cells, k;
    if (!canTurn) { return; }
    var found = [];
    for (i = 0; i < links.length; i++) {
      a = links[i];
      if (String(a.getAttribute("onclick") || "").indexOf("YC.theme()") !== -1) { found.push(a); }
    }
    for (i = 0; i < found.length; i++) {
      td = found[i].parentNode; tr = td && td.parentNode;
      if (!tr || tr.tagName !== "TR" || tr.getAttribute("data-rot")) { continue; }
      tr.setAttribute("data-rot", "1");
      cell = d.createElement("td");
      cell.innerHTML = '<a class="btn yc-rot" href="#" onclick="return YC.rotate()">Rotate</a>';
      tr.appendChild(cell);
      cells = tr.getElementsByTagName("td");
      for (k = 0; k < cells.length; k++) { cells[k].setAttribute("width", "25%"); }
    }
    rotLabel();
  }
  function onReady(fn) {
    if (d.readyState === "interactive" || d.readyState === "complete") { fn(); }
    else if (d.addEventListener) { d.addEventListener("DOMContentLoaded", fn, false); }
  }
  onReady(function () {
    rotButtons();
    if (rot !== "0") { rotWrap(); try { d.getElementById("rot-scroll").focus(); } catch (e) {} }
  });

  function apply() {
    var keep = / ?ys-split/.test(de.className) ? " ys-split" : "";   /* scenes.js's laptop split is its own */
    de.className = "js z" + z + " " + th + (view === "orig" ? " vo" : (view === "mod" ? " vm" : "")) +
                   (rep ? " rs" : "") + (rot !== "0" ? " r" + rot : "") + keep;
    viewLabel();
  }
  apply();

  /* href of this page's <link rel="next"> / "prev", or null */
  function rel(r) {
    var links = d.getElementsByTagName("link"), i;
    for (i = 0; i < links.length; i++) {
      if (links[i].rel === r && links[i].href) { return links[i].href; }
    }
    return null;
  }

  function go(r) {
    var h = rel(r);
    if (h) { window.location.href = h; }
  }

  /* Fetch a page in the background so it is already in the browser's cache when the
     reader turns to it (serve.py lets pages be cached for 10 minutes). Plain XHR so it
     works in old browsers. The fetched page's own scripts do not run, so the bookmark
     does not move. Starts a moment after this page has loaded; any failure is ignored. */
  function warm(href) {
    var run = function () {
      setTimeout(function () {
        try {
          var x = new XMLHttpRequest();
          x.open("GET", href, true);
          x.send(null);
        } catch (e) {}
      }, 300);
    };
    try {
      if (!href || !window.XMLHttpRequest) { return; }
      if (d.readyState === "complete") { run(); }
      else if (window.addEventListener) { window.addEventListener("load", run, false); }
      else if (window.attachEvent) { window.attachEvent("onload", run); }
    } catch (e) {}
  }

  /* true while text is selected on the page (then arrows and swipes adjust the selection, not the page) */
  function selecting() {
    try {
      if (window.getSelection) { var s = window.getSelection(); return !!(s && s.rangeCount && !s.isCollapsed); }
    } catch (e) {}
    return false;
  }

  if (d.addEventListener) {
    d.addEventListener("keydown", function (e) {
      var k = e.keyCode || e.which, t = e.target || e.srcElement;
      if (e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) { return; }       /* shift+arrow extends a selection */
      if (t && (t.tagName === "TEXTAREA" || t.tagName === "INPUT")) { return; } /* typing a note */
      if (hlDirty()) { return; }                                                /* an unsaved note is open */
      if ((k === 39 || k === 37) && BOOK && KG.shown()) {       /* trying the key in the guide: see it go down first */
        KG.did(k, rel(k === 39 ? "next" : "prev") ? (k === 39 ? "next page" : "the page before") : "no page that way");
        setTimeout(function () { go(k === 39 ? "next" : "prev"); }, 700);
        return;
      }
      if (k === 39) { go("next"); }
      else if (k === 37) { go("prev"); }
    }, false);
    /* Swipe to turn pages - single finger only, so pinch-zoom and two-finger
       pans never flip the page; neither does a long press, a swipe while text is selected, a swipe that
       starts on the note box, or any swipe while a note is being written. */
    var sx = 0, sy = 0, st0 = 0, single = false;
    d.addEventListener("touchstart", function (e) {
      single = !!(e.touches && e.touches.length === 1) && !inUi(e.target || e.srcElement);
      if (single) { sx = e.touches[0].clientX; sy = e.touches[0].clientY; st0 = new Date().getTime(); }
    }, false);
    d.addEventListener("touchend", function (e) {
      var was = single;
      single = false;
      if (!was || (e.touches && e.touches.length) || !e.changedTouches || !e.changedTouches.length) { return; }
      if (new Date().getTime() - st0 > 1500 || selecting() || hlDirty() || rot !== "0") { return; }
      var dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
      if (Math.abs(dx) > 90 && Math.abs(dy) < Math.abs(dx) / 2) { go(dx < 0 ? "next" : "prev"); }
    }, false);
  }

  /* A reading page starts from its cookie (no waiting for the laptop). A moment after it has
     loaded, ask the laptop which theme the library is using: if another device changed it, switch
     now and remember it, so the following pages start right. */
  function syncTheme() {
    var run = function () {
      setTimeout(function () {
        try {
          var s = d.createElement("script"), done;
          done = function () {
            var v = state("t");
            if ((v === "light" || v === "sepia" || v === "dark") && v !== th) {
              th = v; put("t", v); apply();
            }
          };
          s.type = "text/javascript";
          s.onload = done;
          s.onreadystatechange = function () {
            if (s.readyState === "loaded" || s.readyState === "complete") { s.onreadystatechange = null; done(); }
          };
          s.src = "/_state.js?_=" + new Date().getTime();
          d.getElementsByTagName("head")[0].appendChild(s);
        } catch (e) {}
      }, 600);
    };
    try {
      if (d.readyState === "complete") { run(); }
      else if (window.addEventListener) { window.addEventListener("load", run, false); }
      else if (window.attachEvent) { window.attachEvent("onload", run); }
    } catch (e) {}
  }

  /* the inside of a name card (/_person), kept once fetched, so one asked for ahead of time opens at once.
     done(html, or null when it could not be had) is always called later, never from inside this call: a
     card swapped in during a click would take the tapped name away from the other click handlers. */
  var people = {}, asking = {};
  function person(book, id, done) {
    var k = book + "/" + id, x;
    if (people.hasOwnProperty(k)) { setTimeout(function () { done(people[k]); }, 0); return; }
    if (asking[k]) { asking[k].push(done); return; }
    asking[k] = [done];
    x = new XMLHttpRequest();
    x.open("GET", "/_person?b=" + encodeURIComponent(book) + "&p=" + encodeURIComponent(id), true);
    x.onreadystatechange = function () {
      var list, i, html;
      if (x.readyState !== 4) { return; }
      html = x.status === 200 ? x.responseText : null;
      if (html !== null) { people[k] = html; }
      list = asking[k];
      delete asking[k];
      for (i = 0; i < list.length; i++) { list[i](html); }
    };
    x.send(null);
  }
  /* a card is up: fetch the cards of the people it names, so that they open at once too */
  function namedIn(book, node) {
    var list, i, id;
    function none() {}
    if (!node.querySelectorAll) { return; }
    list = node.querySelectorAll(".whoref");
    for (i = 0; i < list.length; i++) {
      id = list[i].getAttribute("data-p");
      if (id) { person(book, id, none); }
    }
  }

  /* A character's name card (class "who") opens on hover (CSS) and on a tap (here, for touch
     screens); tapping elsewhere closes it. A person named inside a card (class "whoref") can be tapped
     too: the card shows theirs instead, with a way back; closed, it is the first one's again. */
  if (d.addEventListener) {
    var openWho = null;
    var tipOf = function (w) {
      var k = w.getElementsByTagName("span"), i;
      for (i = 0; i < k.length; i++) { if (hasClass(k[i], "tip")) { return k[i]; } }
      return null;
    };
    /* A card stays wholly in sight and by its name, however it was opened: under the name, else over it,
       else beside it. Worked out in the page's own coordinates, so it holds on a turned screen too. */
    var turned = function () { return rot !== "0" ? d.getElementById("rot") : null; };
    var onPage = function (r) {                     /* a rectangle on the screen, as the page has it */
      var box = turned(), b;
      if (!box) { return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; }
      b = box.getBoundingClientRect();
      if (rot === "90") { return { left: r.top - b.top, top: b.right - r.right, right: r.bottom - b.top, bottom: b.right - r.left }; }
      return { left: b.bottom - r.bottom, top: r.left - b.left, right: b.bottom - r.top, bottom: r.right - b.left };
    };
    /* the window, less the Listen page's player bar. Not innerHeight: on a phone that grows while
       anything sticks out of the page's side. (The pages are in quirks mode, where body has the size.) */
    var seenArea = function () {
      var box = turned(), bar = d.getElementById("fa-bar"), v = d.compatMode === "CSS1Compat" ? de : d.body, s = window.visualViewport;
      /* a page wider than the phone is panned about: then only this part of it is on the screen */
      if (!box && s && s.scale < 1.01) {
        return { left: s.offsetLeft + 6, top: s.offsetTop + 6, right: s.offsetLeft + s.width - 6,
                 bottom: s.offsetTop + s.height - (bar ? bar.offsetHeight : 0) - 6 };
      }
      return { left: 6, top: 6, right: (box ? box.offsetWidth : v.clientWidth) - 6,
               bottom: (box ? box.offsetHeight : v.clientHeight) - (bar ? bar.offsetHeight : 0) - 6 };
    };
    /* While a card is up the text can be set again in another width (the panel opening beside it takes half):
       the name then stays where it was on the screen, and its card is placed again */
    var watch = 0;
    var spot = function (w) {              /* [name's top on the screen, width of its paragraph] */
      var r = w.getClientRects();
      return r.length ? [onPage(r[w.ycFrag] || r[0]).top, w.parentNode.offsetWidth] : null;
    };
    var holdUp = function () {
      var w = openWho || peek, now, was, off;
      if (!w) { clearInterval(watch); watch = 0; return; }
      was = w.ycSpot;
      now = spot(w);
      if (!was || !now) { clearInterval(watch); watch = 0; return; }      /* the name has gone (a page turn) */
      if (now[1] === was[1]) { w.ycSpot = now; return; }      /* the reader scrolling: let it */
      off = now[0] - Math.min(was[0], seenArea().bottom - 40);      /* (nor below a window now shorter) */
      if (turned()) { d.getElementById("rot-scroll").scrollTop += off; } else { window.scrollBy(0, off); }
      fitWho(w, false);
    };
    /* mayScroll: opened by a tap or click, so the page may move to make room (never on hover: the name
       would leave the pointer) */
    var fitWho = function (w, mayScroll) {
      var tip = tipOf(w), r, first, last, a, c, tw, th, x, y, right, left, over;
      if (!tip || !tip.getBoundingClientRect || !w.getClientRects) { return; }
      tip.style.marginTop = tip.style.width = tip.style.fontSize = tip.style.maxHeight = tip.style.overflowY = "";
      tip.style.marginLeft = "-9999px";       /* out of the way while measuring: off the left edge adds no width */
      tip.className = "tip";
      if (!tip.offsetHeight) { tip.style.marginLeft = ""; return; }      /* closed: left as the style sheet has it */
      r = w.getClientRects();
      if (!r.length) { return; }
      first = onPage(r[0]);
      last = onPage(r[r.length - 1]);
      if (r[w.ycFrag]) { first = last = onPage(r[w.ycFrag]); }      /* split over two lines: by the part used */
      a = seenArea();
      if (tip.offsetHeight > a.bottom - a.top) { tip.style.width = Math.min(a.right - a.left - 32, 440) + "px"; }   /* wider is shorter */
      if (tip.offsetHeight > a.bottom - a.top) { tip.style.fontSize = "17px"; }
      if (tip.offsetHeight > a.bottom - a.top) {          /* a very low screen: the card scrolls in itself */
        tip.style.maxHeight = (a.bottom - a.top - 28) + "px";
        tip.style.overflowY = "auto";
        tip.className = "tip long";
      }
      tw = tip.offsetWidth;
      th = tip.offsetHeight;
      x = first.left;
      if (last.bottom + 4 + th <= a.bottom) { x = last.left; y = Math.max(last.bottom + 4, a.top); }
      else if (first.top - 4 - th >= a.top) { y = Math.min(first.top - 4, a.bottom) - th; tip.className += " up"; }
      else {                                              /* beside, lapping the name so the mouse can cross */
        y = Math.max(a.top, Math.min(first.top - 14, a.bottom - th));
        right = Math.max(first.right, last.right) - 4;
        left = Math.min(first.left, last.left) + 4 - tw;
        if (right + tw <= a.right) { x = right; }
        else if (left >= a.left) { x = left; }
        else {                                            /* a narrow screen */
          over = Math.ceil(last.bottom + 4 + th - a.bottom) + 2;
          if (mayScroll && first.top - over >= a.top) {
            if (turned()) { d.getElementById("rot-scroll").scrollTop += over; } else { window.scrollBy(0, over); }
            fitWho(w, false);
            return;
          }
        }
      }
      x = Math.max(a.left, Math.min(x, a.right - tw));
      c = onPage(tip.getBoundingClientRect());
      tip.style.marginLeft = (x - c.left - 9999) + "px";
      tip.style.marginTop = (y - c.top) + "px";
      w.ycSpot = spot(w);
      if (!watch) { watch = setInterval(holdUp, 150); }
    };
    var fragAt = function (w, e) {                  /* which line's part of a name the pointer is on */
      var r = w.getClientRects(), i;
      for (i = 0; i < r.length; i++) {
        if (e.clientX >= r[i].left - 1 && e.clientX <= r[i].right + 1 && e.clientY >= r[i].top - 1 && e.clientY <= r[i].bottom + 1) { w.ycFrag = i; }
      }
    };
    /* so that an iPhone also reports the tap elsewhere that closes the card (see style.css) */
    var anywhere = function () {
      if (window.matchMedia && window.matchMedia("(hover: none)").matches) { d.body.style.cursor = "pointer"; }
    };
    /* the paragraph holding a tapped card is not faded (browsers without :has) */
    var lift = function (w, on) {
      var n = w.parentNode;
      while (n && n !== d && !hasClass(n, "fa-blk")) { n = n.parentNode; }
      if (!n || n === d) { return; }
      n.className = n.className.replace(/ who-on/g, "") + (on ? " who-on" : "");
    };
    /* With a mouse a card opens when the pointer comes onto its name and lingers a moment after it leaves
       (class "peek"), so the pointer can cross to a card placed beside or past its name: CSS :hover alone
       closed it on the way. Another name takes over only when the pointer stays on it. */
    var mouse = !!(window.matchMedia && window.matchMedia("(hover: hover)").matches);
    var peek = null, nextWho = null, restAt = null, peekNext = 0, peekAway = 0;
    var whoOf = function (n) {
      while (n && n !== d && !hasClass(n, "who")) { n = n.parentNode; }
      return n && n !== d ? n : null;
    };
    var keepPeek = function () { clearTimeout(peekNext); clearTimeout(peekAway); peekNext = peekAway = 0; nextWho = null; };
    var unpeek = function () {
      var w = peek;
      keepPeek();
      if (!w) { return; }
      peek = null;
      w.className = w.className.replace(/ peek/g, "");
      stopPops(); dropPops(0);
      if (w !== openWho) { fitWho(w, false); }
    };
    var setPeek = function (w) {
      unpeek();
      peek = w;
      w.className += " peek";
      if (w !== openWho) { fitWho(w, false); }
    };
    var leavePeek = function () { if (peek && !peekAway) { peekAway = setTimeout(unpeek, 400); } };
    /* a pointer still on its way to the card keeps it: a tall card's links can be far from the name */
    var peekGap = 0;
    var nearer = function (e) {
      var tip = tipOf(peek), r, x, y, g, yes;
      if (!tip) { return false; }
      r = tip.getBoundingClientRect();
      x = Math.max(r.left - e.clientX, 0, e.clientX - r.right);
      y = Math.max(r.top - e.clientY, 0, e.clientY - r.bottom);
      g = x * x + y * y;
      yes = g < peekGap;
      peekGap = g;
      return yes;
    };
    if (mouse) {
      d.addEventListener("mousemove", function (e) {
        var w = whoOf(e.target);
        /* (set here: this script runs before there is a body) */
        if (!hasClass(d.body, "yc-mouse")) { d.body.className += " yc-mouse"; }
        if (w && w === peek) { keepPeek(); peekGap = 0; return; }
        if (w) { fragAt(w, e); }
        if (w && !peek) { setPeek(w); return; }
        /* another name takes over once the pointer rests on it, not as it passes across */
        if (!w || w !== nextWho || Math.abs(e.clientX - restAt[0]) + Math.abs(e.clientY - restAt[1]) > 5) {
          clearTimeout(peekNext);
          nextWho = w;
          restAt = [e.clientX, e.clientY];
          if (w) { peekNext = setTimeout(function () { setPeek(w); }, 140); }
        }
        if (peek && nearer(e)) { clearTimeout(peekAway); peekAway = 0; }
        leavePeek();
      }, false);
      d.addEventListener("mouseover", function (e) {     /* also when the page moves under a pointer at rest */
        if (peek) { if (whoOf(e.target) === peek) { keepPeek(); } else { leavePeek(); } }
      }, false);
      d.addEventListener("mouseout", function (e) { if (!e.relatedTarget) { leavePeek(); } }, false);
    } else if (!("ontouchstart" in window)) {      /* an older browser: CSS shows the card, placed as it appears */
      d.addEventListener("mouseover", function (e) {
        var n = e.target, from = e.relatedTarget;
        while (n && n !== d && !hasClass(n, "who")) { n = n.parentNode; }
        if (!n || n === d || n === openWho || (from && n.contains && n.contains(from))) { return; }
        fitWho(n, false);
      }, false);
    }
    var shutWho = function () {
      var tip, w = openWho;
      if (!openWho) { return; }
      openWho.className = openWho.className.replace(/ open/g, "");
      d.body.style.cursor = "";
      stopPops(); dropPops(0);
      tip = tipOf(openWho);
      if (tip && openWho.ycTrail && openWho.ycTrail.length) { tip.innerHTML = openWho.ycTrail[0]; }
      openWho.ycTrail = null;
      lift(openWho, false);
      openWho = null;
      fitWho(w, false);      /* forget where it was; place it again if the mouse still has it up */
    };
    var showPerson = function (w, id) {
      var book = BOOK || (window.YC_AU && window.YC_AU.b);
      if (!book || !id || !window.XMLHttpRequest) { return; }
      person(book, id, function (html) {
        var tip, name, k, i;
        if (html === null || openWho !== w) { return; }
        tip = tipOf(w);
        if (!tip) { return; }
        stopPops(); dropPops(0);
        name = "back";
        k = tip.getElementsByTagName("span");
        for (i = 0; i < k.length; i++) { if (hasClass(k[i], "tn")) { name = k[i].innerHTML; break; } }
        if (!w.ycTrail) { w.ycTrail = []; }
        w.ycTrail.push(tip.innerHTML);
        tip.innerHTML = '<span class="whoback">&lsaquo; ' + name + '</span>' + html;
        fitWho(w, true);
        namedIn(book, tip);
      });
    };
    /* With a mouse, a name inside a card also opens on hover, like a name in the text: that person's card
       appears by it, and a name in that one opens the next. These are spans "whopop" inside the first card
       (so it stays up while the pointer is in one of them), pops[i] being the i+1th. A click still puts the
       person's card in place of the first one, as on a touch screen. */
    var pops = [], popWho = null, popRef = null, popOpen = 0, popDrop = 0, popDropTo = 0, popAsk = 0, popClick = null;
    var dropPops = function (keep) {
      var p;
      while (pops.length > keep) {
        p = pops.pop();
        if (p.el.parentNode) { p.el.parentNode.removeChild(p.el); }
      }
    };
    /* forget anything about to open or close */
    var stopPops = function () { clearTimeout(popOpen); clearTimeout(popDrop); popDrop = 0; popRef = null; popAsk++; };
    var dropSoon = function (keep) {
      if (popDrop && popDropTo === keep) { return; }
      clearTimeout(popDrop);
      popDropTo = keep;
      popDrop = setTimeout(function () { popDrop = 0; dropPops(keep); }, 350);
    };
    /* under the name; over it when there is no room under (the Listen page's player bar); else beside it */
    var placePop = function (tip, el, ref) {
      var t = tip.getBoundingClientRect(), r = ref.getClientRects(), first = r[0], last = r[r.length - 1],
        wide = d.documentElement.clientWidth, floor = window.innerHeight - (hasClass(d.body, "fa") ? 100 : 8),
        w = el.offsetWidth, h = el.offsetHeight, left = last.left - 14, top = last.bottom + 4;
      if (top + h > floor) {
        if (first.top - 4 - h >= 6) { top = first.top - 4 - h; left = first.left - 14; }
        else {
          top = Math.max(6, floor - h);
          left = last.right + 8 + w <= wide - 6 ? last.right + 8 : first.left - 8 - w;
        }
      }
      left = Math.max(6, Math.min(left, wide - 6 - w));
      el.style.left = (left - t.left - tip.clientLeft) + "px";
      el.style.top = (top - t.top - tip.clientTop) + "px";
    };
    var openPop = function (w, ref, depth) {
      var book = BOOK || (window.YC_AU && window.YC_AU.b), id = ref.getAttribute("data-p"), ask = ++popAsk;
      if (!book || !id || hasClass(tipOf(w), "long")) { return; }      /* a scrolling card would cut it off */
      person(book, id, function (html) {
        var tip, el;
        if (html === null || ask !== popAsk) { return; }
        tip = tipOf(w);
        if (!tip || !ref.getClientRects().length) { return; }      /* the card has been closed or changed */
        clearTimeout(popDrop); popDrop = 0;
        dropPops(depth);
        el = d.createElement("span");
        el.className = "whopop";
        el.innerHTML = html;
        tip.appendChild(el);
        popWho = w;
        pops.push({ el: el, src: ref });
        placePop(tip, el, ref);
        namedIn(book, el);
      });
    };
    if (window.matchMedia && window.matchMedia("(hover: hover)").matches && window.XMLHttpRequest) {
      /* mousemove, not mouseover: that also fires when the page moves under a pointer at rest */
      d.addEventListener("mousemove", function (e) {
        var n = e.target, w = null, ref = null, el = null, depth = 0, i, held, keep;
        /* some browsers report a move after a click that did not move: the card has just changed */
        if (popClick && Math.abs(e.clientX - popClick[0]) + Math.abs(e.clientY - popClick[1]) < 4) { return; }
        popClick = null;
        if (rot !== "0") { return; }
        while (n && n !== d) {
          if (hasClass(n, "whoref")) { ref = n; }
          if (hasClass(n, "whopop")) { el = n; }
          if (hasClass(n, "who")) { w = n; break; }
          n = n.parentNode;
        }
        if (!w) { ref = null; }
        if (w && popWho && w !== popWho) { stopPops(); dropPops(0); }
        for (i = 0; i < pops.length; i++) { if (pops[i].el === el) { depth = i + 1; } }
        held = !!(ref && pops[depth] && pops[depth].src === ref);       /* its card is already up */
        if (ref !== popRef) {
          clearTimeout(popOpen);
          popAsk++;
          popRef = ref;
          if (ref && !held) { popOpen = setTimeout(function () { openPop(w, ref, depth); }, 150); }
        }
        keep = held ? depth + 1 : depth;
        if (pops.length > keep) { dropSoon(keep); }
        else { clearTimeout(popDrop); popDrop = 0; }
      }, false);
      d.addEventListener("mouseout", function (e) {          /* the pointer has left the window */
        if (!e.relatedTarget) { stopPops(); if (pops.length) { dropSoon(0); } }
      }, false);
    }
    d.addEventListener("click", function (e) {
      var n = e.target || e.srcElement, w = null, ref = null, back = false, inTip = false, tip;
      stopPops();
      popClick = [e.clientX, e.clientY];
      while (n && n !== d) {
        if (n.tagName === "A") { return; }
        if (hasClass(n, "whoref")) { ref = n; }
        if (hasClass(n, "whoback")) { back = true; }
        if (hasClass(n, "tip")) { inTip = true; }
        if (hasClass(n, "who")) { w = n; break; }
        n = n.parentNode;
      }
      if (openWho && openWho !== w) { shutWho(); }
      if (!w) { unpeek(); return; }              /* a click elsewhere closes at once */
      if (inTip) {                                    /* a tap inside the card keeps it open */
        openWho = w;
        if (!hasClass(w, "open")) { w.className += " open"; anywhere(); lift(w, true); fitWho(w, true); }
        if (ref) { showPerson(w, ref.getAttribute("data-p")); }
        else if (back && w.ycTrail && w.ycTrail.length) {
          dropPops(0);
          tip = tipOf(w);
          if (tip) { tip.innerHTML = w.ycTrail.pop(); fitWho(w, true); }
        }
        return;
      }
      if (hasClass(w, "open")) { openWho = w; shutWho(); }
      else { fragAt(w, e); w.className += " open"; openWho = w; anywhere(); lift(w, true); fitWho(w, true); }
    }, false);
  }

  /* ---- the reading tracker and the Bookmark / Note / Stats buttons of a reading page ----------------
     The page reports how long it has been on screen (visible time only) every 10 seconds, and once more
     when it is left; the laptop decides what counts as reading (see companion.py). */
  var curPage = 0, tracking = false, marked = false, lastSel = "";
  var LOCAL = /^(127\.0\.0\.1|localhost)$/.test(String(window.location.hostname));

  function isHidden() {
    try { return !!(d.hidden || d.webkitHidden || d.mozHidden || d.msHidden); } catch (e) { return false; }
  }

  function track(n) {
    var vid, secs = 0, sent = -1, send, leave;
    if (tracking || !BOOK || !(n > 0)) { return; }
    tracking = true;
    vid = (new Date().getTime()).toString(36) + Math.floor(Math.random() * 1000000).toString(36);
    send = function (last) {
      var q;
      if (secs === sent) { return; }
      sent = secs;
      q = "/_track?b=" + encodeURIComponent(BOOK) + "&n=" + n + "&v=" + vid + "&s=" + secs;
      try {
        if (last && window.navigator && navigator.sendBeacon) { navigator.sendBeacon(q); }
        else { (new Image()).src = q + "&_=" + new Date().getTime(); }
      } catch (e) {}
    };
    send(false);
    setInterval(function () {
      if (isHidden()) { return; }
      secs++;
      if (secs % 10 === 0 || secs === 31) { send(false); }
    }, 1000);
    leave = function () { send(true); };
    if (window.addEventListener) {
      window.addEventListener("pagehide", leave, false);
      window.addEventListener("beforeunload", leave, false);
    }
  }

  function selectedText() {
    var t = "";
    try {
      if (window.getSelection) { t = String(window.getSelection()); }
      else if (d.selection && d.selection.createRange) { t = d.selection.createRange().text; }
    } catch (e) {}
    return t.replace(/\s+/g, " ").replace(/^ | $/g, "");
  }

  var noteCount = 0;
  function paintNoteCount() {
    var a = d.getElementById("yc-note");
    if (a) { a.innerHTML = noteCount > 0 ? "Note (" + noteCount + ")" : "Note"; }
  }

  function paintMark() {
    var a = d.getElementById("yc-mark");
    if (a) { a.innerHTML = marked ? "&#9733; Bookmarked" : "&#9734; Bookmark"; }
  }

  function loadMarks() {
    var s = d.createElement("script");
    s.type = "text/javascript";
    s.onload = s.onreadystatechange = function () {
      var i, a, notes;
      if (s.readyState && s.readyState !== "loaded" && s.readyState !== "complete") { return; }
      s.onload = s.onreadystatechange = null;
      try {
        for (i = 0; i < YC_MARKS.marks.length; i++) { if (YC_MARKS.marks[i] === curPage) { marked = true; } }
        paintMark();
        notes = YC_MARKS.notes[String(curPage)];
        noteCount = notes ? notes : 0;
        paintNoteCount();
      } catch (e) {}
      /* an older reader sends no "hl": it cannot save highlights, so the selection bar stays off */
      try { if (YC_MARKS.hl && typeof YC_MARKS.hl.length === "number") { HL.srv = true; for (i = 0; i < YC_MARKS.hl.length; i++) { hlAdd(YC_MARKS.hl[i]); } } } catch (e2) {}
    };
    s.src = "/_marks.js?b=" + encodeURIComponent(BOOK) + "&n=" + curPage + "&_=" + new Date().getTime();
    d.getElementsByTagName("head")[0].appendChild(s);
  }

  /* Listen is where a book opens, for now (Ady, 11 Dec): on the library and contents pages the book and
     "Continue" go to the Listen page, with "Read" beside it, and the Listen button on a reading page is
     the filled one. Only in a browser that can play MP3 and follow along (so not an old one), and not on
     the friend's copy (:8447). false puts reading first again. */
  var LISTEN_FIRST = true;
  function listenFirst() {
    var a;
    try {
      a = d.createElement("audio");
      return LISTEN_FIRST && window.location.port !== "8447" && !!(a.canPlayType && a.canPlayType("audio/mpeg") &&
             d.documentElement.classList && d.querySelectorAll && window.requestAnimationFrame);
    } catch (e) { return false; }
  }
  /* the library's cards (serve.py): the card and its "Listen" link change places */
  function listenCards() {
    var cards = d.querySelectorAll(".shelfitem"), i, bk, au, read;
    for (i = 0; i < cards.length; i++) {
      bk = cards[i].querySelector("a.bk");
      au = cards[i].querySelector("a.au");
      if (!bk || !au || au.innerHTML.indexOf("on its way") !== -1) { continue; }    /* no audio yet: read */
      read = bk.getAttribute("href");
      bk.setAttribute("href", au.getAttribute("href"));
      au.setAttribute("href", read);
      au.innerHTML = "Read &raquo;";
    }
  }
  if (d.addEventListener && listenFirst()) { d.addEventListener("DOMContentLoaded", listenCards, false); }

  /* a Listen button in the top row of a reading page too: « Prev | Menu | Listen | Next » */
  function topListen() {
    var tables = d.getElementsByTagName("table"), t = null, i, row, cells, cell, k;
    for (i = 0; i < tables.length; i++) {
      if ((" " + tables[i].className + " ").indexOf(" nav ") !== -1) { t = tables[i]; break; }
    }
    if (!t || !BOOK || d.getElementById("yc-top-listen")) { return; }
    row = t.getElementsByTagName("tr")[0];
    cells = row ? row.getElementsByTagName("td") : [];
    if (cells.length !== 3) { return; }
    cell = d.createElement("td");
    cell.innerHTML = '<a class="btn' + (listenFirst() ? ' main' : '') + '" id="yc-top-listen" href="/listen/' + BOOK +
                     '?n=' + curPage + '">Listen</a>';
    row.insertBefore(cell, cells[2]);
    cells = row.getElementsByTagName("td");
    for (k = 0; k < cells.length; k++) { cells[k].setAttribute("width", "25%"); }
  }

  /* the keys of a reading page, for the keyboard guide (KG, below) */
  function READ_KEYS() {
    return { title: "Keys for reading", pop: false, keys: [
      { c: 37, k: "&larr;", t: "page before", d: "the page before / the next page", o: " / ", g: "page" },
      { c: 39, k: "&rarr;", t: "next page", d: "the page before / the next page", g: "page" },
      { c: 32, k: "Space", t: "scroll down", d: "down a screenful (with Shift held: up)", g: "scroll" },
      { c: 38, k: "&uarr;", t: "scroll", d: "up / down a little", o: " / ", g: "scroll" },
      { c: 40, k: "&darr;", t: "scroll", d: "up / down a little", g: "scroll" },
      { c: 27, k: "Esc", t: "close", d: "close this guide", g: "help" }],
      phone: "<li>Swipe left or right to turn the page.</li>" +
             "<li>Tap a name with a dotted line under it to see who it is.</li>" +
             "<li>Select some words to highlight them or write a note.</li>" };
  }
  function tools() {
    var divs = d.getElementsByTagName("div"), ctl = null, i, bar, cells, w;
    for (i = 0; i < divs.length; i++) {
      if ((" " + divs[i].className + " ").indexOf(" jsonly ") !== -1) { ctl = divs[i]; break; }
    }
    if (!ctl || !ctl.parentNode || d.getElementById("yc-mark")) { return; }
    cells = ['<a class="btn" id="yc-mark" href="#" onclick="return YC.mark()">&#9734; Bookmark</a>',
             '<a class="btn" id="yc-note" href="/notes/' + BOOK + "/" + curPage + '" onclick="return YC.note(this)">Note</a>',
             '<a class="btn" href="/stats/' + BOOK + '">Stats</a>',
             '<a class="btn" href="/listen/' + BOOK + '?n=' + curPage + '">Listen</a>'];
    if (LOCAL) { cells.push('<a class="btn" href="#" onclick="return YC.chat(\'' + BOOK + '\', false)">Claude</a>'); }
    try {
      KG.use(READ_KEYS());
      if (KG.ok && KG.likely()) { cells.push('<a class="btn" id="yc-keys" href="#" title="Keyboard keys (?)" onclick="return YC.keys.open()">&#9000; Keys</a>'); }
    } catch (e0) {}
    w = Math.floor(100 / cells.length);
    bar = d.createElement("div");
    bar.className = "jsonly";
    bar.innerHTML = '<table class="nav" width="100%" cellspacing="0" cellpadding="0"><tr><td width="' + w + '%">' +
                    cells.join('</td><td width="' + w + '%">') + '</td></tr></table>' +
                    '<div class="small" id="chatmsg"></div>';
    ctl.parentNode.insertBefore(bar, ctl);
    topListen();
    try { hlInit(); } catch (e) {}
    loadMarks();
    if (d.addEventListener) {
      d.addEventListener("mousedown", function (e) {
        var n = e.target || e.srcElement;
        while (n && n !== d) { if (n.id === "yc-note") { return; } n = n.parentNode; }
        lastSel = "";
      }, false);
      d.addEventListener("mouseup", function () { var t = selectedText(); if (t) { lastSel = t; } }, false);
      d.addEventListener("touchend", function () { var t = selectedText(); if (t) { lastSel = t; } }, false);
    }
  }

  function chatMsg(text) {
    var m = d.getElementById("chatmsg");
    if (m) { m.innerHTML = text; }
  }

  /* ---- highlights and notes made by selecting text --------------------------------------------------
     Select a passage on a reading page and a bar at the bottom of the screen offers Highlight and Note.
     Note opens a box under the paragraph; a note left empty is kept as a highlight. Saved passages are
     painted on the page; tapping one opens its box again (change the note, or delete it).
     A saved passage is found again by its text. "at" = how many letters of the page's text (spaces not
     counted) come before it: when the same words appear twice on a page it picks the right copy.
     Needs window.getSelection and XMLHttpRequest; without them (old browsers) the Note button under the
     page still opens the note form. */
  var HL = { ok: false, srv: false, saving: false, items: {}, spans: {}, cur: null, bar: null, barMsg: null,
             box: null, boxTa: null, boxStart: "", y: -1, timer: null, touch: 0 };
  var WS = /[\s\u00a0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f\u3000\ufeff]/;
  var WSG = /[\s\u00a0\u1680\u2000-\u200b\u2028\u2029\u202f\u205f\u3000\ufeff]+/g;
  var QMAX = 1000, TMAX = 4000;

  function hlText() { return d.getElementById("text"); }

  function hasClass(n, c) { return !!(n && n.className && (" " + n.className + " ").indexOf(" " + c + " ") !== -1); }

  function escHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function squash(s) { return String(s).replace(WSG, " ").replace(/^ | $/g, ""); }

  /* s cut to n characters, never through the middle of a character written as two halves (an emoji) */
  function cut(s, n) {
    var c;
    s = String(s);
    if (s.length <= n) { return s; }
    s = s.substring(0, n);
    c = s.charCodeAt(s.length - 1);
    return (c >= 0xD800 && c <= 0xDBFF) ? s.substring(0, s.length - 1) : s;
  }

  function trim(s) { return String(s).replace(/^\s+|\s+$/g, ""); }

  /* inside our own bar or box (never part of the book's text) */
  function inUi(n) {
    while (n && n !== d) { if (n.nodeType === 1 && hasClass(n, "ycui")) { return true; } n = n.parentNode; }
    return false;
  }

  function inside(root, n) {
    while (n) { if (n === root) { return true; } n = n.parentNode; }
    return false;
  }

  /* not on screen: display:none (a play's other column, a name card) or visibility:hidden (a play's
     identical lines) - a selection leaves those out of its text */
  function hidden(c) {
    try {
      if (c.offsetParent === null && c.offsetWidth === 0 && c.offsetHeight === 0) { return true; }
      if (window.getComputedStyle) { return window.getComputedStyle(c, null).visibility === "hidden"; }
      if (c.currentStyle) { return c.currentStyle.visibility === "hidden"; }
    } catch (e) {}
    return false;
  }

  /* A play's view (Modern On / Off / Only, identical lines shown or not) is a per-browser choice, so a
     passage saved in one view may not be in the text another view shows. These are the other ways to
     read the page, tried in turn when a passage is not found on screen: what to leave out. */
  var HLMODES = [
    function (c) { return hasClass(c, "tip"); },
    function (c) { return hasClass(c, "tip") || hasClass(c, "same"); },
    function (c) { return hasClass(c, "tip") || (c.tagName === "TD" && hasClass(c, "m")); },
    function (c) { return hasClass(c, "tip") || (c.tagName === "TD" && hasClass(c, "o")); }
  ];

  /* The page's text without spaces, and for every letter the text node and offset it came from.
     skip: null = the text on screen; or one of HLMODES. */
  function hlIndex(skip) {
    var root = hlText(), nodes = [], chars = [], map = [];
    var walk = function (el) {
      var c, i, s;
      for (c = el.firstChild; c; c = c.nextSibling) {
        if (c.nodeType === 3) {
          s = c.data;
          for (i = 0; i < s.length; i++) {
            if (!WS.test(s.charAt(i))) { chars.push(s.charAt(i)); map.push(nodes.length); map.push(i); }
          }
          nodes.push(c);
        } else if (c.nodeType === 1 && c.tagName !== "SCRIPT" && c.tagName !== "STYLE" && !hasClass(c, "ycui") &&
                   !(skip ? skip(c) : hidden(c))) {
          walk(c);
        }
      }
    };
    if (!root) { return null; }
    walk(root);
    return { nodes: nodes, text: chars.join(""), map: map };
  }

  /* Where `quote` is in the index: the copy nearest to `at` (or the first one). -1 when it is not there. */
  function hlFind(ix, quote, at) {
    var key = String(quote).replace(WSG, ""), i, best = -1, bd = 0, dd;
    if (!ix || !key) { return -1; }
    i = ix.text.indexOf(key);
    while (i !== -1) {
      dd = Math.abs(i - (at >= 0 ? at : 0));
      if (best < 0 || dd < bd) { best = i; bd = dd; }
      if (!(at >= 0)) { break; }
      i = ix.text.indexOf(key, i + 1);
    }
    return best;
  }

  /* {ix, pos} of a passage: on screen first, then in the other views of a play; null when not found */
  function hlLocate(quote, at) {
    var ix = hlIndex(null), pos = hlFind(ix, quote, at), i;
    for (i = 0; pos < 0 && i < HLMODES.length; i++) { ix = hlIndex(HLMODES[i]); pos = hlFind(ix, quote, at); }
    return pos < 0 ? null : { ix: ix, pos: pos };
  }

  /* Paint letters start .. start+len-1 of the index: wrap each text node's part in <span class="hl">. */
  function hlWrap(ix, start, len, item) {
    var segs = [], k, ni, off, last = null, j, node, a, b, span, list = [];
    for (k = start; k < start + len; k++) {
      ni = ix.map[2 * k]; off = ix.map[2 * k + 1];
      if (last && last[0] === ni) { last[2] = off + 1; }
      else { last = [ni, off, off + 1]; segs.push(last); }
    }
    for (j = 0; j < segs.length; j++) {
      node = ix.nodes[segs[j][0]]; a = segs[j][1]; b = segs[j][2];
      if (!node.parentNode) { continue; }
      if (b < node.data.length) { node.splitText(b); }
      if (a > 0) { node = node.splitText(a); }
      span = d.createElement("span");
      span.className = "hl" + (item.t ? " hn" : "");
      span.ycId = item.id;
      node.parentNode.insertBefore(span, node);
      span.appendChild(node);
      list.push(span);
    }
    HL.spans[item.id] = list;
  }

  function hlUnwrap(id) {
    var list = HL.spans[id] || [], i, s, p;
    for (i = 0; i < list.length; i++) {
      s = list[i]; p = s.parentNode;
      if (!p) { continue; }
      while (s.firstChild) { p.insertBefore(s.firstChild, s); }
      p.removeChild(s);
      try { p.normalize(); } catch (e) {}
    }
    delete HL.spans[id];
  }

  /* A highlight from the server (or just saved): remember it and paint it if its text is on the page. */
  function hlAdd(item) {
    var f;
    if (!HL.ok || !item || !item.id || !item.q) { return; }
    if (HL.spans[item.id]) { hlUnwrap(item.id); }
    HL.items[item.id] = item;
    f = hlLocate(item.q, typeof item.at === "number" ? item.at : -1);
    if (f) { hlWrap(f.ix, f.pos, String(item.q).replace(WSG, "").length, item); }
  }

  function hlRepaint(item) {
    var i, list = HL.spans[item.id] || [];
    for (i = 0; i < list.length; i++) { list[i].className = "hl" + (item.t ? " hn" : ""); }
  }

  /* the node a selection ends in, for placing the note box under it. A selection that ends at the very
     start of a node (a triple-click ends at the start of the next paragraph) ends in what comes before. */
  function hlEndNode(root, r) {
    var n = r.endContainer, o = r.endOffset;
    if (n.nodeType === 1 && o > 0) { return n.childNodes[o - 1] || n; }
    if (o > 0) { return n; }
    while (n && n !== root && !n.previousSibling) { n = n.parentNode; }
    return (n && n !== root) ? n.previousSibling : root;
  }

  /* no text between two points (to accept a selection whose edge lies just outside the book's text) */
  function hlEmpty(sn, so, en, eo) {
    var r;
    try { r = d.createRange(); r.setStart(sn, so); r.setEnd(en, eo); return !squash(r.toString()); } catch (e) { return false; }
  }

  /* The selection, if it is a passage of the book's text: {q, range (a copy: it outlives the selection),
     end (the node it ends in)}. */
  function hlSelection() {
    var s, r, root = hlText(), q, sIn, eIn;
    try {
      s = window.getSelection();
      if (!root || !s || !s.rangeCount || s.isCollapsed) { return null; }
      r = s.getRangeAt(0);
      if (inUi(r.startContainer) || inUi(r.endContainer)) { return null; }
      sIn = inside(root, r.startContainer); eIn = inside(root, r.endContainer);
      if (!sIn && !eIn) { return null; }
      r = r.cloneRange();
      /* a triple-click on the last paragraph ends just after the text: keep it if nothing else is selected */
      if (!eIn) {
        if (!hlEmpty(root, root.childNodes.length, r.endContainer, r.endOffset)) { return null; }
        r.setEnd(root, root.childNodes.length);
      }
      if (!sIn) {
        if (!hlEmpty(r.startContainer, r.startOffset, root, 0)) { return null; }
        r.setStart(root, 0);
      }
      q = cut(squash(String(s)), QMAX).replace(/ $/, "");
      if (!q) { return null; }
      return { q: q, range: r, end: hlEndNode(root, r) };
    } catch (e) { return null; }
  }

  /* how many letters of the page come before the selected passage (-1: unknown) */
  function hlAt(sel) {
    var ix, k, node, off, r = sel.range;
    try {
      if (!r || !r.isPointInRange) { return -1; }
      ix = hlIndex(null);
      for (k = 0; 2 * k < ix.map.length; k++) {
        node = ix.nodes[ix.map[2 * k]]; off = ix.map[2 * k + 1];
        if (r.isPointInRange(node, off) && r.isPointInRange(node, off + 1)) { return k; }
      }
    } catch (e) {}
    return -1;
  }

  /* Send a change to the reader; done(answer) on success, fail(message) otherwise. */
  function hlPost(fields, done, fail) {
    var x, body = [], k;
    try {
      fields.b = BOOK; fields.js = "1";
      for (k in fields) {
        if (fields.hasOwnProperty(k)) { body.push(k + "=" + encodeURIComponent(String(fields[k]))); }
      }
      x = new XMLHttpRequest();
      x.open("POST", "/_note", true);
      x.setRequestHeader("Content-Type", "application/x-www-form-urlencoded");
      x.onreadystatechange = function () {
        var r = null;
        if (x.readyState !== 4) { return; }
        if (x.status === 200 && /^\{[^<]*\}\s*$/.test(x.responseText)) {
          try { r = window.JSON ? window.JSON.parse(x.responseText) : eval("(" + x.responseText + ")"); } catch (e) { r = null; }
        }
        if (r && r.ok) { done(r); }
        else { fail(r && r.error ? String(r.error) : (x.status ? "the reader answered " + x.status : "no answer from the reader")); }
      };
      x.send(body.join("&"));
    } catch (e) { fail("could not reach the reader"); }
  }

  function hlClear() {
    try { if (window.getSelection) { window.getSelection().removeAllRanges(); } } catch (e) {}
  }

  function scrollTop() { return window.pageYOffset || de.scrollTop || (d.body ? d.body.scrollTop : 0) || 0; }

  /* ---- the bar at the bottom of the screen while a passage is selected */
  function hlBarHide() {
    if (HL.bar) { HL.bar.style.display = "none"; }
    HL.cur = null;
  }

  function hlButton(label, fn) {
    var a = d.createElement("a");
    a.className = "btn";
    a.href = "#";
    a.innerHTML = label;
    a.onclick = function () { try { fn(); } catch (e) {} return false; };
    return a;
  }

  function hlRow(buttons) {
    var t = d.createElement("table"), tb = d.createElement("tbody"), tr = d.createElement("tr"), i, td;
    t.className = "nav"; t.width = "100%"; t.cellSpacing = "0"; t.cellPadding = "0";
    for (i = 0; i < buttons.length; i++) {
      td = d.createElement("td");
      td.width = Math.floor(100 / buttons.length) + "%";
      td.appendChild(buttons[i]);
      tr.appendChild(td);
    }
    tb.appendChild(tr); t.appendChild(tb);
    return t;
  }

  function hlBarShow() {
    var bar = HL.bar, inner, st;
    if (!bar) {
      bar = HL.bar = d.createElement("div");
      bar.className = "ycui hlbar";
      /* the layout is also set here, so the bar works while a browser still has an older style.css */
      st = bar.style;
      st.position = "fixed"; st.left = "0"; st.right = "0"; st.bottom = "0"; st.zIndex = "50";
      try { st.webkitUserSelect = "none"; st.MozUserSelect = "none"; st.msUserSelect = "none"; st.userSelect = "none"; } catch (e) {}
      bar.unselectable = "on";
      inner = d.createElement("div");
      inner.className = "hlin";
      inner.appendChild(hlRow([hlButton("Highlight", hlSaveHighlight), hlButton("Note", hlNoteNew),
                               hlButton("&times;", function () { hlClear(); hlBarHide(); })]));
      HL.barMsg = d.createElement("div");
      HL.barMsg.className = "small";
      inner.appendChild(HL.barMsg);
      bar.appendChild(inner);
      /* keep the selection when a button is pressed with a mouse; remember a tap (a tap may clear the
         selection on a phone before the button gets its click) */
      bar.onmousedown = function (e) { e = e || window.event; if (e.preventDefault) { e.preventDefault(); } return false; };
      bar.ontouchstart = function () { HL.touch = new Date().getTime(); };
      d.body.appendChild(bar);
    }
    if (bar.style.display !== "block") { hlBarMsg(""); }
    bar.style.display = "block";
  }

  function hlBarMsg(html) {
    if (!HL.barMsg) { return; }
    HL.barMsg.innerHTML = html;
    HL.barMsg.style.display = html ? "block" : "none";
  }

  /* Keep the latest selection at once (Highlight then saves exactly what is selected); show or hide the
     bar a moment after the selection changes (not on every step of a drag). */
  function hlCheck() {
    var s0;
    if (!HL.srv || HL.saving) { return; }
    s0 = hlSelection();
    if (s0) { HL.cur = s0; }
    if (HL.timer) { clearTimeout(HL.timer); }
    HL.timer = setTimeout(function () {
      var s;
      HL.timer = null;
      if (HL.saving) { return; }
      s = hlSelection();
      if (s) { HL.cur = s; hlBarShow(); }
      else if (new Date().getTime() - HL.touch > 900) { hlBarHide(); }
    }, 250);
  }

  function hlSaveHighlight() {
    var sel = hlSelection() || HL.cur;
    if (!sel || HL.saving) { return; }
    sel.at = hlAt(sel);
    HL.saving = true;
    hlBarMsg("Saving...");
    hlPost({ a: "add", n: curPage, quote: sel.q, text: "", at: sel.at >= 0 ? sel.at : "" }, function (r) {
      HL.saving = false;
      hlBarHide(); hlClear();
      hlAdd({ id: r.id, q: sel.q, t: "", at: sel.at });
      noteCount++; paintNoteCount();
    }, function (msg) {
      HL.saving = false;
      HL.cur = sel;
      hlBarMsg("Not saved: " + escHtml(msg));
    });
  }

  /* ---- the note box under a paragraph */
  function hlBlockOf(n) {
    var root = hlText();
    while (n && n.parentNode && n.parentNode !== root) { n = n.parentNode; }
    return n && n.parentNode === root ? n : null;
  }

  /* a note is being written in the box and is not saved yet */
  function hlDirty() {
    return !!(HL.box && HL.boxTa && HL.boxTa.value !== HL.boxStart);
  }

  function hlBoxClose() {
    if (HL.box && HL.box.parentNode) { HL.box.parentNode.removeChild(HL.box); }
    HL.box = null; HL.boxTa = null;
    if (HL.y >= 0) { try { window.scrollTo(0, HL.y); } catch (e) {} }   /* back to where the passage was */
    HL.y = -1;
  }

  /* item: a saved highlight (to change or delete) or null (a new note on the selection `sel`) */
  function hlBox(item, sel, after) {
    var box, q, ta, msg, buttons, block, root = hlText(), busy = false, r, h;
    if (hlDirty()) {          /* never throw away a note being written: go back to it */
      try { HL.boxTa.focus(); if (HL.box.scrollIntoView) { HL.box.scrollIntoView(false); } } catch (e0) {}
      return;
    }
    if (HL.box && HL.box.parentNode) { HL.box.parentNode.removeChild(HL.box); }
    box = HL.box = d.createElement("div");
    box.className = "ycui hlbox";
    q = d.createElement("div");
    q.className = "hlq";
    q.innerHTML = "&ldquo;" + escHtml(item ? item.q : sel.q) + "&rdquo;";
    ta = HL.boxTa = d.createElement("textarea");
    ta.rows = 4;
    ta.value = item ? (item.t || "") : "";
    HL.boxStart = ta.value;
    msg = d.createElement("div");
    msg.className = "small";
    msg.innerHTML = item ? (item.t ? "" : "Highlighted. Write a note if you like.") : "Leave it empty to just highlight.";
    buttons = [hlButton("Save", function () {
      var text = cut(ta.value, TMAX);
      if (busy) { return; }
      busy = true;
      msg.innerHTML = "Saving...";
      if (item) {
        hlPost({ a: "edit", id: item.id, text: text }, function () {
          busy = false;
          item.t = trim(text); hlRepaint(item); HL.boxStart = ta.value; hlBoxClose();
        }, function (m) { busy = false; msg.innerHTML = "Not saved: " + escHtml(m); });
      } else {
        hlPost({ a: "add", n: curPage, quote: sel.q, text: text, at: sel.at >= 0 ? sel.at : "" }, function (r2) {
          busy = false;
          HL.boxStart = ta.value; hlBoxClose();
          hlAdd({ id: r2.id, q: sel.q, t: trim(text), at: sel.at });
          noteCount++; paintNoteCount();
        }, function (m) { busy = false; msg.innerHTML = "Not saved: " + escHtml(m); });
      }
    })];
    if (item) {
      buttons.push(hlButton("Delete", function () {
        if (busy) { return; }
        busy = true;
        msg.innerHTML = "Deleting...";
        hlPost({ a: "del", n: curPage, id: item.id }, function () {
          busy = false;
          hlUnwrap(item.id); delete HL.items[item.id]; HL.boxStart = ta.value; hlBoxClose();
          if (noteCount > 0) { noteCount--; } paintNoteCount();
        }, function (m) { busy = false; msg.innerHTML = "Not deleted: " + escHtml(m); });
      }));
    }
    buttons.push(hlButton(item ? "Close" : "Cancel", function () { HL.boxStart = ta.value; hlBoxClose(); }));
    box.appendChild(q); box.appendChild(ta); box.appendChild(hlRow(buttons)); box.appendChild(msg);
    block = hlBlockOf(after);
    if (block) { root.insertBefore(box, block.nextSibling); } else { root.appendChild(box); }
    /* bring the box into view only when it is off screen (and come back on close); focus the text box
       only for a new note (tapping a highlight to read it should not bring up a phone's keyboard) */
    HL.y = -1;
    try {
      r = box.getBoundingClientRect();
      h = window.innerHeight || de.clientHeight;
      if (r.bottom > h || r.top < 0) { HL.y = scrollTop(); box.scrollIntoView(false); }
    } catch (e1) {}
    if (!item) { try { ta.focus(); } catch (e2) {} }
  }

  function hlNoteNew() {
    var sel = hlSelection() || HL.cur;
    if (!sel) { return; }
    sel.at = hlAt(sel);
    hlBarHide(); hlClear();
    hlBox(null, sel, sel.end);
  }

  function hlInit() {
    if (HL.ok || !BOOK || !hlText() || !window.getSelection || !window.XMLHttpRequest || !d.addEventListener) { return; }
    HL.ok = true;
    d.addEventListener("selectionchange", hlCheck, false);
    d.addEventListener("mouseup", hlCheck, false);
    d.addEventListener("touchend", hlCheck, false);
    d.addEventListener("keyup", hlCheck, false);
    /* a tap on a painted passage opens its box (not while selecting, not on a link or a name card,
       not on the second click of a double-click) */
    d.addEventListener("click", function (e) {
      var n = e.target || e.srcElement, hit = null;
      if (!HL.srv || (e.detail && e.detail > 1)) { return; }
      while (n && n !== d) {
        if (n.nodeType === 1 && (n.tagName === "A" || hasClass(n, "who") || hasClass(n, "ycui"))) { return; }
        if (!hit && n.ycId && hasClass(n, "hl")) { hit = n; }
        n = n.parentNode;
      }
      if (hit && HL.items[hit.ycId] && !selecting()) { hlBox(HL.items[hit.ycId], null, hit); }
    }, false);
  }

  /* how this page was opened: "navigate" (a link, an address), "reload" or "back_forward" */
  function navType() {
    try {
      var e = window.performance && performance.getEntriesByType && performance.getEntriesByType("navigation")[0];
      if (e && e.type) { return e.type; }
      if (window.performance && performance.navigation) {
        return performance.navigation.type === 1 ? "reload" : (performance.navigation.type === 2 ? "back_forward" : "navigate");
      }
    } catch (x) {}
    return "navigate";
  }
  /* ask the laptop where this book is up to; elsewhere than this page -> a note with a link there.
     saveIfHere: this page is (still) the place -> save it as usual */
  function checkPlace(saveIfHere) {
    var s;
    if (!BOOK || !curPage || !d.getElementsByTagName("head")[0]) { return; }
    try {
      s = d.createElement("script");
      s.type = "text/javascript";
      s.onload = s.onreadystatechange = function () {
        var m, bits, box, wrap;
        if (s.readyState && s.readyState !== "loaded" && s.readyState !== "complete") { return; }
        s.onload = s.onreadystatechange = null;
        m = stateMark();
        bits = m ? m.split("|") : [];
        if (bits.length !== 2 || parseInt(bits[1], 10) === curPage) {
          if (saveIfHere) { YC.here(); }              /* no other place known, or it is this page: this is it */
          return;
        }
        if (d.getElementById("yc-place")) { d.getElementById("yc-place").parentNode.removeChild(d.getElementById("yc-place")); }
        wrap = d.getElementById("wrap") || d.body;
        box = d.createElement("div");
        box.id = "yc-place";
        box.className = "yc-place";
        box.innerHTML = 'You are up to page ' + bits[1] + ' (listening, or on another device). ' +
                        '<a class="btn small" href="' + bits[0] + '">Go to page ' + bits[1] + ' &raquo;</a> ' +
                        '<a class="btn small" href="#" onclick="YC.here(); return false;">Stay here</a>';
        wrap.insertBefore(box, wrap.firstChild);
      };
      s.src = "/_state.js?_=" + new Date().getTime();
      d.getElementsByTagName("head")[0].appendChild(s);
    } catch (e) {}
  }
  var watching = false;
  function watchPlace() {
    if (watching || !d.addEventListener) { return; }
    watching = true;
    d.addEventListener("visibilitychange", function () { if (!d.visibilityState || d.visibilityState === "visible") { checkPlace(false); } }, false);
    window.addEventListener("pageshow", function (e) { if (e && e.persisted) { checkPlace(false); } }, false);
  }

  /* ---- the keyboard guide: the ? key, or a "Keys" link where a keyboard is likely ------------------------
     A drawn keyboard (letter rows, space bar, arrow keys), like a typing course's: the keys that do something
     on this page are coloured and say what they do in plain words, and a legend under it says the same in
     sentences, with a short note on the touch-screen way. While it is open a key pressed goes down on the
     drawing too and still does its job, and a line says which key it was and what it did.
     The Listen page hands over its keys (listen.js: YC.keys.use) and says what each press did
     (YC.keys.did); with the guide shut that shows for a second as a keycap in the top left corner, which
     covers neither the player bar nor the artefact panel ("Show keys as I press them" in the guide, cookie
     "keypop": on unless "0"). Reading pages have the page-turning keys (tools()).
     Its style is put in from here, so a style.css cached from before cannot leave it unstyled. Needs
     addEventListener: without it there is no guide and every key works as before. */
  var KG = (function () {
    var me = {}, def = null, made = null, wrapEl = null, box = null, kbw = null, kb = null, msg = null, popA = null;
    var caps = {}, downAt = {}, lit = [], lastDid = null, pops = [], popBox = null, styled = false, open = false;
    var GROUPS = [["play", "Play and pause"], ["move", "Back and forward"], ["speed", "Speed"], ["voice", "Voice"],
                  ["page", "Turning pages"], ["scroll", "Scrolling"], ["help", "This guide"]];
    var MODS = { 9: 1, 16: 1, 17: 1, 18: 1, 20: 1, 91: 1, 93: 1 };
    /* the drawing, in key widths: [row, x where it starts, [[keyCode, keycap, width (1 if left out)], ...]].
       Row 0 is Esc alone (a lower key); the arrow keys stand apart on the right, as on a full keyboard */
    var ROWS = [[0, 0, [[27, "Esc", 1.25]]],
      [1, 0, [[9, "tab", 1.5], [81, "Q"], [87, "W"], [69, "E"], [82, "R"], [84, "T"], [89, "Y"], [85, "U"], [73, "I"],
              [79, "O"], [80, "P"], [219, "["], [221, "]"], [220, "\\", 1.5]]],
      [2, 0, [[20, "caps", 1.75], [65, "A"], [83, "S"], [68, "D"], [70, "F"], [71, "G"], [72, "H"], [74, "J"], [75, "K"],
              [76, "L"], [186, ";"], [222, "'"], [13, "enter", 2.25]]],
      [3, 0, [[16, "shift", 2.25], [90, "Z"], [88, "X"], [67, "C"], [86, "V"], [66, "B"], [78, "N"], [77, "M"],
              [188, ","], [190, "."], [191, "?"], [16, "shift", 2.75]]],
      [4, 0, [[17, "ctrl", 1.25], [18, "alt", 1.25], [91, "cmd", 1.5], [32, "space", 6.5], [93, "cmd", 1.5],
              [18, "alt", 1.25], [17, "ctrl", 1.75]]],
      [3, 16.5, [[38, "&uarr;"]]],
      [4, 15.5, [[37, "&larr;"], [40, "&darr;"], [39, "&rarr;"]]]];
    var WIDE = 18.5, TALL = 4.85;
    var CSS =
      "#kg{position:fixed;left:0;top:0;right:0;bottom:0;z-index:60;background:transparent;background:rgba(0,0,0,0.45)}" +
      "#kg-box{position:absolute;left:10px;right:10px;top:10px;max-width:1120px;margin:0 auto;overflow-y:auto;-webkit-overflow-scrolling:touch;" +
      "box-sizing:border-box;padding:10px 16px 16px 16px;background:#ffffff;color:#111111;border:2px solid #333333;border-radius:10px;" +
      "font-family:Arial,Helvetica,sans-serif;font-size:16px;line-height:1.4;text-align:left}" +
      "#kg-x{float:right;margin:0 0 6px 10px;padding:10px 14px;border:2px solid #888888;border-radius:8px;background:#e9e9e9;" +
      "color:#111111;font-size:18px;font-weight:bold;text-decoration:none}" +
      "#kg .kg-title{font-size:22px;font-weight:bold;padding-top:6px}" +
      "#kg .kg-sub{color:#555555;margin:2px 0 8px 0}" +
      "#kg-msg{clear:both;min-height:24px;margin:0 0 10px 0;padding:8px 10px;border-radius:6px;background:#f1f1f1;font-size:18px}" +
      "#kg-kbw{position:relative;margin:0 0 12px 0}#kg-kb{position:relative;margin:0 auto}" +
      ".kgk{position:absolute;box-sizing:border-box;overflow:hidden;text-align:center;border:1px solid #c4c4c4;border-radius:6px;" +
      "background:#f6f6f6;color:#a0a0a0;box-shadow:0 3px 0 #cfcfcf;line-height:1.1;" +
      "-webkit-transition:margin-top .06s,box-shadow .06s;transition:margin-top .06s,box-shadow .06s}" +
      ".kgk .kgl{display:block;font-weight:bold}.kgk .kgt{display:block;font-size:10px}" +
      ".kgk.dn{margin-top:3px;box-shadow:0 0 0 #cfcfcf}" +
      ".kgk.hit{outline:3px solid #f2a900;outline-offset:1px}" +
      ".kgc{display:inline-block;min-width:16px;padding:1px 6px;margin:1px 0;border:1px solid #c4c4c4;border-radius:4px;background:#f6f6f6;" +
      "color:#111111;font-weight:bold;font-size:14px;line-height:1.3;text-align:center;box-shadow:0 2px 0 #cfcfcf;white-space:nowrap}" +
      ".g-play{background:#1a7f37;border-color:#126128;color:#ffffff;box-shadow:0 3px 0 #0c4a1e}" +
      ".g-move{background:#0b57c2;border-color:#08439a;color:#ffffff;box-shadow:0 3px 0 #063479}" +
      ".g-speed{background:#c25e00;border-color:#9a4a00;color:#ffffff;box-shadow:0 3px 0 #763900}" +
      ".g-voice{background:#7a3fb5;border-color:#5f2f8f;color:#ffffff;box-shadow:0 3px 0 #48236d}" +
      ".g-page{background:#0b57c2;border-color:#08439a;color:#ffffff;box-shadow:0 3px 0 #063479}" +
      ".g-scroll{background:#5f6f80;border-color:#4b5866;color:#ffffff;box-shadow:0 3px 0 #39434e}" +
      ".g-help{background:#444444;border-color:#2e2e2e;color:#ffffff;box-shadow:0 3px 0 #1f1f1f}" +
      ".kgk.dn.g-play,.kgk.dn.g-move,.kgk.dn.g-speed,.kgk.dn.g-voice,.kgk.dn.g-page,.kgk.dn.g-scroll,.kgk.dn.g-help{box-shadow:0 0 0 #000000}" +
      "#kg .kg-h{font-weight:bold;margin:10px 0 3px 0}#kg table.kg-t td.kg-h{padding:8px 0 2px 0;font-size:16px}" +
      "#kg table.kg-t{border-collapse:collapse;width:100%}#kg table.kg-t td{padding:2px 0;vertical-align:top;font-size:15px;line-height:1.3}" +
      "#kg table.kg-t td.kg-ks{width:1px;white-space:nowrap;padding-right:10px}" +
      "#kg .kg-small{color:#555555;font-size:14px;margin:10px 0 0 0}" +
      "#kg-pop{display:block;margin:10px 0 0 0;padding:10px 12px;border:2px solid #888888;border-radius:8px;background:#e9e9e9;color:#111111;" +
      "font-size:17px;font-weight:bold;text-decoration:none}" +
      "#kg .kg-phone{margin:12px 0 0 0;padding:4px 12px 6px 12px;border-left:4px solid #bbbbbb;background:#f7f7f7}" +
      "#kg .kg-phone ul{margin:2px 0 0 0;padding-left:18px}#kg .kg-phone li{margin:3px 0}" +
      "#kg-box.kg-wide .kg-col{float:left;width:31%;margin-right:3%}#kg-box.kg-wide .kg-col.kg-c3{width:32%;margin-right:0}" +
      "#kg .kg-end{clear:both}" +
      "#kc{position:fixed;left:12px;top:12px;z-index:55;pointer-events:none;font-family:Arial,Helvetica,sans-serif;font-size:17px}" +
      "#kc .kce{margin:0 0 6px 0;padding:6px 14px 6px 7px;border-radius:12px;background:#222222;color:#ffffff;white-space:nowrap;" +
      "opacity:0.95;-webkit-transition:opacity .3s;transition:opacity .3s}" +
      "#kc .kce.out{opacity:0}#kc .kgc{font-size:17px;padding:2px 8px;margin-right:8px;box-shadow:none}#kc .kcn{color:#bbbbbb;margin-left:6px}" +
      "html.sepia #kg-box{background:#f6eeda;color:#3b2f1e;border-color:#7a4b12}html.sepia #kg-msg,html.sepia #kg .kg-phone{background:#efe4cc}" +
      "html.sepia .kgk,html.sepia .kgc{background:#efe6cf;border-color:#c9b88f;box-shadow:0 3px 0 #d3c6a6}html.sepia .kgk{color:#a8987a}" +
      "html.sepia #kg-x,html.sepia #kg-pop{background:#e6dbc0;color:#3b2f1e;border-color:#a08c66}" +
      "html.dark #kg-box{background:#151515;color:#eeeeee;border-color:#8a8a8a}html.dark #kg-msg,html.dark #kg .kg-phone{background:#242424}" +
      "html.dark #kg .kg-sub,html.dark #kg .kg-small{color:#aaaaaa}" +
      "html.dark .kgk,html.dark .kgc{background:#2a2a2a;border-color:#444444;box-shadow:0 3px 0 #0a0a0a;color:#eeeeee}html.dark .kgk{color:#777777}" +
      "html.dark #kg-x,html.dark #kg-pop{background:#222222;color:#ffffff;border-color:#777777}" +
      "html.dark .g-play{background:#238a42}html.dark .g-move,html.dark .g-page{background:#2f6fd0}html.dark .g-speed{background:#d06a10}" +
      "html.dark .g-voice{background:#8a52c4}html.dark .g-scroll{background:#6b7c8e}html.dark .g-help{background:#5a5a5a}" +
      "html.dark .kgk.g-play,html.dark .kgk.g-move,html.dark .kgk.g-page,html.dark .kgk.g-speed,html.dark .kgk.g-voice,html.dark .kgk.g-scroll," +
      "html.dark .kgk.g-help,html.dark .kgc.g-play,html.dark .kgc.g-move,html.dark .kgc.g-page,html.dark .kgc.g-speed,html.dark .kgc.g-voice," +
      "html.dark .kgc.g-scroll,html.dark .kgc.g-help{color:#ffffff}" +
      "html.dark #kc .kce{background:#eeeeee;color:#111111}html.dark #kc .kcn{color:#555555}";

    me.ok = !!(d.addEventListener && d.getElementById && d.createElement && d.getElementsByTagName);
    function style() {
      var st, head = d.getElementsByTagName("head")[0];
      if (styled || !head) { return; }
      styled = true;
      st = d.createElement("style");
      st.type = "text/css";
      try { st.appendChild(d.createTextNode(CSS)); } catch (e) { try { st.styleSheet.cssText = CSS; } catch (e2) {} }
      head.appendChild(st);
    }
    function holder() { return d.getElementById("rot") || d.body; }      /* turned: in #rot, like the player bar */
    function stop(e) { if (e.preventDefault) { e.preventDefault(); } if (e.stopPropagation) { e.stopPropagation(); } }
    function entry(k) {
      var i;
      for (i = 0; def && i < def.keys.length; i++) { if (def.keys[i].c === k) { return def.keys[i]; } }
      return null;
    }
    function capOf(k) {
      var i, j, e = entry(k);
      if (e) { return e.k; }
      for (i = 0; i < ROWS.length; i++) {
        for (j = 0; j < ROWS[i][2].length; j++) { if (ROWS[i][2][j][0] === k) { return ROWS[i][2][j][1]; } }
      }
      return (k >= 48 && k <= 90) ? String.fromCharCode(k) : "";
    }
    function chip(k) { var e = entry(k); return '<span class="kgc' + (e ? " g-" + e.g : "") + '">' + capOf(k) + "</span>"; }
    function popOn() { return cookie("keypop") !== "0"; }
    function paintPop() { if (popA) { popA.innerHTML = (popOn() ? "&#9745;" : "&#9744;") + " Show keys as I press them"; } }

    /* the legend: one line per thing keys do (keys with the same d share it: "J / L back / forward 15
       seconds", or "Space or K"), under its group; in two columns when wide, as [html, html] */
    function legend() {
      var blocks = [], total = 0, g, i, j, e, lines, line, html, out = ["", ""], half = 0, col = 0;
      for (g = 0; g < GROUPS.length; g++) {
        lines = [];
        for (i = 0; i < def.keys.length; i++) {
          e = def.keys[i];
          if (e.g !== GROUPS[g][0]) { continue; }
          line = null;
          for (j = 0; j < lines.length; j++) { if (lines[j].d === e.d) { line = lines[j]; } }
          if (line) { line.ks.push(e.c); } else { lines.push({ d: e.d, ks: [e.c], o: e.o || " or " }); }
        }
        if (!lines.length) { continue; }
        html = '<tr><td colspan="2" class="kg-h">' + GROUPS[g][1] + "</td></tr>";
        for (j = 0; j < lines.length; j++) {
          html += '<tr><td class="kg-ks">';
          for (i = 0; i < lines[j].ks.length; i++) { html += (i ? lines[j].o : "") + chip(lines[j].ks[i]); }
          html += "</td><td>" + lines[j].d + "</td></tr>";
        }
        blocks.push([html, lines.length + 1]);
        total += lines.length + 1;
      }
      for (i = 0; i < blocks.length; i++) {
        if (col === 0 && half > 0 && half + blocks[i][1] / 2 > total / 2) { col = 1; }
        out[col] += blocks[i][0];
        if (col === 0) { half += blocks[i][1]; }
      }
      for (i = 0; i < 2; i++) { out[i] = out[i] ? '<table class="kg-t" cellspacing="0" cellpadding="0">' + out[i] + "</table>" : ""; }
      return out;
    }
    function build() {
      var i, j, x, L, k, e, el, leg;
      if (made === def && wrapEl) { return; }
      if (wrapEl && wrapEl.parentNode) { wrapEl.parentNode.removeChild(wrapEl); }
      style();
      made = def;
      caps = {}; lit = [];
      wrapEl = d.createElement("div");
      wrapEl.id = "kg";
      wrapEl.className = "rot-fixed ycui";
      wrapEl.setAttribute("role", "dialog");
      wrapEl.setAttribute("aria-label", "Keyboard keys");
      leg = legend();
      wrapEl.innerHTML = '<div id="kg-box"><a href="#" id="kg-x" title="Close (Esc)">&times; Close</a>' +
        '<div class="kg-title">' + def.title + '</div>' +
        '<div class="kg-sub">Press any key to try it: it does its job, and goes down on the drawing too.</div>' +
        '<div id="kg-msg" aria-live="polite"></div><div id="kg-kbw"><div id="kg-kb"></div></div>' +
        '<div class="kg-col">' + leg[0] + "</div>" +
        '<div class="kg-col">' + leg[1] +
        '<div class="kg-small">Keys do nothing while you type in a box, or with Ctrl, Alt or Cmd held down.</div></div>' +
        '<div class="kg-col kg-c3">' + (def.pop ? '<a href="#" id="kg-pop"></a>' : "") +
        (def.phone ? '<div class="kg-phone"><div class="kg-h">On a phone</div><ul>' + def.phone + "</ul></div>" : "") +
        '</div><div class="kg-end"></div></div>';
      holder().appendChild(wrapEl);
      box = d.getElementById("kg-box"); kbw = d.getElementById("kg-kbw"); kb = d.getElementById("kg-kb");
      msg = d.getElementById("kg-msg"); popA = d.getElementById("kg-pop");
      d.getElementById("kg-x").onclick = function () { me.close(); return false; };
      if (popA) {
        popA.onclick = function () { put("keypop", popOn() ? "0" : "1"); paintPop(); return false; };
        paintPop();
      }
      wrapEl.onclick = function (ev) { ev = ev || window.event; if ((ev.target || ev.srcElement) === wrapEl) { me.close(); } };
      for (i = 0; i < ROWS.length; i++) {
        x = ROWS[i][1];
        for (j = 0; j < ROWS[i][2].length; j++) {
          L = ROWS[i][2][j];
          k = L[0];
          e = entry(k);
          el = d.createElement("div");
          el.className = "kgk" + (e ? " g-" + e.g : "");
          el.innerHTML = '<span class="kgl">' + L[1] + "</span>" + (e && e.t ? '<span class="kgt">' + e.t + "</span>" : "");
          el.ycAt = [x, ROWS[i][0], L.length > 2 ? L[2] : 1, L[1].length > 1 && L[1].charAt(0) !== "&"];   /* (a word: smaller) */
          x += el.ycAt[2];
          kb.appendChild(el);
          if (!caps[k]) { caps[k] = []; }
          caps[k].push(el);
        }
      }
    }
    /* sizes from the space there is: the window, or the turned page */
    function layout() {
      var h = d.getElementById("rot"), H, avail, u, g, i, k, j, el, a, fs, ts, show;
      if (!open || !box) { return; }
      h = (rot !== "0" && h) ? h : null;
      H = h ? h.clientHeight : (window.innerHeight || de.clientHeight);
      box.style.maxHeight = Math.max(120, H - 20) + "px";
      avail = kbw.clientWidth;
      box.className = avail >= 640 ? "kg-wide" : "";
      avail = kbw.clientWidth;
      u = Math.max(12, Math.min(50, Math.floor(avail / WIDE)));
      g = u >= 30 ? 4 : 2;
      show = u >= 34;
      fs = Math.max(9, Math.round(u * (show ? 0.3 : 0.45)));
      ts = Math.max(9, Math.round(u * 0.22));
      kb.style.width = Math.round(u * WIDE) + "px";
      kb.style.height = Math.round(u * TALL + 3) + "px";
      for (k in caps) {
        if (!caps.hasOwnProperty(k)) { continue; }
        for (j = 0; j < caps[k].length; j++) {
          el = caps[k][j]; a = el.ycAt;
          el.style.left = Math.round(a[0] * u + g / 2) + "px";
          el.style.top = Math.round((a[1] ? 0.85 + (a[1] - 1) : 0) * u + g / 2) + "px";
          el.style.width = Math.round(a[2] * u - g) + "px";
          el.style.height = Math.round((a[1] ? 1 : 0.75) * u - g) + "px";
          el.style.fontSize = (a[3] ? Math.max(8, Math.round(fs * 0.62)) : fs) + "px";
          el.style.paddingTop = (show ? Math.round(u * 0.08) : Math.max(0, Math.round((a[1] ? 1 : 0.75) * u - g - fs * 1.2) / 2)) + "px";
          if (el.childNodes.length > 1) { el.childNodes[1].style.display = show ? "block" : "none"; el.childNodes[1].style.fontSize = ts + "px"; }
        }
      }
    }
    function say(k, text) {
      var e;
      if (!msg) { return; }
      if (k === null) { msg.innerHTML = "Try a coloured key."; return; }
      e = entry(k);
      if (!text) { text = e ? e.t : (MODS[k] ? "" : "it does nothing here"); }
      if (!text) { return; }
      msg.innerHTML = "You pressed " + chip(k) + " &nbsp;" + text;
    }
    function press(k) {
      var list = caps[k], i;
      for (i = 0; i < lit.length; i++) { lit[i].className = lit[i].className.replace(/ hit/g, ""); }
      lit = [];
      if (!list) { return; }
      downAt[k] = new Date().getTime();
      for (i = 0; i < list.length; i++) {
        if (!/ dn/.test(list[i].className)) { list[i].className += " dn"; }
        list[i].className += " hit";
        lit.push(list[i]);
      }
      setTimeout(function () { release(k, true); }, 700);        /* a key let go of elsewhere */
    }
    function release(k, late) {
      var list = caps[k], wait, i;
      if (!list) { return; }
      wait = 140 - (new Date().getTime() - (downAt[k] || 0));       /* a quick tap still shows */
      if (wait > 0 && !late) { setTimeout(function () { release(k, true); }, wait); return; }
      for (i = 0; i < list.length; i++) { list[i].className = list[i].className.replace(/ dn/g, ""); }
    }
    /* the pop-up: a keycap and what it did, top left; the same key again updates it (x2, x3), another key
       stacks above it, three at most; each goes a second after its last press */
    function pop(k, text) {
      var top = pops[0], el, old;
      if (!popBox || !popBox.parentNode) {
        style();
        popBox = d.createElement("div");
        popBox.id = "kc";
        popBox.className = "rot-fixed ycui";
        popBox.setAttribute("aria-hidden", "true");
        holder().appendChild(popBox);
      }
      if (top && top.k === k && !top.gone) { top.n++; }
      else {
        el = d.createElement("div");
        el.className = "kce";
        popBox.insertBefore(el, popBox.firstChild);
        top = { k: k, n: 1, el: el, t: 0, gone: false };
        pops.unshift(top);
        while (pops.length > 3) { old = pops.pop(); clearTimeout(old.t); if (old.el.parentNode) { old.el.parentNode.removeChild(old.el); } }
      }
      top.el.className = "kce";
      top.el.innerHTML = chip(k) + text + (top.n > 1 ? '<span class="kcn">&times;' + top.n + "</span>" : "");
      clearTimeout(top.t);
      top.t = setTimeout(function () {
        var i;
        top.gone = true;
        top.el.className = "kce out";
        top.t = setTimeout(function () {
          if (top.el.parentNode) { top.el.parentNode.removeChild(top.el); }
          for (i = 0; i < pops.length; i++) { if (pops[i] === top) { pops.splice(i, 1); break; } }
        }, 320);
      }, 1100);
    }

    /* this page's keys: { title, keys: [{ c, k, t, d, g }], phone: "<li>...", pop: true for the pop-ups } */
    me.use = function (x) {
      var i, q = false;
      if (!me.ok || !x || !x.keys) { return; }
      for (i = 0; i < x.keys.length; i++) { if (x.keys[i].c === 191) { q = true; } }
      if (!q) { x.keys.push({ c: 191, k: "?", t: "this guide", d: "open or close this guide", g: "help" }); }
      def = x;
      if (open) { build(); me.open(); }
    };
    /* key k did something (text: what, in a few words): told in the guide when it is open, else popped up */
    me.did = function (k, text) {
      if (!me.ok || !def) { return; }
      lastDid = { k: k, text: text, at: new Date().getTime() };
      if (!open && def.pop && popOn() && d.body) {
        try { pop(k, text); } catch (e) {}
      }
    };
    me.shown = function () { return open; };
    me.open = function () {
      if (!me.ok || !def || !d.body) { return false; }
      try {
        build();
        /* a Keys link that was clicked lets go of the focus: Enter would open the guide again, not a key's job */
        if (d.activeElement && d.activeElement.tagName === "A" && d.activeElement.blur) { d.activeElement.blur(); }
        if (wrapEl.parentNode !== holder()) { holder().appendChild(wrapEl); }
        wrapEl.style.display = "block";
        open = true;
        press(-1);                          /* (no key lit from last time) */
        layout();
        say(null);
        if (popBox) { popBox.style.display = "none"; }
      } catch (e) { open = false; }
      return false;
    };
    me.close = function () {
      open = false;
      if (wrapEl) { wrapEl.style.display = "none"; }
      if (popBox) { popBox.innerHTML = ""; popBox.style.display = ""; pops = []; }
      return false;
    };
    me.toggle = function () { return open ? me.close() : me.open(); };
    /* where a keyboard is likely: a mouse or trackpad, or a wide screen */
    me.likely = function () {
      var w = window.innerWidth || de.clientWidth || 0;
      if (w >= 760) { return true; }
      try { return !!(window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches); } catch (e) { return false; }
    };
    function question(e) {
      var key = e.key;
      if (key === "?") { return true; }
      if (key && key !== "Unidentified" && key.length === 1) { return false; }
      return (e.keyCode || e.which) === 191 && e.shiftKey;
    }
    if (me.ok) {
      d.addEventListener("keydown", function (e) {
        var k = e.keyCode || e.which, t = e.target || e.srcElement;
        if (!def || e.ctrlKey || e.metaKey || e.altKey) { return; }
        if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) { return; }
        if (question(e)) {
          stop(e);
          me.toggle();
          if (open) { press(191); say(191, "opened this guide"); }
          return;
        }
        if (!open) { return; }
        if (k === 27) { me.close(); return; }
        press(k);
        /* what the key did is told (me.did) by the page's own handler, which may run after this one */
        setTimeout(function () {
          var r = lastDid;
          say(k, r && r.k === k && new Date().getTime() - r.at < 400 ? r.text : null);
        }, 0);
      }, false);
      d.addEventListener("keyup", function (e) { if (open) { release(e.keyCode || e.which, false); } }, false);
      window.addEventListener("resize", function () { if (open) { layout(); } }, false);
    }
    return me;
  }());

  warm(rel("next"));
  if (typeof YC_STATE === "undefined") { syncTheme(); }   /* else the laptop's answer is already here */

  return {
    size: function (delta) {
      z = Math.max(0, Math.min(MAXZ, z + delta));
      set("z", z); apply(); return false;
    },
    rotate: function () {
      var sc, y, ev;
      if (!canTurn) { return false; }
      sc = d.getElementById("rot-scroll");
      y = rot === "0" ? (window.pageYOffset || de.scrollTop || 0) : (sc ? sc.scrollTop : 0);
      rot = rot === "0" ? "90" : (rot === "90" ? "270" : "0");
      put("o", rot);
      if (rot !== "0") { rotWrap(); }
      apply();
      rotLabel();
      sc = d.getElementById("rot-scroll");
      if (rot !== "0" && sc) { sc.scrollTop = y; try { sc.focus(); } catch (e) {} }
      else { window.scrollTo(0, y); }
      /* the screen's width and height have swapped for the page: what is sized to the window (the
         artefact panel in scenes.js) measures itself again, as on a resize */
      try {
        if (typeof Event === "function") { ev = new Event("resize"); }
        else { ev = d.createEvent("HTMLEvents"); ev.initEvent("resize", false, false); }
        window.dispatchEvent(ev);
      } catch (e2) {}
      return false;
    },
    /* where the page scrolls (the turned box when rotated), for scripts that scroll it */
    scroller: function () { return rot !== "0" ? d.getElementById("rot-scroll") : null; },
    theme: function () {
      var i, n = 0;
      for (i = 0; i < THEMES.length; i++) { if (THEMES[i] === th) { n = i; } }
      th = THEMES[(n + 1) % THEMES.length];
      set("t", th); apply(); return false;
    },
    warm: warm,
    viewLabel: viewLabel,
    view: function () {
      var i, n = 0;
      for (i = 0; i < VIEWS.length; i++) { if (VIEWS[i] === view) { n = i; } }
      view = VIEWS[(n + 1) % VIEWS.length];
      put("v", view); apply(); return false;
    },
    rep: function () {
      rep = !rep;
      put("r", rep ? "1" : "0"); apply(); return false;
    },
    save: function (file, n) {
      var v = file + "|" + n;
      if (!BOOK) { return; }
      curPage = parseInt(n, 10);
      /* a page opened by a link (turning the page, Continue, Contents) is where you are. A page the browser
         reloads or brings back from its history (an old tab) may be behind you: it only becomes the
         bookmark if the laptop's bookmark is this page anyway; else it says where you are instead. */
      if (navType() === "navigate") {
        put("p_" + BOOK, v);
        beacon("b=" + encodeURIComponent(BOOK) + "&p=" + encodeURIComponent(v));
      } else {
        checkPlace(true);
      }
      watchPlace();
      try { tools(); } catch (e) {}
      try { track(curPage); } catch (e) {}
    },
    /* "Stay here" on the note: this page is the place after all */
    here: function () {
      var box = d.getElementById("yc-place"), v = String(window.location.pathname.split("/").pop()) + "|" + curPage;
      put("p_" + BOOK, v);
      beacon("b=" + encodeURIComponent(BOOK) + "&p=" + encodeURIComponent(v));
      if (box) { box.parentNode.removeChild(box); }
      return false;
    },
    /* bookmark this page / open the note form (with the text selected on the page, if any) */
    mark: function () {
      marked = !marked;
      paintMark();
      (new Image()).src = "/_mark?b=" + encodeURIComponent(BOOK) + "&n=" + curPage + "&on=" + (marked ? 1 : 0) +
                          "&_=" + new Date().getTime();
      return false;
    },
    note: function (a) {
      var t = lastSel || selectedText();
      if (t.length > 600) { t = t.substring(0, 600); }
      if (t) { a.href = "/notes/" + BOOK + "/" + curPage + "?q=" + encodeURIComponent(t); }
      return true;
    },
    /* laptop only: open Claude Code in this book's folder (the control panel's "Chat" button) */
    chat: function (book, cont) {
      var x;
      if (!LOCAL || !/^[a-z0-9-]+$/.test(book)) { return false; }
      try {
        x = new XMLHttpRequest();
        x.open("POST", "/admin/api/run", true);
        x.setRequestHeader("X-Treadmill-Admin", "1");
        x.setRequestHeader("Content-Type", "application/json");
        x.onreadystatechange = function () {
          var r, y;
          if (x.readyState !== 4) { return; }
          try { r = eval("(" + x.responseText + ")"); } catch (e) { r = {}; }
          if (!r.id) { chatMsg("Could not open Claude: " + (r.error || "no answer")); return; }
          chatMsg("Opening Terminal...");
          setTimeout(function () {
            y = new XMLHttpRequest();
            y.open("GET", "/admin/api/job?id=" + r.id, true);
            y.setRequestHeader("X-Treadmill-Admin", "1");
            y.onreadystatechange = function () {
              var j;
              if (y.readyState !== 4) { return; }
              try { j = eval("(" + y.responseText + ")"); } catch (e) { j = {}; }
              chatMsg(j.log ? String(j.log).replace(/&/g, "&amp;").replace(/</g, "&lt;").split("\n").slice(-3).join("<br>") : "");
            };
            y.send(null);
          }, 2500);
        };
        x.send('{"cmd":"chat","id":"' + book + '"' + (cont ? ',"continue":true' : "") + "}");
      } catch (e) {}
      return false;
    },
    person: person,          /* listen.js fetches the cards a page's names lead to ahead of time */
    keys: KG,                /* the keyboard guide and the key pop-ups (listen.js hands over its keys) */
    claudeBox: function (book) {
      var box = d.getElementById("claudebox");
      if (!box || !LOCAL || !/^[a-z0-9-]+$/.test(book)) { return; }
      box.innerHTML = '<table class="nav" width="100%" cellspacing="0" cellpadding="0"><tr><td width="50%">' +
        '<a class="btn" href="#" onclick="return YC.chat(\'' + book + '\', false)">Talk to Claude about this book</a></td>' +
        '<td width="50%"><a class="btn" href="#" onclick="return YC.chat(\'' + book + '\', true)">Resume the last chat</a></td></tr></table>' +
        '<div class="small" id="chatmsg"></div>';
    },
    resume: function () {
      /* the laptop's bookmark wins: it is updated from every device, a cookie only from this one */
      var v = stateMark() || cookie("p_" + BOOK), box = d.getElementById("resume"), bits, html = "", au = false;
      if (!box) { return; }
      try { au = typeof YC_STATE !== "undefined" && !!YC_STATE.au; } catch (e) {}   /* the server makes audiobooks */
      bits = v ? v.split("|") : [];
      if (bits.length === 2 && /^p\d+\.html$/.test(bits[0]) && /^\d+$/.test(bits[1])) {
        html = '<a class="btn big" href="' + bits[0] + '">Continue (page ' + bits[1] + ')</a>';
        if (au && listenFirst()) {
          html = '<a class="btn big main" href="/listen/' + BOOK + '">Listen from page ' + bits[1] + ' &raquo;</a>' +
                 '<a class="btn big" href="' + bits[0] + '">Read page ' + bits[1] + '</a>';
        } else if (au) {
          html += '<a class="btn big" href="/listen/' + BOOK + '">Listen from page ' + bits[1] + ' &raquo;</a>';
        }
        warm(bits[0]);
      } else if (au) {
        html = '<a class="btn big" href="/listen/' + BOOK + '?n=1">Listen from the start &raquo;</a>';
      }
      box.innerHTML = html;
    }
  };
}());
