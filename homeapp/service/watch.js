// שירות הרקע של "מסך הבית שלי". הטלוויזיה מריצה אותו כתהליך נפרד מהעמוד,
// כך שהוא ממשיך לעבוד גם כשהטלוויזיה מקפיאה את העמוד בזמן אפליקציה כבדה.
// מבוסס על הרעיון של Skylight (MIT): כשאפליקציה שנפתחה ממסך הבית יורדת
// מהמסך, ושום אפליקציה אחרת לא תפסה את המקום, מסך הבית חוזר.
//
// שירות הסטטוס של הטלוויזיה (פורט 8001, נגיש רק מתוך הטלוויזיה) מדווח לכל
// אפליקציה אם היא רצה ואם היא על המסך. יציאה מיוטיוב לא עוצרת אותו - הוא רק
// יורד מהמסך - לכן הירידה מהמסך היא האות. אם שירות הסטטוס לא עונה, משתמשים
// ברשימת האפליקציות הרצות.
//
// השירות מאזין גם על 127.0.0.1:8131 לפקודות מהעמוד.
'use strict';

var http = require('http');
var url = require('url');

var HOME_APP = 'InstHome01.Home';
var PORT = 8131;
var MAX_WATCH_MS = 3 * 60 * 60 * 1000;
var job = null; // { appId, shown, baseline, seen, hiddenSince, busy, stops, started, timer }
var lines = [];
var startedAt = '';

function log(text) {
  var t = new Date();
  var two = function (n) { return (n < 10 ? '0' : '') + n; };
  lines.push(two(t.getHours()) + ':' + two(t.getMinutes()) + ':' + two(t.getSeconds()) + ' helper: ' + text);
  if (lines.length > 80) lines.shift();
  console.log('[HomeWatch] ' + text);
}

// ---- שאלת הטלוויזיה --------------------------------------------------------

function get(port, path, done) {
  var finished = false;
  function finish(status, body) { if (!finished) { finished = true; done(status, body); } }
  var req = http.get({ host: '127.0.0.1', port: port, path: path, headers: { 'Cache-Control': 'no-cache' } }, function (res) {
    var body = '';
    res.setEncoding('utf8');
    res.on('data', function (chunk) { body += chunk; });
    res.on('end', function () { finish(res.statusCode, body); });
  });
  req.setTimeout(1500, function () { req.abort(); finish(0, ''); });
  req.on('error', function (e) { finish(0, String(e && e.message)); });
}

function appState(appId, done) {
  get(8001, '/api/v2/applications/' + appId, function (status, body) {
    try {
      var info = JSON.parse(body);
      done(status === 200 && typeof info.running === 'boolean' ? { running: info.running, visible: !!info.visible } : null);
    } catch (e) {
      done(null);
    }
  });
}

function runningApps(done) {
  try {
    tizen.application.getAppsContext(function (list) {
      done(list.map(function (c) { return c.appId; }));
    }, function (e) { log('getAppsContext failed: ' + e.name); done(null); });
  } catch (e) {
    log('getAppsContext threw: ' + e.name);
    done(null);
  }
}

// ---- מעקב אחרי אפליקציה שנפתחה ---------------------------------------------

function stop(reason) {
  if (job) { clearInterval(job.timer); if (reason) log('stopped watching ' + job.appId + ': ' + reason); }
  job = null;
}

function start(appId, shown) {
  stop('replaced');
  runningApps(function (ids) {
    var baseline = {};
    (ids || []).forEach(function (id) { baseline[id] = true; });
    job = { appId: appId, shown: shown || [], baseline: baseline, seen: false,
            hiddenSince: 0, busy: false, stops: 0, started: Date.now(), timer: null };
    log('watching ' + appId);
    job.timer = setInterval(tick, 1000);
  });
}

function tick() {
  if (!job || job.busy || guard.off) return;
  if (Date.now() - job.started > MAX_WATCH_MS) { stop('too long'); return; }
  job.busy = true;
  appState(job.appId, function (state) {
    if (!job || guard.off) return; /* turned off mid-operation */
    job.busy = false;
    if (state) {
      if (!state.running) {
        if (++job.stops < 2) return;
        log(job.appId + ' has closed');
        runningApps(function (ids) { if (job && !guard.off) settle(ids || []); });
        return;
      }
      /* רץ וגם על המסך = הכל בסדר. בלי הבדיקה הזו כל שנייה של צפייה
         נחשבה בטעות "ירד לרקע" ומסך הבית היה קופץ באמצע הסרטון. */
      if (state.visible) {
        job.seen = true;
        if (job.hiddenSince) { job.hiddenSince = 0; log(job.appId + ' is on screen again'); }
        return;
      }
      if (!job.hiddenSince) { job.hiddenSince = Date.now(); log(job.appId + ' went to the background'); return; }
      if (Date.now() - job.hiddenSince < 1500) return;
      job.busy = true;
      visibleAmong(job.shown, job.appId, function (visible) {
        if (!job || guard.off) return; /* turned off mid-operation */
        job.busy = false;
        if (visible.length) {
          log(job.appId + ' was replaced by ' + visible.join(' ') + '; following that instead');
          start(visible[0], job.shown);
          return;
        }
        var left = job.appId;
        stop();
        log('bringing the home screen back; ' + left + ' left the screen');
        launchHome();
      });
      return;
    }
    // שירות הסטטוס לא ענה: נופלים לרשימת הרצות
    runningApps(function (ids) {
      if (!job || !ids || guard.off) return;
      if (ids.indexOf(job.appId) >= 0) { job.seen = true; return; }
      if (!job.seen) {
        if (Date.now() - job.started > 10000) stop(job.appId + ' never showed up as running');
        return;
      }
      settle(ids);
    });
  });
}

function visibleAmong(ids, except, done) {
  var pending = 0;
  var visible = [];
  ids.forEach(function (id) {
    if (!id || id === except || id === HOME_APP) return;
    pending++;
    appState(id, function (state) {
      if (state && state.running && state.visible) visible.push(id);
      if (--pending === 0) done(visible);
    });
  });
  if (!pending) done(visible);
}

function settle(ids) {
  if (guard.off) return; /* turned off mid-operation */
  var j = job;
  stop();
  var openedSince = ids.filter(function (id) {
    return id !== j.appId && id !== HOME_APP && !j.baseline[id] && j.shown.indexOf(id) >= 0;
  });
  if (openedSince.length) { log(j.appId + ' closed, but ' + openedSince.join(' ') + ' was opened since'); return; }
  log('bringing the home screen back after ' + j.appId + ' closed');
  launchHome();
}

function launchHome(onLaunched) {
  if (guard.off) { log('service is off; not bringing the home screen back'); return; }
  try {
    tizen.application.launch(HOME_APP, function () { log('home launched'); if (onLaunched) onLaunched(); },
      function (e) { log('launch failed: ' + e.name + ' ' + e.message); });
  } catch (e) {
    log('launch threw: ' + e.name);
  }
}

// ---- שמירה: מסך סמסונג לא נשאר על המסך --------------------------------------
// כשמסך הבית לא על המסך ואף אפליקציה שנפתחה ממנו לא מוצגת, בודקים מה כן.
// אם זה המסך של סמסונג (אחרי כפתור הבית, או בהפעלה) - פותחים את מסך הבית במקומו.
// השהייה (אריח סמסונג בסרגל) משאירה את מסך סמסונג לזמן מה.

var HOME_CANDIDATES = ['com.samsung.tv.coba.newhome', 'com.samsung.tv.home', 'com.samsung.tv.homescreen',
  'org.tizen.homescreen', 'com.samsung.tv.smarthub', 'com.samsung.tv.home.sidebar', 'com.samsung.tv.csfs',
  'HEPsqFNie0.tvplusstandalone'];
var KNOWN_SYSTEM = ['org.tizen.tv-viewer', 'org.tizen.menu'];
var BOOT_SOURCES = ['org.tizen.tv-viewer', 'HEPsqFNie0.tvplusstandalone'];
var BOOT_WINDOW_MS = 4 * 60 * 1000;
/* כבוי כברירת מחדל: לא עושה כלום עד שמסך הבית מדליק אותו במפורש */
var guard = { off: true, shown: [], pausedUntil: 0, busy: false, lastSeen: '', wasAway: false, lastSweep: 0, force: false,
  timer: null, homeSeen: false, bootDone: false, lastBootTry: 0, since: Date.now(), lastTick: 0 };

function guardTick() {
  var now = Date.now();
  if (guard.lastTick && now - guard.lastTick > 20000) {
    guard.since = now;
    guard.homeSeen = false;
    guard.bootDone = false;
    log('the TV woke up after ' + Math.round((now - guard.lastTick) / 60000) + ' min');
  }
  guard.lastTick = now;
  if (guard.off) return;
  if (guard.busy) return;
  appState(HOME_APP, function (home) {
    if (guard.off) return; /* turned off mid-operation */
    var away = !!home && !home.visible;
    if (home && home.visible) guard.homeSeen = true;
    if (away !== guard.wasAway) { guard.wasAway = away; log(away ? 'home screen left the screen' : 'home screen is on screen'); }
    if (!away && !guard.force) { guard.lastSeen = ''; return; }
    if (job && !job.hiddenSince && !guard.force) return;
    var force = guard.force;
    guard.force = false;
    guard.busy = true;
    var ids = unique(guard.shown.concat(HOME_CANDIDATES, KNOWN_SYSTEM));
    visibleAmong(ids, '', function (visible) {
      if (guard.off) { guard.busy = false; return; } /* turned off mid-operation */
      var samsungHome = visible.filter(function (id) { return HOME_CANDIDATES.indexOf(id) >= 0; });
      var user = visible.filter(function (id) { return HOME_CANDIDATES.indexOf(id) < 0; });
      if (user.length || !visible.length) {
        if (user.length && user.join(' ') !== guard.lastSeen) { guard.lastSeen = user.join(' '); log('on screen: ' + guard.lastSeen); }
        if (user.length && bootedInto(user, now)) {
          guard.busy = false;
          guard.lastBootTry = now;
          log('the TV started into ' + user.join(' ') + '; opening the home screen instead');
          launchHome(function () { guard.bootDone = true; });
          return;
        }
        if (!visible.length && (force || now - guard.lastSweep > 6000)) { guard.lastSweep = now; sweep(force); } else { guard.busy = false; }
        return;
      }
      guard.busy = false;
      if (samsungHome.join(' ') !== guard.lastSeen) { guard.lastSeen = samsungHome.join(' '); log('Samsung screen is up (' + guard.lastSeen + ')'); }
      if (now < guard.pausedUntil) return;
      log('opening the home screen over it');
      launchHome();
    });
  });
}

function bootedInto(visible, now) {
  if (guard.bootDone || guard.homeSeen || now < guard.pausedUntil) return false;
  if (now - guard.since > BOOT_WINDOW_MS || now - guard.lastBootTry < 5000) return false;
  return visible.every(function (id) { return BOOT_SOURCES.indexOf(id) >= 0; });
}

function sweep(force) {
  runningApps(function (ids) {
    if (!ids) { guard.busy = false; return; }
    visibleAmong(unique(ids), '', function (visible) {
      guard.busy = false;
      if (guard.off) return; /* turned off mid-operation */
      var key = visible.join(' ');
      if (force || key !== guard.lastSeen) { guard.lastSeen = key; log('on screen (full sweep): ' + (key || 'nothing reported visible')); }
    });
  });
}

function unique(list) {
  var seen = {};
  return list.filter(function (id) { if (!id || seen[id]) return false; seen[id] = true; return true; });
}

// ---- פקודות ----------------------------------------------------------------

function handle(cmd, params) {
  if (cmd === 'watch' && params.app) {
    if (guard.off) { log('service is off; not watching ' + params.app); return; }
    if (params.shown) guard.shown = params.shown.split(',');
    start(params.app, (params.shown || '').split(','));
  } else if (cmd === 'stop') {
    stop('home screen is back on screen');
  } else if (cmd === 'guard') {
    if (params.shown) guard.shown = params.shown.split(',');
    log('standing guard for ' + guard.shown.length + ' apps');
  } else if (cmd === 'off') {
    guard.off = true;
    stop('service switched off');           /* מבטל את טיימר המעקב */
    if (guard.timer) { clearInterval(guard.timer); guard.timer = null; } /* מבטל את לולאת השמירה */
    guard.force = false;                    /* away ממתין לא יורשת להדלקה הבאה */
    guard.pausedUntil = 0;
    guard.busy = false;
    guard.lastSeen = '';
    log('return-home service switched OFF; all pending actions cancelled');
  } else if (cmd === 'on') {
    guard.off = false;
    guard.pausedUntil = 0;
    if (!guard.timer) guard.timer = setInterval(guardTick, 1000);
    log('return-home service switched on');
  } else if (cmd === 'pause') {
    var seconds = parseInt(params.seconds, 10) || 180;
    guard.pausedUntil = Date.now() + seconds * 1000;
    log('leaving Samsung screen alone for ' + seconds + ' s');
  } else if (cmd === 'away') {
    if (guard.off) { log('service is off; ignoring away'); return; }
    guard.force = true;
    guardTick();
  } else if (cmd === 'state') {
    // העמוד משתמש בזה כדי שהפורט יישאר חם; אין פעולה
  } else {
    log('unknown command: ' + cmd);
  }
}

function readRequest() {
  var out = {};
  try {
    var data = tizen.application.getCurrentApplication().getRequestedAppControl().appControl.data;
    data.forEach(function (item) { out[item.key] = item.value[0]; });
  } catch (e) {
    log('no request data: ' + e.name);
  }
  return out;
}

var server = http.createServer(function (req, res) {
  var parsed = url.parse(req.url, true);
  var path = parsed.pathname.replace(/^\/+/, '');
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Cache-Control', 'no-store');
  if (path === 'log') {
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({ watching: job ? job.appId : '', off: guard.off, paused: Date.now() < guard.pausedUntil, since: startedAt, lines: lines }));
    return;
  }
  if (path === 'watch' || path === 'stop' || path === 'guard' || path === 'pause' || path === 'away' || path === 'state' || path === 'off' || path === 'on') {
    handle(path, parsed.query);
    res.end('ok');
    return;
  }
  res.statusCode = 404;
  res.end('not found');
});
server.on('error', function (e) { log('could not listen on port ' + PORT + ': ' + e.message); });

module.exports = {
  onStart: function () {
    var t = new Date();
    startedAt = t.toDateString().slice(0, 10) + ' ' + t.toTimeString().slice(0, 8);
    log('started');
    try { server.listen(PORT, '127.0.0.1', function () { log('listening on 127.0.0.1:' + PORT); }); } catch (e) { log('listen threw: ' + e.message); }
    log('return-home service is OFF by default until the home app switches it on');
  },
  onRequest: function () {
    var req = readRequest();
    log('request: ' + (req.cmd || '?') + (req.app ? ' ' + req.app : ''));
    handle(req.cmd, req);
  },
  onExit: function () { stop('helper exiting'); if (guard.timer) clearInterval(guard.timer); },
  onStop: function () { stop('helper stopping'); if (guard.timer) clearInterval(guard.timer); }
};
