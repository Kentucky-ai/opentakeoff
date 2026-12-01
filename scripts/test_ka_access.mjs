// Node tests for lib/kaAccess.js — who may ADD a Kentucky AI paid feature. Every team member uses what the company has;
// only the "Add …" action greys out, and only when signed in with can_add_features false.
// Run: node scripts/test_ka_access.mjs   — exits non-zero on any failure.
import { ASK_OWNER, addFeatureAction, canAddFeatures, hostedModelsReady, marketplacePath } from "../frontend/src/lib/kaAccess.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

const out = { signed_in: false, features: {}, add_urls: {} };
const owner = { signed_in: true, can_add_features: true, features: { hosted_models: false }, add_urls: { hosted_models: "https://example.test/add/models" } };
const member = { ...owner, can_add_features: false };

console.log("can_add_features gating");
{
  ok(canAddFeatures(out) === true, "signed out is not 'not allowed' — its action is sign-in");
  const so = addFeatureAction(out, "hosted_models");
  ok(so.kind === "sign_in" && !so.disabled, "signed out keeps Sign in with Kentucky AI", J(so));

  const a = addFeatureAction(owner, "hosted_models");
  ok(a.kind === "add" && !a.disabled && a.href === "/marketplace?want=models&feature=hosted_models", "an allowed person opens the Marketplace at the item", J(a));

  const m = addFeatureAction(member, "hosted_models");
  ok(m.kind === "add" && m.disabled && !m.href && m.title === ASK_OWNER, "a member who can't add sees it greyed out with the reason", J(m));

  const fromAccount = { signed_in: true, account: { can_add_features: false }, add_urls: {} };
  ok(canAddFeatures(fromAccount) === false, "account.can_add_features is read when the top-level flag is absent");
  ok(canAddFeatures({ signed_in: true, can_add_features: true, account: { can_add_features: false } }) === true, "the top-level flag wins");
  ok(canAddFeatures({ signed_in: true }) === true, "an older answer without the flag does not grey anything out");

  ok(marketplacePath("plan_indexer") === "/marketplace?want=plan-indexer&feature=plan_indexer" && marketplacePath("nope") === "/marketplace",
    "each feature maps to its Marketplace item");
}

console.log("job-mail ingestion");
{
  const mail = addFeatureAction(owner, "mail_ingestion");
  ok(mail.kind === "add" && !mail.disabled && mail.href === "/marketplace?want=mail-ingestion&feature=mail_ingestion", "job-mail ingestion opens its Marketplace item", J(mail));
  ok(addFeatureAction(member, "mail_ingestion").disabled && addFeatureAction(member, "mail_ingestion").title === ASK_OWNER, "greyed out for a member who can't add");
  ok(addFeatureAction(out, "mail_ingestion").kind === "sign_in", "signed out offers the sign-in");
  ok(marketplacePath("company_inbox") === "/marketplace", "there is no company inbox item");
}

console.log("using a feature is never gated by can_add_features");
{
  ok(hostedModelsReady({ ...member, features: { hosted_models: true } }) === true, "a member uses the models the company has");
  ok(hostedModelsReady(owner) === false && hostedModelsReady(null) === false, "no hosted models → not ready");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
