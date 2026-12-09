// Allowlist enforcement test: simulates openApp against a battery of app
// identities, including deliberate attempts to bypass the allowlist with
// lookalike ids and lookalike names. Asserts tizen.application.launch is
// reached ONLY for curated, exactly-verified apps.
'use strict';
const fs = require('fs');
const src = fs.readFileSync(__dirname + '/../homeapp/js/app.js', 'utf8');

// two slices: the reviewed shortcut id lists, then the resolver block
// (KNOWN_APPS, knownApp/resolveName, SHORTCUT_IDS, isLaunchAllowed)
const shortcuts = src.slice(src.indexOf('var SETTINGS_IDS'), src.indexOf('var BRAND_COLORS'));
const block = shortcuts + src.slice(src.indexOf('var KNOWN_APPS'), src.indexOf('function makeMonogram'));
// openApp function source
const oaStart = src.indexOf('function openApp(id)');
const oaEnd = src.indexOf('/* ניסיון פתיחה לפי רשימת מועמדים');
const openAppSrc = src.slice(oaStart, oaEnd);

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
  function askHelper(){}
  function startPageWatch(){}
  function launchInGroup(id){ __launched.push(id); }
  ${block}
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
  // verified: exact id match
  ['3201907018807', 'App', true],            // Netflix store id
  ['org.tizen.netflix-app', 'App', true],    // Netflix tizen id
  ['9Ur5IzDKqV.TizenYouTube', 'App', true],  // YouTube tizen id
  ['3202010022079', 'App', true],            // browser store id
  ['org.tizen.browser', 'App', true],        // browser tizen id
  // verified: exact whole-name match
  ['com.disney.disneyplus-prod', 'Disney+', true],
  ['com.stingtv.stingplus', 'STING+', true],
  // bypass attempts - all must be BLOCKED:
  ['com.fake.netflix', 'App', false],        // known name as id substring
  ['32019070188070', 'App', false],          // known id + extra digit
  ['x3201907018807', 'App', false],          // known id with prefix
  ['com.samsung.tv.netflixsettings', 'Netflix Settings', false], // name + suffix
  ['com.streaming.netflixpro', 'NetFlix Pro', false],            // name + suffix, mixed case
  ['com.samsung.dashboardmax', 'Dashboard Max', false],          // contains "Max"
  ['3201710015037', 'App', false],           // numeric Samsung store id, unidentified
  ['com.samsung.tv.agingtest', 'App', false],// hidden diagnostic
  ['com.aov.dashboard', 'aov dashboard', false], // tv-named, unreviewed
  ['org.tizen.aging', 'Aging Test', false],
  ['com.samsung.factory.test', 'App', false],
  ['com.samsung.tv.settings', 'Settings', false], // name alone never whitelists
  ['com.unknown.disneyplus', 'disney+ premium', false], // known name + suffix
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
