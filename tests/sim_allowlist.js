// Allowlist enforcement test: simulates openApp against a battery of app
// identities, including deliberate attempts to bypass the allowlist with
// lookalike ids and lookalike names. Asserts tizen.application.launch is
// reached ONLY for curated, exactly-verified apps.
'use strict';
const fs = require('fs');
const src = fs.readFileSync(__dirname + '/../homeapp/js/app.js', 'utf8');

// resolver block (KNOWN_APPS .. just before makeMonogram): exact-id table,
// knownById/knownByName, resolveName, isLaunchAllowed
const block = src.slice(src.indexOf('var KNOWN_APPS'), src.indexOf('function makeMonogram'));
// openApp function source, plus the real safeLaunch checkpoint it calls
const oaStart = src.indexOf('function openApp(id)');
const oaEnd = src.indexOf('/* ---------- actions on bar items ---------- */');
const openAppSrc = src.slice(oaStart, oaEnd);
const slStart = src.indexOf('function safeLaunch(');
const safeLaunchSrc = src.slice(slStart, src.indexOf('\n  }', slStart) + 5);

let launched = [];
let announced = [];
let appsById = {};
const sandbox = `
  var HAS_TIZEN = true;
  var launching = false;
  function bidi(n){ return String(n); }
  function announce(t){ __announced.push(t); }
  function appById(id){ return __apps[id] || null; }
  function rememberLaunched(){}
  function claimAction(){ return true; }
  function releaseAction(){}
  function askHelper(){}
  function startPageWatch(){}
  var groupReturn = false;
  function launchInGroup(id, useGroup, onLaunched){ __launched.push(id); onLaunched(); }
  ${block}
  ${safeLaunchSrc}
  ${openAppSrc}
  Object.keys(__apps).forEach(function (id) { openApp(id); });
`;
global.__launched = launched;
global.__announced = announced;
global.__apps = appsById;

function mkApp(id, name) {
  const resolved = eval(block + '; resolveName({id:' + JSON.stringify(id) + ', name:' + JSON.stringify(name) + '});');
  return { id: id, name: resolved.name, iconPath: '', generic: resolved.generic, allowed: resolved.allowed };
}

const battery = [
  // [id, tv-reported name, expectedLaunch]
  // verified: exact id match - the ONLY way anything launches
  ['3201907018807', 'App', true],            // Netflix store id
  ['org.tizen.netflix-app', 'App', true],    // Netflix tizen id
  ['111299001912', 'App', true],             // YouTube store id
  ['9Ur5IzDKqV.TizenYouTube', 'App', true],  // YouTube tizen id
  ['3201910019365', 'App', true],            // prime video store id
  ['3202010022079', 'App', true],            // browser store id
  ['org.tizen.browser', 'App', true],        // browser tizen id
  ['3201807016590', 'App', true],            // Apple TV store id
  // name match alone NEVER launches (round-3 rule):
  ['com.disney.disneyplus-prod', 'Disney+', false],
  ['com.stingtv.stingplus', 'STING+', false],
  // forbidden apps wearing the EXACT name of an approved app:
  ['com.samsung.fakeflix', 'Netflix', false],
  ['org.tizen.aging', 'YouTube', false],
  ['com.fake.browser', 'דפדפן', false],
  ['com.fake.primeclone', 'prime video', false],
  // other bypass attempts - all blocked:
  ['com.fake.netflix', 'App', false],        // known name as id substring
  ['32019070188070', 'App', false],          // known id + extra digit
  ['x3201907018807', 'App', false],          // known id with prefix
  ['com.samsung.tv.netflixsettings', 'Netflix Settings', false],
  ['com.streaming.netflixpro', 'NetFlix Pro', false],
  ['com.samsung.dashboardmax', 'Dashboard Max', false],
  ['3201710015037', 'App', false],           // numeric Samsung store id, unidentified
  ['com.samsung.tv.agingtest', 'App', false],// hidden diagnostic
  ['com.aov.dashboard', 'aov dashboard', false], // tv-named, unreviewed
  ['com.samsung.factory.test', 'App', false],
  ['com.samsung.tv.settings', 'Settings', false],
  ['com.unknown.disneyplus', 'disney+ premium', false],
];

battery.forEach(function (b) { appsById[b[0]] = mkApp(b[0], b[1]); });

eval(sandbox);

let fail = 0;
battery.forEach(function (b) {
  const got = launched.indexOf(b[0]) >= 0;
  const ok = got === b[2];
  if (!ok) fail++;
  console.log((ok ? 'PASS' : 'FAIL') + '  launch(' + b[0] + ') -> ' + (got ? 'LAUNCHED' : 'blocked') + ' (expected ' + (b[2] ? 'LAUNCHED' : 'blocked') + ')');
});
const expectedBlocked = battery.filter(b => !b[2]).length;
console.log('announcements for blocked:', announced.length === expectedBlocked ? 'ok' : 'MISSING (' + announced.length + ' of ' + expectedBlocked + ')');
if (announced.length !== expectedBlocked) fail++;
if (launched.length !== battery.filter(b => b[2]).length) { console.log('unexpected launch count', launched); fail++; }
console.log(fail ? 'ALLOWLIST TEST FAILED' : 'all allowlist checks passed');
process.exit(fail ? 1 : 0);
