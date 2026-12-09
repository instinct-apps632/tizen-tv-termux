/* מסך הבית שלי - מסך בית בסגנון Smart Hub של Tizen 9.
 * שורת אפליקציות, מסך כל האפליקציות, חיפוש, וסרגל עליון עם קיצורים.
 * מנגנון החזרה: שירות רקע (service/watch.js) + מעקב מקומי, בלי root,
 * בלי שינוי מערכת. הסרה של האפליקציה מחזירה את הטלוויזיה למצבה הקודם. */
(function () {
  "use strict";

  var CFG = window.HOME_CONFIG || { name: "", wallpaper: "wallpaper.jpg" };
  var HAS_TIZEN = typeof window.tizen !== "undefined" && !!window.tizen.application;
  var APP_ID = "InstHome01.Home";
  var HELPER_ID = "InstHome01.HomeWatch";
  var HELPER_URL = "http://127.0.0.1:8131/";

  var RECENCY_KEY = "home.recency";
  var ORDER_KEY = "home.order";
  var HIDDEN_KEY = "home.hidden";

  var ALL_TILE = "__all__";
  var HIDDEN_TILE = "__hidden__";
  var SERVICE_TILE = "__service__";
  var SERVICE_KEY = "home.serviceOff";

  var WEEKDAYS = ["ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת"];
  var MONTHS = ["בינואר", "בפברואר", "במרץ", "באפריל", "במאי", "ביוני",
                "ביולי", "באוגוסט", "בספטמבר", "באוקטובר", "בנובמבר", "בדצמבר"];

  /* מזהים של מסכי מערכת; נבדקים מול מה שבאמת מותקן בטלוויזיה. */
  var SETTINGS_IDS = ["org.tizen.menu", "com.samsung.tv.setting", "com.samsung.tv.settings",
                      "org.tizen.settings", "com.samsung.tv.quicksettings"];
  var SOURCE_IDS = ["org.tizen.tv-viewer", "com.samsung.tv.source", "com.samsung.tv.sources"];
  var SAMSUNG_HOME_IDS = ["com.samsung.tv.coba.newhome", "com.samsung.tv.home",
                          "com.samsung.tv.homescreen", "org.tizen.homescreen",
                          "com.samsung.tv.smarthub"];

  var BRAND_COLORS = {
    youtube: "#FF0033", netflix: "#B20710", "prime video": "#00A8E1",
    "apple tv": "#2b2b30", spotify: "#1DB954", xbox: "#107C10",
    disney: "#113CCF", "disney+": "#113CCF", smartthings: "#2E73E8"
  };

  var DEMO_APPS = [
    { id: "demo.youtube", name: "YouTube" },
    { id: "demo.xbox", name: "Xbox" },
    { id: "demo.netflix", name: "Netflix" },
    { id: "demo.smartthings", name: "SmartThings" },
    { id: "demo.prime", name: "prime video" },
    { id: "demo.appletv", name: "Apple TV" },
    { id: "demo.spotify", name: "Spotify" },
    { id: "demo.browser", name: "דפדפן" },
    { id: "demo.sting", name: "STING+" },
    { id: "demo.free", name: "FreeTV" }
  ];

  var BAR_ITEMS = [
    { key: "tab-home", label: "בית", tab: true },
    { key: "tab-apps", label: "אפליקציות", tab: true },
    { key: "search", label: "חיפוש" },
    { key: "settings", label: "הגדרות" },
    { key: "source", label: "מקורות" },
    { key: "samsung", label: "Smart Hub של סמסונג" }
  ];

  var KBD_ROWS = [
    "1234567890".split(""),
    "qwertyuiop".split(""),
    "asdfghjkl".split(""),
    "zxcvbnm".split(""),
    "אבגדהוזחטיכך".split(""),
    "למנסעפצקרשתףץ".split(""),
    [
      { label: "רווח", insert: " " },
      { label: "מחיקה", action: "backspace" },
      { label: "ניקוי", action: "clear" }
    ]
  ];

  /* ---------- state ---------- */
  var apps = [];            /* כל האפליקציות הגלויות (בלי מוסתרות) */
  var installedIds = {};    /* כל מה שמותקן, כולל מערכת */
  var view = "home";        /* home | apps | search */
  var zone = "main";        /* bar | main */
  var barIndex = 0;
  var dockIds = [];         /* סדר השורה הראשית */
  var dockIndex = 0;
  var gridIndex = 0;
  var kbdRow = 0, kbdCol = 0;
  var searchText = "";
  var searchZone = "kbd";   /* kbd | results */
  var resultIndex = 0;
  var moving = false;       /* מצב הזזה בשורה הראשית */
  var movingSnapshot = null;
  var launching = false;
  var pressTimer = null;
  var longFired = false;
  var prevView = "home";

  function $(id) { return document.getElementById(id); }
  function announce(text) {
    $("announcer").textContent = text;
    $("focus-name").textContent = text;
  }

  /* ---------- storage ---------- */
  function loadList(key) {
    try { return JSON.parse(localStorage.getItem(key) || "[]"); } catch (e) { return []; }
  }
  function saveList(key, list) {
    try { localStorage.setItem(key, JSON.stringify(list)); } catch (e) {}
  }
  function rememberLaunched(id) {
    var r = loadList(RECENCY_KEY).filter(function (x) { return x !== id; });
    r.unshift(id);
    saveList(RECENCY_KEY, r.slice(0, 50));
  }
  function hiddenIds() { return loadList(HIDDEN_KEY); }
  function serviceOff() {
    try { return localStorage.getItem(SERVICE_KEY) === "1"; } catch (e) { return false; }
  }

  /* ---------- clock, greeting ---------- */
  function pad(n) { return n < 10 ? "0" + n : "" + n; }
  function tickClock() {
    var d = new Date();
    $("clock").textContent = pad(d.getHours()) + ":" + pad(d.getMinutes());
    $("date").textContent =
      "יום " + WEEKDAYS[d.getDay()] + ", " + d.getDate() + " " + MONTHS[d.getMonth()];
    var h = d.getHours();
    var part = h < 5 ? "לילה טוב" : h < 12 ? "בוקר טוב" :
               h < 17 ? "צהריים טובים" : h < 22 ? "ערב טוב" : "לילה טוב";
    $("greeting").textContent = CFG.name ? part + ", " + CFG.name : part;
  }

  function loadWallpaper() {
    var img = new Image();
    img.onload = function () { $("wall").style.backgroundImage = "url('" + CFG.wallpaper + "')"; };
    img.onerror = function () {};
    img.src = CFG.wallpaper;
  }

  /* ---------- apps data ---------- */
  function appById(id) {
    for (var i = 0; i < apps.length; i++) if (apps[i].id === id) return apps[i];
    return null;
  }

  function computeDock() {
    var installed = {};
    apps.forEach(function (a) { installed[a.id] = true; });
    var order = loadList(ORDER_KEY).filter(function (id) { return installed[id]; });
    var recency = loadList(RECENCY_KEY).filter(function (id) {
      return installed[id] && order.indexOf(id) === -1;
    });
    dockIds = order.concat(recency).slice(0, 14);
    dockIds.push(ALL_TILE);
  }

  /* ---------- tiles ---------- */
  function brandColor(name) {
    var key = String(name || "").toLowerCase();
    for (var k in BRAND_COLORS) if (key.indexOf(k) !== -1) return BRAND_COLORS[k];
    return null;
  }
  function hueFor(name) {
    var h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % 360;
    return h;
  }
  function fileUrl(path) { return /^file:\/\//i.test(path) ? path : "file://" + path; }

  /* ---------- name & icon resolution ----------
     On Tizen 9 (DU7100) getAppsInfo returns name:"App" for most Samsung
     store/system apps, so the real name is resolved from the app id:
     an exact-match curated table first, then a cleaned id segment. */
  /* Closed allowlist - EXACT matches only, no patterns or substrings.
     An app may be OPENED only when its id exactly equals one of the reviewed
     ids here, or (when the TV reports a real name) its whole name exactly
     equals one of the reviewed names. A lookalike id or name never matches.
     Adding an app = adding one reviewed entry with its exact ids/names. */
  var KNOWN_APPS = [
    { ids: ["3201907018807", "org.tizen.netflix-app"], names: ["netflix"], label: "Netflix", icon: "3201907018807", color: "#E50914" },
    { ids: ["111299001912", "9ur5izdkqv.tizenyoutube"], names: ["youtube"], label: "YouTube", icon: "111299001912", color: "#FF0000" },
    { ids: ["3201910019365"], names: ["prime video", "amazon prime video"], label: "prime video", icon: "3201910019365", color: "#00A8E1" },
    { ids: [], names: ["disney+", "disney plus"], label: "Disney+", icon: null, color: "#113CCF" },
    { ids: ["3201807016590"], names: ["apple tv"], label: "Apple TV", icon: "3201807016590", color: "#000000" },
    { ids: [], names: ["smartthings"], label: "SmartThings", icon: null, color: "#0AAA8A" },
    { ids: [], names: ["spotify"], label: "Spotify", icon: null, color: "#1DB954" },
    { ids: [], names: ["tiktok"], label: "TikTok", icon: null, color: "#000000" },
    { ids: ["3202010022079", "org.tizen.browser"], names: ["internet", "browser", "web browser", "דפדפן"], label: "דפדפן", icon: "3202010022079", color: "#35A4EF" },
    { ids: [], names: ["sting+", "sting"], label: "STING+", icon: null, color: "#7B2FF7" },
    { ids: [], names: ["freetv", "free tv", "free.tv"], label: "FreeTV", icon: null, color: "#00B2A9" },
    { ids: [], names: ["hulu"], label: "Hulu", icon: null, color: "#1CE783" },
    { ids: [], names: ["max", "hbo max"], label: "Max", icon: null, color: "#5822B4" },
    { ids: [], names: ["paramount+", "paramount plus"], label: "Paramount+", icon: null, color: "#0064FF" },
    { ids: [], names: ["twitch"], label: "Twitch", icon: null, color: "#9146FF" },
    { ids: [], names: ["plex"], label: "Plex", icon: null, color: "#E5A00D" },
    { ids: [], names: ["kodi"], label: "Kodi", icon: null, color: "#2D7DB2" },
    { ids: [], names: ["vlc"], label: "VLC", icon: null, color: "#FF7F00" },
    { ids: [], names: ["deezer"], label: "Deezer", icon: null, color: "#A238FF" },
    { ids: [], names: ["tunein", "tunein radio"], label: "TuneIn", icon: null, color: "#1C203C" },
    { ids: [], names: ["i24news", "i24 news"], label: "i24NEWS", icon: null, color: "#B59A5B" },
    { ids: [], names: ["קשת 12", "keshet 12", "keshet12", "mako"], label: "קשת 12", icon: null, color: "#FF6A00" },
    { ids: [], names: ["רשת 13", "reshet 13", "reshet13"], label: "רשת 13", icon: null, color: "#00C8C8" },
    { ids: [], names: ["כאן 11", "kan 11", "kan11"], label: "כאן 11", icon: null, color: "#E53935" },
    { ids: [], names: ["cellcom tv", "cellcomtv"], label: "Cellcom tv", icon: null, color: "#008FD7" },
    { ids: [], names: ["partner tv"], label: "Partner TV", icon: null, color: "#FF5A00" },
    { ids: [], names: ["yes+", "yes plus", "yesstv"], label: "yes+", icon: null, color: "#FFDD00" },
    { ids: [], names: ["xbox", "xbox game pass"], label: "Xbox", icon: null, color: "#107C10" },
    { ids: [], names: ["steam link"], label: "Steam Link", icon: null, color: "#171A21" },
    { ids: [], names: ["גלריה", "gallery"], label: "גלריה", icon: null, color: "#8E8E93" },
    { ids: [], names: ["crunchyroll"], label: "Crunchyroll", icon: null, color: "#F47521" },
    { ids: [], names: ["dazn"], label: "DAZN", icon: null, color: "#0C161B" },
    { ids: [], names: ["espn"], label: "ESPN", icon: null, color: "#D00000" },
    { ids: [], names: ["peacock"], label: "Peacock", icon: null, color: "#000000" },
    { ids: [], names: ["tubi"], label: "Tubi", icon: null, color: "#7408E3" },
    { ids: [], names: ["pluto tv"], label: "Pluto TV", icon: null, color: "#FFE600" },
    { ids: [], names: ["discovery+", "discovery plus"], label: "discovery+", icon: null, color: "#232C8E" },
    { ids: [], names: ["bbc iplayer", "iplayer"], label: "BBC iPlayer", icon: null, color: "#FF4E98" },
    { ids: [], names: ["geforce now"], label: "GeForce NOW", icon: null, color: "#76B900" },
    { ids: [], names: ["luna", "amazon luna"], label: "Luna", icon: null, color: "#7C4DFF" },
    { ids: [], names: ["speedtest"], label: "Speedtest", icon: null, color: "#1B5BE0" },
    { ids: [], names: ["hot", "hot tv"], label: "HOT", icon: null, color: "#E20714" },
    { ids: [], names: ["נענע 10", "nana10", "nana 10"], label: "נענע 10", icon: null, color: "#00B4A0" },
    { ids: [], names: ["sport 5", "sport5"], label: "Sport 5", icon: null, color: "#0033A0" },
    { ids: [], names: ["מוסיקה", "music"], label: "מוסיקה", icon: null, color: "#FA2D48" }
  ];
  var ID_SKIP = { com: 1, org: 1, net: 1, tizen: 1, samsung: 1, samsungtv: 1, www: 1, app: 1, apps: 1, tv: 1, mobi: 1, il: 1, co: 1, io: 1 };

  function pkgOf(id) { return String(id).split(".")[0]; }

  function knownApp(app) {
    var id = String(app.id || "").toLowerCase();
    var name = String(app.name || "").trim().toLowerCase();
    if (name === "app") name = ""; /* Tizen 9 generic placeholder, not a name */
    for (var i = 0; i < KNOWN_APPS.length; i++) {
      var k = KNOWN_APPS[i];
      if (id && k.ids.indexOf(id) >= 0) return k;
      if (name && k.names.indexOf(name) >= 0) return k;
    }
    return null;
  }

  function nameFromId(id) {
    var parts = String(id).split(".");
    for (var i = parts.length - 1; i >= 0; i--) {
      var p = parts[i].replace(/[^A-Za-z0-9\-]/g, "");
      if (!p || /^[0-9]+$/.test(p)) continue;
      if (ID_SKIP[p.toLowerCase()]) continue;
      p = p.replace(/^tizen/i, "");
      if (p.length < 3) continue;
      p = p.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[\-_]+/g, " ");
      return p.charAt(0).toUpperCase() + p.slice(1);
    }
    return null;
  }

  /* Closed allowlist: an app may be OPENED only when it matches the curated
     map of verified ordinary apps (KNOWN_APPS). Everything else - hidden
     Samsung system entries, store apps the TV calls "App", and apps the TV
     names but nobody reviewed - stays visible but does not open. Adding an
     app = adding one reviewed line to KNOWN_APPS. */
  function resolveName(a) {
    var known = knownApp(a);
    if (known) return { name: known.label, generic: false, allowed: true };
    var n = String(a.name || "").trim();
    if (n && n.toLowerCase() !== "app") return { name: n, generic: false, allowed: false };
    var fromId = nameFromId(a.id);
    if (fromId) return { name: fromId, generic: false, allowed: false };
    var digits = String(a.id).replace(/[^0-9]/g, "");
    return { name: "אפליקציה " + (digits ? digits.slice(-4) : pkgOf(a.id)), generic: true, allowed: false };
  }

  /* Reviewed system shortcuts: the fixed id lists behind the three bar tiles
     he asked for (Settings, Sources, Samsung Home). Fixed constants, not user
     data - and even they launch only through the checkpoint below. */
  var SHORTCUT_IDS = {};
  SETTINGS_IDS.concat(SOURCE_IDS, SAMSUNG_HOME_IDS).forEach(function (id) {
    SHORTCUT_IDS[String(id).toLowerCase()] = true;
  });

  /* The single launch checkpoint. EVERY path that starts another app goes
     through here: grid/search tiles (openApp) and bar shortcuts
     (tryLaunchCandidates). A grid app launches only when the closed
     allowlist verified it; a shortcut launches only when its id is one of
     the reviewed constants. Anything else is blocked at code level. */
  function isLaunchAllowed(id) {
    if (!id) return false;
    var app = appById(id);
    if (app) return !!app.allowed;
    return !!SHORTCUT_IDS[String(id).toLowerCase()];
  }

  /* icon candidates, best first: the registry path, Samsung's Smart Hub
     icon store (store-id and package-id forms), then the monogram. */
  function iconCandidates(a) {
    var out = [];
    function add(p) { if (p && out.indexOf(p) === -1) out.push(p); }
    add(a.iconPath);
    var known = knownApp(a);
    if (known && known.icon) add("/opt/share/webappservice/apps_icon/all/" + known.icon + "/304x304.png");
    var pkg = pkgOf(a.id);
    if (pkg && !ID_SKIP[pkg.toLowerCase()]) add("/opt/share/webappservice/apps_icon/all/" + pkg + "/304x304.png");
    return out;
  }

  /* wrap Latin names so they stay ordered inside Hebrew announcements */
  function bidi(name) {
    return /[A-Za-z]/.test(String(name)) ? "\u202A" + name + "\u202C" : String(name);
  }

  function makeMonogram(name) {
    var wrap = document.createElement("div");
    wrap.className = "monogram";
    var brand = brandColor(name);
    if (brand) {
      wrap.style.background = brand;
    } else {
      var hue = hueFor(name);
      wrap.style.background =
        "linear-gradient(135deg, hsl(" + hue + ",62%,46%), hsl(" + ((hue + 40) % 360) + ",68%,32%))";
    }
    var letter = document.createElement("div");
    letter.className = "monogram-letter";
    letter.textContent = String(name || "?").trim().charAt(0).toUpperCase() || "?";
    wrap.appendChild(letter);
    var label = document.createElement("div");
    label.className = "monogram-name";
    label.textContent = name;
    wrap.appendChild(label);
    return wrap;
  }

  function buildTile(app, animate, index) {
    var tile = document.createElement("div");
    tile.className = "tile" + (animate ? " enter" : "");
    if (animate) tile.style.animationDelay = Math.min(index, 10) * 40 + "ms";
    tile.setAttribute("role", "button");
    tile.setAttribute("aria-label", app.name);
    tile.dataset.appId = app.id;
    var paths = iconCandidates(app);
    if (paths.length) {
      var img = document.createElement("img");
      img.alt = "";
      var step = 0;
      img.onerror = function () {
        step += 1;
        if (step < paths.length) { img.src = fileUrl(paths[step]); return; }
        if (img.parentNode) tile.removeChild(img);
        tile.appendChild(makeMonogram(app.name));
      };
      img.src = fileUrl(paths[0]);
      tile.appendChild(img);
    } else {
      tile.appendChild(makeMonogram(app.name));
    }
    return tile;
  }

  function specialTile(id, label) {
    return buildTile({ id: id, name: label, iconPath: "" }, false, 0);
  }

  /* ---------- render: bar ---------- */
  function renderBar() {
    var bar = $("bar");
    bar.innerHTML = "";
    BAR_ITEMS.forEach(function (item, i) {
      var el = document.createElement("div");
      el.className = "bar-item" + (item.tab ? " tab" : "");
      if (item.key === "tab-home" && view === "home") el.className += " active";
      if (item.key === "tab-apps" && view === "apps") el.className += " active";
      el.textContent = item.label;
      el.setAttribute("role", "button");
      el.dataset.index = i;
      bar.appendChild(el);
    });
    paintBarFocus();
  }

  function paintBarFocus() {
    var items = $("bar").children;
    for (var i = 0; i < items.length; i++) {
      items[i].classList.toggle("focused", zone === "bar" && i === barIndex);
    }
  }

  /* ---------- render: dock ---------- */
  function renderDock(animate) {
    var dock = $("dock");
    dock.innerHTML = "";
    dockIds.forEach(function (id, i) {
      var el;
      if (id === ALL_TILE) {
        el = specialTile(ALL_TILE, "כל האפליקציות");
      } else {
        var app = appById(id);
        if (!app) return;
        el = buildTile(app, animate, i);
      }
      if (moving && i === dockIndex) el.classList.add("moving");
      dock.appendChild(el);
    });
    paintDockFocus();
  }

  function paintDockFocus() {
    var tiles = $("dock").children;
    for (var i = 0; i < tiles.length; i++) {
      tiles[i].classList.toggle("focused", view === "home" && zone === "main" && i === dockIndex);
    }
    var t = tiles[dockIndex];
    if (t && t.scrollIntoView && zone === "main" && view === "home") {
      t.scrollIntoView({ inline: "center", block: "nearest" });
    }
  }

  /* ---------- render: grid ---------- */
  function renderGrid() {
    var grid = $("grid");
    grid.innerHTML = "";
    var hidden = hiddenIds();
    apps.forEach(function (app, i) {
      grid.appendChild(buildTile(app, i < 12, i));
    });
    gridExtras().forEach(function (id) { grid.appendChild(specialTile(id, specialLabel(id))); });
    paintGridFocus();
  }

  function paintGridFocus() {
    var tiles = $("grid").children;
    for (var i = 0; i < tiles.length; i++) {
      tiles[i].classList.toggle("focused", view === "apps" && zone === "main" && i === gridIndex);
    }
    var t = tiles[gridIndex];
    if (t && t.scrollIntoView && view === "apps" && zone === "main") {
      t.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  /* ---------- render: search ---------- */
  function renderKbd() {
    var kbd = $("kbd");
    kbd.innerHTML = "";
    KBD_ROWS.forEach(function (row) {
      row.forEach(function (k) {
        var el = document.createElement("div");
        el.className = "key";
        el.textContent = typeof k === "string" ? k : k.label;
        kbd.appendChild(el);
      });
    });
    paintKbdFocus();
  }

  function paintKbdFocus() {
    var keys = $("kbd").children;
    var flat = kbdFlatIndex();
    for (var i = 0; i < keys.length; i++) {
      keys[i].classList.toggle("focused", view === "search" && searchZone === "kbd" && i === flat);
    }
  }

  function kbdFlatIndex() {
    var n = 0;
    for (var r = 0; r < kbdRow; r++) n += KBD_ROWS[r].length;
    return n + kbdCol;
  }

  function searchMatches() {
    if (!searchText) return [];
    var q = searchText.toLowerCase();
    return apps.filter(function (a) {
      return String(a.name).toLowerCase().indexOf(q) !== -1;
    }).slice(0, 12);
  }

  function renderSearch() {
    $("search-text").textContent = searchText || "כתוב שם של אפליקציה";
    var results = searchMatches();
    var box = $("search-results");
    box.innerHTML = "";
    results.forEach(function (app, i) {
      box.appendChild(buildTile(app, false, i));
    });
    if (resultIndex >= results.length) resultIndex = Math.max(0, results.length - 1);
    var tiles = box.children;
    for (var i = 0; i < tiles.length; i++) {
      tiles[i].classList.toggle("focused", view === "search" && searchZone === "results" && i === resultIndex);
    }
    paintKbdFocus();
  }

  /* ---------- views ---------- */
  function showView(name) {
    view = name;
    $("view-home").hidden = name !== "home";
    $("view-apps").hidden = name !== "apps";
    $("view-search").hidden = name !== "search";
    renderBar();
    if (name === "home") { computeDock(); renderDock(false); }
    if (name === "apps") { renderGrid(); }
    if (name === "search") { renderSearch(); }
  }

  /* ---------- focus movement (RTL: שמאלה = קדימה ברשימה) ---------- */
  function moveInRow(count, index, deltaVisual) {
    /* deltaVisual: -1 שמאלה, +1 ימינה. ב-RTL שמאלה = אינדקס גדל. */
    var next = index + (deltaVisual < 0 ? 1 : -1);
    if (next < 0) next = count - 1;
    if (next >= count) next = 0;
    return next;
  }

  /* מעבר שורה אנכי לפי מיקום אמיתי על המסך (עובד לכל רוחב שורה) */
  function moveVertical(container, index, dir) {
    var tiles = container.children;
    if (!tiles.length || !tiles[index]) return index;
    var cur = tiles[index];
    var wantTop = cur.offsetTop + dir * (cur.offsetHeight * 1.4);
    var best = -1, bestDist = -1;
    for (var i = 0; i < tiles.length; i++) {
      var t = tiles[i];
      if (dir < 0 && t.offsetTop >= cur.offsetTop - 2) continue;
      if (dir > 0 && t.offsetTop <= cur.offsetTop + 2) continue;
      var d = Math.abs(t.offsetLeft - cur.offsetLeft) + Math.abs(t.offsetTop - wantTop) * 0.001;
      if (best === -1 || d < bestDist) { best = i; bestDist = d; }
    }
    return best === -1 ? index : best;
  }

  /* ---------- comeback machinery (Skylight-style, no root) ---------- */
  function helperGet(path, done) {
    if (!HAS_TIZEN) { done(null); return; }
    var finished = false;
    function finish(text) { if (!finished) { finished = true; done(text); } }
    try {
      var xhr = new XMLHttpRequest();
      xhr.open("GET", HELPER_URL + path, true);
      xhr.timeout = 1500;
      xhr.onload = function () { finish(xhr.status === 200 ? xhr.responseText : null); };
      xhr.onerror = xhr.ontimeout = xhr.onabort = function () { finish(null); };
      xhr.send();
    } catch (e) { finish(null); }
  }

  function tellHelper(data, onDone, onFailed) {
    if (!HAS_TIZEN) { if (onFailed) onFailed(); return; }
    var query = [];
    for (var key in data) query.push(key + "=" + encodeURIComponent(String(data[key])));
    helperGet(data.cmd + "?" + query.join("&"), function () {});
    try {
      var items = [];
      for (var k in data) items.push(new tizen.ApplicationControlData(k, [String(data[k])]));
      var control = new tizen.ApplicationControl(
        "http://tizen.org/appcontrol/operation/service", null, null, null, items);
      tizen.application.launchAppControl(control, HELPER_ID,
        onDone || function () {}, onFailed || function () {});
    } catch (e) { if (onFailed) onFailed(e); }
  }

  function shownIds() {
    return apps.map(function (a) { return a.id; });
  }

  function askHelper(appId) {
    tellHelper({ cmd: "watch", app: appId, shown: shownIds().join(",") });
  }

  /* מעקב מקומי: אם השירות לא זמין, העמוד עצמו בודק שהאפליקציה שנפתחה עדיין חיה */
  var pageWatch = null;
  function startPageWatch(appId) {
    stopPageWatch();
    if (!HAS_TIZEN) return;
    var stops = 0;
    pageWatch = setInterval(function () {
      helperGet("state?app=" + encodeURIComponent(appId), function () {});
      try {
        tizen.application.getAppsContext(function (contexts) {
          var alive = contexts.some(function (c) { return c.appId === appId; });
          if (alive) { stops = 0; return; }
          if (++stops >= 2) {
            stopPageWatch();
            bringSelfBack("האפליקציה נסגרה");
          }
        }, function () {});
      } catch (e) {}
    }, 1000);
  }
  function stopPageWatch() {
    if (pageWatch) { clearInterval(pageWatch); pageWatch = null; }
  }

  function bringSelfBack(reason) {
    if (!HAS_TIZEN) return;
    try {
      tizen.application.launch(APP_ID, function () {}, function () {});
    } catch (e) {}
  }

  /* פתיחת אפליקציה כחלק מהקבוצה שלנו, כדי שסגירה שלה תחזיר לכאן */
  function launchInGroup(id, onLaunched, onFailed) {
    function plain() {
      try { tizen.application.launch(id, onLaunched, onFailed); }
      catch (e) { onFailed(); }
    }
    try {
      var control = new tizen.ApplicationControl(
        "http://tizen.org/appcontrol/operation/default", null, null, null, [], "GROUP");
      tizen.application.launchAppControl(control, id, onLaunched, function () { plain(); });
    } catch (e) { plain(); }
  }

  /* חסימה ברמת הקוד: נפתחות רק אפליקציות מהרשימה הסגורה (KNOWN_APPS).
     אין דרך עקיפה - לא מהאריח, לא מהחיפוש, לא מכפתור אחר. */
  function openApp(id) {
    var app = appById(id);
    if (!HAS_TIZEN) {
      announce(bidi(app ? app.name : id) + " - תצוגה מקדימה בלבד");
      return;
    }
    if (!isLaunchAllowed(id)) {
      announce(bidi(app ? app.name : id) + " - אפליקציה לא מאומתת. היא מוצגת, אבל לא נפתחת מכאן.");
      return;
    }
    launching = true;
    rememberLaunched(id);
    launchInGroup(id, function () {
      askHelper(id);
      startPageWatch(id);
      setTimeout(function () {
        if (!document.hidden) { launching = false; }
      }, 6000);
    }, function () {
      launching = false;
      announce("לא הצלחתי לפתוח את " + bidi(app ? app.name : id));
    });
  }

  /* ניסיון פתיחה לפי רשימת מועמדים (הגדרות, מקורות) */
  function tryLaunchCandidates(ids, failMsg, done) {
    if (!HAS_TIZEN) { announce("תצוגה מקדימה בלבד"); return; }
    var i = 0;
    function attempt() {
      if (i >= ids.length) { announce(failMsg); if (done) done(false); return; }
      var id = ids[i++];
      if (!isLaunchAllowed(id)) { attempt(); return; } /* אותו סף בדיקה כמו האריחים */
      try {
        tizen.application.launch(id, function () { if (done) done(true); }, function () { attempt(); });
      } catch (e) { attempt(); }
    }
    /* מעדיפים מזהה שבאמת מותקן, אם יודעים */
    var known = ids.filter(function (id) { return installedIds[id]; });
    ids = known.length ? known : ids;
    attempt();
  }

  function openSamsungHome() {
    tellHelper({ cmd: "pause", seconds: 180 });
    announce("מעבר למסך של סמסונג ל-3 דקות. אם לא נפתח, לחץ על כפתור הבית בשלט.");
    tryLaunchCandidates(SAMSUNG_HOME_IDS, "לחץ על כפתור הבית בשלט כדי לפתוח את מסך סמסונג.");
  }

  /* ---------- actions on bar items ---------- */
  function activateBar(item) {
    if (item.key === "tab-home") { showView("home"); zone = "main"; announceDock(); }
    else if (item.key === "tab-apps") { showView("apps"); zone = "main"; announceGrid(); }
    else if (item.key === "search") { prevView = view; showView("search"); zone = "main"; searchZone = "kbd"; }
    else if (item.key === "settings") {
      tryLaunchCandidates(SETTINGS_IDS, "לא נמצאה אפליקציית הגדרות שאפשר לפתוח מכאן.");
    }
    else if (item.key === "source") {
      tryLaunchCandidates(SOURCE_IDS, "מעבר מקורות לא זמין מאפליקציה צדדית. השתמש בכפתור המקורות בשלט.");
    }
    else if (item.key === "samsung") { openSamsungHome(); }
  }

  /* ---------- announcements ---------- */
  function dockName(id) {
    if (id === ALL_TILE) return "כל האפליקציות";
    var app = appById(id);
    return app ? app.name : id;
  }
  function announceDock() {
    if (!dockIds.length) return;
    announce(bidi(dockName(dockIds[dockIndex])) + ", " + (dockIndex + 1) + " מתוך " + dockIds.length);
  }
  function announceGrid() {
    var total = apps.length + gridExtras().length;
    var name = gridIndex < apps.length ? apps[gridIndex].name : specialLabel(gridSpecialId());
    announce(bidi(name) + ", " + (gridIndex + 1) + " מתוך " + total);
  }

  /* ---------- service off switch (full off, not a pause) ---------- */
  function gridExtras() {
    var ex = [];
    if (hiddenIds().length) ex.push(HIDDEN_TILE);
    ex.push(SERVICE_TILE);
    return ex;
  }
  function specialLabel(id) {
    if (id === HIDDEN_TILE) return "אפליקציות מוסתרות";
    return serviceOff() ? "שירות חזרה הביתה: כבוי" : "שירות חזרה הביתה: פעיל";
  }
  function gridSpecialId() {
    if (gridIndex < apps.length) return null;
    return gridExtras()[gridIndex - apps.length] || null;
  }
  function toggleService() {
    var off = !serviceOff();
    try { localStorage.setItem(SERVICE_KEY, off ? "1" : "0"); } catch (e) {}
    if (off) {
      tellHelper({ cmd: "off" });
      announce("שירות חזרה הביתה כבוי לגמרי. כשאפליקציה נסגרת, מסך הבית לא יחזור לבד. הקשה נוספת על האריח מדליקה אותו מחדש.");
    } else {
      tellHelper({ cmd: "on" });
      tellHelper({ cmd: "guard", shown: shownIds().join(",") });
      announce("שירות חזרה הביתה פעיל. כשאפליקציה נסגרת, מסך הבית חוזר.");
    }
    renderGrid();
  }

  /* ---------- hide / move ---------- */
  function hideFocusedGridApp() {
    var sp = gridSpecialId();
    if (sp === SERVICE_TILE) {
      announce("זהו מתג שירות חזרה הביתה. הקשה קצרה מכבה או מדליקה אותו.");
      return;
    }
    if (sp === HIDDEN_TILE) {
      var hidden = hiddenIds();
      saveList(HIDDEN_KEY, []);
      loadAppsInto(apps, true);
      announce("שוחזרו " + hidden.length + " אפליקציות מוסתרות");
      renderGrid();
      return;
    }
    var app = apps[gridIndex];
    var hidden = hiddenIds();
    hidden.push(app.id);
    saveList(HIDDEN_KEY, hidden);
    announce(bidi(app.name) + " הוסתרה. לשחזור: האריח 'אפליקציות מוסתרות' בסוף הרשימה.");
    loadAppsInto(apps, true);
    if (gridIndex >= apps.length) gridIndex = Math.max(0, apps.length - 1);
    renderGrid();
  }

  function startMove() {
    if (dockIds[dockIndex] === ALL_TILE) return;
    moving = true;
    movingSnapshot = dockIds.slice();
    announce("מצב הזזה של " + bidi(dockName(dockIds[dockIndex])) +
      ". חצים להזזה, אנטר לאישור, חזרה לביטול.");
    renderDock(false);
  }
  function moveTile(deltaVisual) {
    var swapWith = dockIndex + (deltaVisual < 0 ? 1 : -1);
    if (swapWith < 0 || swapWith >= dockIds.length - 1) return; /* לא מזיזים מעבר ל'כל האפליקציות' */
    var tmp = dockIds[dockIndex];
    dockIds[dockIndex] = dockIds[swapWith];
    dockIds[swapWith] = tmp;
    dockIndex = swapWith;
    renderDock(false);
  }
  function finishMove(save) {
    if (!save) dockIds = movingSnapshot;
    else saveList(ORDER_KEY, dockIds.filter(function (id) { return id !== ALL_TILE; }));
    moving = false;
    movingSnapshot = null;
    renderDock(false);
    announceDock();
  }

  /* ---------- key handling ---------- */
  function onKeyDown(ev) {
    var k = ev.keyCode;
    if (k === 13 && ev.repeat) { ev.preventDefault(); return; }
    if (k === 13) {
      longFired = false;
      pressTimer = setTimeout(function () {
        longFired = true;
        pressTimer = null;
        onLongPress();
      }, 550);
      ev.preventDefault();
      return;
    }
    handleKey(k, ev);
  }

  function onKeyUp(ev) {
    if (ev.keyCode !== 13) return;
    if (pressTimer) {
      clearTimeout(pressTimer);
      pressTimer = null;
      onShortPress();
    }
    ev.preventDefault();
  }

  function onLongPress() {
    if (view === "home" && zone === "main") startMove();
    else if (view === "apps" && zone === "main") hideFocusedGridApp();
  }

  function onShortPress() {
    if (longFired) { longFired = false; return; }
    if (moving) { finishMove(true); return; }
    if (zone === "bar") { activateBar(BAR_ITEMS[barIndex]); return; }
    if (view === "home") {
      var id = dockIds[dockIndex];
      if (id === ALL_TILE) { showView("apps"); announceGrid(); }
      else openApp(id);
    } else if (view === "apps") {
      if (gridIndex < apps.length) openApp(apps[gridIndex].id);
      else if (gridSpecialId() === HIDDEN_TILE) hideFocusedGridApp();
      else toggleService();
    } else if (view === "search") {
      if (searchZone === "kbd") {
        var keyDef = KBD_ROWS[kbdRow][kbdCol];
        if (typeof keyDef === "string") searchText += keyDef;
        else if (keyDef.action === "backspace") searchText = searchText.slice(0, -1);
        else if (keyDef.action === "clear") searchText = "";
        else if (keyDef.insert) searchText += keyDef.insert;
        renderSearch();
      } else {
        var results = searchMatches();
        if (results[resultIndex]) openApp(results[resultIndex].id);
      }
    }
  }

  function handleKey(k, ev) {
    var LEFT = 37, RIGHT = 39, UP = 38, DOWN = 40, BACK1 = 10009, BACK2 = 27;

    if (moving) {
      if (k === LEFT) moveTile(-1);
      else if (k === RIGHT) moveTile(1);
      else if (k === BACK1 || k === BACK2) finishMove(false);
      ev.preventDefault();
      return;
    }

    if (k === UP) {
      if (zone === "main") {
        if (view === "search" && searchZone === "results") {
          searchZone = "kbd"; renderSearch();
        } else if (view === "search" && searchZone === "kbd" && kbdRow > 0) {
          kbdRow--; kbdCol = Math.min(kbdCol, KBD_ROWS[kbdRow].length - 1); paintKbdFocus();
        } else if (view === "apps" && gridIndex >= 0) {
          var up = moveVertical($("grid"), gridIndex, -1);
          if (up === gridIndex) { zone = "bar"; renderBar(); }
          else { gridIndex = up; paintGridFocus(); announceGrid(); }
        } else {
          zone = "bar"; renderBar();
        }
      }
      ev.preventDefault();
      return;
    }
    if (k === DOWN) {
      if (zone === "bar") {
        zone = "main";
        renderBar();
        if (view === "home") { paintDockFocus(); announceDock(); }
        else if (view === "apps") { paintGridFocus(); announceGrid(); }
        else renderSearch();
      } else if (view === "apps") {
        var down = moveVertical($("grid"), gridIndex, 1);
        if (down !== gridIndex) { gridIndex = down; paintGridFocus(); announceGrid(); }
      } else if (view === "search") {
        if (searchZone === "kbd" && kbdRow < KBD_ROWS.length - 1) {
          kbdRow++; kbdCol = Math.min(kbdCol, KBD_ROWS[kbdRow].length - 1); paintKbdFocus();
        } else if (searchZone === "kbd" && searchMatches().length) {
          searchZone = "results"; renderSearch();
          announce("תוצאות: " + searchMatches().length);
        }
      }
      ev.preventDefault();
      return;
    }
    if (k === LEFT || k === RIGHT) {
      var delta = k === LEFT ? -1 : 1;
      if (zone === "bar") {
        barIndex = moveInRow(BAR_ITEMS.length, barIndex, delta);
        paintBarFocus();
        announce(BAR_ITEMS[barIndex].label);
      } else if (view === "home") {
        dockIndex = moveInRow(dockIds.length, dockIndex, delta);
        paintDockFocus(); announceDock();
      } else if (view === "apps") {
        var total = apps.length + (hiddenIds().length ? 1 : 0);
        gridIndex = moveInRow(total, gridIndex, delta);
        paintGridFocus(); announceGrid();
      } else if (view === "search") {
        if (searchZone === "kbd") {
          var len = KBD_ROWS[kbdRow].length;
          var next = kbdCol + (delta < 0 ? 1 : -1);
          if (next < 0) next = len - 1;
          if (next >= len) next = 0;
          kbdCol = next; paintKbdFocus();
        } else {
          var results = searchMatches();
          if (results.length) {
            resultIndex = moveInRow(results.length, resultIndex, delta);
            renderSearch();
          }
        }
      }
      ev.preventDefault();
      return;
    }
    if (k === BACK1 || k === BACK2) {
      if (view === "search") { showView(prevView); announceDock(); }
      else if (view === "apps") { showView("home"); announceDock(); }
      else announce("זהו מסך הבית שלך.");
      ev.preventDefault();
      return;
    }
  }

  /* ---------- visibility: Home button comeback ---------- */
  function onVisibility() {
    if (document.hidden) {
      if (!launching) tellHelper({ cmd: "away" });
    } else {
      launching = false;
      stopPageWatch();
      tellHelper({ cmd: "stop" });
      tellHelper({ cmd: "guard", shown: shownIds().join(",") });
      showView("home");
      tickClock();
    }
  }

  /* ---------- load ---------- */
  function loadAppsInto(target, keepRef) {
    var hidden = {};
    hiddenIds().forEach(function (id) { hidden[id] = true; });
    var filtered = target.filter(function (a) { return !hidden[a.id]; });
    filtered.sort(function (a, b) {
      if (!!a.allowed !== !!b.allowed) return a.allowed ? -1 : 1;
      if (!!a.generic !== !!b.generic) return a.generic ? 1 : -1;
      return String(a.name).localeCompare(String(b.name), "he");
    });
    apps.length = 0;
    filtered.forEach(function (a) { apps.push(a); });
  }

  function loadApps() {
    if (!HAS_TIZEN || !window.tizen.application.getAppsInfo) {
      DEMO_APPS.forEach(function (a) { installedIds[a.id] = true; });
      loadAppsInto(DEMO_APPS.slice());
      afterLoad();
      return;
    }
    try {
      window.tizen.application.getAppsInfo(function (list) {
        var raw = [];
        list.forEach(function (a) {
          if (a && a.id) {
            installedIds[a.id] = true;
            if (a.show && a.id !== APP_ID) {
              var resolved = resolveName(a);
              raw.push({ id: a.id, name: resolved.name, iconPath: a.iconPath || "", generic: resolved.generic, allowed: resolved.allowed });
            }
          }
        });
        if (!raw.length) raw = DEMO_APPS.slice();
        loadAppsInto(raw);
        afterLoad();
      }, function () {
        loadAppsInto(DEMO_APPS.slice());
        afterLoad();
      });
    } catch (e) {
      loadAppsInto(DEMO_APPS.slice());
      afterLoad();
    }
  }

  function afterLoad() {
    computeDock();
    renderBar();
    renderDock(true);
    renderKbd();
    announceDock();
    if (serviceOff()) tellHelper({ cmd: "off" });
    else tellHelper({ cmd: "guard", shown: shownIds().join(",") });
  }

  /* ---------- boot ---------- */
  loadWallpaper();
  tickClock();
  setInterval(tickClock, 15000);
  ["clock", "date", "greeting", "focus-name"].forEach(function (id) {
    $(id).classList.add("outline");
  });
  document.addEventListener("keydown", onKeyDown);
  document.addEventListener("keyup", onKeyUp);
  document.addEventListener("visibilitychange", onVisibility);
  loadApps();
})();
