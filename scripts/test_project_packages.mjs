import assert from 'node:assert/strict';
import { activePackage, defaultActivePackageId, conditionDefaults, flooringPackageRows, conditionInput, addedWorkPackage, groupScopeByTrade, packageForTrade, packagesWith, packagesWithout, typedTradeChoice } from '../frontend/src/lib/projectPackages.js';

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
assert.equal(packageForTrade(bid, 'general'), 'flooring');
assert.equal(packageForTrade({ ...bid, work_packages: pick('flooring', 'paint') }, 'roofing'), 'flooring');
assert.equal(packageForTrade({ ...bid, legacy_defaults: true }, 'paint'), '');
console.log("New trade conditions: booked to their trade's package, else General");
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
