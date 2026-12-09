/* מסך הבית שלי - home screen logic.
 * Reads installed apps from the Tizen registry, shows them in an accessible
 * D-pad dock over the personal wallpaper. No network, no tracking. */
(function () {
  "use strict";

  var CFG = window.HOME_CONFIG || { name: "", wallpaper: "wallpaper.jpg" };
  var HAS_TIZEN = typeof window.tizen !== "undefined" && !!window.tizen.application;
  var RECENCY_KEY = "home.recency";

  var WEEKDAYS = ["ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת"];
  var MONTHS = ["בינואר", "בפברואר", "במרץ", "באפריל", "במאי", "ביוני",
                "ביולי", "באוגוסט", "בספטמבר", "באוקטובר", "בנובמבר", "בדצמבר"];

  /* Demo data for a desktop browser preview (no Tizen runtime there). */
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

  var apps = [];
  var focus = 0;

  function $(id) { return document.getElementById(id); }

  /* ---------- clock, date, greeting ---------- */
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

  /* ---------- wallpaper ---------- */
  function loadWallpaper() {
    var img = new Image();
    img.onload = function () { $("wall").style.backgroundImage = "url('" + CFG.wallpaper + "')"; };
    img.onerror = function () { /* keep the dark default background */ };
    img.src = CFG.wallpaper;
  }

  /* ---------- apps ---------- */
  function loadRecency() {
    try { return JSON.parse(localStorage.getItem(RECENCY_KEY) || "[]"); }
    catch (e) { return []; }
  }
  function rememberLaunched(id) {
    var r = loadRecency().filter(function (x) { return x !== id; });
    r.unshift(id);
    try { localStorage.setItem(RECENCY_KEY, JSON.stringify(r.slice(0, 50))); } catch (e) {}
  }

  function sortApps(list) {
    var rec = loadRecency();
    return list.slice().sort(function (a, b) {
      var ra = rec.indexOf(a.id), rb = rec.indexOf(b.id);
      if (ra !== -1 || rb !== -1) {
        return (ra === -1 ? 999 : ra) - (rb === -1 ? 999 : rb);
      }
      return String(a.name).localeCompare(String(b.name), "he");
    });
  }

  function hueFor(name) {
    var h = 0;
    for (var i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) % 360;
    return h;
  }

  function fileUrl(path) { return /^file:\/\//i.test(path) ? path : "file://" + path; }

  function buildTile(app, index) {
    var tile = document.createElement("div");
    tile.className = "tile enter";
    tile.style.animationDelay = (index * 45) + "ms";
    tile.setAttribute("role", "button");
    tile.setAttribute("tabindex", index === focus ? "0" : "-1");
    tile.setAttribute("aria-label", app.name + ". לחץ אנטר לפתיחה");
    tile.dataset.appId = app.id;

    if (app.iconPath) {
      var img = document.createElement("img");
      img.alt = "";
      img.onerror = function () {
        tile.removeChild(img);
        tile.appendChild(makeMonogram(app));
      };
      img.src = fileUrl(app.iconPath);
      tile.appendChild(img);
    } else {
      tile.appendChild(makeMonogram(app));
    }
    return tile;
  }

  function brandColor(name) {
    var key = String(name || "").toLowerCase();
    for (var k in BRAND_COLORS) if (key.indexOf(k) !== -1) return BRAND_COLORS[k];
    return null;
  }

  function makeMonogram(app) {
    var name = app.name || "?";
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
    letter.textContent = name.trim().charAt(0).toUpperCase() || "?";
    wrap.appendChild(letter);
    var label = document.createElement("div");
    label.className = "monogram-name";
    label.textContent = name;
    wrap.appendChild(label);
    return wrap;
  }

  function renderDock() {
    var dock = $("dock");
    dock.innerHTML = "";
    apps.forEach(function (app, i) { dock.appendChild(buildTile(app, i)); });
    applyFocus();
  }

  function applyFocus() {
    var tiles = $("dock").children;
    for (var i = 0; i < tiles.length; i++) {
      tiles[i].classList.toggle("focused", i === focus);
      tiles[i].setAttribute("tabindex", i === focus ? "0" : "-1");
    }
    var app = apps[focus];
    if (app) {
      $("focus-name").textContent = app.name;
      $("announcer").textContent =
        app.name + ", " + (focus + 1) + " מתוך " + apps.length;
      var t = tiles[focus];
      if (t && t.scrollIntoView) t.scrollIntoView({ inline: "center", block: "nearest" });
    }
  }

  function moveFocus(delta) {
    if (!apps.length) return;
    focus = (focus + delta + apps.length) % apps.length;
    applyFocus();
  }

  function launchFocused() {
    var app = apps[focus];
    if (!app) return;
    rememberLaunched(app.id);
    if (HAS_TIZEN) {
      try {
        window.tizen.application.launch(app.id, function () {}, function () {
          $("announcer").textContent = "לא הצלחתי לפתוח את " + app.name;
        });
      } catch (e) {}
    } else {
      $("focus-name").textContent = app.name + " (תצוגה מקדימה)";
    }
  }

  /* ---------- keys ---------- */
  function onKey(ev) {
    var k = ev.keyCode;
    if (k === 37) { moveFocus(-1); ev.preventDefault(); }       /* Left  */
    else if (k === 39) { moveFocus(1); ev.preventDefault(); }   /* Right */
    else if (k === 13) { launchFocused(); ev.preventDefault(); }/* Enter */
    else if (k === 10009 || k === 27) {                         /* Back  */
      if (HAS_TIZEN) {
        try { window.tizen.application.getCurrentApplication().exit(); } catch (e) {}
      }
    }
  }

  /* ---------- installed apps from the TV ---------- */
  function loadApps() {
    if (!HAS_TIZEN || !window.tizen.application.getAppsInfo) {
      apps = sortApps(DEMO_APPS);
      renderDock();
      return;
    }
    try {
      window.tizen.application.getAppsInfo(function (list) {
        var mine = "InstHome01.Home";
        apps = sortApps(list.filter(function (a) {
          return a && a.show && a.id && a.id !== mine && a.name;
        }).map(function (a) {
          return { id: a.id, name: a.name, iconPath: a.iconPath || "" };
        }));
        if (!apps.length) apps = sortApps(DEMO_APPS);
        renderDock();
      }, function () {
        apps = sortApps(DEMO_APPS);
        renderDock();
      });
    } catch (e) {
      apps = sortApps(DEMO_APPS);
      renderDock();
    }
  }

  /* ---------- boot ---------- */
  loadWallpaper();
  tickClock();
  setInterval(tickClock, 15000);
  document.addEventListener("keydown", onKey);
  loadApps();
})();
