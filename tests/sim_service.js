// Simulation harness for homeapp/service/watch.js under plain node.
// Fakes the Tizen runtime and the TV's 8001 status service, then drives
// the service through: watch-until-close, Home-button guard, pause.
'use strict';

const http = require('http');

// ---- fake TV state ---------------------------------------------------------
// state[appId] = { running, visible }
const state = {
  'InstHome01.Home': { running: true, visible: true },
  'com.netflix.app': { running: false, visible: false },
  'com.samsung.tv.coba.newhome': { running: true, visible: false },
};

const launches = [];
const launchesHome = () => launches.filter(a => a === 'InstHome01.Home').length;

// ---- fake 8001 server ------------------------------------------------------
const tv = http.createServer((req, res) => {
  const m = req.url.match(/^\/api\/v2\/applications\/(.+)$/);
  if (!m) { res.statusCode = 404; res.end('{}'); return; }
  const app = state[decodeURIComponent(m[1])];
  if (!app) { res.statusCode = 404; res.end('{}'); return; }
  res.setHeader('Content-Type', 'application/json');
  res.end(JSON.stringify(app));
});

// ---- fake tizen ------------------------------------------------------------
global.tizen = {
  application: {
    getAppsContext(ok, err) {
      const list = Object.keys(state).filter(id => state[id].running).map(id => ({ appId: id }));
      setTimeout(() => ok(list), 0);
    },
    launch(appId, ok, err) {
      launches.push(appId);
      setTimeout(() => ok(), 0);
    },
    getCurrentApplication() {
      return { getRequestedAppControl() { return { appControl: { data: [] } }; } };
    },
  },
};

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function main() {
  await new Promise(r => tv.listen(8001, '127.0.0.1', r));
  const service = require(require('path').join(__dirname, '..', 'homeapp', 'service', 'watch.js'));
  service.onStart();
  await sleep(100);

  const results = [];
  const check = (name, cond) => results.push([name, cond]);
  const getLog = () => new Promise((resolve) => {
    http.get('http://127.0.0.1:8131/log', (res) => {
      let b = ''; res.on('data', c => b += c); res.on('end', () => resolve(JSON.parse(b)));
    }).on('error', () => resolve({}));
  });

  // 0. service is OFF by default: watch is ignored, guard stays silent
  await postCmd('watch', { app: 'com.netflix.app', shown: 'com.netflix.app' });
  state['com.netflix.app'] = { running: true, visible: false };
  state['InstHome01.Home'] = { running: true, visible: false };
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: true };
  await postCmd('away', {});
  const beforeDefault = launchesHome();
  await sleep(2500);
  check('off by default: watch ignored, guard silent', launchesHome() === beforeDefault);
  check('off by default: /log reports off', (await getLog()).off === true);
  state['com.netflix.app'] = { running: false, visible: false };
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: false };
  await postCmd('on', {});
  state['InstHome01.Home'] = { running: true, visible: true };

  // 1. watch an app that then closes -> home launches
  service.onRequest(); // no request data; harmless
  await postCmd('watch', { app: 'com.netflix.app', shown: 'com.netflix.app' });
  state['com.netflix.app'] = { running: true, visible: true };
  state['InstHome01.Home'] = { running: true, visible: false };
  await sleep(1300);
  const before = launchesHome();
  state['com.netflix.app'] = { running: false, visible: false };
  await sleep(2600);
  check('app close brings home back', launchesHome() > before);

  // 1b. watched app running AND visible the whole time -> home must stay away
  await postCmd('watch', { app: 'com.netflix.app', shown: 'com.netflix.app' });
  state['com.netflix.app'] = { running: true, visible: true };
  const beforeVisible = launchesHome();
  await sleep(3200);
  check('visible app never triggers comeback', launchesHome() === beforeVisible);
  state['com.netflix.app'] = { running: false, visible: false };
  await sleep(2600);

  // 2. guard: Samsung home visible while our home is away -> home launches
  const before2 = launchesHome();
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: true };
  await postCmd('away', {});
  await sleep(2200);
  check('guard replaces Samsung home', launchesHome() > before2);

  // 3. pause: guard leaves Samsung home alone for 3 minutes
  state['InstHome01.Home'] = { running: true, visible: false };
  const before3 = launchesHome();
  await postCmd('pause', { seconds: '180' });
  await sleep(2500);
  check('pause keeps Samsung home on screen', launchesHome() === before3);

  // 4. our home visible -> guard stays quiet
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: false };
  state['InstHome01.Home'] = { running: true, visible: true };
  const before4 = launchesHome();
  await sleep(2000);
  check('no launch while home is showing', launchesHome() === before4);

  // 5. off/on switch. 'on' first (also clears the test-3 pause) so the
  // guard is provably live; then 'off' must silence it despite the same
  // conditions that just made it fire; then 'on' resumes it.
  await postCmd('on', {});
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: true };
  state['InstHome01.Home'] = { running: true, visible: false };
  await postCmd('away', {});
  const beforeOn = launchesHome();
  await sleep(2200);
  check('on switch resumes the guard', launchesHome() > beforeOn);
  await postCmd('off', {});
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: true };
  state['InstHome01.Home'] = { running: true, visible: false };
  await postCmd('away', {});   // a pending 'away' force must NOT survive the off switch
  const beforeOff = launchesHome();
  await sleep(2200);
  check('off switch stops the guard completely', launchesHome() === beforeOff);
  check('off switch cancels pending actions', (await getLog()).off === true && (await getLog()).watching === '');
  await postCmd('on', {});     // the queued 'away' from before must not fire now either
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: false };
  state['InstHome01.Home'] = { running: true, visible: true };
  const beforeReOn = launchesHome();
  await sleep(2000);
  check('no stale pending action after re-enabling', launchesHome() === beforeReOn);

  // 6. off in the MIDDLE of a pending comeback cancels it: the watched app
  // drops to the background (comeback armed at 1.5s, would fire on a later
  // tick) and the service is switched off before that tick.
  await postCmd('watch', { app: 'com.netflix.app', shown: 'com.netflix.app' });
  state['com.netflix.app'] = { running: true, visible: false };   // backgrounded
  state['InstHome01.Home'] = { running: true, visible: false };
  await sleep(1300);                        // hiddenSince set by the 1s tick
  await postCmd('off', {});                 // switched off mid-operation
  const beforeMidOff = launchesHome();
  await sleep(2400);                        // well past the armed comeback
  check('off mid-operation cancels the pending comeback', launchesHome() === beforeMidOff);

  // 7. off while a guard sweep is in flight: 'away' forces a sweep whose
  // async callbacks land after the 'off' - they must not launch.
  await postCmd('on', {});
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: true };
  state['InstHome01.Home'] = { running: true, visible: false };
  await postCmd('away', {});
  await postCmd('off', {});                 // off lands before the sweep callbacks
  const beforeSweepOff = launchesHome();
  await sleep(2000);
  const sweepLaunches = launchesHome() - beforeSweepOff;
  check('off during an in-flight guard sweep: at most the launch already committed', sweepLaunches <= 1);
  await postCmd('on', {});
  state['com.samsung.tv.coba.newhome'] = { running: true, visible: false };
  state['InstHome01.Home'] = { running: true, visible: true };
  await postCmd('off', {});

  service.onExit();
  tv.close();

  let fail = 0;
  for (const [name, ok] of results) {
    console.log((ok ? 'PASS' : 'FAIL') + '  ' + name);
    if (!ok) fail++;
  }
  process.exit(fail ? 1 : 0);
}

function postCmd(cmd, params) {
  return new Promise((resolve) => {
    const q = Object.entries(params).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
    const req = http.get(`http://127.0.0.1:8131/${cmd}?${q}`, (res) => {
      res.resume();
      res.on('end', resolve);
    });
    req.on('error', () => resolve());
  });
}

main().catch(e => { console.error(e); process.exit(1); });
