# In-app marketplace upgrade: audit, five directions, plan

> **Decision (founder): direction A, Stack Shelf, is built for real.** See section 9. The dev-only lab described in sections 3 to 8
> was deleted once A shipped; its scenes remain here as screenshots. B, C, D and E are not built.

Scope: the OpenTakeoff app side only (framing of the Marketplace tab, first run, empty states, the moment a stack is offered,
how added items become usable, in-app billing). The platform's Explore models and My models pages are the sibling chat's
(`claude/mkt-web-ui`). Nothing here touches the takeoff canvas.

Constraints taken as given (founder, already decided): app mode stays (no native marketplace rebuild); adding from the
marketplace and the stack sync keep working untouched; the tab must not flicker when switching; new offerings appear without
an app update; billing can be set up in the app; it must look enterprise-grade; the free app has no indexing without the paid
Plan Indexer.

How this was made: the browser build of the app and backend were run locally against the repo's fake Kentucky AI platform
(`backend/tests/fake_ka_platform.py`), and Playwright captured today's screens. Prototypes are in
`frontend/src/dev/marketplaceLab/`, compiled only with `VITE_MKT_LAB=1` (verified: a normal `npm run build` has no Lab chunk),
reachable at `/dev/marketplace/<a-e>?s=<scene>`. Every name, price of a model and card number in them is fictional. The
Plan Indexer prices ($0.05 a drawing page, $0.03 a spec page, $2 minimum per upload) are the real ones from the brief.
The fake platform's portal is a stand-in, so the real Explore/My models pages are not in any screenshot; prototypes draw a
placeholder pane where the real one sits.

## 1. Audit: what is weak today

Screenshots: `screenshots/today/`.

| # | Finding | Evidence |
|---|---|---|
| 1 | **The Marketplace tab is a blank frame around someone else's page.** The app contributes a Back/Reload bar and nothing else: no recommendation, no price for *your* plans, no "what do I buy first". Everything depends on what the pane shows. | `today/signed_marketplace.png`, `pages/Marketplace.jsx` |
| 2 | **First launch asks for an account and then stops.** The welcome dialog ends at sign-in. Nothing says what the next useful thing is, and the app lands on "Pat, start your first project". | `today/home.png`, `today/signed_projects.png` |
| 3 | **The moment of need is the weakest screen.** After uploading a plan set the page shows a ghosted "Add Plan Indexer" button and a card saying "Named by file and page · add the Plan Ind…" (truncated). A half-filled "First: read the plan set" row claims "Every page indexed" while nothing is. No price, no stack, no one-click. | `today/signed_project_after_upload.png` |
| 4 | **Setup > Services explains instead of offering.** A paragraph of prices and a text link "See it in the Marketplace". No button, no estimate. | `today/signed_setup_services.png` |
| 5 | **There is no model picker where models are used.** The Assistant has none; choosing a model is a `<select>` in Settings > Account & AI, listing only models already on the account. A new model is invisible until you go looking. | `today/signed_settings_ai.png`, `AccountAiTab.jsx` `AiModel` |
| 6 | **"Added" has no ceremony.** The app learns of an add by polling every 5 s while the pane is open (`Marketplace.jsx`); nothing in the app says "this just turned on, here is where". |
| 7 | **No billing in the app.** Card setup exists only as the platform's `/ka/billing/` page inside the pane (it works, including 3-D Secure, per `e2e/account-marketplace.mjs` 5b) but nothing in the app leads there at the moment payment is needed, and no spend is visible. |
| 8 | **Bundles do not exist.** The founder's "DeepSeek Fast + Indexer for most balanced results" is two separate adds on two separate pages. |

What already works and must be kept: the pane stays mounted so tab switches do not flicker (`PANE` module state, `portal.rs`
hide/show); the 5 s `refreshNow` after anything changes; `can_add_features` greying "Add" for members; the closed-Marketplace
gate (`useMarketplaceOpen`); 402 `paid_feature_locked` never degrading silently.

## 2. Research: how other tools do discovery and activation

| Product | What it does | Lesson for us | Source |
|---|---|---|---|
| **Cursor** | The model picker is in the composer; "Auto" routes for you with an "Optimize for" mode (Cost / Balance / Intelligence); choosing a model manually bills at that model's list price. | A named *mode* beats a list of models for most people; keep the manual list one click away. Stack = mode. | [Models & Pricing](https://cursor.com/docs/pricing), [Cursor Router](https://cursor.com/docs/cursor-router) |
| **VS Code** | The *project* recommends extensions (`.vscode/extensions.json`); users see "Workspace recommendations" and install all in one action. | Recommend from context (this project's plans), not from a catalogue. One action installs the set. | [Recommending extensions (dev.to walk-through)](https://dev.to/spboyer/recommending-vscode-extensions-within-your-open-source-projects-5167) |
| **Raycast** | In-app Store: open an extension, press Enter, it is "added instantly, ready to use from Root Search". Monthly highlights of three extensions. | Install and *use* are the same gesture; a short curated highlight beats a long grid. | [Raycast manual: Store](https://manual.raycast.com/store), [Install an extension](https://developers.raycast.com/basics/install-an-extension) |
| **Figma** | Plugins run from a Resources panel with Recents, Suggested and a search, inside the editor; "Run" is the primary button on the detail modal. | Suggested + Recent inside the tool; run immediately. | [Figma Help: use plugins](https://help.figma.com/hc/en-us/articles/360042532714) |
| **Notion AI** | Everyone gets a number of complimentary AI responses; at the limit the message names the plan that is needed; only the owner can upgrade. | Let people feel it first where possible; say who can approve. (We cannot give free indexing, so we give a *price* and a preview instead.) | [Complimentary AI responses](https://www.notion.com/help/complimentary-ai-responses) |
| **Adobe Firefly / Photoshop** | A credits balance widget in the app; at the monthly limit the app offers add-on credits in place; "Adobe will not charge you for additional credits unless you decide to buy more". | Show a balance, offer the top-up at the point of use, state plainly that nothing is charged without a decision. Complaints are about surprise pop-ups and mid-task cut-offs, so no modals at random. | [Generative credits access and use](https://helpx.adobe.com/photoshop/using/generative-credits-access-and-use.html), [PetaPixel on the pop-up](https://petapixel.com/2025/06/24/adobe-is-now-tracking-generative-credit-use-what-you-need-to-know) |
| **Procore** | Apps are installed by a company admin from the Marketplace, started from inside Procore (Admin > App Management > Install App), company-wide. | Admin-gated install is normal; start inside the app and say who can do it. We already model this (`can_add_features`). | [Install an App from the Procore Marketplace](https://support.procore.com/products/online/user-guide/company-level/admin/tutorials/install-app-from-marketplace) |
| **Togal.AI** (competitor) | Subscription per user, about $299 a month on its public pricing page; also sells done-for-you takeoff. No pay-as-you-go. | Our pay-per-set price is a real differentiator; the app should show it per upload, in dollars, before anything runs. Prices vary by source, check before quoting. | [Togal pricing](https://togal.ai/pricing) |
| **Bluebeam** | Searched, no first-party in-app marketplace page found; its Procore integration is installed from Procore's Marketplace. Not used as a pattern. | n/a | [Procore: Bluebeam integration](https://v2.support.procore.com/en-ca/product-manuals/bluebeam/tutorials/bluebeam-overview-tutorial) |

Not done: the research chat's `docs/marketplace-upgrade/RESEARCH.md` is in another repository this session is not attached to,
so it was not read. Reconcile when both branches meet.

## 3. The five directions

All five share: one **featured stack** ("Balanced": DeepSeek V4.1 Flash (Fast) + Plan Indexer) whose price is computed from
the person's own upload (`indexCents`: 5¢ / 3¢ / $2 minimum); one **billing sheet** (card on file, shown from the platform's
billing page, never typed into the app); and one **"what just turned on" receipt** listing each unlocked capability with a
link to where it lives. They differ in *where the person meets them*.

### A. Stack Shelf (frame the tab)

The Marketplace tab keeps the portal pane exactly as it is, but the app puts a native hero band above it: the featured stack,
what is in it, the price for this person's set, one button. After adding, the hero is replaced by a slim "Using the Balanced
stack" band and the receipt. Other stacks are three compact cards.

| Scene | Screenshot |
|---|---|
| Shelf, nothing added | ![A shelf](screenshots/a-shelf.png) |
| Card on file | ![A billing](screenshots/a-billing.png) |
| Using now | ![A using](screenshots/a-using.png) |

- First launch to first indexed set: sign in > Marketplace (hero) > Add > card > New project > drop plans > indexing starts
  (auto, because the stack is on). Decisions: 3 (add, card, upload) plus the manual navigation to Marketplace.
- Newly added becomes usable: the band flips to "Using", the receipt lists Assistant / Schedules / Find more doors with links.
- **Pros:** smallest change, zero risk to the add flow and the flicker fix (the pane is untouched, the hero is above it);
  works with no platform changes (the built-in stack is enough); good home for "compare stacks".
- **Cons:** relies on the person *going to the tab*; the moment of need (an upload) is still unserved; a hero over a pane
  means less pane height.
- **Effort:** S (about 3 days). **Risk:** low. The pane rect observer already follows layout changes; verify it with the
  taller header (desktop `portal.rs` bounds) and that hero show/hide never re-navigates the pane.

### B. At the moment (offer where the need is) — recommended

No trip to the Marketplace. Right after plans are uploaded, the project's Documents page shows a callout: "Index this set
with the Balanced stack · $7.80 once, for this upload", the two items, one primary button, "Not now". First time only, a card
sheet appears in the flow. Then a progress bar, then the same page shows named sheets, the schedules found, and the receipt.

| Scene | Screenshot |
|---|---|
| Plans just uploaded | ![B offer](screenshots/b-offer.png) |
| First time: card | ![B billing](screenshots/b-billing.png) |
| Indexing | ![B indexing](screenshots/b-indexing.png) |
| Done, unlocked | ![B done](screenshots/b-done.png) |

- First launch to first indexed set: sign in > New project > drop plans > **Index with Balanced** > card (once) > done.
  Decisions: 2 (the button, the card). It replaces today's ghost "Add Plan Indexer".
- Newly added becomes usable: the project page itself changes (sheets named, chip "204 pages read · 23 schedules"), a toast
  names the first useful thing ("Schedules found on 9 sheets. Open the finish schedule."), and the Assistant's model is set
  by the stack so the next question just works.
- **Pros:** the strongest activation: the offer is for *this* set at *this* price at the instant the need exists (the
  VS Code and Adobe lessons); fewest clicks; nothing to learn; members who cannot add see "Ask <owner>" in the same place.
- **Cons:** needs a price quote from page counts (the app knows page counts free) and a one-call "add this stack" from the
  platform; the offer must never feel like a nag (shown once per upload, "Not now" remembered per project).
- **Effort:** M (about 2 weeks including the platform calls). **Risk:** medium. Charge surprise: always show the quote and
  say nothing is charged until the button. Edge cases: a very large upload (quote > a cap, confirm), a set already indexed
  (no offer), several files in one upload (one quote per upload because the $2 minimum is per upload).

### C. Guided start (first-launch flow)

Replaces "welcome dialog, then nothing" with a four-step flow: choose how plans are read (Balanced pre-selected), card, drop
plans, ready. One decision per screen, progress bar on top, skippable at every step ("Skip, I'll measure by hand"), reopenable
from the empty Projects page.

| Scene | Screenshot |
|---|---|
| 1 Choose | ![C choose](screenshots/c-choose.png) |
| 2 Card | ![C card](screenshots/c-card.png) |
| 3 Drop plans | ![C drop](screenshots/c-drop.png) |
| 4 Ready | ![C ready](screenshots/c-ready.png) |

- First launch to first indexed set: 4 screens, 3 button presses (Continue with Balanced, Save card, Index it).
- Newly added becomes usable: the last screen is the receipt with the live progress bar above it.
- **Pros:** the best first impression; the founder's "use it immediately without thinking" in its purest form; the right
  home for the billing setup.
- **Cons:** only serves first launch; people who skip never see it again except the Projects empty state; asks for a card
  *before* showing the person their own price (less honest than B, where the quote comes first). A card before value is
  where Adobe-style pop-up complaints come from.
- **Effort:** M. **Risk:** medium: it sits on top of the required sign-in dialog (`FirstRunAccount.jsx`) and must not
  appear on task pages (`TASK_PAGE`); desktop first-run is a different window state than a browser's.

### D. Stack dock (a persistent control)

A single chip in the top bar, like Cursor's model picker: "Choose a stack" (pulsing softly, no animation under
reduced-motion) when none is on; "Balanced · DeepSeek Fast + Indexer" when on. The popover lists stacks, this month's spend
against a limit the person set, and Switch is one click.

| Scene | Screenshot |
|---|---|
| No stack yet | ![D none](screenshots/d-none.png) |
| Popover open | ![D open](screenshots/d-open.png) |
| On, switched | ![D on](screenshots/d-on.png) |
| Spend and switch | ![D spend](screenshots/d-spend.png) |

- First launch to first indexed set: sign in > chip > Add and use > card > upload (auto-index). 3 decisions.
- Newly added becomes usable: the chip changes, a toast says what is on, the project chip reads "Indexed with Balanced".
- **Pros:** always visible, answers "what am I paying for and how much so far"; the right long-term control for switching
  and spend; reads as enterprise.
- **Cons:** a permanent top-bar element that most people look at twice a month; it does not make the *first* decision for
  anyone; needs spend and a limit from the platform that does not exist yet.
- **Effort:** M-L. **Risk:** medium: the top bar is shared chrome (`Shell.jsx`); the spend cap is a real platform feature.

### E. Assistant-led (offer inside the conversation)

The Assistant, asked a question it cannot answer, says so and offers the stack as an inline card. Its composer gets a model
picker listing models on the account and, below, models that can be added ("Add and use"). After adding, the picker row and
the answer carry a NEW badge and the question is answered.

| Scene | Screenshot |
|---|---|
| Asked, no stack | ![E ask](screenshots/e-ask.png) |
| Picker with addable | ![E picker](screenshots/e-picker.png) |
| Added, answered | ![E answer](screenshots/e-answer.png) |

- First launch to first indexed set: not the primary path (the Assistant is not the first thing people open). Open the
  Assistant, ask, Add and ask again, card.
- Newly added becomes usable: the most visible of the five: the new model is selected and answers the same question.
- **Pros:** teaches what the stack is *for* by using it; fixes finding #5; a model picker is something people expect.
- **Cons:** the Assistant answering "I can't" and selling is the easiest to read as a nag; it only reaches people who open
  the Assistant; pairing a model with an indexer in a *model* picker blurs the stack idea.
- **Effort:** M. **Risk:** medium: the Assistant is the busiest surface (`assistant/Assistant.jsx`, `Turn.jsx`).

### Comparison

| | A Shelf | B Moment | C Guided | D Dock | E Assistant |
|---|---|---|---|---|---|
| Decisions to first indexed set | 3 + navigate | **2** | 3 | 3 | 3 |
| Serves the moment of need | no | **yes** | no | partly | partly |
| First-launch impression | low | medium | **high** | low | low |
| Long-term (switch, spend) | medium | low | low | **high** | medium |
| Effort | **S** | M | M | M-L | M |
| Risk to add flow / flicker | **lowest** | low | low | low | low |

## 4. Recommendation

**Build B, open it with C's first screen, and ship A's "Using" band and D's chip after.** Concretely, in this order:

1. **B is the product**: the offer on the upload moment, priced for the set. It is the only direction that puts the right
   action in front of the person at the instant they need it, and it removes the most steps. Everything else makes B easier to
   reach or easier to live with.
2. **C's choose + card screens are B's first-time path**, not a separate flow: the first time a person uploads, B's card
   sheet is C's step 2. A separate first-launch wizard is not needed on top of it (it would ask for a card before showing
   the price). The empty Projects page gets one line pointing at upload, and the sign-in dialog stays as it is.
3. **A's slim "Using" band plus a one-line "Start with Balanced" strip** above the pane: cheap, and it covers people who
   do go to the Marketplace tab. Keep the pane untouched.
4. **D's dock** once the platform can report spend; **E's picker** as a later addition to the Assistant composer.

Why not only A: it only helps people who already went looking. Why not only C: it asks for a card first and never sees an
upload. Why not D or E first: they are control surfaces for people who already bought.

## 5. Build plan (B first)

### What it needs from the platform (coordinate with `claude/mkt-web-ui`)

All are additive; none changes an existing call, so the stack sync and the add flow stay as they are.

| # | Platform item | Used for | If it is late |
|---|---|---|---|
| P1 | `GET /api/ka/app/stacks/` -> `{stacks:[{id,name,tagline,featured,badge,sort,items:[{id,kind,name,note,page_url}],unlocks:[]}]}` | The catalogue. New or changed stacks appear with no app update. | The app already serves a built-in Balanced stack (`backend/ka_stacks.py`); only the *item ids* in it must match the platform's model and extension ids. |
| P2 | `POST /api/ka/app/stacks/<id>/add/` (idempotent; adds every item; needs `can_add_paid`; 402 `card_required` if no card) | "Add and use" in one call. | Fall back to adding the Plan Indexer and the model with two existing add calls; slower and not atomic. |
| P3 | `POST /api/ka/app/quote/` `{drawing_pages, spec_pages}` -> `{cents, lines[]}` | The exact price shown before anything runs, so the app never duplicates pricing rules. | Compute in the app (as the prototypes do); wrong the day prices change. |
| P4 | `GET /api/ka/app/billing/` -> `{card_on_file, brand, last4, month_to_date_cents, limit_cents}` and a billing-setup page `/ka/billing/setup/?app=opentakeoff&return=<app path>` that returns to the app when the card is saved | The in-app card step, and later the dock's spend meter. | Open the existing `/ka/billing/` in the pane and poll the account (works today). |
| P5 | Portal deep link `?stack=<id>` in app mode: Explore models highlights the featured stack at the top | The same featured stack on the web and in the app, one source of truth. | The app's own hero (A) covers it. |
| P6 | Explore/My models rows carry `stack_ids` so a model's page can say "Part of Balanced" | Consistency between pages. | None needed. |

Ask the web branch to share its stack/featured data shape so P1 and the Explore page read the same rows.

### Steps in this repository

1. **Catalogue (done in this branch).** `backend/ka_stacks.py` (clean + order + `active`), `GET /api/marketplace/stacks` in
   `ka_account_api.py` (platform catalogue, else built-in; never an error), tests `backend/tests/test_ka_stacks.py`.
2. **Quote.** `GET /api/marketplace/quote?project=<id>`: the backend already knows page counts of an upload; returns
   `{cents, drawing_pages, spec_pages, minimum_applied}` from P3 (fallback local). Unit-test the $2 minimum, zero pages,
   drawings-only, specs-only.
3. **Stack add.** `POST /api/marketplace/stacks/<id>/add`: calls P2, then `kentucky_link.refresh()` so the add is visible at
   once; on success also sets the Assistant's model to the stack's model (`provider_settings`, only if none is chosen).
   Respect `can_add_features`; map 402 `card_required` to the billing step.
4. **Frontend primitives** (`frontend/src/components/market/`): `StackOffer` (the callout), `BillingStep` (pane at P4's setup page
   in a modal; reuse `lib/portal.js` helpers and the `modalOpen` hide logic so the desktop child webview hides under it),
   `UnlockedReceipt`, `useStacks()` (one shared fetch like `useKentuckyExtensions`). Every string through `tx()`, then
   `node scripts/i18n_catalog.mjs` for en/es/fr.
5. **Mount B.** Replace the ghost `AddFeatureAction` in the locked Plan Index chip / project overview with `StackOffer` when
   `indexerLocked` and the Marketplace is open; "Not now" is remembered per project in local state. Leave 402 handling
   (`PaidFeatureLocked`) unchanged for every other surface.
6. **After-add ceremony.** On success: toast, the project's index chip flips (the existing `PlanIndexChip` status already
   follows the index job), the Assistant composer shows the model, the receipt links go to real routes.
7. **A band.** `Marketplace.jsx`: a slim `StackStrip` above `.mk-body`. The pane's box is observed (`ResizeObserver` +
   `rectParams`), so it shrinks without re-navigating; add an e2e that visits the tab, leaves, returns and asserts no
   navigation (the flicker regression).
8. **Setup > Services** row becomes a button ("Index with Balanced") instead of a paragraph.
9. **Phase 2:** D's dock (needs P4 spend and a limit), E's picker, and the first-launch empty state line.
10. **Remove the lab** from the release path: it is already absent from a normal build; keep it for design review until
    phase 2 ships, then delete `frontend/src/dev/marketplaceLab`.

### Rules to keep

- Closed Marketplace (`useMarketplaceOpen`) means no offer anywhere; a member who cannot add sees the disabled "Ask <owner>".
- Never charge without the visible quote and the button; never degrade silently (402 stays 402).
- No card fields in the app: the card form is the platform's billing page (Stripe), shown in the pane.
- No prices, ids or hosts for models hard-coded beyond the built-in fallback; the catalogue is the platform's.
- Do not touch the takeoff canvas.

## 6. Test plan

- **Backend (pytest):** `test_ka_stacks.py` (written: cleaning, ordering, garbage, active mark, built-in fallback, platform
  catalogue, old platform without the endpoint); add: quote ($2 minimum, zero pages, mixed), stack add (idempotent, `card_required`
  402, member without `can_add_paid` refused, closed Marketplace refused), assistant model set only when none chosen.
  Existing suites to keep green: `test_portal_api.py`, `test_ka_account.py`, `test_marketplace_closed.py`, `test_kentucky_ai.py`.
- **Node:** `scripts/test_portal_pane.mjs`, `scripts/test_ka_access.mjs` (unchanged and passing); add a pure test for the
  quote formatting and the stack ordering helper.
- **i18n:** `node scripts/i18n_catalog.mjs --check` (en/es/fr complete; run after step 4).
- **E2E (Playwright, fake platform extended with `/app/stacks/`, `/app/quote/`, billing):** (1) upload, offer shows the
  quote, button, card (stand-in), indexing, receipt links; (2) a member without add rights sees "Ask owner", no button;
  (3) Marketplace closed shows nothing; (4) Marketplace tab away and back does not reload the pane (flicker); (5) an add done
  *in the portal* (not the app) still unlocks features within the 5 s refresh; (6) offline and unreachable platform show the
  built-in stack and an honest "can't reach Kentucky AI" rather than a dead button.
- **Visual:** the lab scenes double as screenshot baselines; add axe (`e2e/a11y-axe.mjs`) over the offer, the card sheet
  and the receipt; check dark mode and 320 px width.
- **Manual desktop:** the child webview hides under the billing sheet and returns at the right place on macOS and Windows.

## 7. Open questions for the founder

1. Is "Balanced" exactly DeepSeek V4.1 Flash (Fast) + Plan Indexer, and are Economy, Max accuracy and Team the right other
   three? (The prototypes assume so; model prices in them are placeholders.)
2. A monthly spend limit (D) is a real feature with real consequences; is it wanted at launch or later?
3. May the app set the Assistant's model automatically when a stack is added, if none was chosen?

## 8. What is in this branch

- `docs/marketplace-upgrade/APP_PLAN.md` (this file) and `screenshots/` (`today/` and the 20 prototype scenes `a-*` to `e-*`).
- `frontend/src/dev/marketplaceLab/` (prototypes, dev-only, flag `VITE_MKT_LAB=1`) and the guarded route in `frontend/src/main.jsx`.
- `backend/ka_stacks.py`, `GET /api/marketplace/stacks`, `backend/tests/test_ka_stacks.py`.

Run the prototypes: `cd frontend && VITE_MKT_LAB=1 npm run build`, start the backend as in the README, open
`/dev/marketplace/b?s=offer` (add `&bare=1` to hide the scene bar).

## 9. Built: the Stack Shelf (production)

Screenshots: `screenshots/shelf/` (real app, fake platform): `1-offer-light`, `2-offer-dark`, `3-card-step`, `3b-card-step-billing-page`,
`4-using-just-added`, `4b-using-dark`, `5-using-other-stacks`, `6-member-cannot-add`, `7-offer-es`, `7-offer-fr`.

| Piece | Where |
|---|---|
| The band, above the pane for every signed-in person (no flag) | `frontend/src/components/market/StackShelf.jsx`, mounted in `pages/Marketplace.jsx` between the toolbar and `.mk-body`; `styles/stackShelf.css` |
| Decisions as pure functions | `frontend/src/lib/stacks.js` (`shelfMode`, `addStep`, price words), `scripts/test_stack_shelf.mjs` |
| Catalogue from the platform, in its published shape (`WEB_PLAN.md` section 12, keyed by `key`; llm items by `slug`) with the built-in Balanced fallback | `backend/ka_stacks.py`, `GET /api/marketplace/stacks` |
| One-click add of a whole stack (idempotent), 403 / 402 / 400 in plain words, then `kentucky_link.refresh()` | `POST /api/marketplace/stacks/{key}/add` -> platform `POST /api/ka/app/stacks/<key>/add/` |
| Fake platform serves the same endpoints (off by default) | `backend/tests/fake_ka_platform.py` (`/__test/stacks?on=1&card=0`) |
| Tests | `backend/tests/test_ka_stacks.py` (13), `scripts/test_stack_shelf.mjs`, `e2e/stack-shelf.mjs` |

Behaviour:

- **Offer** (no stack on): the platform's stacks side by side in its order, the recommended one first and primary. Each card: name,
  badge, the items, the platform's tagline, **"about $4.36 for a typical bid package"** (the platform's job estimate, labelled as an estimate)
  and one Add button. A footer line states the Indexer's own prices from the platform's item: 5¢ a drawing page, 3¢ a spec page,
  $2 minimum per upload once at least one page is indexed. Copy says "Most capable", never "Most accurate".
- **No card**: Add shows an in-band card step ("Add a card to start Balanced"). Its button opens Kentucky AI's billing page in the pane below
  (the existing `openPortal`); the shelf asks again every 3 s and **finishes the add by itself the moment the card is on file**. Nothing is
  added before. If the platform does not say, Add is tried and a 402 `card_required` opens the same step.
- **Using**: one slim line, "Balanced is on. Turned on just now:" then the items and what they unlocked (Assistant, Schedules, Find more
  doors, Search across the set, Shared projects: words the app owns, derived from the items). "Other stacks" opens the rest; the x dismisses it
  (remembered per stack). Once dismissed, or when signed out or the platform lists nothing, the shelf is not there at all.
- **Collapsible** ("Hide"), remembered. A member who may not add sees disabled buttons and "Ask your company owner to add this".
- **Unchanged on purpose:** the pane and its keep-alive, the 5 s refresh, the add buttons inside the portal (an add made there makes the
  shelf read the stack as on, because it refetches whenever the account's features change), the stack sync, the canvas. The app never sets
  the Assistant's model, adds no free credit and no spend limit.

Platform contract used: P1 `GET /api/ka/app/stacks/` and P2 `POST /api/ka/app/stacks/<key>/add/` as in `WEB_PLAN.md` section 12. Not used:
P3 quote, P4 billing endpoint, P5 deep link (the shelf reads `billing.card_on_file` from P1). Until P1 is live the shelf shows the built-in
Balanced stack and Add answers "can't be added from the app yet. Open it in the Marketplace." (HTTP 502, mapped from the platform's 404).

Known limits: the built-in stack's item ids (`deepseek-v4-1-flash-1017-fast`, `plan-indexer`) must match the platform's; the desktop
child webview's re-placement under a shelf that changes height (collapse, "Using" line) is by the existing observers but was not run here (no desktop shell in
this sandbox); `e2e/account-marketplace.mjs` stopped at its first step (login page, before the Marketplace) in this sandbox and was not run to completion.

### 9.1 Aligned to the web Storefront (`claude/mkt-web-ui` 1cf759b, `WEB_PLAN.md` sections 12 and 13)

- **One shelf, the app's.** The pane is always opened with `?shelf=off` (`lib/portal.js` `SHELF_OFF`, sent in `POST /api/portal/open` and in the
  fallback `paneUrl`), also once the app's shelf is dismissed or collapsed. "Open in browser" is unchanged (the normal portal, with its own shelf).
- **Who may add:** the platform's `can_add` (top level; a per-stack value is honoured too) disables Add, on top of the account rule.
- **Job breakdown:** `typical_job.parts` is read as structured parts (`{kind, name, usd, questions | drawing_pages, spec_pages}`; the old `what` is not read) and shown
  as the price's tooltip.
- **Slugs:** the built-in Balanced stack's ids (`deepseek-v4-1-flash-1017-fast`, `plan-indexer`) match `stacks.py` `DEFAULT_STACKS`. The platform may resolve a
  model to a listed fallback (`deepseek-v4-1-flash-1017`, `gemini-4-hydrogen`): the app takes `all_added` and each item's `added` from the platform, never matches a fixed slug.
  The platform's keys are `balanced`, `us-only`, `capable`; the shelf takes whatever it sends, in its order.
- Open point for the web side: confirm `shelf=off` survives in-pane navigation (Explore to My models and back), since the app asks for it only on the pane's first address.
