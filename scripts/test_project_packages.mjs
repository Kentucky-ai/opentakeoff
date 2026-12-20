import assert from 'node:assert/strict';
import { activePackage, defaultActivePackageId, conditionDefaults, flooringPackageRows, conditionInput, addedWorkPackage, groupScopeByTrade, newConditionPackageId, packageForTrade, packagesServingTrade, packagesWith, packagesWithout, typedTradeChoice } from '../frontend/src/lib/projectPackages.js';

// Packages as the server builds them from the company's trades (project_scope.packages_for_company_trades).
const P = {
  general: { id: 'general', label: 'General', trade: 'general', suite_id: null },
  flooring: { id: 'flooring', label: 'Flooring', trade: 'flooring', suite_id: 'flooring' },
  drywall: { id: 'drywall', label: 'Drywall', trade: 'drywall', suite_id: 'drywall' },
  doors_windows: { id: 'doors_windows', label: 'Doors & Windows', trade: 'doors_windows', suite_id: 'doors_windows' },
  paint: { id: 'paint', label: 'Paint', trade: 'paint', suite_id: null },
};
const pick = (...ids) => ids.map(id => ({ ...P[id] }));
import { conditionFingerprint } from '../frontend/src/lib/dirty.js';

const mixed = pick('flooring', 'drywall', 'paint');
const sameTagPackages = [{id:'legacy',finish_tag:'CPT-1'}, {id:'east',finish_tag:'CPT-1',work_package_id:'east'},
  {id:'west',finish_tag:'CPT-1',work_package_id:'west'}, {id:'paint',finish_tag:'CPT-1',work_package_id:'east',trade:'paint'}];
assert.deepEqual(flooringPackageRows(sameTagPackages, 'east').map(row => row.id), ['east']);
assert.deepEqual(flooringPackageRows(sameTagPackages, 'east', true).map(row => row.id), ['east', 'legacy']);
assert.deepEqual(flooringPackageRows(sameTagPackages).map(row => row.id), ['legacy']);
const context = { work_packages: mixed, active_work_package_id: 'drywall', legacy_defaults: false };
assert.equal(activePackage(context).trade, 'drywall');
assert.deepEqual(conditionDefaults(context), { trade: 'drywall', work_package_id: 'drywall' });
assert.deepEqual(conditionDefaults({ ...context, active_work_package_id: 'flooring', legacy_defaults: true }),
  { trade: '', work_package_id: '' });
assert.deepEqual(conditionDefaults(null), {});
const condition = { id: 'one', finish_tag: 'A-1', trade: 'paint', measure_kind: 'area' };
assert.notEqual(conditionFingerprint({ ...condition, work_package_id: 'one' }),
  conditionFingerprint({ ...condition, work_package_id: 'two' }));
console.log('Project packages: explicit trade defaults, no inferred suite, legacy identity and ownership changes passed');

assert.equal(conditionInput(context, {suite_id:'flooring'}), null, 'explicit suite choice beats the general/default trade');
assert.deepEqual(conditionInput(context, null), {trade:'drywall',work_package_id:'drywall',measure_kind:'area',params:{},buildup:[]});
const authored = {trade:'paint',measure_kind:'area'};
assert.equal(conditionInput(context, authored), authored);

const owned = [{id:'floor',label:'Floor',trade:'flooring',scope_ownership:'owner_furnished',suite_id:'flooring'}];
const before = structuredClone(owned);
const added = addedWorkPackage(owned,{id:'ceiling',label:' Ceilings ',trade:' Ceiling ',scope_ownership:'unresolved'});
assert.deepEqual(owned,before,'adding a package never changes existing responsibilities');
assert.equal(added[1].trade,'ceiling');assert.equal(added[1].label,'Ceilings');
assert.equal(added[1].suite_id,null,'a typed trade never silently opens a specialist suite');
assert.equal(added[1].scope_ownership,'unresolved');
assert.throws(()=>addedWorkPackage(owned,{id:'floor',label:'Duplicate',trade:'paint'}));
assert.throws(()=>addedWorkPackage(owned,{label:'Missing identity',trade:'paint'}));
assert.throws(()=>addedWorkPackage(owned,{id:'empty',label:'Name',trade:' '}));
assert.throws(()=>addedWorkPackage(owned,{id:'unknown',label:'Name',trade:'paint',scope_ownership:'assumed'}));
console.log('Add package: existing ownership and suite boundaries preserved; invalid identity/responsibility refused');

// Live 2026-10-18 (Multi-Trade): General + Flooring + Drywall opened on General; the first trade suite is active.
assert.equal(defaultActivePackageId(pick('general', 'flooring', 'drywall')), 'flooring');
assert.equal(defaultActivePackageId(pick('general', 'drywall')), 'drywall');
assert.equal(defaultActivePackageId(pick('general', 'paint')), 'paint', 'the first trade of the bid, suite or not');
assert.equal(defaultActivePackageId(pick('general')), 'general', 'General alone');
// the company's primary trade wins when it is in the bid (tester 2026-12-15: a new project opened on General)
assert.equal(defaultActivePackageId(pick('general', 'flooring', 'drywall'), 'drywall'), 'drywall');
assert.equal(defaultActivePackageId(pick('general', 'flooring'), 'roofing'), 'flooring', 'a primary not in the bid is ignored');
assert.equal(defaultActivePackageId(pick('general'), ''), 'general');
console.log('New project: the first trade suite opens active');

// One Scope (2026-10-21): scope rows by trade; a trade not in the bid lands in By others.
const items = [{ id: 's1', trade: '' }, { id: 's2', trade: 'paint' }, { id: 's3', trade: 'casework' },
  { id: 's4', trade: 'flooring', work_package_id: 'flooring' }, { id: 's5', trade: 'drywall', work_package_id: 'gone' }];
const groups = groupScopeByTrade(items, pick('general', 'flooring', 'paint'));
assert.deepEqual(groups.map(g => [g.key, g.items.map(i => i.id)]),
  [['flooring', ['s1', 's4']], ['paint', ['s2']], ['__by_others', ['s3', 's5']]]);
assert.equal(groups.at(-1).inBid, false);
assert.deepEqual(groupScopeByTrade([], pick('general')), []);
console.log('Scope by trade: blank trade is flooring, a missing trade is by others');

// Adding or removing a trade is the PUT /work-packages body; the active trade moves only when it is removed.
const caps = { work_packages: pick('general', 'flooring', 'paint'), active_work_package_id: 'flooring', version: 4 };
const without = packagesWithout(caps, 'flooring');
assert.deepEqual(without.work_packages.map(p => p.id), ['general', 'paint']);
assert.equal(without.active_work_package_id, 'paint');      // the next trade of the bid takes over (2026-10-31)
assert.equal(without.base_version, 4);
assert.equal(packagesWithout(caps, 'paint').active_work_package_id, 'flooring');
assert.throws(() => packagesWithout({ ...caps, work_packages: pick('general') }, 'general'));
const withDrywall = packagesWith(caps, P.drywall);
assert.deepEqual(withDrywall.work_packages.map(p => p.id), ['general', 'flooring', 'paint', 'drywall']);
assert.equal(withDrywall.active_work_package_id, 'flooring');
assert.throws(() => packagesWith(caps, { id: 'paint-2', label: 'Paint', trade: 'paint' }), /already in this bid/);
console.log('Trades in this bid: add and remove keep the version and the active trade');

// A new trade condition books to its own trade's package, else General, else the active one (trade check 2026-10-30:
// conditions drawn while Flooring was active were booked to Flooring and never priced).
const bid = { work_packages: [...pick('general', 'flooring', 'paint', 'doors_windows'),
  { id: 'acoustical-ceiling', label: 'Acoustical ceiling', trade: 'acoustical ceiling', suite_id: null }], active_work_package_id: 'flooring' };
assert.equal(packageForTrade(bid, 'paint'), 'paint');
assert.equal(packageForTrade(bid, 'Acoustical Ceiling'), 'acoustical-ceiling');
assert.equal(packageForTrade(bid, 'doors and windows'), 'doors_windows');
assert.equal(packageForTrade(bid, 'roofing'), 'general');
assert.equal(packageForTrade(bid, 'general'), 'general');   // General is the General package, not the active trade's (trades tester 2026-12-16)
assert.equal(packageForTrade({ ...bid, work_packages: pick('flooring', 'paint') }, 'roofing'), 'flooring');
assert.equal(packageForTrade({ ...bid, legacy_defaults: true }, 'paint'), '');
assert.equal(packageForTrade({ ...bid, work_packages: pick('flooring', 'paint') }, 'general'), 'flooring');   // no General package: the active one
console.log("New trade conditions: booked to their trade's package, else General");

// The package a condition minted on the canvas is filed in (trades tester 2026-12-16: a Paint, Flooring and Doors company,
// the picker on Paint; F-1, a Flooring area of 731.59 sf, was filed in Paint's package, read "Who supplies this is not
// set" with no price box and was left out of the bid; G-1, typed General with the picker on Doors, was filed in Doors).
{
  const tested = { work_packages: pick('general', 'paint', 'flooring', 'doors_windows'), active_work_package_id: 'paint' };
  const flooring = conditionInput(tested, { suite_id: 'flooring' });       // the Add condition dialog's Flooring kind
  assert.equal(flooring, null);
  assert.equal(newConditionPackageId(tested, flooring), 'flooring', 'a Flooring condition is filed under Flooring, the trade of its type');
  assert.equal(newConditionPackageId({ ...tested, active_work_package_id: 'doors_windows' }, { trade: 'general' }), 'general', 'General goes to the General package');
  assert.equal(newConditionPackageId(tested, { trade: 'paint' }), 'paint');
  assert.equal(newConditionPackageId(tested, { trade: 'doors and windows' }), 'doors_windows');
  assert.equal(newConditionPackageId(tested, conditionInput(tested, null)), 'paint', 'a draw with no condition stays in the trade on screen');
  // two flooring packages: the active one keeps its own flooring condition
  const twoFloors = { work_packages: [...pick('general', 'flooring'), { id: 'flooring-east', label: 'Flooring east', trade: 'flooring', suite_id: 'flooring' }], active_work_package_id: 'flooring-east' };
  assert.equal(newConditionPackageId(twoFloors, conditionInput(twoFloors, { suite_id: 'flooring' })), 'flooring-east');
  // no Flooring package: General owns it (it prices), never Paint's
  assert.equal(newConditionPackageId({ ...tested, work_packages: pick('general', 'paint') }, null), 'general');
  // a trade nobody serves: the General package the project gains; a legacy project books nothing
  assert.equal(newConditionPackageId({ ...tested, work_packages: pick('paint', 'flooring') }, { trade: 'roofing' }), 'general');
  assert.equal(newConditionPackageId({ ...tested, legacy_defaults: true }, null), '');
  assert.equal(newConditionPackageId(null, null), '');
  // the canvas mints through it
  const canvas = (await import('node:fs')).readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'latin1');
  // (the mint itself, with the package set last: lib/mintCondition.js, scripts/test_mint_condition_package.mjs)
  assert.match(canvas, /const packageFor = mintPackageFor\(capabilities, generic\);/);
  assert.match(canvas, /const c = mintedCondition\(\{ id: uid\("cnd"\), tag, capabilities, generic, si,/);
  assert.doesNotMatch(canvas, /work_package_id: defaults\.work_package_id/);
  // the General package's toast reads as project costs, and a 409 (the condition's save already gave the project General
  // on the server, project_scope.gain_general_package) re-reads the packages instead of an error
  assert.match(canvas, /general \? tx\("Added a General work package for this project's own costs\."\)/);
  assert.match(canvas, /if \(e\?\.status === 409\) \{ refreshCapabilities\(\); return; \}/);
}
// a company with no General trade (Paint, Flooring, Doors): G-1, General with the picker on Doors, listed under Doors on the
// canvas and only on the Doors tab of the Estimate while the CSV said General (coordinator live check of 21de6f280). The
// project gains a General package, as it does for a trade nobody serves, and G-1 is filed there.
{
  const noGeneral = { work_packages: pick('paint', 'flooring', 'doors_windows'), active_work_package_id: 'doors_windows' };
  const gained = packagesServingTrade(noGeneral, 'general');
  assert.deepEqual(gained?.map((p) => p.id), ['paint', 'flooring', 'doors_windows', 'general'], 'a General condition makes the project gain General');
  assert.equal(gained.at(-1).trade, 'general');
  assert.equal(newConditionPackageId(noGeneral, { trade: 'general' }), 'general', 'never Doors');
  assert.equal(newConditionPackageId(noGeneral, conditionInput(noGeneral, null)), 'doors_windows', 'a draw with no condition stays on Doors');
  assert.equal(packagesServingTrade({ ...noGeneral, work_packages: pick('general', 'doors_windows') }, 'general'), null, 'General already there');
  assert.equal(packagesServingTrade({ ...noGeneral, legacy_defaults: true }, 'general'), null);
  // filed there, the canvas rail and the Estimate both put G-1 under General (a tab of its own)
  const { tradeKeyOf } = await import('../frontend/src/lib/conditionTrades.js');
  const { estimateView } = await import('../frontend/src/lib/estimateView.js');
  const g1 = { id: 'g1', finish_tag: 'G-1', trade: 'general', work_package_id: newConditionPackageId(noGeneral, { trade: 'general' }) };
  assert.equal(tradeKeyOf(g1, noGeneral.work_packages), 'general', 'before the package arrives');
  assert.equal(tradeKeyOf(g1, gained), 'general');
  const view = estimateView({ lines: [{ id: 'EL-1', scope_item_ref: 's-g1', item: 'Fictional cleanup', qty: 1 }] },
    { scope_items: [{ id: 's-g1', finish_tag: 'G-1', trade: 'general', work_package_id: g1.work_package_id }] }, { work_packages: gained });
  assert.deepEqual(view.packages, [{ id: 'general', label: 'General' }]);
}
console.log('New conditions: filed under the trade of their type, General under General');
// Scope tab: an item booked to another trade's package shows under its own trade, else General (as it prices)
const misbooked = groupScopeByTrade([{ id: 'act', trade: 'acoustical ceiling', work_package_id: 'flooring' },
  { id: 'roof', trade: 'roofing', work_package_id: 'flooring' }, { id: 'cpt', trade: '', work_package_id: 'flooring' }], bid.work_packages);
assert.deepEqual(misbooked.map(g => [g.key, g.items.map(i => i.id)]), [['general', ['roof']], ['flooring', ['cpt']], ['acoustical-ceiling', ['act']]]);
console.log('Scope by trade: a misbooked trade item groups under its own trade');

// a typed trade is the catalog trade it names (concrete trade check 2026-11-21): label, id or alias, any case
{
  const catalog = [{ id: 'concrete', label: 'Concrete', trade: 'concrete', package: 'concrete', aliases: ['cast in place concrete', 'flatwork', 'rebar', 'foundations'] },
    { id: 'doors and windows', label: 'Doors & windows', trade: 'doors_windows', package: 'doors_windows', aliases: ['doors'] }];
  const choices = [{ id: 'concrete', label: 'Concrete', trade: 'concrete', suite_id: null }, { id: 'doors_windows', label: 'Doors & windows', trade: 'doors_windows', suite_id: 'doors_windows' }];
  for (const typed of ['concrete', 'Concrete', ' CONCRETE ', 'flatwork', 'Rebar', 'Cast-in-place concrete']) assert.equal(typedTradeChoice(typed, catalog, choices), choices[0], typed);
  assert.equal(typedTradeChoice('doors & windows', catalog, choices), choices[1]);
  assert.equal(typedTradeChoice('pool plaster', catalog, choices), null);   // not in the catalog: a package of its own
  assert.equal(typedTradeChoice('concrete', undefined, choices), null);     // no catalog yet: the old behaviour
}
