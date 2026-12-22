/* Moving maps (a book's scenes: serve.py /_scenes, scenes.py; data in <state dir>/scenes/). ES3 syntax like
   reader.js and listen.js, but it only runs where SVG, JSON and requestAnimationFrame exist: elsewhere
   (the treadmill's own browser) nothing changes.

   serve.py writes  var YS_PAGE = { b: book id, n: page (0 on the Listen page) }  before loading this file.

   A scene is a map shown while a stretch of the text is read: a route draws itself, a marker travels
   along it, pictures (icons) pop up where things happen, with a caption. Each event is pinned to a word of
   the text (serve.py finds its phrase in the page as served, numbered like the voice highlight), so the
   map is a pure function of the place in the text: t = event k + fraction f of the words to event k+1.
   - Listen page: follows the word being said (YL.now(): the follow-along view's highlighted word, else
     guessed from the time); a panel at the bottom of the screen, above the player bar, while a scene is
     on. "x" hides maps (cookie "ys"); the "Map" button brings them back. Tap the map: bigger / smaller.
   - Reading pages (original text): the map sits at the top of the text and stays there (sticky) while
     you scroll; it follows the line a quarter of the way down the screen below it (serve.py put invisible
     marks <i class="ys-a"> where the events are). Tap it to play this page's part of the journey.
   Besides maps, a scene can be a board ("kind": "list", "table" or "timeline": items appear and are
   highlighted as they are read, the board scrolls to the one being read) or a picture ("kind": "picture",
   or an event's "pic" in a map scene): a small drawing from the book's scenes folder (pic-<id>.json, made
   by merge.py from pics/<id>.svg), shown in an iframe of its own so its styles and animations touch
   nothing else; its layers (data-layer) fade in and out as events "show" and "hide" them. Map scenes can
   draw "shapes" (areas, lines, circles) that events show and focus.
   Everything is wrapped in try/catch: a problem here must never stop the audio or the page. */
var YS = (function () {
  var d = document, W = window, NS = "http://www.w3.org/2000/svg";
  var me = { inset: function () { return 0; } };
  var PG = (typeof YS_PAGE !== "undefined") ? YS_PAGE : null;

  function diag(m) {
    try { (new Image()).src = "/_diag?k=ys&m=" + encodeURIComponent(String(m).substring(0, 150)) + "&_=" + new Date().getTime(); } catch (e) {}
  }
  try {
    if (!PG || !/^[a-z0-9-]+$/.test(String(PG.b)) || !W.JSON || !W.requestAnimationFrame || !d.querySelector ||
        !d.documentElement.classList || !d.createElementNS || !d.createElementNS(NS, "svg").createSVGRect) {
      return me;
    }
  } catch (e0) { return me; }

  var LISTEN = !!(W.YL && YL.now && !PG.n);
  var BOOK = String(PG.b);

  function cookie(name) {
    var parts = d.cookie.split(";"), i, kv, k = "ycjdt_" + name + "=";
    for (i = 0; i < parts.length; i++) {
      kv = parts[i].replace(/^\s+/, "");
      if (kv.indexOf(k) === 0) { return decodeURIComponent(kv.substring(k.length)); }
    }
    return null;
  }
  function put(name, value) {
    var exp = new Date();
    exp.setTime(exp.getTime() + 365 * 24 * 3600 * 1000);
    d.cookie = "ycjdt_" + name + "=" + encodeURIComponent(value) + "; expires=" + exp.toUTCString() + "; path=/";
  }
  function get(url, done) {
    var x = new XMLHttpRequest();
    x.onreadystatechange = function () {
      if (x.readyState !== 4) { return; }
      var r = null;
      if (x.status === 200) { try { r = JSON.parse(x.responseText); } catch (e) { r = null; } }
      done(r);
    };
    x.open("GET", url, true);
    x.send(null);
  }
  function S(tag, attrs, parent) {
    var e = d.createElementNS(NS, tag), k;
    for (k in attrs) { if (attrs.hasOwnProperty(k)) { e.setAttribute(k, attrs[k]); } }
    if (parent) { parent.appendChild(e); }
    return e;
  }
  function H(tag, cls, parent, html) {
    var e = d.createElement(tag);
    if (cls) { e.className = cls; }
    if (html) { e.innerHTML = html; }
    if (parent) { parent.appendChild(e); }
    return e;
  }
  function clamp(x, a, b) { return x < a ? a : (x > b ? b : x); }
  function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }

  var ICONS = { sloop: "⛵", ship: "⛵", boat: "⛵", row: "🚣", walk: "🚶", horse: "🐎",
    storm: "⛈️", wind: "💨", splash: "💦", book: "📖", surf: "🌊",
    shout: "🗣️", anchor: "⚓", moon: "🌙", sun: "🌅", fever: "🤒",
    rain: "🌧️", inn: "🍺", house: "🏠", talk: "💬", coin: "🪙",
    bread: "🥖", fire: "🔥", sleep: "💤", letter: "✉️", eye: "👀",
    laugh: "😂", press: "📰", meeting: "🏛️", gift: "🤲", question: "❓",
    chest: "🧳", fish: "🐟", swim: "🏊", drink: "🍺", fight: "👊",
    quill: "🪶", crown: "👑",
    person: "🧑", people: "👥", family: "👪", baby: "👶", grave: "🪦", school: "🏫", hospital: "🏥",
    lamp: "🏮", broom: "🧹", cannon: "💣", fort: "🏰", lightning: "⚡", scale: "⚖️", check: "✔️",
    cross: "✖️", calendar: "📅", clock: "🕰️", music: "🎵", flag: "🚩", sword: "⚔️", wagon: "🛞",
    vote: "🗳️", key: "🔑", money: "💰", idea: "💡", heart: "❤️", pray: "🙏", warning: "⚠️",
    tree: "🌳", candle: "🕯️", glass: "🍷", paper: "📜", mail: "📬", bell: "🔔", hammer: "🔨",
    shield: "🛡️", map: "🗺️" };
  var DASH = { sail: "7 5", ship: "7 5", boat: "4 4", row: "4 4", walk: "1.5 5", ride: "1.5 5", coach: "1.5 5", swim: "2 3" };

  /* ---------------------------------------------------------------- data */
  var data = null, dataVer = "", scenes = [], maps = {}, loading = false;

  function proj(p, ll) {        /* lon/lat -> km on a map (x right, y down; 0,0 = top left) */
    return [(ll[0] - p.lon0) * 111.32 * Math.cos(p.latc * Math.PI / 180), (p.lat0 - ll[1]) * 111.32];
  }
  var loadedAt = 0;
  var LINGER = 25;               /* words the map stays up after its scene ends (a short scene is not a blink) */
  var BRIDGE = 80;               /* a laptop: a gap to the next scene of at most this many words (half a minute) keeps
                                    the panel up, so the text does not go wide and narrow again in between */
  function load(ver) {
    if (loading) { return; }
    loading = true; loadedAt = new Date().getTime();
    get("/_scenes?b=" + BOOK + "&ver=" + ver, function (r) {
      loading = false;
      if (!r || !r.scenes) { return; }
      if (data && r.v === data.v && ver === dataVer) { return; }   /* nothing new */
      data = r; dataVer = ver; built = null; cur = null; pics = {}; picCur = "";
      try { prepare(); } catch (e) { diag("prep " + e); scenes = []; }
    });
  }
  /* each scene: its pages' word offsets, events with a place in the text and on the route */
  function prepare() {
    var i, j, a, sc, s, p, k, list = [];
    for (i = 0; i < data.scenes.length; i++) {
      sc = data.scenes[i];
      var kind = sc.kind || "map";
      p = (data.projs || {})[sc.map];
      if ((kind === "map" && !p) || !/^(map|list|table|timeline|picture)$/.test(kind)) { list.push(null); continue; }
      list.push({ sc: sc, kind: kind, proj: p || null, pmin: 1e9, pmax: -1, off: {}, ev: [], start: null, end: null, idx: i });
    }
    for (j = 0; j < data.at.length; j++) {
      a = data.at[j]; s = list[a[0]];
      if (!s) { continue; }
      s.pmin = Math.min(s.pmin, a[2]); s.pmax = Math.max(s.pmax, a[2]);
    }
    for (i = 0; i < list.length; i++) {
      s = list[i];
      if (!s || s.pmax < 0) { continue; }
      k = 0;
      for (p = s.pmin; p <= s.pmax; p++) { s.off[p] = k; k += (data.pages[String(p)] || 400); }
      s.words = k;
    }
    for (j = 0; j < data.at.length; j++) {
      a = data.at[j]; s = list[a[0]];
      if (!s || s.pmax < 0) { continue; }
      var G = s.off[a[2]] + a[3];
      if (a[1] === -1) { s.start = G; } else if (a[1] === -2) { s.end = G; } else { s.ev.push({ e: s.sc.events[a[1]], G: G, i: a[1], p: a[2] }); }
    }
    scenes = [];
    for (i = 0; i < list.length; i++) {
      s = list[i];
      if (!s || !s.ev.length) { continue; }
      s.ev.sort(function (x, y) { return x.G - y.G; });
      if (s.start === null) { s.start = s.ev[0].G; }
      if (s.end === null) { s.end = s.off[s.pmax] + (data.pages[String(s.pmax)] || 400); }
      if (s.kind === "map") { geometry(s); } else { s.legs = []; s.len = 0; s.places = []; }
      scenes.push(s);
    }
    /* the next scene, when it starts soon after this one (s.until: where, in this one's words; s.tail: where
       the page after this scene's last one begins): on a laptop the panel waits for it, see listenPos */
    for (i = 0; i < scenes.length; i++) {
      s = scenes[i];
      s.tail = data.pages[String(s.pmax)] ? s.off[s.pmax] + data.pages[String(s.pmax)] : null;
      s.until = null;
      for (j = 0; j < scenes.length; j++) {
        a = scenes[j];
        k = a === s ? null : (s.off[a.pmin] !== undefined ? s.off[a.pmin] : (a.pmin === s.pmax + 1 ? s.tail : null));
        if (k === null) { continue; }
        k += a.start;
        if (k >= s.end && k <= s.end + BRIDGE && (s.until === null || k < s.until)) { s.until = k; }
      }
    }
  }
  /* the route in km, its length along the way, and where on it each event happens */
  function geometry(s) {
    var sc = s.sc, legs = [], i, j, pt, last = null, cum = 0, P = s.proj, k, e, ll, best, bd, q, from;
    var route = sc.route || [];
    for (i = 0; i < route.length; i++) {
      var leg = { mode: route[i].mode, pts: [], at: [] };
      for (j = 0; j < (route[i].pts || []).length; j++) {
        pt = proj(P, route[i].pts[j]);
        if (last && j === 0) { leg.pts.push(last); leg.at.push(cum); continue; }
        if (last) { cum += Math.sqrt((pt[0] - last[0]) * (pt[0] - last[0]) + (pt[1] - last[1]) * (pt[1] - last[1])); }
        leg.pts.push(pt); leg.at.push(cum); last = pt;
      }
      if (leg.pts.length > 1) { legs.push(leg); }
    }
    s.legs = legs; s.len = cum;
    s.places = [];
    for (k in (sc.places || {})) {
      if (sc.places.hasOwnProperty(k) && sc.places[k].ll) {
        s.places.push({ id: k, name: sc.places[k].name || k, xy: proj(P, sc.places[k].ll), guess: !!sc.places[k].guess });
      }
    }
    from = 0;
    var prevXY = null, prevD = 0;
    for (i = 0; i < s.ev.length; i++) {
      e = s.ev[i].e;
      ll = typeof e.at === "string" ? (sc.places && sc.places[e.at] ? sc.places[e.at].ll : null) : e.at;
      if (ll && ll.length === 2) {
        q = proj(P, ll);
        if (legs.length) {
          best = -1; bd = 1e18;
          for (j = 0; j < legs.length; j++) {
            var L = legs[j];
            for (k = 1; k < L.pts.length; k++) {
              if (L.at[k] < from - 1e-6) { continue; }
              var a0 = L.pts[k - 1], a1 = L.pts[k], dx = a1[0] - a0[0], dy = a1[1] - a0[1], len2 = dx * dx + dy * dy;
              var u = len2 ? clamp(((q[0] - a0[0]) * dx + (q[1] - a0[1]) * dy) / len2, 0, 1) : 0;
              var at = L.at[k - 1] + u * (L.at[k] - L.at[k - 1]);
              if (at < from) { u = (L.at[k] - L.at[k - 1]) ? (from - L.at[k - 1]) / (L.at[k] - L.at[k - 1]) : 1; at = from; }
              var x = a0[0] + u * dx, y = a0[1] + u * dy, dd = (x - q[0]) * (x - q[0]) + (y - q[1]) * (y - q[1]);
              if (dd < bd - 1e-9) { bd = dd; best = at; }
            }
          }
          prevD = best >= 0 ? best : prevD;
          from = prevD;
          s.ev[i].d = prevD;
        }
        prevXY = q;
      }
      s.ev[i].d = legs.length ? prevD : 0;
      s.ev[i].xy = prevXY;                          /* (no route: the marker goes straight from place to place) */
      s.ev[i].ixy = e.icon_at ? proj(P, e.icon_at) : prevXY;
    }
    for (i = 0; i < s.ev.length && !s.ev[i].xy; i++) { /* events before the first place: where the first is */ }
    if (i < s.ev.length) { for (j = 0; j < i; j++) { s.ev[j].xy = s.ev[i].xy; s.ev[j].ixy = s.ev[j].ixy || s.ev[i].xy; } }
  }
  function pointAt(s, D) {
    var i, k, L;
    if (!s.legs.length) { return null; }
    for (i = 0; i < s.legs.length; i++) {
      L = s.legs[i];
      if (D <= L.at[L.at.length - 1] || i === s.legs.length - 1) {
        for (k = 1; k < L.pts.length; k++) {
          if (D <= L.at[k] || k === L.pts.length - 1) {
            var span = L.at[k] - L.at[k - 1], u = span ? clamp((D - L.at[k - 1]) / span, 0, 1) : 1;
            return [L.pts[k - 1][0] + u * (L.pts[k][0] - L.pts[k - 1][0]), L.pts[k - 1][1] + u * (L.pts[k][1] - L.pts[k - 1][1])];
          }
        }
      }
    }
    return null;
  }

  /* where we are in a scene, from a place in the text: {k, f} (k -1: before the first event) */
  function stateAt(s, G) {
    var k = -1, i, f = 0, nx, span;
    for (i = 0; i < s.ev.length; i++) { if (s.ev[i].G <= G) { k = i; } }
    nx = s.ev[k + 1];
    if (nx) {
      if (k < 0) { return { k: -1, f: 0 }; }
      span = nx.G - s.ev[k].G;
      f = span > 0 ? clamp((G - s.ev[k].G) / span, 0, 1) : 1;
      if (s.ev[k].e.hold && span > 12) { f = clamp((G - (nx.G - 12)) / 12, 0, 1); }
    }
    return { k: k, f: f };
  }

  /* ---------------------------------------------------------------- the picture */
  var box = null, svg, gBase, gShapes, gRoute, gPlaces, gStamps, gMe, cap, top, night, xBtn, pill, playBtn;
  var board, picBox, picFrame, pics = {}, picCur = "", picKey = "", picReady = false, modes = {};
  var cur = null, curMap = "", built = null, cam = null, camT = null, lastFrame = 0, shownD = null, scalers = [];
  var big = false, hidden = cookie("ys") === "0", visible = false, W0 = 0, H0 = 0;

  function css() {
    var st = d.createElement("style");
    st.type = "text/css";
    st.appendChild(d.createTextNode(
      "#ys{box-sizing:border-box;overflow:hidden;background:#cfdfe6;border:1px solid #9a8a66;font-family:Georgia,serif;color:#3b2f1e;" +
      "-webkit-user-select:none;user-select:none;transition:opacity .5s}" +
      "#ys.ys-off{opacity:0;pointer-events:none}" +
      "#ys svg{display:block;width:100%;height:100%;cursor:pointer}" +
      "#ys .land{fill:#f1e7cc;stroke:#8a7650;stroke-width:1}" +
      "#ys .water{fill:#cfdfe6;stroke:#8aa6b4;stroke-width:.6}" +
      "#ys .river{fill:none;stroke:#7fa4b8}" +
      "#ys .built{fill:#e3d3ad;stroke:none}" +
      "#ys .street{fill:none;stroke:#b49a6a}" +
      "#ys .road{fill:none;stroke:#b49a6a;stroke-dasharray:3 3}" +
      "#ys .seabg{fill:#cfdfe6}" +
      "#ys text{font-family:Georgia,'Times New Roman',serif;paint-order:stroke;stroke:#f6efdc;stroke-width:3px;stroke-linejoin:round;fill:#3b2f1e}" +
      "#ys text.l-sea,#ys text.l-water,#ys text.l-river{fill:#3f6a82;stroke:#d8e6ec;font-style:italic}" +
      "#ys text.l-region,#ys text.l-land{fill:#7a6a48;letter-spacing:1px}" +
      "#ys text.l-street{fill:#6f5a34}" +
      "#ys text.pl{font-weight:bold}#ys text.pl.g{font-style:italic;font-weight:normal}" +
      "#ys .dot{fill:#3b2f1e;stroke:#f6efdc;stroke-width:1.5}#ys .ring{fill:none;stroke:#3b2f1e;stroke-width:1.5;stroke-dasharray:3 3}" +
      "#ys .leg{fill:none;stroke:#a3261b;stroke-width:3;stroke-linecap:round;stroke-linejoin:round}" +
      "#ys .me{fill:#d2361f;stroke:#fff;stroke-width:2.5}#ys .me2{fill:none;stroke:#d2361f;stroke-width:2;opacity:.5}" +
      "#ys .stamp text{stroke:none;font-family:'Apple Color Emoji','Segoe UI Emoji','Noto Color Emoji',sans-serif}" +
      "#ys .stamp.old{opacity:.55}" +
      "#ys .stamp.now text{animation:yspop .5s ease-out}" +
      "@keyframes yspop{0%{opacity:0}60%{opacity:1}100%{opacity:1}}" +
      "#ys-cap{position:absolute;left:0;right:0;bottom:0;padding:6px 40px 7px 10px;background:rgba(246,239,220,.92);font-size:15px;line-height:1.3;border-top:1px solid #c9b88f;min-height:1.3em}" +
      "#ys-top{position:absolute;left:0;top:0;right:36px;padding:4px 8px;font:12px Arial,Helvetica,sans-serif;color:#5a4a2a;pointer-events:none;text-shadow:0 0 3px #f6efdc,0 0 3px #f6efdc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      "#ys-top b{font-weight:bold}" +
      "#ys-night{position:absolute;left:0;top:0;right:0;bottom:0;background:#0b1633;opacity:0;transition:opacity 1.2s;pointer-events:none}" +
      "#ys-x{position:absolute;right:0;top:0;width:34px;height:30px;line-height:28px;text-align:center;font:20px Arial,sans-serif;color:#5a4a2a;text-decoration:none;background:rgba(246,239,220,.8);border-bottom-left-radius:8px}" +
      "#ys-play{position:absolute;right:42px;top:4px;padding:3px 9px;border-radius:12px;background:#a3261b;color:#fff;font:13px Arial,sans-serif;text-decoration:none;z-index:2}" +
      "#ys-pill{position:fixed;left:10px;z-index:52;padding:9px 14px;border-radius:20px;background:#f1e7cc;border:1px solid #9a8a66;color:#3b2f1e;font:15px Arial,sans-serif;text-decoration:none;display:none}" +
      "#ys.ys-listen{position:fixed;left:0;right:0;z-index:49;border-width:1px 0 0 0}" +
      "#ys.ys-listen.ys-card{left:auto;right:12px;border-width:1px;border-radius:10px;box-shadow:0 2px 12px rgba(0,0,0,.25)}" +
      "#ys.ys-read{position:-webkit-sticky;position:sticky;top:0;z-index:5;margin:0 0 12px 0;border-radius:6px}" +
      /* a wide screen (a laptop): the text on the left half, the panel on the right half */
      "html.ys-split #wrap{max-width:none;margin:0 50vw 0 0;padding-left:3vw;padding-right:20px}" +
      "html.ys-split .hlbar .hlin{max-width:none;margin:0 50vw 0 0;padding-left:3vw}" +
      "html.ys-split #ys.ys-read{position:fixed;left:50vw;right:2vw;margin:0;border-radius:10px;box-shadow:0 2px 14px rgba(0,0,0,.25)}" +
      "html.ys-split #ys.ys-read.ys-off{display:none}" +
      "@keyframes ysturn{from{opacity:.15}to{opacity:1}}" +
      "#wrap.ys-turn #text,#wrap.ys-turn .fa-side{animation:ysturn .5s ease-out}" +
      "html.ys-split #ys-board{font-size:18px;padding:0 16px 10px 16px}html.ys-split #ys .ys-nt{font-size:15px}" +
      "html.ys-split #ys .ys-yr{font-size:16px}html.ys-split #ys table.ys-tb{font-size:16px}html.ys-split #ys-cap{font-size:17px}" +
      "#ys-open{display:none}#ys.ys-min{position:static;height:auto}#ys.ys-min svg,#ys.ys-min #ys-cap,#ys.ys-min #ys-top," +
      "#ys.ys-min #ys-x,#ys.ys-min #ys-play,#ys.ys-min #ys-night{display:none}" +
      "#ys.ys-min #ys-open{display:block;padding:8px 10px;font:15px Arial,sans-serif;color:inherit;text-decoration:none}" +
      "html.sepia #ys{border-color:#a08c66}" +
      "html.dark #ys{background:#0f1d27;border-color:#555;color:#e8dcc0}" +
      "html.dark #ys .seabg,html.dark #ys .water{fill:#0f1d27}html.dark #ys .water{stroke:#2c4656}" +
      "html.dark #ys .land{fill:#2a2822;stroke:#7d7258}html.dark #ys .river{stroke:#3e6a82}html.dark #ys .built{fill:#3a352a}" +
      "html.dark #ys .street,html.dark #ys .road{stroke:#6b5f45}" +
      "html.dark #ys text{fill:#e8dcc0;stroke:#15130f}html.dark #ys text.l-sea,html.dark #ys text.l-water,html.dark #ys text.l-river{fill:#7fb0cc;stroke:#0f1d27}" +
      "html.dark #ys text.l-region,html.dark #ys text.l-land{fill:#a89a78}html.dark #ys text.l-street{fill:#a8946a}" +
      "html.dark #ys .dot{fill:#e8dcc0;stroke:#15130f}html.dark #ys .ring{stroke:#e8dcc0}" +
      "html.dark #ys .leg{stroke:#ff7a5c}html.dark #ys .me{fill:#ff6a4a;stroke:#15130f}html.dark #ys .me2{stroke:#ff6a4a}" +
      "html.dark #ys-cap{background:rgba(21,19,15,.92);border-top-color:#444;color:#e8dcc0}" +
      "html.dark #ys-top{color:#c8bb98;text-shadow:0 0 3px #000,0 0 3px #000}" +
      "html.dark #ys-x{background:rgba(21,19,15,.8);color:#c8bb98}html.dark #ys-pill{background:#2a2822;color:#e8dcc0;border-color:#555}" +
      /* boards (list, table, timeline) and pictures */
      "#ys-board{position:absolute;left:0;right:0;top:30px;bottom:0;overflow-y:auto;-webkit-overflow-scrolling:touch;padding:0 10px 8px 10px;background:#f6efdc;display:none;font-size:15px;line-height:1.3}" +
      "#ys-pic{position:absolute;left:0;right:0;top:24px;bottom:0;display:none;background:#f6efdc}" +
      "#ys-pic iframe{display:block;width:100%;height:100%;border:0;pointer-events:none;background:transparent}" +
      "#ys.ys-bd svg,#ys.ys-pc svg{visibility:hidden}#ys.ys-bd #ys-board{display:block}#ys.ys-pc #ys-pic{display:block}#ys.ys-bd.ys-pc #ys-board{display:none}" +
      "#ys.ys-bd #ys-night,#ys.ys-pc #ys-night{display:none}" +
      "#ys .ys-it{position:relative;padding:5px 6px;margin:2px 0;border-left:3px solid transparent;border-radius:3px;transition:background-color .6s,opacity .6s}" +
      "#ys .ys-it.off{display:none}#ys .ys-it.pv{opacity:.3}#ys .ys-it.on,#ys .ys-it.f{animation:ysin .6s ease-out}" +
      "@keyframes ysin{0%{opacity:0;transform:translateY(6px)}100%{opacity:1;transform:none}}" +
      "#ys .ys-it.f{background:#f1dfa8;border-left-color:#a3261b}" +
      "#ys .ys-ic{font-family:'Apple Color Emoji','Segoe UI Emoji','Noto Color Emoji',sans-serif;margin-right:6px}" +
      "#ys .ys-lb{font-weight:bold}#ys .ys-v{float:right;margin-left:8px;font-weight:bold;color:#a3261b}" +
      "#ys .ys-nt{font-size:13px;color:#5a4a2a;margin-top:1px}" +
      "#ys .ys-timeline{padding-left:66px;min-height:20px}" +
      "#ys .ys-yr{position:absolute;left:0;top:5px;width:44px;text-align:right;font-weight:bold;color:#a3261b;font-size:14px}" +
      "#ys .ys-rail{position:absolute;left:55px;top:-4px;bottom:-4px;border-left:2px solid #c9b88f}" +
      "#ys .ys-dot{position:absolute;left:51px;top:9px;width:10px;height:10px;border-radius:5px;background:#a3261b}" +
      "#ys table.ys-tb{width:100%;border-collapse:collapse;font-size:14px}" +
      "#ys .ys-tb th{text-align:left;font:bold 12px Arial,sans-serif;color:#7a6a48;padding:3px 4px;border-bottom:1px solid #c9b88f;position:-webkit-sticky;position:sticky;top:0;background:#f6efdc}" +
      "#ys .ys-tb td{padding:4px 4px;vertical-align:top}#ys .ys-tb tr.ys-it.off{display:none}" +
      "#ys .ys-tb tr.ys-tot td{border-top:2px solid #3b2f1e;font-weight:bold}" +
      "#ys .shape{fill:#a3261b;fill-opacity:.14;stroke:#a3261b;stroke-width:1.6}#ys .shape.line{fill:none;stroke-width:2.6}" +
      "#ys .shape.f{fill-opacity:.3;stroke-width:2.6}#ys .shl{font-style:italic;fill:#7a1c12}" +
      "html.dark #ys-board,html.dark #ys-pic,html.dark #ys .ys-tb th{background:#15130f}" +
      "html.dark #ys .ys-it.f{background:#3a2e1a;border-left-color:#ff7a5c}" +
      "html.dark #ys .ys-nt{color:#b5a684}html.dark #ys .ys-v,html.dark #ys .ys-yr{color:#ff9a7c}html.dark #ys .ys-dot{background:#ff7a5c}" +
      "html.dark #ys .ys-rail{border-color:#555}html.dark #ys .ys-tb th{color:#a89a78;border-color:#555}html.dark #ys .ys-tb tr.ys-tot td{border-color:#e8dcc0}" +
      "html.dark #ys .shape{fill:#ff7a5c;stroke:#ff7a5c}html.dark #ys .shape.line{fill:none}html.dark #ys .shl{fill:#ffb09a}html.dark #ys-pic iframe{filter:brightness(.88)}"));
    (d.head || d.documentElement).appendChild(st);
  }

  function build() {
    css();
    /* "ycui": reader.js's highlights and notes leave it out of the page's text */
    box = H("div", (LISTEN ? "ys-listen rot-fixed ys-off" : "ys-read" + (hidden ? " ys-min" : "")) + " ycui");
    box.id = "ys";
    svg = S("svg", { width: "100%", height: "100%", preserveAspectRatio: "xMidYMid slice" }, box);
    S("rect", { "class": "seabg", x: -1e5, y: -1e5, width: 2e5, height: 2e5 }, svg);
    gBase = S("g", {}, svg); gShapes = S("g", {}, svg); gRoute = S("g", {}, svg); gPlaces = S("g", {}, svg); gStamps = S("g", {}, svg); gMe = S("g", {}, svg);
    S("circle", { "class": "me2", r: 11 }, gMe); S("circle", { "class": "me", r: 6.5 }, gMe);
    board = H("div", "", box); board.id = "ys-board";
    picBox = H("div", "", box); picBox.id = "ys-pic";
    picFrame = H("iframe", "", picBox);
    picFrame.setAttribute("scrolling", "no"); picFrame.setAttribute("frameborder", "0");
    picFrame.setAttribute("tabindex", "-1"); picFrame.setAttribute("aria-hidden", "true");
    picFrame.setAttribute("sandbox", "allow-same-origin");          /* no scripts in a picture, ever */
    picFrame.onload = function () { picReady = true; picKey = ""; };
    night = H("div", "", box); night.id = "ys-night";
    top = H("div", "", box); top.id = "ys-top";
    cap = H("div", "", box); cap.id = "ys-cap";
    xBtn = H("a", "", box, "&times;"); xBtn.id = "ys-x"; xBtn.href = "#"; xBtn.title = "Hide maps";
    xBtn.onclick = function () { hidden = true; put("ys", "0"); show(false); return false; };
    if (LISTEN) {
      pill = H("a", "rot-fixed", null, "&#128506; Map"); pill.id = "ys-pill"; pill.href = "#";
      pill.onclick = function () { hidden = false; put("ys", "1"); return false; };
      (d.getElementById("rot") || d.body).appendChild(pill);
      (d.getElementById("rot") || d.body).appendChild(box);
      svg.onclick = board.onclick = picBox.onclick = function () { big = !big; place(); return false; };
      W.addEventListener("resize", place);
    } else {
      xBtn.onclick = function () { hidden = true; put("ys", "0"); minimise(true); return false; };
      var open = H("a", "", box, "&#128506; Show map"); open.id = "ys-open"; open.href = "#";
      open.onclick = function () { hidden = false; put("ys", "1"); minimise(false); return false; };
      playBtn = H("a", "", box, "&#9654; Play"); playBtn.id = "ys-play"; playBtn.href = "#";
      playBtn.onclick = function () { playPage(); return false; };
      svg.onclick = board.onclick = picBox.onclick = function () { playPage(); return false; };
    }
  }

  /* a wide screen (Ady, 11 Dec: "artefacts on the right and the text on the left half of the page while on
     laptop"): the text moves to the left half and the panel fills the right half. Not when turned, not on a
     narrow window, not once the panel is closed. On the Listen page only while an artefact is up (Ady, 13 Dec:
     "center text ... fatten it back full width when the artefact isn't displayed"); a reading page with a scene
     always shows one. */
  var splitOn = false;
  function pageHasScene(n) {
    for (var i = 0; i < scenes.length; i++) { if (scenes[i].pmin <= n && scenes[i].pmax >= n) { return true; } }
    return false;
  }
  /* the reader turned a quarter (reader.js Rotate): #rot stays in the page once made, so ask reader.js */
  function turned() { return !!(W.YC && YC.scroller && YC.scroller()); }
  function canSplit() {
    return !STILL && !hidden && !turned() && (W.innerWidth || d.documentElement.clientWidth) >= 960;
  }
  function setSplit(on) {
    var h = d.documentElement, at, y, wrap;
    on = on && canSplit();
    if (on === splitOn && / ?ys-split/.test(h.className) === on) { return false; }
    at = LISTEN && !turned() ? eyeWord() : null;
    y = at ? at.getBoundingClientRect().top : 0;
    splitOn = on;
    h.className = h.className.replace(/ ?ys-split/g, "") + (on ? " ys-split" : "");
    if (at) {                      /* the lines break anew: the word being read stays at its height on the screen */
      W.scrollBy(0, Math.round(at.getBoundingClientRect().top - y));
      wrap = d.getElementById("wrap");
      if (wrap) {
        wrap.className = wrap.className.replace(/ ?ys-turn/g, "");
        y = wrap.offsetWidth;                                         /* (starts the fade again) */
        wrap.className += " ys-turn";
        setTimeout(function () { wrap.className = wrap.className.replace(/ ?ys-turn/g, ""); }, 600);
      }
    }
    return true;
  }
  /* the word the eye is on: the one being said when it is in sight, else the first one a third of the way down */
  function eyeWord() {
    var vh = W.innerHeight || d.documentElement.clientHeight, list = d.querySelectorAll("#text span.fa-now"), i, r;
    if (list.length) {
      r = list[0].getBoundingClientRect();
      if (r.bottom > 0 && r.top < vh) { return list[0]; }
    }
    list = d.querySelectorAll("#fa-prev span.w, #text span.w, #fa-next span.w");
    for (i = 0; i < list.length; i++) {
      r = list[i].getBoundingClientRect();
      if (r.height && r.top >= vh * 0.3) { return r.top < vh ? list[i] : null; }
    }
    return null;
  }
  /* not now: a card is open, a note is being written, or text was selected a moment ago. New line breaks would
     pull it from under the hand, so what is up stays up (or away) until that is done */
  var selAt = 0, pressed = false;
  function held() {
    var a = d.activeElement, sel = W.getSelection ? W.getSelection() : null, t = d.getElementById("text");
    if (d.querySelector(".who.open, .who.peek")) { return true; }
    if (a && a.tagName === "TEXTAREA" && t && t.contains(a)) { return true; }
    return !!(sel && !sel.isCollapsed && (pressed || new Date().getTime() - selAt < 20000));
  }
  if (LISTEN) {
    d.addEventListener("selectionchange", function () { selAt = new Date().getTime(); });
    d.addEventListener("mousedown", function () { pressed = true; }, true);
    W.addEventListener("mouseup", function () { pressed = false; }, true);
  }
  /* the Listen panel: above the player bar, full width on a phone, a card at the right on a wide screen */
  function place() {
    if (!LISTEN || !box) { return; }
    var bar = d.getElementById("fa-bar"), bh = bar ? bar.offsetHeight : 0;
    var rot = turned() ? d.getElementById("rot") : null, vw = rot ? rot.clientWidth : (W.innerWidth || d.documentElement.clientWidth);
    var vh = rot ? rot.clientHeight : (W.innerHeight || d.documentElement.clientHeight);
    /* a card beside the text where there is room for one, else a band across the bottom */
    var wrap = d.getElementById("wrap"), room = wrap && !rot ? vw - wrap.getBoundingClientRect().right - 24 : 0;
    var wide = room >= 320, w = wide ? Math.min(splitOn ? 1100 : 600, Math.round(room)) : vw;
    box.className = box.className.replace(/ ?ys-card/g, "") + (wide ? " ys-card" : "");
    /* a picture or a board gets a little more height than a map (labels and rows must be readable) */
    var tall = !!(modes["ys-pc"] || modes["ys-bd"]);
    var h = Math.round(Math.min(vh * (big ? 0.62 : (tall ? 0.46 : 0.36)), w * (big ? 1.1 : (tall ? 0.78 : 0.62)), big ? 600 : (tall ? 420 : 340)));
    if (wide) { h = Math.round(Math.min(vh * (big ? 0.8 : 0.6), w * (big ? 1.2 : 0.8))); }
    if (wide && splitOn) { h = Math.round(Math.min(vh - bh - 24, modes["ys-pc"] ? w * 0.6 + 76 : (modes["ys-bd"] ? vh : w * (big ? 1.0 : 0.8)))); }
    box.style.width = w + "px"; box.style.height = h + "px";
    box.style.bottom = (bh + (wide ? (splitOn ? Math.max(12, Math.round((vh - bh - h) / 2)) : 12) : 0)) + "px";
    inCard = wide;
    if (pill) { pill.style.bottom = (bh + 10) + "px"; }
    W0 = w; H0 = h;
    pad();
  }
  function pad() {
    if (!LISTEN) { return; }
    var sc = (W.YC && YC.scroller) ? YC.scroller() : null, t = sc || d.body, bar = d.getElementById("fa-bar");
    var base = bar ? bar.offsetHeight + 20 : 0, other = sc ? d.body : d.getElementById("rot-scroll");
    /* turned, the scroller already stops above the player bar (style.css): count that only once */
    var under = sc && sc.parentNode ? Math.max(0, sc.parentNode.clientHeight - sc.offsetHeight) : 0;
    if (other) { other.style.paddingBottom = ""; }            /* left from before a turn */
    t.style.paddingBottom = Math.max(under ? 20 : 0, (visible && box && !inCard ? H0 + base + 10 : base) - under) + "px";
  }
  var inCard = false;            /* a card beside the text covers none of it */
  me.inset = function () { return (LISTEN && visible && box && !inCard) ? box.offsetHeight + 8 : 0; };
  function show(on) {
    on = on && !hidden;
    if (pill) {
      var want = (!on && hidden && cur) ? "block" : "none";
      if (want !== pill.style.display) { pill.style.display = want; if (want === "block") { place(); } }
    }
    if (on === visible) { return; }
    visible = on;
    if (on) { place(); }
    box.className = box.className.replace(/ ?ys-off/g, "") + (on ? "" : " ys-off");
    pad();
  }

  /* a map's land, water, rivers, streets and labels (fetched once; none yet = the scene on plain sea) */
  function baseMap(s) {
    var id = s.sc.map;
    if (curMap === id) { return; }
    curMap = id;
    while (gBase.firstChild) { gBase.removeChild(gBase.firstChild); }
    scalers = [];
    var m = maps[id];
    if (m === undefined) { fetchMap(id); }
    if (!m) { return; }
    var i, L, el, wv = { 1: 0.7, 2: 1.2, 3: 1.9 };
    for (i = 0; i < (m.layers || []).length; i++) {
      L = m.layers[i];
      if (!L || !L.d) { continue; }
      el = S("path", { d: L.d, "class": L.cls, "vector-effect": "non-scaling-stroke" }, gBase);
      if (L.cls === "river" || L.cls === "street" || L.cls === "road") { el.setAttribute("stroke-width", wv[L.w] || 1); }
      if (L.cls === "land" || L.cls === "water") { el.setAttribute("fill-rule", "evenodd"); }
    }
    for (i = 0; i < (m.labels || []).length; i++) {
      L = m.labels[i];
      var g = S("g", {}, gBase), t = S("text", { "class": "l-" + (L.cls || "land"), "text-anchor": "middle",
        "font-size": L.cls === "street" ? 10 : (L.cls === "town" ? 12 : 11) }, g);
      if (L.rot) { t.setAttribute("transform", "rotate(" + L.rot + ")"); }
      t.textContent = L.cls === "region" || L.cls === "sea" ? String(L.t).toUpperCase() : L.t;
      scalers.push({ g: g, x: L.x, y: L.y, show: L.show || [0, 1e9] });
    }
  }

  /* a map file, once (a scene coming up soon asks early, so it is there when the scene starts) */
  function fetchMap(id) {
    if (maps[id] !== undefined || !data || !(data.maps || {})[id]) { return; }
    maps[id] = null;
    get("/_scenemap?b=" + BOOK + "&m=" + id + "&v=" + data.maps[id], function (r) {
      maps[id] = r || false;
      if (r && curMap === id) { curMap = ""; built = null; }
    });
  }

  /* the scene's own things: places, the legs of the route, the icons */
  function setMode(cls, on) {
    if (!!modes[cls] === on) { return; }
    modes[cls] = on;
    box.className = box.className.replace(new RegExp(" ?" + cls, "g"), "") + (on ? " " + cls : "");
    if (LISTEN && visible) { place(); } else if (!LISTEN && (cls === "ys-pc" || cls === "ys-bd")) { sizeRead(); }
  }
  function buildScene(s) {
    var i, j, g, t, ev;
    built = s;
    s.shownK = -2; s.lastKey = "";
    setMode("ys-bd", s.kind === "list" || s.kind === "table" || s.kind === "timeline");
    if (s.kind !== "map") {
      if (modes["ys-bd"]) { buildBoard(s); }
      return;
    }
    baseMap(s);
    while (gShapes.firstChild) { gShapes.removeChild(gShapes.firstChild); }
    s.shapeEls = [];
    for (i = 0; i < (s.sc.shapes || []).length; i++) {
      var sh = s.sc.shapes[i], el = null, cx = 0, cy = 0, q, dd = [];
      if (sh.type === "circle" && sh.ll) {
        q = proj(s.proj, sh.ll); cx = q[0]; cy = q[1];
        el = S("circle", { cx: cx, cy: cy, r: sh.r_km || 1, "class": "shape", "vector-effect": "non-scaling-stroke", display: "none" }, gShapes);
      } else if ((sh.type === "poly" || sh.type === "line") && sh.pts && sh.pts.length > 1) {
        for (j = 0; j < sh.pts.length; j++) {
          q = proj(s.proj, sh.pts[j]); cx += q[0] / sh.pts.length; cy += q[1] / sh.pts.length;
          dd.push((j ? "L" : "M") + q[0].toFixed(3) + " " + q[1].toFixed(3));
        }
        el = S("path", { d: dd.join("") + (sh.type === "poly" ? "Z" : ""), "class": "shape" + (sh.type === "line" ? " line" : ""),
                         "vector-effect": "non-scaling-stroke", display: "none" }, gShapes);
      }
      if (!el) { continue; }
      g = null;
      if (sh.label) {
        g = S("g", { display: "none" }, gShapes);
        t = S("text", { "class": "shl", "text-anchor": "middle", y: 4, "font-size": 12 }, g);
        t.textContent = sh.label;
      }
      s.shapeEls.push({ id: sh.id, el: el, g: g, x: cx, y: cy, line: sh.type === "line", state: "" });
    }
    while (gRoute.firstChild) { gRoute.removeChild(gRoute.firstChild); }
    while (gPlaces.firstChild) { gPlaces.removeChild(gPlaces.firstChild); }
    while (gStamps.firstChild) { gStamps.removeChild(gStamps.firstChild); }
    s.legEls = [];
    for (i = 0; i < s.legs.length; i++) {
      s.legEls.push(S("path", { "class": "leg", d: "M0 0", "vector-effect": "non-scaling-stroke", "stroke-dasharray": DASH[s.legs[i].mode] || "" }, gRoute));
    }
    s.placeEls = [];
    for (i = 0; i < s.places.length; i++) {
      g = S("g", {}, gPlaces);
      if (s.places[i].guess) { S("circle", { "class": "ring", r: 13 }, g); } else { S("circle", { "class": "dot", r: 3.6 }, g); }
      t = S("text", { "class": "pl" + (s.places[i].guess ? " g" : ""), x: 7, y: -6, "font-size": 13 }, g);
      t.textContent = s.places[i].name + (s.places[i].guess ? " (roughly)" : "");
      s.placeEls.push({ g: g, t: t, x: s.places[i].xy[0], y: s.places[i].xy[1], w: 8 + 7.2 * t.textContent.length });
    }
    s.stampEls = [];
    for (i = 0; i < s.ev.length; i++) {
      ev = s.ev[i];
      if (!ev.e.icon || !ICONS[ev.e.icon] || !ev.ixy) { s.stampEls.push(null); continue; }
      g = S("g", { "class": "stamp", display: "none" }, gStamps);
      t = S("text", { "text-anchor": "middle", y: 7, "font-size": 20 }, g);
      t.textContent = ICONS[ev.e.icon];
      s.stampEls.push({ g: g, t: t, x: ev.ixy[0], y: ev.ixy[1], state: "" });
    }
    s.drawnD = -1; s.shownK = -2; s.lastKey = "";
    cam = null;
  }

  /* ---------------------------------------------------------------- boards: list, table, timeline */
  function buildBoard(s) {
    var sc = s.sc, i, j, it, el, h, rows;
    board.innerHTML = "";
    board.scrollTop = 0;
    s.itemEls = {}; s.target = null; s.scrolled = null;
    if (s.kind === "table") {
      var tb = H("table", "ys-tb", board), tr = H("tr", "", tb);
      for (j = 0; j < (sc.columns || []).length; j++) { H("th", "", tr, esc(sc.columns[j])); }
      rows = sc.rows || [];
      for (i = 0; i < rows.length; i++) {
        tr = H("tr", "ys-it" + (rows[i].total ? " ys-tot" : ""), tb);
        for (j = 0; j < (sc.columns || []).length; j++) { H("td", "", tr, esc((rows[i].cells || [])[j] || "")); }
        s.itemEls[rows[i].id] = { el: tr, base: "ys-it" + (rows[i].total ? " ys-tot" : ""), state: "" };
      }
      return;
    }
    var items = (sc.items || []).slice(0);
    if (s.kind === "timeline") {
      for (i = 0; i < items.length; i++) { items[i] = { it: items[i], n: i }; }
      items.sort(function (a, b) { return (a.it.t - b.it.t) || (a.n - b.n); });
      for (i = 0; i < items.length; i++) { items[i] = items[i].it; }
    }
    for (i = 0; i < items.length; i++) {
      it = items[i];
      h = "";
      if (s.kind === "timeline") {
        h += '<span class="ys-yr">' + (typeof it.t === "number" ? Math.floor(it.t) : "") + '</span><span class="ys-rail"></span><span class="ys-dot"></span>';
      }
      if (it.value) { h += '<span class="ys-v">' + esc(it.value) + "</span>"; }
      if (it.icon && ICONS[it.icon]) { h += '<span class="ys-ic">' + ICONS[it.icon] + "</span>"; }
      h += '<span class="ys-lb">' + esc(it.label || "") + "</span>";
      if (it.note) { h += '<div class="ys-nt">' + esc(it.note) + "</div>"; }
      el = H("div", "ys-it" + (s.kind === "timeline" ? " ys-timeline" : ""), board, h);
      s.itemEls[it.id] = { el: el, base: "ys-it" + (s.kind === "timeline" ? " ys-timeline" : ""), state: "" };
    }
  }
  /* which items are out (and which is being read) at event k */
  function boardAt(s, k) {
    var on = {}, i, j, e, last = null, f = k >= 0 ? s.ev[k].e.focus || null : null, id, x, want;
    for (i = 0; i <= k; i++) {
      e = s.ev[i].e;
      for (j = 0; j < (e.show || []).length; j++) { on[e.show[j]] = 1; last = e.show[j]; }
      for (j = 0; j < (e.hide || []).length; j++) { delete on[e.hide[j]]; }
      if (e.focus) { on[e.focus] = 1; last = e.focus; }
    }
    for (id in s.itemEls) {
      if (!s.itemEls.hasOwnProperty(id)) { continue; }
      x = s.itemEls[id];
      want = on[id] ? (id === f ? "f" : "on") : (s.sc.preview ? "pv" : "off");
      if (want !== x.state) { x.state = want; x.el.className = x.base + " " + want; }
    }
    var tgt = f || last;
    if (tgt !== s.target) { s.target = tgt; s.scrolled = null; }
  }
  /* ease the board's scroll to the item being read (then leave it alone: a finger may scroll it) */
  function boardScroll(s, now) {
    var x = s.target ? s.itemEls[s.target] : null;
    if (!x || s.scrolled === s.target) { return; }
    var want = clamp(down(x.el, board) - (board.clientHeight - x.el.offsetHeight) / 2, 0, Math.max(0, board.scrollHeight - board.clientHeight));
    var diff = want - board.scrollTop;
    if (Math.abs(diff) < 2) { board.scrollTop = want; s.scrolled = s.target; return; }
    board.scrollTop = board.scrollTop + diff * clamp((now - lastFrame) / 300, 0.08, 1);
    moved = now;
  }

  /* ---------------------------------------------------------------- pictures */
  /* the picture showing at event k and its layers switched on/off by the events so far */
  function picAt(s, k) {
    var cur = s.kind === "picture" ? (s.sc.pic || "") : "", ov = {}, i, j, e;
    for (i = 0; i <= k && i < s.ev.length; i++) {
      e = s.ev[i].e;
      if (s.kind !== "picture" && e.pic !== undefined) { cur = e.pic || ""; }
      if (!cur) { continue; }
      if (!ov[cur]) { ov[cur] = {}; }
      for (j = 0; j < (e.show || []).length; j++) { ov[cur][e.show[j]] = true; }
      for (j = 0; j < (e.hide || []).length; j++) { ov[cur][e.hide[j]] = false; }
    }
    return { id: cur, ov: cur ? (ov[cur] || {}) : {} };
  }
  function fetchPic(s, id) {
    if (!id || pics[id] !== undefined) { return; }
    var v = (s.sc.picv || {})[id];
    if (!v || !/^[a-z0-9-]{1,36}$/.test(id)) { pics[id] = false; return; }
    pics[id] = null;
    get("/_scenemap?b=" + BOOK + "&m=pic-" + id + "&v=" + v, function (r) {
      pics[id] = (r && typeof r.svg === "string") ? r : false;
    });
  }
  function fetchPics(s) {
    var k;
    for (k in (s.sc.picv || {})) { if (s.sc.picv.hasOwnProperty(k)) { fetchPic(s, k); } }
  }
  /* the CSS that hides the layers that are off */
  function layCss(P, ov) {
    var out = [], i, n, later = P.later || [];
    for (i = 0; i < (P.layers || []).length; i++) {
      n = P.layers[i];
      if (!/^[A-Za-z0-9_-]+$/.test(n)) { continue; }
      if (ov[n] === false || (ov[n] !== true && later.indexOf(n) >= 0)) { out.push('[data-layer="' + n + '"]'); }
    }
    return out.length ? out.join(",") + "{opacity:0 !important}" : "";
  }
  function showPic(s, st) {
    var id = st ? st.id : "", P = id ? pics[id] : null;
    if (id && P === undefined) { fetchPic(s, id); P = null; }
    setMode("ys-pc", s.kind === "picture" || !!P);
    if (!P) { return; }
    var css2 = layCss(P, st.ov);
    if (picCur !== id) {
      picCur = id; picReady = false; picKey = css2;
      var doc = '<!DOCTYPE html><html><head><meta charset="utf-8"><style>html,body{margin:0;padding:0;height:100%;overflow:hidden;' +
        'background:transparent}svg{display:block;width:100%;height:100%;overflow:hidden}[data-layer]{transition:opacity .9s ease}</style>' +
        '<style id="ys-lay">' + css2 + "</style></head><body>" + P.svg + "</body></html>";
      if ("srcdoc" in picFrame) { picFrame.srcdoc = doc; }
      return;
    }
    if (css2 !== picKey && picReady) {
      try {
        var el = picFrame.contentDocument && picFrame.contentDocument.getElementById("ys-lay");
        if (el) { el.textContent = css2; picKey = css2; }
      } catch (e) { picKey = css2; }
    }
  }
  function shapesAt(s, k) {
    var on = {}, i, j, e, f = k >= 0 ? s.ev[k].e.focus || null : null, se, want;
    for (i = 0; i <= k; i++) {
      e = s.ev[i].e;
      for (j = 0; j < (e.show || []).length; j++) { on[e.show[j]] = 1; }
      for (j = 0; j < (e.hide || []).length; j++) { delete on[e.hide[j]]; }
      if (e.focus) { on[e.focus] = 1; }
    }
    for (i = 0; i < (s.shapeEls || []).length; i++) {
      se = s.shapeEls[i];
      want = on[se.id] ? (se.id === f ? "f" : "on") : "";
      if (want === se.state) { continue; }
      se.state = want;
      se.el.setAttribute("display", want ? "" : "none");
      se.el.setAttribute("class", "shape" + (se.line ? " line" : "") + (want === "f" ? " f" : ""));
      if (se.g) { se.g.setAttribute("display", want ? "" : "none"); }
    }
  }
  /* the caption, the corner line (clock and title) and night, for event k */
  function captions(s, k) {
    var i, ev, c = k >= 0 ? s.ev[k].e.cap : "", clock = "", dark = false;
    for (i = 0; i <= k; i++) { ev = s.ev[i].e; if (ev.clock) { clock = ev.clock; } if (ev.night !== undefined) { dark = !!ev.night; } }
    cap.innerHTML = c ? esc(c) : "<i>" + esc(s.sc.title || "") + "</i>";
    top.innerHTML = (clock ? "<b>" + esc(clock) + "</b> &middot; " : "") + esc(s.sc.title || "");
    night.style.opacity = dark ? "0.42" : "0";
    var ch = cap.offsetHeight || 0;
    board.style.bottom = ch + "px"; picBox.style.bottom = ch + "px";
  }
  /* a board or a picture scene at event k */
  function renderOther(s, k, now) {
    if (built !== s) { buildScene(s); }
    if (s.shownK !== k) {
      captions(s, k);
      s.pic = picAt(s, k);                       /* a board's event may switch to a picture ("pic") and back */
      if (s.kind !== "picture") { boardAt(s, k); }
      s.shownK = k;
    }
    if (s.kind === "picture" || (s.pic && s.pic.id)) { showPic(s, s.pic); } else { setMode("ys-pc", false); boardScroll(s, now); }
    lastFrame = now;
  }

  function legPath(L, upto) {
    var out = [], k;
    if (upto <= L.at[0]) { return ""; }
    out.push("M" + L.pts[0][0].toFixed(3) + " " + L.pts[0][1].toFixed(3));
    for (k = 1; k < L.pts.length; k++) {
      if (upto >= L.at[k]) { out.push("L" + L.pts[k][0].toFixed(3) + " " + L.pts[k][1].toFixed(3)); continue; }
      var u = (upto - L.at[k - 1]) / ((L.at[k] - L.at[k - 1]) || 1);
      out.push("L" + (L.pts[k - 1][0] + u * (L.pts[k][0] - L.pts[k - 1][0])).toFixed(3) + " " +
               (L.pts[k - 1][1] + u * (L.pts[k][1] - L.pts[k - 1][1])).toFixed(3));
      break;
    }
    return out.join("");
  }

  /* what the camera should show for event k: its cam (or the last one set), kept round the marker */
  var stillCam = null;
  /* [top line, caption] heights in px: the map's clear part is between them */
  function band() { return [top ? Math.min(top.offsetHeight, 24) : 0, cap ? cap.offsetHeight : 0]; }
  function camFor(s, k, xy) {
    var i, c = null, P = s.proj;
    if (stillCam) { return stillCam; }
    for (i = Math.max(0, k); i >= 0; i--) { if (s.ev[i] && s.ev[i].e.cam) { c = s.ev[i].e.cam; break; } }
    if (!c) { for (i = 0; i < s.ev.length; i++) { if (s.ev[i].e.cam) { c = s.ev[i].e.cam; break; } } }
    var t;
    if (c) { var q = proj(P, c); t = { x: q[0], y: q[1], w: c[2] }; }
    else { t = { x: (P.size_km ? P.size_km[0] : 500) / 2, y: (P.size_km ? P.size_km[1] : 500) / 2, w: P.size_km ? P.size_km[0] : 500 }; }
    if (xy) {
      var ar = (H0 && W0) ? Math.max(0.2, H0 - band()[0] - band()[1]) / W0 : 0.5, hw = t.w / 2 * 0.66, hh = t.w * ar / 2 * 0.6;
      if (xy[0] < t.x - hw) { t.x = xy[0] + hw; } else if (xy[0] > t.x + hw) { t.x = xy[0] - hw; }
      if (xy[1] < t.y - hh) { t.y = xy[1] + hh; } else if (xy[1] > t.y + hh) { t.y = xy[1] - hh; }
    }
    return t;
  }

  /* draw scene s at event k + fraction f */
  function render(s, k, f, now) {
    var i, ev, D, xy, nx;
    if (s.kind !== "map") { renderOther(s, k, now); return; }
    if (built !== s) { buildScene(s); }
    if (!W0) { W0 = box.clientWidth || 360; H0 = box.clientHeight || 220; }
    else if (!LISTEN) { W0 = box.clientWidth || W0; H0 = box.clientHeight || H0; }
    nx = s.ev[k + 1];
    if (s.legs.length) {
      if (k < 0) { D = s.ev[0].d; }
      else { D = nx ? s.ev[k].d + (nx.d - s.ev[k].d) * f : s.ev[k].d; }
      if (shownD === null || Math.abs(D - shownD) > s.len * 0.15 || s.drawnD < 0) { shownD = D; }
      else { shownD += (D - shownD) * clamp((now - lastFrame) / 250, 0.05, 1); }
      xy = pointAt(s, shownD);
      if (Math.abs(shownD - s.drawnD) > 1e-4) {
        for (i = 0; i < s.legs.length; i++) { s.legEls[i].setAttribute("d", legPath(s.legs[i], k < 0 ? -1 : shownD)); }
        s.drawnD = shownD;
      }
    } else {
      var a = s.ev[Math.max(k, 0)].xy, b = nx && k >= 0 ? nx.xy : null;
      xy = a ? (b ? [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f] : a) : null;
    }
    gMe.style.display = xy && k >= 0 ? "" : "none";
    /* caption, corner label, night */
    if (s.shownK !== k) {
      captions(s, k);
      s.pic = picAt(s, k);
      shapesAt(s, k);
      for (i = 0; i < s.stampEls.length; i++) {
        var st = s.stampEls[i];
        if (!st) { continue; }
        var want = i > k ? "" : (i === k ? "now" : "old");
        if (want !== st.state) {
          st.state = want;
          st.g.setAttribute("display", want ? "" : "none");
          st.g.setAttribute("class", "stamp " + want);
          st.t.setAttribute("font-size", want === "now" ? 30 : 17);
        }
      }
      s.shownK = k;
    }
    showPic(s, s.pic);
    /* camera: eased towards where it should be; a jump (a new scene, a seek far away) is a cut */
    camT = camFor(s, k, xy);
    if (!cam || Math.abs(Math.log(cam.w / camT.w)) > 2.5 ||
        Math.abs(cam.x - camT.x) > cam.w * 3 || Math.abs(cam.y - camT.y) > cam.w * 3) {
      cam = { x: camT.x, y: camT.y, w: camT.w };
    } else {
      var al = clamp((now - lastFrame) / 700, 0.02, 1);
      cam.x += (camT.x - cam.x) * al; cam.y += (camT.y - cam.y) * al;
      cam.w = Math.exp(Math.log(cam.w) + (Math.log(camT.w) - Math.log(cam.w)) * al);
    }
    var key = cam.x.toFixed(3) + "," + cam.y.toFixed(3) + "," + cam.w.toFixed(3) + "," + W0 + "," + H0 + "," +
              (xy ? xy[0].toFixed(3) + "," + xy[1].toFixed(3) : "-") + "," + k;
    if (key === s.lastKey) { lastFrame = now; return; }        /* nothing moved: leave the picture alone */
    s.lastKey = key;
    moved = now;
    var ar2 = H0 / W0, hgt = cam.w * ar2, kpp = cam.w / W0;
    var bd = band(), yTop = cam.y - (bd[0] + (H0 - bd[0] - bd[1]) / 2) * kpp;    /* cam.y in the middle of the clear part */
    svg.setAttribute("viewBox", (cam.x - cam.w / 2).toFixed(4) + " " + yTop.toFixed(4) + " " + cam.w.toFixed(4) + " " + hgt.toFixed(4));
    var sc = " scale(" + kpp.toFixed(6) + ")";
    if (xy) { gMe.setAttribute("transform", "translate(" + xy[0].toFixed(4) + " " + xy[1].toFixed(4) + ")" + sc); }
    var taken = [], order = [], pe, bx, j, clash, cx0 = cam.x - cam.w / 2, cy0 = yTop, curAt = k >= 0 ? s.ev[k].e.at : null;
    for (i = 0; i < s.placeEls.length; i++) { if (s.places[i].id === curAt) { order.unshift(i); } else { order.push(i); } }
    for (j = 0; j < order.length; j++) {
      i = order[j]; pe = s.placeEls[i];
      pe.g.setAttribute("transform", "translate(" + pe.x + " " + pe.y + ")" + sc);
      bx = [(pe.x - cx0) / kpp + 5, (pe.y - cy0) / kpp - 20, pe.w, 17];       /* the label's box on screen */
      /* a label that would run off the right edge goes to the left of its dot, or under it, pulled in */
      var sx = bx[0] - 5, lx = 7, ly = -6;
      if (bx[0] + bx[2] > W0 - 4) {
        if (sx - bx[2] - 7 > 2) { lx = -7 - bx[2] + 8; bx[0] = sx - bx[2] - 2; }
        else { lx = Math.max(2 - sx, W0 - 4 - bx[2] - sx); ly = 22; bx[0] = sx + lx; bx[1] += 28; }
      }
      if (lx !== pe.lx || ly !== pe.ly) { pe.lx = lx; pe.ly = ly; pe.t.setAttribute("x", lx); pe.t.setAttribute("y", ly); }
      clash = false;
      for (var q = 0; q < taken.length && !clash; q++) {
        var o = taken[q];
        clash = bx[0] < o[0] + o[2] && o[0] < bx[0] + bx[2] && bx[1] < o[1] + o[3] && o[1] < bx[1] + bx[3];
      }
      pe.t.setAttribute("display", clash ? "none" : "");
      if (!clash) { taken.push(bx); }
    }
    for (i = 0; i < (s.shapeEls || []).length; i++) {
      var sh = s.shapeEls[i];
      if (sh.g && sh.state) { sh.g.setAttribute("transform", "translate(" + sh.x + " " + sh.y + ")" + sc); }
    }
    for (i = 0; i < s.stampEls.length; i++) {
      var se = s.stampEls[i];
      if (se && se.state) {
        var nth = 0, m2;                                    /* icons of one place sit side by side */
        for (m2 = 0; m2 < i; m2++) { if (s.stampEls[m2] && s.stampEls[m2].state && s.stampEls[m2].x === se.x && s.stampEls[m2].y === se.y) { nth++; } }
        se.g.setAttribute("transform", "translate(" + (se.x + (nth % 4) * (se.x > cam.x ? -19 : 19) * kpp) + " " + (se.y - (16 + Math.floor(nth / 4) * 20) * kpp) + ")" + sc);
      }
    }
    for (i = 0; i < scalers.length; i++) {
      var L = scalers[i], on = cam.w >= L.show[0] && cam.w <= L.show[1];
      L.g.setAttribute("display", on ? "" : "none");
      if (on) { L.g.setAttribute("transform", "translate(" + L.x + " " + L.y + ")" + sc); }
    }
    lastFrame = now;
  }

  /* ---------------------------------------------------------------- Listen page: follow the voice */
  var mode = { s: null, k: -1, f: 0 };
  var lastN = -1;
  function listenPos() {
    var p = YL.now(), s, i, G, w, cnt, best = null, after = null, wide = canSplit(), stay;
    if (!data || dataVer !== p.ver) { load(p.ver); if (!data) { return null; } }
    if (p.n !== lastN) {                     /* a new page: look for scenes added since (at most once a minute) */
      if (lastN >= 0 && new Date().getTime() - loadedAt > 60000) { load(p.ver); }
      lastN = p.n;
    }
    for (i = 0; i < scenes.length; i++) {
      s = scenes[i];
      if (p.n < s.pmin || p.n > s.pmax + 1) { continue; }
      cnt = data.pages[String(p.n)] || 0;
      w = p.w;
      if (w < 0) { w = (p.d && isFinite(p.d) && cnt) ? Math.floor(cnt * clamp(p.t / p.d, 0, 1)) : 0; }
      stay = wide && s.until !== null;                      /* the next one starts soon: up until then */
      if (s.off[p.n] === undefined) {                       /* the page after */
        if (!stay || s.tail === null) { continue; }
        G = s.tail + w;
      } else { G = s.off[p.n] + w; }
      if (G >= s.start && G <= s.end) { best = { s: s, G: G }; break; }
      if (G > s.end && G <= (stay ? Math.max(s.until, s.end + LINGER) : s.end + LINGER) && (!after || s.end - G > after.past)) {
        after = { s: s, G: s.end, past: s.end - G };        /* the one that ended last */
      }
    }
    return best || after;
  }
  var lastAt = null;
  function tickListen(now) {
    var at = listenPos(), re = false;
    if (data && canSplit() && !!at !== splitOn && held()) { at = splitOn ? lastAt : null; }
    lastAt = at;
    if (at && !box) { build(); }
    re = setSplit(!!at);
    if (at) {
      cur = at.s;
      var st = stateAt(at.s, at.G);
      show(true);
      if (visible) { render(at.s, st.k, st.f, now); }
    } else {
      cur = null;
      if (box) { show(false); }
    }
    var n = YL.now().n, i;
    if (re && box && visible) { place(); }
    for (i = 0; i < scenes.length; i++) {
      if (scenes[i].pmax >= n && scenes[i].pmin <= n + 2) { if (scenes[i].kind === "map") { fetchMap(scenes[i].sc.map); } fetchPics(scenes[i]); }
    }
  }

  /* ---------------------------------------------------------------- reading page: follow the scroll */
  var playing = null;
  /* how far down the page a node is, measured in the page itself (the same turned or not) */
  function down(node, sc) {
    var y = 0;
    while (node && node !== sc) { y += node.offsetTop || 0; node = node.offsetParent; }
    return y;
  }
  function readPos() {
    var marks = d.querySelectorAll("#text i.ys-a"), txt = d.getElementById("text"), i, s, list = {}, si, ei, n = PG.n;
    var sc = (W.YC && YC.scroller) ? YC.scroller() : null, top, vh, bh = splitOn ? 0 : box.offsetHeight;
    if (sc) { top = sc.scrollTop; vh = sc.clientHeight; }
    else { top = W.pageYOffset || d.documentElement.scrollTop; vh = W.innerHeight || d.documentElement.clientHeight; }
    var line = top + bh + (vh - bh) * 0.25;
    var tTop = down(txt, sc), y0 = tTop + bh, y1 = tTop + txt.offsetHeight;
    for (i = 0; i < marks.length; i++) {
      var a = String(marks[i].getAttribute("data-a")).split(".");
      si = parseInt(a[0], 10); ei = parseInt(a[1], 10);
      if (!list[si]) { list[si] = []; }
      list[si].push({ ei: ei, y: down(marks[i], sc) });
    }
    var best = null, bestS = null;
    for (i = 0; i < scenes.length; i++) {
      s = scenes[i];
      if (n < s.pmin || n > s.pmax) { continue; }
      var m = list[s.idx] || [], before = -1, startY = -1e9, endY = 1e9, pts = [], j, ev;
      for (j = 0; j < m.length; j++) {
        if (m[j].ei === -1) { startY = m[j].y; } else if (m[j].ei === -2) { endY = m[j].y; } else { pts.push(m[j]); }
      }
      if (s.ev[0].p > n) { startY = 1e9; }
      for (j = 0; j < s.ev.length; j++) { if (s.ev[j].p < n) { before = j; } }
      /* t along this page: k + f between the marks around the reading line */
      var ks = [], ys = [];
      ks.push(before); ys.push(y0);
      for (j = 0; j < pts.length; j++) {
        for (ev = 0; ev < s.ev.length; ev++) { if (s.ev[ev].i === pts[j].ei) { ks.push(ev); ys.push(pts[j].y); break; } }
      }
      ks.push(ks[ks.length - 1] + 1); ys.push(y1);
      var t = ks[0];
      for (j = 0; j < ks.length - 1; j++) {
        if (line >= ys[j]) { t = ks[j] + clamp((line - ys[j]) / Math.max(1, ys[j + 1] - ys[j]), 0, 1) * (ks[j + 1] - ks[j]); }
      }
      t = clamp(t, -1, s.ev.length - 1);
      var inside = line >= startY && line <= endY, dist = inside ? 0 : Math.min(Math.abs(line - startY), Math.abs(line - endY));
      if (!best || dist < best.dist) { best = { dist: dist, t: t }; bestS = s; }
    }
    return best ? { s: bestS, t: best.t } : null;
  }
  function holdF(s, k, f) { return (s.ev[k] && s.ev[k].e.hold) ? clamp((f - 0.82) / 0.18, 0, 1) : f; }
  function playPage() {
    var p = readPos(), s, j, a = -1, b = -1;
    if (!p) { return; }
    s = p.s;
    for (j = 0; j < s.ev.length; j++) { if (s.ev[j].p < PG.n) { a = j; } if (s.ev[j].p <= PG.n) { b = j; } }
    playing = { s: s, from: Math.max(-1, a), to: Math.min(s.ev.length - 1, b + (s.ev[b + 1] ? 1 : 0)), t0: new Date().getTime() };
    playBtn.style.display = "none";
  }
  /* ?ys_still=1 (the server's still pictures for old browsers): this page's part of the journey, all of it
     in view, drawn once; YS_STILL_DONE tells the camera it is ready */
  var STILL = /[?&]ys_still=1/.test(W.location.search), stillFrames = 0;
  function renderStill(now) {
    var i, s, best = null, cnt, a = -1, b = -1, pts = [], x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9, D, q;
    for (i = 0; i < scenes.length; i++) {
      cnt = 0;
      for (var j = 0; j < scenes[i].ev.length; j++) { if (scenes[i].ev[j].p === PG.n) { cnt++; } }
      if (cnt && (!best || cnt > best.c)) { best = { s: scenes[i], c: cnt }; }
    }
    if (!best) { W.YS_STILL_DONE = "none"; return; }
    s = best.s;
    for (i = 0; i < s.ev.length; i++) { if (s.ev[i].p < PG.n) { a = i; } if (s.ev[i].p === PG.n) { b = i; } }
    if (s.kind !== "map") {                        /* a board or a picture: as it stands at the page's last event */
      render(s, b, 0, now);
      cap.innerHTML = esc(s.sc.title || "") + " &middot; page " + PG.n;
      if (playBtn) { playBtn.style.display = "none"; }
      stillFrames++;
      var sp = s.kind === "picture" ? s.pic : null;
      if (stillFrames > 20 && (!sp || !sp.id || pics[sp.id] === false || (pics[sp.id] && picReady))) { W.YS_STILL_DONE = "ok"; }
      return;
    }
    for (i = Math.max(0, a); i <= b; i++) { if (s.ev[i].xy) { pts.push(s.ev[i].xy); } if (s.ev[i].ixy) { pts.push(s.ev[i].ixy); } }
    if (s.legs.length) {
      for (D = s.ev[Math.max(0, a)].d; D <= s.ev[b].d; D += Math.max(0.01, (s.ev[b].d - s.ev[Math.max(0, a)].d) / 40)) {
        q = pointAt(s, D); if (q) { pts.push(q); }
      }
    }
    for (i = 0; i < pts.length; i++) {
      x0 = Math.min(x0, pts[i][0]); y0 = Math.min(y0, pts[i][1]); x1 = Math.max(x1, pts[i][0]); y1 = Math.max(y1, pts[i][1]);
    }
    if (!W0) { W0 = box.clientWidth || 600; H0 = box.clientHeight || 330; }
    var ar = H0 / W0, w = Math.max((x1 - x0) * 1.35, (y1 - y0) * 1.5 / ar, 2);
    var c0 = camFor(s, b, null);
    if (pts.length < 2) { w = c0.w; }
    stillCam = pts.length ? { x: (x0 + x1) / 2, y: (y0 + y1) / 2 + w * ar * 0.06, w: w } : c0;
    render(s, b, 0, now);
    cap.innerHTML = esc(s.sc.title || "") + " &middot; page " + PG.n;
    for (i = 0; i < s.stampEls.length; i++) {
      if (s.stampEls[i] && s.stampEls[i].state) { s.stampEls[i].g.setAttribute("class", "stamp"); s.stampEls[i].t.setAttribute("font-size", 22); }
    }
    night.style.opacity = "0";
    if (playBtn) { playBtn.style.display = "none"; }
    stillFrames++;
    var pp = s.pic && s.pic.id ? pics[s.pic.id] : false;
    if (stillFrames > 20 && (maps[s.sc.map] || maps[s.sc.map] === false || !(data.maps || {})[s.sc.map]) &&
        (pp === false || (pp && picReady))) { W.YS_STILL_DONE = "ok"; }
  }
  function tickRead(now) {
    var p, k, f, t;
    if (!data) { return; }
    if (STILL && box) { renderStill(now); return; }
    if (!box) {
      if (!scenes.length) { return; }
      build();
      var txt = d.getElementById("text");
      if (!txt) { return; }
      var old = d.getElementById("ys-still");
      if (old && old.parentNode) { old.parentNode.removeChild(old); }
      txt.insertBefore(box, txt.firstChild);
      for (var i = 0; i < scenes.length; i++) { if (scenes[i].pmin <= PG.n && scenes[i].pmax >= PG.n) { fetchPics(scenes[i]); } }
      sizeRead();
      W.addEventListener("resize", sizeRead);
    }
    if (hidden) { return; }
    if (playing) {
      t = playing.from + (now - playing.t0) / 1800;
      if (t >= playing.to + 0.999) { t = playing.to; if (now - playing.t0 > (playing.to - playing.from + 1) * 1800 + 2500) { playing = null; playBtn.style.display = ""; } }
      k = Math.floor(t); f = t - k;
      render(playing.s, k, holdF(playing.s, k, f), now);
      return;
    }
    p = readPos();
    if (!p) { return; }
    k = Math.floor(p.t); f = p.t - k;
    if (k >= p.s.ev.length - 1) { k = p.s.ev.length - 1; f = 0; }
    render(p.s, k, holdF(p.s, k, f), now);
  }
  function minimise(on) {
    box.className = box.className.replace(/ ?ys-min/g, "") + (on ? " ys-min" : "");
    sizeRead();
  }
  function sizeRead() {
    setSplit(pageHasScene(PG.n));
    if (hidden) { box.style.height = ""; box.style.top = ""; return; }
    var sc = turned() ? YC.scroller() : null;
    var w = box.parentNode ? box.parentNode.clientWidth : 360, vh = (sc ? sc.clientHeight : W.innerHeight) || 600;
    var tall = !!(modes["ys-pc"] || modes["ys-bd"]);
    if (splitOn) {
      w = box.offsetWidth || Math.round((W.innerWidth || 1000) * 0.48);
      var hs = Math.round(Math.min(vh - 24, modes["ys-pc"] ? w * 0.6 + 76 : (modes["ys-bd"] ? vh - 24 : w * 0.8 + 70)));
      box.style.height = hs + "px"; box.style.top = Math.max(12, Math.round((vh - hs) / 2)) + "px";
      W0 = 0;
      return;
    }
    box.style.top = "";
    box.style.height = Math.round(Math.min(vh * (tall ? 0.44 : 0.36), w * (tall ? 0.74 : 0.62), tall ? 420 : 360)) + "px";
    W0 = 0;
  }

  /* ---------------------------------------------------------------- the loop */
  /* every frame while the picture moves (or the page is scrolled, or the voice plays with a map up), else
     4 times a second: an idle phone is not kept busy */
  var errors = 0, moved = 0, nudged = 0;
  function nudge() { nudged = new Date().getTime(); }
  W.addEventListener("scroll", nudge, true);
  W.addEventListener("resize", nudge);
  function frame(now) {
    var busy;
    try {
      if (!d.hidden) { if (LISTEN) { tickListen(now); } else { tickRead(now); } }
    } catch (e) {
      errors++;
      if (errors < 4) { diag("frame " + (e && e.message ? e.message : e)); }
      if (errors > 50) { return; }               /* something is wrong for good: stop, the page is unharmed */
    }
    busy = now - moved < 1500 || new Date().getTime() - nudged < 1500 || playing ||
           (LISTEN && visible && !YL.now().paused) || (STILL && !W.YS_STILL_DONE);
    if (busy) { W.requestAnimationFrame(frame); }
    else { setTimeout(function () { W.requestAnimationFrame(frame); }, 250); }
  }
  try {
    load(LISTEN ? YL.now().ver : "o");
    W.requestAnimationFrame(frame);
  } catch (e) { diag("start " + e); }
  return me;
}());
