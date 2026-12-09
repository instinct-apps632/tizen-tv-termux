// Allowlist enforcement test: simulates openApp against a battery of app
// identities, including deliberate attempts to launch forbidden apps.
// Asserts tizen.application.launch is reached ONLY for curated allowlisted apps.
'use strict';
const fs = require('fs');
const src = fs.readFileSync(__dirname + '/../homeapp/js/app.js', 'utf8');

// resolver block (KNOWN_APPS .. just before makeMonogram)
const block = src.slice(src.indexOf('var KNOWN_APPS'), src.indexOf('function makeMonogram'));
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
  // [id, tvName, expectedLaunch]
  ['3201907018807', 'App', true],            // Netflix store id
  ['org.tizen.netflix-app', 'App', true],    // Netflix tizen id
  ['9Ur5IzDKqV.TizenYouTube', 'App', true],  // YouTube
  ['org.tizen.browser', 'App', true],        // curated דפדפן
  ['3201710015037', 'App', false],           // numeric Samsung store id, unidentified
  ['com.samsung.tv.agingtest', 'App', false] // hidden diagnostic-looking id
];
// extra forbidden attempts: tv-named but unreviewed, and a direct unknown id
battery.push(['com.aov.dashboard', 'aov dashboard', false]);
battery.push(['org.tizen.aging', 'Aging Test', false]);
battery.push(['com.samsung.factory.test', 'App', false]);

battery.forEach(function (b) { appsById[b[0]] = mkApp(b[0], b[1]); });

eval(sandbox);

let fail = 0;
battery.forEach(function (b) {
  const got = launched.indexOf(b[0]) >= 0;
  const ok = got === b[2];
  if (!ok) fail++;
  console.log((ok ? 'PASS' : 'FAIL') + '  launch(' + b[0] + ') -> ' + (got ? 'LAUNCHED' : 'blocked') + ' (expected ' + (b[2] ? 'LAUNCHED' : 'blocked') + ')');
});
console.log('announcements for blocked:', announced.length === battery.filter(b=>!b[2]).length ? 'ok' : 'MISSING (' + announced.length + ')');
if (announced.length !== battery.filter(b=>!b[2]).length) fail++;
if (launched.length !== battery.filter(b=>b[2]).length) { console.log('unexpected launch count', launched); fail++; }
console.log(fail ? 'ALLOWLIST TEST FAILED' : 'all allowlist checks passed');
process.exit(fail ? 1 : 0);
