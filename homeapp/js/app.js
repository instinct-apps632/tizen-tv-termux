/* מסך הבית שלי 2.2 - מסך בית בסגנון Smart Hub של Tizen 9.
 * שורת אפליקציות, מסך כל האפליקציות, חיפוש, וסרגל עליון.
 * חזרה באמצעות קבוצת אפליקציות בלבד, ללא שירות רקע או שינוי מערכת.
 * אבטחה: כל פתיחה של אפליקציה אחרת - כולל הגדרות וחנות - עוברת
 * בנקודת בדיקה אחת (safeLaunch) מול רשימה סגורה של מזהים מדויקים.
 * אין גישה לתפריט שירות, מצב מלון, מצב מפתחים או אפליקציות מערכת נסתרות. */
(function () {
  "use strict";

  var CFG = window.HOME_CONFIG || { name: "", wallpaper: "wallpaper.jpg" };
  var HAS_TIZEN = typeof window.tizen !== "undefined" && !!window.tizen.application;
  var APP_ID = "InstHome01.Home";
  var groupReturn = false;
  var actionUntil = 0;
  function claimAction() {
    if (document.hidden || Date.now() < actionUntil) return false;
    actionUntil = Date.now() + 8000; return true;
  }
  /* שחרור הנעילה כשפתיחה נכשלה, כדי שלא יצטרכו לחכות 8 שניות */
  function releaseAction() { actionUntil = 0; }

  var RECENCY_KEY = "home.recency";
  var ORDER_KEY = "home.order";
  var HIDDEN_KEY = "home.hidden";

  var ALL_TILE = "__all__";
  var HIDDEN_TILE = "__hidden__";
  var SERVICE_TILE = "__service__";


  var WEEKDAYS = ["ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת"];
  var MONTHS = ["בינואר", "בפברואר", "במרץ", "באפריל", "במאי", "ביוני",
                "ביולי", "באוגוסט", "בספטמבר", "באוקטובר", "בנובמבר", "בדצמבר"];

  var BRAND_COLORS = {
    youtube: "#FF0033", netflix: "#B20710", "prime video": "#00A8E1",
    "apple tv": "#2b2b30", spotify: "#1DB954", xbox: "#107C10",
    disney: "#113CCF", "disney+": "#113CCF", smartthings: "#2E73E8"
  };

  var DEMO_APPS = [];

  var BAR_ITEMS = [
    { key: "tab-home", label: "בית", tab: true },
    { key: "tab-apps", label: "אפליקציות", tab: true },
    { key: "search", label: "חיפוש" },
    { key: "refresh", label: "רענון" },
    { key: "store", label: "חנות סמסונג" },
    { key: "settings", label: "הגדרות" },
    { key: "sources", label: "HDMI ומקורות" },
    { key: "exit", label: "יציאה" }
  ];

  var KBD_EN = [
    "1234567890".split(""),
    "qwertyuiop".split(""),
    "asdfghjkl".split(""),
    "zxcvbnm".split(""),
    [
      { label: "עברית / EN", action: "language" },
      { label: "רווח", insert: " " },
      { label: "מחיקה", action: "backspace" },
      { label: "ניקוי", action: "clear" }
    ]
  ];

  var KBD_HE = ["1234567890".split(""), "קראטוןםפ".split(""), "שדגכעיחלךף".split(""), "זסבהנמצתץ".split(""), KBD_EN[4]];
  var KBD_ROWS = KBD_HE;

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
    $("visible-status").textContent = text;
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
  function fileUrl(path) { if (/^icons\//.test(path)) return path; return /^file:\/\//i.test(path) ? path : "file://" + path; }

  /* ---------- name & icon resolution ----------
     On Tizen 9 (DU7100) getAppsInfo returns name:"App" for most Samsung
     store/system apps, so the real name is resolved from the app id:
     an exact-match curated table first, then a cleaned id segment. */
  /* id provenance, stated honestly (merged list):
     VERIFIED against public real-TV id dumps (arlogilbert/tizen-app-id and the
     samsung-tizen-launcher catalog): org.tizen.netflix-app, 9Ur5IzDKqV.TizenYouTube,
     org.tizen.primevideo, org.tizen.browser, com.samsung.tv.aria-video,
     rJeHak5zRg.Spotify, the old store-id forms 3201907018807/111299001912/
     3201910019365/3202010022079/3201807016590 (kept as aliases - his TV may use
     either form), and the two fixed system shortcuts below (Settings, store).
     NOT publicly verified (probably from a listing of his own TV, unconfirmed):
     com.samsung.tv.SmartThingsApp, com.samsung.tv.gallery, Di0N6xZMEA.disneyplus
     and the Israeli/IPTV ids. An unverified id fails closed: launch returns an
     error and the app announces it. We never ran an id listing on his TV;
     more ids get added only from a real listing he sends. */
  /* Closed allowlist - LAUNCH by exact verified id only, nothing else.
     The names lists are used ONLY to label tiles on screen; a matching name
     never makes an app openable. An app whose id is not listed here cannot be
     opened from here - even if its name is identical to an approved app -
     and on the TV it is hidden entirely. */
  var KNOWN_APPS = [
  {
    "ids": [
      "org.tizen.netflix-app",
      "3201907018807"
    ],
    "names": [
      "netflix"
    ],
    "label": "Netflix",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "com.samsung.tv.SmartThingsApp"
    ],
    "names": [
      "smartthings"
    ],
    "label": "SmartThings",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "org.tizen.primevideo",
      "3201910019365"
    ],
    "names": [
      "prime video"
    ],
    "label": "Prime Video",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "com.samsung.tv.aria-video",
      "3201807016590"
    ],
    "names": [
      "apple tv"
    ],
    "label": "Apple TV",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "zR96TMhFF7.Channel14"
    ],
    "names": [
      "עכשיו 14"
    ],
    "label": "עכשיו 14",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "org.tizen.browser",
      "3202010022079"
    ],
    "names": [
      "browser"
    ],
    "label": "Browser",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "mQW7KpVv5g.FreeTV"
    ],
    "names": [
      "freetv"
    ],
    "label": "FreeTV",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "com.samsung.tv.gallery"
    ],
    "names": [
      "gallery"
    ],
    "label": "Gallery",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "WnHJ5hrafY.13"
    ],
    "names": [
      "13+"
    ],
    "label": "13+",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "MAKOTvrpak.12plus"
    ],
    "names": [
      "12+"
    ],
    "label": "12+",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "gz3rVzUIC7.IBOPlayer"
    ],
    "names": [
      "iboplayer"
    ],
    "label": "IBOPlayer",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "O1oM4DEEIN.SmartIPTV"
    ],
    "names": [
      "smart iptv"
    ],
    "label": "Smart IPTV",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "5Zpjbj5VZ7.TVCast"
    ],
    "names": [
      "tv cast - screen mirroring"
    ],
    "label": "TV Cast - Screen Mirroring",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "t11i22v33i.TiviPlayer"
    ],
    "names": [
      "iptv stream player"
    ],
    "label": "IPTV Stream Player",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "FDLMAplSUt.PlayWorks"
    ],
    "names": [
      "free games by playworks"
    ],
    "label": "Free Games by PlayWorks",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "gowAotxT6M.Setiptv"
    ],
    "names": [
      "set iptv"
    ],
    "label": "Set iptv",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "9Ur5IzDKqV.TizenYouTube",
      "111299001912"
    ],
    "names": [
      "youtube"
    ],
    "label": "YouTube",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "Kan11IPBC1.KanTV"
    ],
    "names": [
      "כאן box"
    ],
    "label": "כאן BOX",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "rJeHak5zRg.Spotify"
    ],
    "names": [
      "spotify - music and podcasts"
    ],
    "label": "Spotify - Music and Podcasts",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "pQcXqJ5Dp5.partnertv"
    ],
    "names": [
      "partner tv+"
    ],
    "label": "Partner tv+",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "xNjDbgVJeT.stingtv"
    ],
    "names": [
      "sting+"
    ],
    "label": "STING+",
    "icon": null,
    "color": "#335577"
  },
  {
    "ids": [
      "Di0N6xZMEA.disneyplus"
    ],
    "names": [
      "disney+"
    ],
    "label": "Disney+",
    "icon": null,
    "color": "#335577"
  }
];
  var ID_SKIP = { com: 1, org: 1, net: 1, tizen: 1, samsung: 1, samsungtv: 1, www: 1, app: 1, apps: 1, tv: 1, mobi: 1, il: 1, co: 1, io: 1 };

  function pkgOf(id) { return String(id).split(".")[0]; }

  /* launch verification: exact id only */
  function knownById(id) {
    id = String(id || "");
    if (!id) return null;
    for (var i = 0; i < KNOWN_APPS.length; i++) {
      if (KNOWN_APPS[i].ids.indexOf(id) >= 0) return KNOWN_APPS[i];
    }
    return null;
  }

  /* display label only - never used for launch decisions */
  function knownByName(name) {
    name = String(name || "").trim().toLowerCase();
    if (!name || name === "app") return null;
    for (var i = 0; i < KNOWN_APPS.length; i++) {
      if (KNOWN_APPS[i].names.indexOf(name) >= 0) return KNOWN_APPS[i];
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

  /* Closed allowlist: an app may be OPENED only when its exact id is in
     KNOWN_APPS. Adding an app = adding one reviewed line to KNOWN_APPS. */
  function resolveName(a) {
    var byId = knownById(a.id);
    if (byId) return { name: byId.label, generic: false, allowed: true };
    var byName = knownByName(a.name);
    if (byName) return { name: byName.label, generic: false, allowed: false };
    var n = String(a.name || "").trim();
    if (n && n.toLowerCase() !== "app") return { name: n, generic: false, allowed: false };
    var fromId = nameFromId(a.id);
    if (fromId) return { name: fromId, generic: false, allowed: false };
    var digits = String(a.id).replace(/[^0-9]/g, "");
    return { name: "אפליקציה " + (digits ? digits.slice(-4) : pkgOf(a.id)), generic: true, allowed: false };
  }

  /* Fixed system screens that the bar buttons may open - and nothing else.
     These are Samsung's ordinary Settings and Store apps, the same screens the
     remote's own buttons open. No service menu, hotel mode or test screens. */
  var SYSTEM_SHORTCUTS = {
    settings: "com.samsung.tv.coba.setting",
    store: "com.samsung.tv.store"
  };
  function isSystemShortcutId(id) {
    for (var k in SYSTEM_SHORTCUTS) if (SYSTEM_SHORTCUTS[k] === id) return true;
    return false;
  }

  /* The single launch checkpoint. EVERY path that starts another app goes
     through here: an exact id from the closed allowlist, or one of the two
     fixed system shortcuts above. Nothing else. */
  function isLaunchAllowed(id) {
    if (!id || typeof id !== "string") return false;
    if (isSystemShortcutId(id)) return true;
    var app = appById(id);
    return !!(app && app.allowed && knownById(id));
  }

  /* icon candidates, best first: the registry path, Samsung's Smart Hub
     icon store (store-id and package-id forms), then the monogram. */
  var LOCAL_ICONS = {"9Ur5IzDKqV.TizenYouTube": "icons/app0.png", "org.tizen.netflix-app": "icons/app2.png", "com.samsung.tv.SmartThingsApp": "icons/app3.png", "org.tizen.primevideo": "icons/app4.png", "Di0N6xZMEA.disneyplus": "icons/app5.png", "com.samsung.tv.aria-video": "icons/app6.png", "org.tizen.browser": "icons/app8.png", "rJeHak5zRg.Spotify": "icons/app9.png", "xNjDbgVJeT.stingtv": "icons/app10.png", "mQW7KpVv5g.FreeTV": "icons/app11.png", "Kan11IPBC1.KanTV": "icons/app12.png", "MAKOTvrpak.12plus": "icons/app13.png", "WnHJ5hrafY.13": "icons/app14.png", "zR96TMhFF7.Channel14": "icons/app15.png"};
  function iconCandidates(a) {
    var out = [];
    function add(p) { if (p && out.indexOf(p) === -1) out.push(p); }
    if (LOCAL_ICONS[a.id]) add(LOCAL_ICONS[a.id]);
    if (a.iconPath && /^(?:file:\/\/)?\//.test(a.iconPath)) add(a.iconPath);
    var known = knownById(a.id) || knownByName(a.name);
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
        tile.insertBefore(makeMonogram(app.name), tile.querySelector(".tile-caption"));
      };
      img.src = fileUrl(paths[0]);
      tile.appendChild(img);
    } else {
      tile.insertBefore(makeMonogram(app.name), tile.querySelector(".tile-caption"));
    }
    var caption = document.createElement("span"); caption.className = "tile-caption"; caption.textContent = app.name; tile.appendChild(caption);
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
      row.forEach(function (k, col) {
        var el = document.createElement("div");
        el.className = "key";
        el.style.gridRow = String(KBD_ROWS.indexOf(row)+1);
        el.style.gridColumn = String(col+1);
        if (row === KBD_ROWS[KBD_ROWS.length-1]) el.style.gridColumn = String(col*2+1)+" / span 2";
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
    $("view-sources").hidden = name !== "sources";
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
      var d = Math.abs(t.offsetTop - cur.offsetTop) * 1000 + Math.abs(t.offsetLeft - cur.offsetLeft);
      if (best === -1 || d < bestDist) { best = i; bestDist = d; }
    }
    return best === -1 ? index : best;
  }

  function exitHome() {
    groupReturn = false;
    if (!HAS_TIZEN) { announce("תצוגה מקדימה בלבד"); return; }
    try { tizen.application.getCurrentApplication().exit(); }
    catch (e) { announce("לחץ על כפתור הבית המקורי בשלט"); }
  }

  /* פתיחת אפליקציה כחלק מהקבוצה שלנו, כדי שסגירה שלה תחזיר לכאן */
  function launchInGroup(id, useGroup, onLaunched, onFailed) {
    var settled = false;
    setTimeout(function () { fail(); }, 7500);
    function ok() { if (!settled) { settled = true; onLaunched(); } }
    function fail(err) { if (!settled) { settled = true; groupReturn = false; onFailed(err); } }
    try {
      if (!useGroup) { tizen.application.launch(id, ok, fail); return; }
      var control = new tizen.ApplicationControl(
        "http://tizen.org/appcontrol/operation/default", null, null, null, [], "GROUP");
      tizen.application.launchAppControl(control, id, ok, fail);
    } catch (e) { fail(e); }
  }

  /* נקודת הבדיקה היחידה לפתיחת כל אפליקציה אחרת.
     onFailed מקבל את השגיאה (אם יש). */
  function safeLaunch(id, useGroup, onLaunched, onFailed) {
    if (!isLaunchAllowed(id)) { onFailed({ name: "חסום" }); return false; }
    if (!claimAction()) { onFailed({ name: "busy" }); return false; }
    launching = true;
    launchInGroup(id, useGroup, function () {
      setTimeout(function () { if (!document.hidden) launching = false; }, 6000);
      onLaunched();
    }, function (err) {
      launching = false;
      releaseAction();
      onFailed(err);
    });
    return true;
  }

  /* פתיחת אפליקציה מהשורה, מהרשת או מהחיפוש */
  function openApp(id) {
    var app = appById(id);
    var name = bidi(app ? app.name : id);
    if (!HAS_TIZEN) { announce(name + " - תצוגה מקדימה בלבד"); return; }
    if (!isLaunchAllowed(id)) {
      announce(name + " - אפליקציה לא מאומתת, לא נפתחת מכאן.");
      return;
    }
    safeLaunch(id, groupReturn, function () {
      rememberLaunched(id);
    }, function (err) {
      if (err && err.name === "busy") { announce("רגע, אפליקציה כבר נפתחת"); return; }
      announce("לא הצלחתי לפתוח את " + name);
    });
  }

  /* ---------- actions on bar items ---------- */
  /* הגדרות וחנות: רק המסכים הרגילים של סמסונג, דרך אותה נקודת בדיקה.
     נפתחים בקבוצה שלנו, כך שסגירה/חזרה מחזירה למסך הבית שלך. */
  function openSystemShortcut(key) {
    var id = SYSTEM_SHORTCUTS[key];
    if (!id) return;
    if (!HAS_TIZEN) { announce("תצוגה מקדימה בלבד"); return; }
    var label = key === "store" ? "החנות" : "ההגדרות";
    var fallback = key === "store" ? "פתח את החנות דרך כפתור הבית בשלט" : "פתח את ההגדרות דרך כפתור ההגדרות בשלט";
    announce("פותח את " + label);
    safeLaunch(id, true, function () {}, function (err) {
      if (err && err.name === "busy") { announce("רגע, אפליקציה כבר נפתחת"); return; }
      /* אם פתיחה בקבוצה לא נתמכת - ניסיון אחד רגיל, לאותו מזהה קבוע בלבד */
      safeLaunch(id, false, function () {}, function (err2) {
        announce(fallback + (err2 && err2.name ? " (" + err2.name + ")" : ""));
      });
    });
  }

  var hdmiSources = [], sourceIndex = 0, sourceEpoch = 0, sourceBusy = false;
  function sourceStatus(text) { $("source-status").textContent = text; announce(text); }
  function renderSources() {
    var list = $("source-list"); list.innerHTML = "";
    hdmiSources.forEach(function (src, i) {
      var tile = specialTile("hdmi-" + i, "HDMI " + src.number);
      tile.classList.toggle("focused", i === sourceIndex);
      list.appendChild(tile);
    });
  }
  function openSources() {
    showView("sources"); zone = "main"; renderBar();
    hdmiSources = []; sourceIndex = 0; sourceBusy = false; renderSources();
    var epoch = ++sourceEpoch;
    if (!HAS_TIZEN) { sourceStatus("תצוגה מקדימה בלבד"); return; }
    sourceStatus("מחפש כניסות HDMI");
    function receive(items) {
      if (epoch !== sourceEpoch || view !== "sources") return;
      hdmiSources = (items || []).filter(function(src) { return src && src.type === "HDMI" && Number(src.number) > 0 && Number(src.number) % 1 === 0; }).sort(function(a,b){return a.number-b.number;});
      renderSources(); sourceStatus(hdmiSources.length ? "בחר כניסת HDMI ולחץ אישור" : "לא נמצאו כניסות HDMI. השתמש בשלט המקורי.");
    }
    function fallback() {
      if (epoch !== sourceEpoch || view !== "sources") return;
      try { tizen.systeminfo.getPropertyValue("VIDEOSOURCE", function(info){receive((info.connected || []).concat(info.disconnected || []));}, function(e){sourceStatus("קריאת מקורות נכשלה: " + (e.name || "לא זמין"));}); }
      catch(e){sourceStatus("מקורות אינם זמינים: " + (e.name || "שגיאה"));}
    }
    try { if (tizen.tvwindow && tizen.tvwindow.getAvailableSources) tizen.tvwindow.getAvailableSources(receive, fallback); else fallback(); } catch(e){fallback();}
  }
  var videoMode = false, videoAttempt = 0;
  function closeVideo() {
    ++videoAttempt; videoMode = false; sourceBusy = false;
    document.body.classList.remove("video-mode"); document.documentElement.classList.remove("video-mode");
    try { tizen.tvwindow.hide(function(){}, function(){}, "MAIN"); } catch(e) {}
  }
  function selectSource() {
    if (!HAS_TIZEN || sourceBusy || !hdmiSources[sourceIndex]) return;
    var src = hdmiSources[sourceIndex], epoch = sourceEpoch;
    if (src.type !== "HDMI" || !claimAction()) return;
    sourceBusy = true;
    var attempt = ++videoAttempt;
    function active() { return attempt === videoAttempt && epoch === sourceEpoch && view === "sources" && !document.hidden; }
    function fail() { if (attempt !== videoAttempt) return; releaseAction(); closeVideo(); sourceStatus("לא ניתן להציג HDMI. השתמש בשלט המקורי."); }
    setTimeout(function(){ if (attempt === videoAttempt && sourceBusy) fail(); }, 7500);
    try { tizen.tvwindow.setSource(src, function(){
      if (!active()) return;
      try { tizen.tvwindow.show(function(){
        if (!active()) return;
        sourceBusy = false; videoMode = true;
        document.body.classList.add("video-mode"); document.documentElement.classList.add("video-mode");
      }, fail, ["0px", "0px", "1920px", "1080px"], "MAIN", "BEHIND"); } catch(e){ fail(); }
    }, fail, "MAIN"); } catch(e){ fail(); }
  }

  function activateBar(item) {
    if (item.key === "exit") { exitHome(); return; }
    if (item.key === "sources") { openSources(); return; }
    if (item.key === "refresh") { loadApps(); return; }
    if (item.key === "store" || item.key === "settings") { openSystemShortcut(item.key); return; }
    if (item.key === "tab-home") { showView("home"); zone = "main"; announceDock(); }
    else if (item.key === "tab-apps") { showView("apps"); zone = "main"; announceGrid(); }
    else if (item.key === "search") { prevView = view; showView("search"); zone = "main"; searchZone = "kbd"; }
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
    return groupReturn ? "חזרה ניסיונית: פעילה" : "חזרה ניסיונית: כבויה";
  }
  function gridSpecialId() {
    if (gridIndex < apps.length) return null;
    return gridExtras()[gridIndex - apps.length] || null;
  }
  function toggleService() {
    groupReturn = !groupReturn;
    announce(groupReturn ? "חזרה ניסיונית באמצעות קבוצת אפליקציות, עד היציאה ממסך הבית" : "חזרה ניסיונית כבויה");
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
    if (k === 13 && (ev.repeat || pressTimer)) { ev.preventDefault(); return; }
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
    if (videoMode) return;
    if (longFired) { longFired = false; return; }
    if (moving) { finishMove(true); return; }
    if (zone === "bar") { activateBar(BAR_ITEMS[barIndex]); return; }
    if (view === "sources") { selectSource(); return; }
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
        else if (keyDef.action === "language") { KBD_ROWS = KBD_ROWS === KBD_HE ? KBD_EN : KBD_HE; kbdRow = KBD_ROWS.length-1; kbdCol = 0; renderKbd(); }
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
    if (videoMode) { if (k === 10009 || k === 27) { closeVideo(); ev.preventDefault(); } return; }
    var LEFT = 37, RIGHT = 39, UP = 38, DOWN = 40, BACK1 = 10009, BACK2 = 27;

    if (view === "sources") {
      if (k === BACK1 || k === BACK2) { ++sourceEpoch; showView("home"); zone = "bar"; renderBar(); }
      else if (k === UP) { zone = "bar"; renderBar(); }
      else if (k === DOWN) { zone = "main"; renderBar(); renderSources(); }
      else if ((k === LEFT || k === RIGHT) && zone === "bar") { barIndex = moveInRow(BAR_ITEMS.length, barIndex, k === LEFT ? -1 : 1); paintBarFocus(); }
      else if ((k === LEFT || k === RIGHT) && hdmiSources.length && !sourceBusy) { sourceIndex = moveInRow(hdmiSources.length, sourceIndex, k === LEFT ? -1 : 1); renderSources(); }
      if ([LEFT, RIGHT, UP, DOWN, BACK1, BACK2].indexOf(k) !== -1) ev.preventDefault(); return;
    }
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
        var total = apps.length + gridExtras().length;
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
      else { exitHome(); }
      ev.preventDefault();
      return;
    }
  }

  /* ---------- visibility: Home button comeback ---------- */
  function onVisibility() {
    if (videoMode || sourceBusy) closeVideo();
    if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; }
    groupReturn = false;
    if (!document.hidden) {
      launching = false;
      showView("home"); tickClock(); loadApps();
    }
  }

  /* ---------- load ---------- */
  /* On the TV, every app that is not in the closed allowlist is hidden
     completely - it is neither shown nor opened. (In the desktop preview,
     named third-party apps are shown so the layout can be checked.) */
  var SYSTEM_PREFIX = /^(com\.samsung\.|org\.tizen\.|com\.tizen\.|org\.samsung\.)/;
  function autoHidden(a) {
    if (a.allowed) return false;
    if (HAS_TIZEN) return true;
    if (a.generic) return true;
    return SYSTEM_PREFIX.test(String(a.id || "").toLowerCase());
  }

  function loadAppsInto(target, keepRef) {
    var hidden = {};
    hiddenIds().forEach(function (id) { hidden[id] = true; });
    var filtered = target.filter(function (a) { return !hidden[a.id] && !autoHidden(a); });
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
      DEMO_APPS = KNOWN_APPS.map(function (a) { return {id:a.ids[0],name:a.label,allowed:true}; });
      DEMO_APPS.forEach(function (a) { installedIds[a.id] = true; });
      loadAppsInto(DEMO_APPS.slice());
      afterLoad();
      return;
    }
    try {
      window.tizen.application.getAppsInfo(function (list) {
        var raw = [];
        installedIds = {};
        list.forEach(function (a) {
          if (a && a.id) {
            installedIds[a.id] = true;
            if (a.show && a.id !== APP_ID) {
              var resolved = resolveName(a);
              raw.push({ id: a.id, name: resolved.name, iconPath: a.iconPath || "", generic: resolved.generic, allowed: resolved.allowed });
            }
          }
        });
        
        loadAppsInto(raw);
        afterLoad();
      }, function () {
        loadAppsInto([]);
        afterLoad();
      });
    } catch (e) {
      loadAppsInto([]);
      afterLoad();
    }
  }

  function afterLoad() {
    computeDock();
    renderBar();
    renderDock(true);
    gridIndex = Math.max(0, Math.min(gridIndex, apps.length + gridExtras().length - 1));
    if (view === "apps") renderGrid();
    if (view === "search") renderSearch();
    renderKbd();
    announceDock();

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
