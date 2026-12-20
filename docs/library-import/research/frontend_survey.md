# Frontend survey: Cost Library import box + Estimate inline pricing

Repo: /home/user/opentakeoff-premium (HEAD 13260a3 "Library: Settings moves in..."). All paths below are under `frontend/src/` unless absolute.
Read-only survey; no repo files edited.

## 0. Headline findings

* The Library already has an import drop box and a full import review flow: `components/CostImportWizard.jsx` (+`.css`). Its source step (`SourceStep`, lines ~340-395) is a drop zone that accepts Excel/CSV/TSV/JSON, PDF price lists, photo/scan of a quote, and a "Paste a price list instead" textarea. 5 steps: Source -> Columns -> Check -> Dry run -> Done. The "Done" step already says "N items need a price" and offers "Review them".
* There is ALSO an existing "drop anything" pipeline, built for the assistant/guide: `api.libraryIntakeUpload` (chunked, api.js:765) + `api.libraryIntake(id)` (poll) + `api.libraryIntakeImport(intakeId, previewId)` (api.js:787-788); backend `backend/library_intake.py`. `guide/DropZone.jsx` classifies files on-device (`guide/classify.js`), reads spreadsheets/price PDFs via the intake, shows a review card and imports on click. `components/assistant/LibraryIntakeCard.jsx` shows "{sheet}: materials, N new, N changed" with an Import button. These are the nearest precedents for "one drop box for everything".
* "Found 412 items across 6 trades, 9 need a look" has no existing component. Closest copy: `ImportsSection` stat strip (`.ciw-stats`), `DoneStep` (`.ciw-done-head` + `.ciw-next`), `TitleBlock` cells (`Needs you` cell).
* Library "tabs" are `LibraryGroups` (Prices & items / Company / Account), in `components/LibraryNav.jsx` bottom; they are `role=tablist` using `.lib-views.lib-groups` / `.lib-view`. Cross-tab search = `findInLibrary` in `lib/libraryNav.js:245` rendered by `LibraryNav` (`.lib-find`).
* Estimate tab: the grid is `components/EstimateWorkbench.jsx` (835 lines), mounted by `pages/project/EstimateTab.jsx:328`. It ALREADY has: inline unit-price cells with "Add price" placeholder (typed in place, saves a PROJECT override, not the Library), "needs price" status, "N lines need you" chip, "Not priced" bid total, bulk "Set price" on selected lines, price sanity check, "Price source" in the inspector. It does NOT have: % priced indicator, per-price date, stale flag, paste-a-column, save-to-Library toggle, labor-in-one-sentence. See section 3.
* No paid gate is needed for any of this unless a new reader goes through Kentucky AI (see section 4).

## 1. Library page structure

### 1.1 Files
* `pages/Library.jsx` (931 lines), `pages/Library.css` (536 lines)
* Sections: `components/library/{ItemsSection,ImportsSection,PricingRules,ItemInspector,parts}.jsx`; `components/{CostbookPanel,AssemblyLibraryPanel,ConditionLibraryPanel,CostImportWizard,LibraryNav,LibraryAssistant}.jsx`
* Pure model: `lib/libraryNav.js` (index, groups, routing, search), `lib/libraryItems.js` (product rows, statuses, facets).
* Set components: `components/set/*` (TitleBlock, StatusMark, Stamp, DraftingGrid, SetEmpty, Inspector, GlassBar).

### 1.2 Page layout (Library.jsx:187-232)
```jsx
<div className={inSettings ? "lib-frame" : "lib-frame lib2"} ref={pageRef}>
  <TitleBlock cells={cells} actions={actions} label={tx("Library summary")} className="lib-tb" />
  <LibraryGroups current={route.entry} companyItems={companyItems} onSelect={setTab} />   // tab strip: Prices & items | Company | Account
  <div className="lib-body">                                                                // grid 240px | 1fr
    <div className="lib-side"><LibraryNav current=... data={nav} companyItems onSelect onOpen /></div>   // index + search
    {inSettings ? <div className="lib-main lib-main-flush"><SettingsPanel route={route} /></div>
     : section === "setup" && isAdmin ? ...CompanyArea only="checklist"
     : <div className="lib-main" role="region" aria-label={SECTION_LABELS[tab]}>  {section === "cost_items" && <ItemsSection .../>} ... </div>}
  </div>
  {importing && <CostImportWizard kind={importing} book={book} currency={currency} projectId={project || ""}
      onBookChange={data.updateBook} onClose={() => setImporting(null)} onConditionsMade=... onShowNeedsPrice=... />}
</div>
```
CSS: `.lib-frame` (Library.css:~18), `.lib-body` (grid 240px/1fr), `.lib-main { padding: 24px 32px 96px; overflow:auto; container-type: inline-size }`.

### 1.3 Groups ("tabs") and index
* `libraryGroups({companyItems})` (lib/libraryNav.js:149) -> 3 groups: `prices` ("Prices & items": the 9 numbered `LIBRARY_INDEX` entries cost_items, labor_crews, equipment, assembly, conditions, cost_codes, imports "Price lists & imports", pricing, templates, + utility `setup`), `company` (the company's sheets + More settings + Contacts), `account` (`ACCOUNT_ENTRIES`).
* Route = `libraryRoute(location,{isAdmin,hosted})` (libraryNav.js:168): `?tab=<key>` for price sections, `#company?section=..`, `#account`, `#account-ai` for settings. `entryLocation(search,id)` writes an address; `?project=<id>` is kept (the "Back to the estimate" link).
* Tab strip JSX (components/LibraryNav.jsx, `LibraryGroups`):
```jsx
<div className="lib-views lib-groups" role="tablist" aria-label={tx("Library")}>
  {groups.map((g) => <button key={g.id} type="button" role="tab" className="lib-view" aria-selected={here === g.id}
     onClick={() => { if (here !== g.id) onSelect(g.items[0].id); }}>{g.label}</button>)}
</div>
```
* Cross-tab search: `LibraryNav` holds `query` state; `findInLibrary(query, groups, search)` (libraryNav.js:245) matches section labels plus named settings (list at ~219-240 `SEARCHABLE`-style extras); results render as `<ul className="set-index-list lib-index-list lib-find-list" data-plain>` with `.lib-find-in` sub-label. Search box: `<div className="lib-find" role="search"><input className="ot-input" type="search" .../></div>`. (Items grid has its own `q` search in the URL, ItemsSection.jsx ~205.)

### 1.4 Library.jsx state/data
`useLibraryData()` (Library.jsx:~72-95) loads once and hands down: `lib` (api.library), `book` (api.costbook), `setup` (api.estimatingSetup), `settings` (api.getSettings), `usage` (api.costbookUsage), `batches` (api.costbookBatches), `conditions` (api.libraryConditions); `reload/reloadBook/reloadSetup/reloadUsage/reloadBatches/updateBook(next)`. Local state: `importing` (null | kind string, opens the wizard; `?import=items` URL param also opens it), `route` via useMemo. Derived: `products = productRows(book.items,...)`, `needs` = rows whose statuses include "needs"/"sample", `lastBatch`.
Title block `cells` (Library.jsx:~170-182) include a "Needs you" cell: `value: needs ? "${needs} to price"`, `tone:"needs"`, `onClick` -> `?tab=cost_items&view=needs&f=status:needs,sample`. Next action button: `<button className="ot-btn ot-btn-primary" onClick={() => openImport()}>Import your price list</button>` when items===0.

### 1.5 API calls used by the Library (api.js lines)
library 693, costbook 697, costbookPut/Delete 701-702, costbookBulkAdjust 698, costbookGridPreview/Commit 699-700, costbookImportOptions 718 (multipart: file, sheet, kind), costbookPreview 726 (multipart: kind,file,mapping,sheet,header_row,resolutions), costbookCommit 736 (preview_id + opts), costbookBatches 738, costbookRollback 739, costbookDeleteMapping 740, costbookHistory 741 (per-item price history with source), costbookUsage 742, costbookTags 743, costbookCorrectPreview 762, coverageLookup 761, libraryConditions* 746-754, libraryIntakeUpload 765 / libraryIntake 787 / libraryIntakeImport 788 / libraryIntakeAddAssembly 789, bid sheets 790-804, estimatingSetup 1273, startLibraryAssistance/libraryAssistance 1277-1280, setupImport 712 (old proposal/estimate -> markups, language; saves nothing), api.edit 535 (estimate edits), pricedEstimate 493.

### 1.6 Existing import / upload / drop UI (exact names)
| Where | Component / classes | Notes |
|---|---|---|
| Library import dialog | `components/CostImportWizard.jsx`, `CostImportWizard.css`; `SourceStep` drop zone `className="ciw-drop set-grid" data-framed=""` (+ `is-over`), `.ciw-drop-title`, `.ciw-drop-sub`, hidden `<input type=file aria-label="Price list file">`, `.ciw-paste*` | Dialog = `.ciw-scrim > .ciw.ciw-dialog`; `embedded` prop renders inline. Props: kind, book, currency, file (pre-chosen File), onCommitted, onBookChange, onConditionsMade, onShowNeedsPrice, onClose, onFooter, projectId. `file={File}` lets a host hand it a dropped file. |
| Import wrapper | `components/PriceListImport.jsx` | embedded wizard for setup sheets (`pages/Setup/ImportSheet.jsx`) |
| Imports section | `components/library/ImportsSection.jsx` | "Import a price list" primary, `.lib-import-kinds` row of other kinds, Batches table (`.set-table.lib-batches`, roll back), saved supplier mappings |
| Bid sheet upload | `Library.jsx` `BidSheets` (~line 262-320) | THE copy for a Library drop box, see 1.7 |
| Template import | `components/TemplateTransfer.jsx` | `<label className="ot-btn ot-btn-sm">Import template<input type=file hidden/></label>` |
| Setup "Read an old proposal" | `pages/Setup/ProposalSheet.jsx:182`, `MarkupsSheet.jsx:216` -> `api.setupImport(file)` | file button, `.pdf,.docx,.xlsx` |
| Logo | `ProposalSheet.jsx:142` | |
| Setup guide drop zone | `guide/DropZone.jsx` (+`guide/guide.css`, `.fm-*` classes), `guide/classify.js` (`classifyLocal`, `sheetVerdict`, `unzipFiles`) | classifies price list / labor / old proposal / logo / plans / specs / CAD / zip locally, then `readIntake()` -> staged review -> import on click. Has per-sheet cards, `Review` (`fm-review`, `fm-map`, `fm-rows`, `fm-q`). |
| Assistant composer attach | `components/assistant/Composer.jsx:150` -> `api.libraryIntakeUpload`; result `LibraryImportCard` in `components/assistant/LibraryIntakeCard.jsx` | uses `as-*` assistant classes (not the Library look) |
| Import old projects | `components/ImportProjectsDialog.jsx`, `ImportMarkupsDialog.jsx` | |
| Settings restore | `pages/Settings.jsx:347` (zip) | |
Settings.jsx / Setup/ have no price-list drop box beyond `ImportSheet` (wraps the wizard).

### 1.7 Snippets a new drop box should copy
(a) Library's own drop box (Library.jsx BidSheets, ~lines 280-296) = the app's drop-zone-in-a-Library-section idiom:
```jsx
<div className={`ot-card ot-empty ot-drop lib-empty ${over ? "is-over" : ""}`}
  onDragOver={(e) => { if (canEdit) { e.preventDefault(); setOver(true); } }} onDragLeave={() => setOver(false)}
  onDrop={(e) => { e.preventDefault(); setOver(false); if (canEdit) upload(e.dataTransfer.files?.[0]); }}>
  <h2>{tx("No bid sheet yet — using the OpenTakeoff default")}</h2>
  <div className="small">{tx("Upload the .xlsx ...")}</div>
  {canEdit && <button className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy} onClick={() => fileRef.current?.click()}>{busy ? tx("Uploading…") : tx("Upload a bid sheet")}</button>}
  <div className="small">{tx("Plain .xlsx only (no macros), up to 10 MB.")}</div>
</div>
```
(b) Wizard's drop (CostImportWizard.jsx SourceStep):
```jsx
<div className={`ciw-drop set-grid ${over ? "is-over" : ""}`} data-framed=""
  onDragOver={(e)=>{e.preventDefault();setOver(true)}} onDragLeave={()=>setOver(false)}
  onDrop={(e)=>{e.preventDefault();setOver(false);onFile(e.dataTransfer.files?.[0])}}
  onClick={...fileRef.current?.click()} data-pick={file ? undefined : ""}>
  <p className="ciw-drop-title">{file ? file.name : tx("Drop your {{v1}} here", ...)}</p>
  <p className="ciw-drop-sub">{tx("Or click here to choose one.")} ...</p>
  <input ref={fileRef} type="file" hidden accept={accept} aria-label={tx("Price list file")} onChange={(e)=>{onFile(e.target.files?.[0]); e.target.value="";}} />
</div>
{!file && !pasting && <button className="ot-btn ot-btn-sm ot-btn-ghost ciw-paste-open" onClick={() => setPasting(true)}>{tx("Paste a price list instead")}</button>}
```
CSS: `.ot-drop` + `.ot-drop.is-over` (styles/ui.css:452-458: dashed `--ink-muted` border -> `--cobalt`, `--tint-08` fill); `.ciw-drop` (CostImportWizard.css:~58: flex column, min-height 240, padding 32); `.ciw-drop.is-over { border-color: var(--set-accent); background-color: var(--set-select); }`. Multiple-file list rows: `.ot-files`/`.ot-file` (ui.css:~460), progress: `.ot-progress > span` (ui.css:469) / `.ot-docready .ot-progress.is-indeterminate`.
NOTE both existing drop zones take ONE file (`files?.[0]`); a multi-file box is new behavior but not a new look.
(c) Result strip + results list to copy:
 * Stat strip: `.ciw-stats` > `.ciw-stat` (`dd` big number, `dt` label, `data-tone="needs"` turns amber) used in the dry run (CostImportWizard.css:~90).
 * Done head: `.ciw-done-head.set-grid` with `<Stamp>`-like `.set-stamp`, `h3`, `p`; `.ciw-next` list of rows (`<li data-needs>` with `<b>`, `<span>`, button).
 * Review table: `<div className="set-table-wrap ciw-diff-wrap" data-scroll><table className="set-table" data-density="compact">` with `<th data-num>`, `<td data-num>`, `<td data-code>`, `<td data-muted>`, and the needs cell `<span className="lib-needs">Needs price</span>` (dry-run table, CostImportWizard.jsx ~560-585).
 * Row-list card: `.ot-card.lib-card` > `.lib-row` > `.ico` + `.main` (`.title` with `.ot-badge`s, `.sub`) + `.acts` (Library.css:329-340).
 * Section header: `<SectionHead number title lead>{actions}</SectionHead>` (components/library/parts.jsx) -> `.lib-sec-head/.lib-sec-title/.lib-sec-lead/.lib-sec-actions`.
 * Sub heading: `<h2 className="set-h">Title<span className="lib-list-n">{n}</span></h2>`.
 * Empty state: `<EmptySheet title actions>text</EmptySheet>` (parts.jsx; `.lib-empty-sheet`), or `SetEmpty` (components/set).
 * Loading: `<TableSkeleton rows label/>` (`.lib-skel*`), `className="skeleton"`.
 * Group facets: `FacetMenu` (parts.jsx, `.lib-facet*`); view chips: `.lib-views > button.lib-view[aria-selected]`.
 * Modal: `Sheet` (parts.jsx, `.lib-sheet*`) or `confirmDialog`/`promptDialog` (lib/dialogs.js).
 * Counts text helper: Library.jsx `plural(n, word)`; `plural` in lib/vocabulary.js; `<Tx k="Price <0/> item" c={[n]} />` for markup in a sentence.

## 2. Design system

### 2.1 Tokens
* `styles/tokens.css` (:root + `[data-theme="dark"]`; "OT-01" spec-sheet look; cyan accent): surfaces `--paper-bright` (page), `--paper-cream` (card), `--paper-shadow` (hover); ink `--ink`, `--ink-soft`, `--ink-muted`, `--ink-faint` (hairline only); accent `--cobalt` (teal text/links, NAME stays), `--accent-fill`/`--accent-fill-hover`/`--accent-fill-ink` (primary button); semantic `--c-positive`, `--c-warning`, `--c-danger`; `--tint-08/14`, `--tint-select`, `--scrim`, `--shadow-pop`, `--ring`; fonts `--f-body` (Inter Tight), `--f-mono` (Space Mono); spacing `--sp-1..8` (4px grid); type `--fs-2xs..2xl`; radius `--r-0/--r-1`; control heights `--ctl-s/m/l`.
* `styles/set.css` (:root): the "set" look the Library/Estimate use: `--set-page`, `--set-sheet`, `--set-rule`, `--set-hover`, `--set-select`, `--set-select-strong`, `--set-label`, `--set-accent`, `--set-needs` (amber = needs you) + `--set-needs-tint`, `--set-error`, `--set-r` 6px, `--set-r-lg` 10px, `--set-row` 40px, `--set-row-compact` 36px, `--set-t*`, `--set-ease`.
* Library legibility rules (Library.css header): cells/body 14px, secondary >= 13px, nothing < 12px; text colors only `--ink/--ink-soft/--ink-muted`; Space Mono only for codes/numbers in tables; sub-headings sentence case.
* Guards: `node scripts/test_css_tokens.mjs` (every `var(--x)` must be declared; literal background colors need allowlist `scripts/css_literal_background_allowlist.json`), `scripts/test_css_class_collisions.mjs` (class prefixes shared across stylesheets collide; Vite bundles CSS globally) -> pick unique prefixes.
* Naming: `ot-*` = base kit (styles/ui.css); `set-*` = set look (styles/set.css); `lib-*` Library (Library.css); `ciw-*` import wizard; `eg-*` estimate grid (pages/project/workspace.css); `es-*` estimate stage/empty; `pf-*` paid feature / settings; `pw-*` project workspace.

### 2.2 Exact class names
* Buttons (styles/ui.css:40-65): `ot-btn` (secondary), `ot-btn ot-btn-primary`, `ot-btn-ghost`, `ot-btn-danger`, sizes `ot-btn-sm` (30px) / `ot-btn-lg`, `ot-btn-block`, icon `ot-icon-btn`; Library-only xs `ot-btn-xs` (used in ItemsSection "Use"). Link-ish: `ot-link`, `lib-link` (underlined accent). One primary per view (rule in comments: "the ONE primary").
* Inputs: `ot-input` (also `ot-input-sm`), `select.ot-input`, `ot-field`, `ot-label`, `ot-help` (muted help text 12.5px), `ot-check` (checkbox label), `ciw-field` (label > span + control + small), `ciw-check-line`, `ot-search`.
* Card / panel: `ot-card` (+ `ot-card-head/-body/-foot`), `lib-card` (set-styled list card, 10px radius), `lib-row`, `set-sheet` surfaces via `.set-grid` (drafting grid, `data-framed`), `lib-sheet` modal, `ot-dialog`. Empty: `ot-empty` / `lib-empty-sheet` / `set-empty`.
* Tables: `set-table` inside `set-table-wrap` (`data-scroll` for bounded scroll, `style="--set-table-min:760px"`), `data-density="compact"`, `data-fixed`, th/td attrs `data-num`, `data-code`, `data-muted`, `data-wrap`, `data-check`, `data-group` row, `aria-selected="true"` row; cell helpers `.lib-sub` (second line), `.lib-row-act` (right-aligned actions col). Older `ot-table`/`ot-row` exist for non-set pages.
* Pills / badges / marks:
  - `ot-badge` + `is-info | is-positive | is-warning | is-danger` (+ `no-dot`, `is-live`): e.g. `<span className="ot-badge is-warning">Needs mapping</span>`, `is-positive` "Mapped", `no-dot` "Built-in".
  - `<StatusMark status="none|progress|done|needs" count size="sm" label decorative/>` (components/set/StatusMark.jsx): the circle/half/dot/amber triangle used in index rows and Estimate chips.
  - `<Stamp kind tone size date>` (set/Stamp.jsx) for decisive states (Reviewed, Sent, Rolled back).
  - `.lib-needs` (amber "Needs price" text), `.lib-sample` (amber outlined "Sample" tag), `.lib-tag` (neutral tag), `.eg-ph` (amber "unpriced"), `.eg-ovr` ("◆" your price), `.ciw-state[data-state]`.
  - `.ot-chip[aria-pressed]` (+ `.ot-count`), `.eg-chip` / `.eg-chip.is-change` (round 30px chips in the Estimate toolbar; `<StatusMark status="needs" decorative size="sm"/>` + text), `.ciw-choice[aria-pressed]` (segmented choice), `.lib-view[aria-selected]` (tab/view).
  - Good/warn/bad: positive `--c-positive`/`.is-positive`, warn `--c-warning`/`--set-needs`/`.is-warning`/`.is-warn`, bad `--c-danger`/`.is-danger`/`.ciw-error`.
* Notices: `<Notice tone="info|warn|danger|positive" onClose>` (components/Notice.jsx -> `.ot-notice [is-warn|is-danger|is-positive]`); `.ciw-error` (inline error box), `.eg-note.is-needs|is-error` (Estimate status line), `.setup-callout[data-tone="needs"]`.
* Muted text: `.ciw-muted`, `.lib-muted-13`, `.lib-sub`, `.ot-help`, `.pw-note`, `.ot-sub`; color tokens `--ink-muted`.
* Section headers: `SectionHead` (`.lib-sec-head`), `.set-h` (ruled sub-heading; uppercase tracked in set pages, sentence-case 16px inside `.lib2` / `.ciw`), `.set-label`, `.ot-eyebrow`, `.ot-section-title`, `.ot-card-title`.
* Toasts: `toast.success/info/warn/error(msg, {key, action:{label,onClick}, sticky, ms})` (lib/toast.js; host `components/Toaster.jsx`). Library uses `setMsg()` wrapper with key "library".
* Modals/confirm: `confirmDialog({title, body, confirmLabel, tone})`, `promptDialog({...})` (lib/dialogs.js, host `DialogHost.jsx`); `Sheet` in library/parts.jsx; wizard `.ciw-dialog`.
* Progress: `.ot-progress > span` (width%), indeterminate `.ot-docready .ot-progress.is-indeterminate`; `PlanIndexProgress.jsx`; upload progress callback in `api.libraryIntakeUpload(file, onBytes)`.
* Glass bulk bar: `GlassBar/GlassButton/GlassRule` (set/GlassBar.jsx), `.eg-bulk`, `.lib-bars` in Library.
* Inspector drawer: `components/set/Inspector.jsx` (used by ItemInspector and Estimate line inspector).

## 3. Estimate tab

### 3.1 Where
* Route: `pages/ProjectDetail.jsx:1535` `case "estimate": return <EstimateTab {...stageProps} .../>`.
* `pages/project/EstimateTab.jsx` (754 lines): `EstimateTab` (line ~35) -> `EstimateEmpty` (no model; 3 starts, with `AddLineEditor`) or `EstimateStage` (line 79). Stage mounts the grid at **EstimateTab.jsx:328** `<EstimateWorkbench key={id} exportMenu=... {...{id, model, project, pricedBusy, priceError, pending, book, canEdit, onEdit, flags, ..., commitAddon, deleteAddon}} onRefresh={showPricing} pricing={editorPricing} current={pricingCurrent} onRate={onRate} .../>`.
* `components/EstimateWorkbench.jsx` is the grid. Also `components/EstimateAddLine.jsx` (AddLineEditor, LibraryDrawer), `lib/estimateGrid.js` (lineStatus, rateKind, reconcileEstimate, priceSanity, filterLines, placeholderSummary, costTiles), `lib/estimateView.js`, `lib/projectWorkspace.js` (`estimateNeeds`, `groupRows`, `lineState`), `pages/project/workspace.css` (`.eg-*`, `.es-*`), `styles/estimateGrid.css`.

### 3.2 How lines show prices / unpriced (file:line)
* Row render `const line = (row) =>` EstimateWorkbench.jsx:420. Unit-cost cell `<td className="eg-rate">` ~line 485-505: a `<Cell format={rateCellText} value={...} placeholder={tx("Add price")} onCommit={(v, el) => commitRate(row, kind, v, el)} />` (typed in place, Enter/blur commits, Esc reverts; `Cell` defined line 85; arrow keys move via `data-grid-row/col`). Placeholder lines (`matched_by === "stub"`, $1) show `eg-ph` "placeholder"/"unpriced" and their amount cell says "unpriced" (line ~442).
* Row status text from `lib/estimateGrid.js:13-38 lineStatus(row)`: labels "Needs price", "Sample price — type yours", "Placeholder $1 — type a price", "Needs quantity", "Your price" (matched_by==="override"), "Priced", "Out of date" (priced estimate not current), etc.; `attention:true` means needs you. Status column cell ~line 510-518 (`eg-needs` with `StatusMark status="needs"`).
* Priced line fields (from `api.pricedEstimate`, backend pricing.price_model): `unit_price`, `extended`, `matched_by` ("override" | "stub" | "sample_unpriced" | "choose_item" ...), `library_source` (text like "Placeholder..." / source name), `library_price`, `sample_price`, `price_tbd`, `rate_issue`, `by_owner/by_others`. No price date field is read anywhere in the grid.
* "N lines need you" chip: EstimateWorkbench.jsx:642 `needN = estimateNeeds(pricing.lines, flags)`; chip ~line 722 inside `<div className="eg-chips">` (line 703); click toggles filter `show:"review"`. Also `eg-chip is-change` "Labor not priced on N lines" with `SetupLaborRateButton` (line ~705, `readiness.labor`).
* Filters list `SHOWS` (line ~50): "Needs a price or quantity" (`attention`), "At the $1 placeholder", "Sample prices"; URL section `#estimate/attention` etc. applied at ~line 204.
* Bid total shows "Not priced / draft $X" when placeholders or lines without price (line ~821-830, `.eg-total.is-unpriced`, amber `--set-needs`). `noAmount` computed line ~250. This is the nearest thing to a priced-% indicator; NO "82% priced" exists. Raw counts available: `view.rows` (each has `extended`, `by_others/by_owner`), `view.unpriced`, `placeholderSummary(pricing)`, `noAmount`; group-level `priced/unpriced` counts exist in `lib/estimateGrid.js groupLines` (line 58-72).
* Source on a price: only in the inspector: EstimateWorkbench.jsx:622 `<dt>Price source</dt><dd>{...selected.library_source || selected.matched_by}</dd>` and :623 "Library price"; :615 "Your price $x / unit (library $y)". Grid row only shows ◆ (`eg-ovr`) for overrides. No dates. Library side has date: `row.updated` = max `price_updated_at` of item + labor twin (lib/libraryItems.js:70), shown as "Price set" column via `shortDate`, or "Not dated"; per-item history with source/batch/by via `api.costbookHistory` in ItemInspector (SOURCE map line 19: Edited/Import/Reviewed table edit/Rolled back; `sourceWords`). `RECENT_DAYS = 14` -> "changed" status (not stale).
* Stale flag: none exists for prices. (Estimate has "Prices are out of date." = priced estimate not refreshed, EstimateWorkbench.jsx ~734 `.eg-note-slim`; unrelated.)

### 3.3 How a price is edited / saved
* `commitRate(row, kind, value, input)` EstimateWorkbench.jsx:288: handles clear/revert (confirmDialog), validation (`parseAmountText`: decimal comma refused), typed library price = restore, typed 0 = real $0 (`zero_ok`), `priceLooksRight` sanity (10x / tenth, via `priceSanity` in estimateGrid.js:392; confirm dialog "Keep the old price" default), then `attempt(key, () => onRate(kind, row.item, value, finishTagOrNull, zero))`, toast with Undo.
* `onRate` defined **EstimateTab.jsx:262**: `onEdit(kind==="labor" ? "labor_override" : kind==="installed" ? "installed_price" : "finish_price", { label, rate|price: value, zero_ok? })` or, for finish-scoped, `{..., finish_tags:[tag]}`; `onEdit` (EstimateTab.jsx:116) = `api.edit(id, target, {fields...})` -> `POST /projects/{id}/edit` (api.js:535 `estimateReq`), then `repriced` = setModel + `api.pricedEstimate(id)` (api.js:493). So today a typed price is a PROJECT override (`model.finish_price_overrides` / `labor_rate_overrides`, keyed `"label :: item"` when finish-scoped). It does NOT write the Library. Writing to the Library = `api.costbookPut("items", id, row)` (api.js:701) with `unit_cost` (+ it stamps `price_updated_at` and a history entry server-side, source "edit"), or find item via book.items by code/name/unit.
* Add-on lines (typed/picked in the estimate): `commitAddon(addonId, { unit_cost | labor_unit_cost, qty ...})` (EstimateTab/ProjectDetail).
* Bulk: `setBulk()` line 355 (one price for selected lines, `confirmDialog`, toast Undo; data-testid `bulk-set-price`; input `.eg-bulk-price` in the `GlassBar` line ~804). `scripts/test_bulk_price.mjs` covers the bulk path.
* Picking a library price for a line: `PriceItemPicker` (line ~105, inspector "Price item"): lists `book.items` priced per the row's unit; `onPick` -> `onRate(...)`. Link out: `/library?tab=cost_items&project=<id>`.
* PASTE: no paste-a-column in the estimate. Closest precedent: `components/CostbookGrid.jsx` (paste handler `onPasteCapture` line 164, `pasteGridCells` in `lib/costbookGridDraft.js:43`, textarea fallback `.costbook-grid-paste`), and the wizard's "Paste a price list instead" textarea. Parsing helper `lib/numericInput.js` (`parseAmountText`, `normalizeAmountText`, `blurNumber`), `lib/csv.js`.
* Labor: labor rate cell = same `Cell` with `rateKind(row, method)==="labor"` (`lib/estimateGrid.js:366`); labor items/crews/productivity are costbook kinds (labor_classes, crews, productivity); `readiness.labor.offer` + `SetupLaborRateButton` (components/ReadinessPanel.jsx) is the existing "set a labor rate" helper; `LibraryAssistant`/`askEstimatingAssistant(prompt, ctx)` (lib/estimatingWorkspace.js) = existing way to hand a sentence to the assistant ("Ask the assistant" button in Library title block, Library.jsx:~200). A "labor in one sentence" helper has no precedent besides these (paid model path -> kentucky_ai, see 4).

### 3.4 Estimate classes to reuse for new bits
Chips `eg-chips`/`eg-chip` (+`is-change`, `aria-pressed`), status line `eg-note eg-note-slim [is-needs|is-error]`, totals band `eg-totals` > `div` > `dt/dd` (+`small`), `eg-total.is-unpriced`, inspector `set-fields` dl, `eg-insp-warn`, `eg-insp-block`, `pw-note`, `eg-ovr`, `eg-ph`, `eg-kind` (tiny word badge), `eg-sub-name`, GlassBar for selection actions. Empty-estimate: `es-empty set-grid`, `es-starts` list.

## 4. PaidFeatureLocked / gating
* `components/PaidFeatureLocked.jsx` (+`paidFeatureLocked.css`): default export `<PaidFeatureLocked feature="plan_indexer|hosted_models|mail_ingestion|teams|cloud_backup" detail={err.paidFeature} compact onClose from resume note />` (renders `section.pf-locked[.is-compact]` with sparkle icon, h2 title, message, "Add <feature>"/"Sign in to Kentucky AI" via `AddFeatureAction`, "Check again"). Named exports: `AddFeatureAction`, `PlanIndexerNote` (inline note `p.pf-inline`), `notePlanIndexer/notePlanIndexerOnce` (toast with "Add Plan Indexer" action), `paidFeatureOf(error)`, `modelLockOf`, `indexerLocked`, `indexLockDetail`, `PAID_FEATURE_INFO`, `SIGNED_OUT_AI`.
* Flow: backend 402 `{detail:{code:"paid_feature_locked", feature, title, message, signed_in, ...}}` -> api.js:81-109 `paidFeatureDetail()` puts it on `error.paidFeature` -> caller does `catch (e) { const lock = paidFeatureOf(e); if (lock) setLocked(lock); else toast.error(e.message) }` and renders `{locked && <PaidFeatureLocked feature="plan_indexer" detail={locked} compact onClose={() => setLocked(null)} />}` (examples: AddendaPanel.jsx:264, AddendumSchedules.jsx:107, MailboxSettings.jsx:57, AiTakeoffLauncher.jsx:269/346, DoorsPanel.jsx:292). Hook `usePaidFeatures()` (hooks/useKentuckyExtensions.js) = GET /api/ka/account state. Marketplace closed -> component returns null / a one-line "isn't available yet" (`useMarketplaceOpen`).
* Rule (AGENTS.md): never degrade silently; a paid feature without access raises `kentucky_ai.PaidFeatureLocked` -> 402 -> UI shows the component. Free (no gate): import wizard, price edits, costbook, on-device OCR. A drop box that reads photos/PDF quotes/invoices/QuickBooks via the server model or Plan Indexer must surface `PaidFeatureLocked` on 402 (precedent: wizard offers PDF/photo formats when `formats` includes ".pdf" from backend; CostImportWizard handles `LibraryAssistant`). Check what the free path reads first (`backend/os_reading.py`, on-device OCR) before routing anything paid.

## 5. i18n
* Keys are the English text itself: `tx("Save")`, `tx("{{name}} uploaded", {name})` from `i18n/index.js`; markup inside a sentence: `<Tx k={"Price <0/> item"} c={[n]} />` from `i18n/Tx.jsx`. English is the fallback, so a missing locale entry just shows English.
* Plural idiom: `"{{n}} row{{v1}}"` with `v1` = "" / "s" (English grammar fragments are blanked in other languages, `isGrammarFragment` in i18n/index.js). Avoid string-gluing elsewhere. Module-level label tables must call `tx()` at module scope (see HEADER_LABELS in Library.jsx) - note `tx` at import time reads the active language.
* New strings: add them via the catalog, don't hand-edit translations. `node scripts/i18n_catalog.mjs --write` regenerates `frontend/src/locales/en.json` from the code; `--check` validates. Other locale files (`locales/<code>.json`, 15 languages, `.i18n-lock/`) are filled by `scripts/i18n_sync.py` / the `i18n-sync.yml` workflow on main (machine translation; bot commits only touch locales/<code>.json). docs/I18N.md explains.
* Tests/checks: `node scripts/test_i18n.mjs` (runs `i18n_catalog.mjs --check`: every key the code uses is in en.json; es and fr must be 100% translated with 0 stale / 0 problems (so new strings need es + fr entries in the same PR, or the test fails); other languages may miss keys (warning); placeholders/tags must match). `node scripts/check_i18n_strings.mjs [--changed origin/main]` fails on hard-coded JSX text and copy attributes (title, placeholder, aria-label, alt, label); `// i18n-ignore` escapes. Python: `backend/tests/test_i18n_sync.py`.
* MCP tool names/payloads never go through tx.

## 6. Build, test, run

### Build/lint
* `frontend/package.json` scripts: `dev` (vite), `build` (vite build -> `backend/static/`), `preview`, `styles:sync`. NO lint script / eslint config in the frontend dir (only `// eslint-disable-line` comments exist). AGENTS.md checks: `(cd frontend && npm ci) && (cd mcp && npm ci)`; `node scripts/check_node_packages.mjs`; `cd backend && python -m pytest -q -n auto`; `(cd frontend && npm run build)`; `for f in scripts/test_*.mjs; do node "$f"; done`.
* Frontend-relevant Node suites in scripts/ (all `test_*.mjs`, plain node assert): `test_i18n.mjs`, `test_css_tokens.mjs`, `test_css_class_collisions.mjs`, `test_library_items.mjs`, `test_library_nav.mjs`, `test_bulk_price.mjs`, `test_condition_library_row_css.mjs`, `test_api_methods.mjs`, `test_api_request.mjs`, `test_estimate*`/`test_price*` (ls `scripts/test_*` for full list; pure lib/ functions are what is tested, e.g. libraryItems.js `rowStatuses`, estimateGrid.js `lineStatus`). Also `backend/tests/test_paid_code_removed.py` / `scripts/check_paid_code.py` (do not add private reader code).
* New pure logic should live in `frontend/src/lib/*.js` with a `scripts/test_*.mjs` beside it (pattern used everywhere).

### E2E (Playwright, `e2e/`)
* How the local app runs (e2e/README.md "The local token"): `backend/local_server.py` (single-user local mode):
```bash
export OTP_LOCAL_TOKEN=$(python3 -c 'import secrets;print(secrets.token_hex(16))')
OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 SPLINE_WORKSPACE=$(mktemp -d) SPLINE_SESSION_SECRET=<32+ chars> OTP_SECRET_KEY=<32+ chars> \
  python backend/local_server.py --port 8765 &
NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8765 node e2e/<script>.mjs
```
  (`--port 0` prints `OTP_LOCAL_PORT=n`; `e2e/lib/local_token.mjs` preloads the token into every context/fetch.)
* Best templates:
  - `e2e/cost-labor-import.mjs`: Library import wizard end to end + estimate totals to the cent + assistant paste. Pattern: `chromium.launch(process.env.OTP_CHROMIUM_PATH ? {executablePath} : {})`, `context.newPage()`, guard `["localhost","127.0.0.1"]`, `visit()` that clicks "Continue without an account" if shown, `api(method,url,body)` via `context.request`, `snap()` screenshots into `OTP_E2E_EVIDENCE`, fixtures from `backend/tests/fixtures/cost_imports` (+`expected.json`). Run: `OTP_E2E_URL=... OTP_E2E_EVIDENCE=/tmp/shots node e2e/cost-labor-import.mjs`.
  - `e2e/cost-import-formats.mjs` (+`cost-import-formats-files.py` writes fixtures) - messy files, pasted quote.
  - `e2e/library-ux-evidence.mjs` (needs `OTP_UI_ROOT` tenant from `e2e/ui-setup.mjs`, `session.json` storageState; seeds items with `PUT /api/library/costbook/items/<32hex>`; navigates `nav[aria-label="Library"] a`, `?tab=`).
  - Estimate: `e2e/estimate-live.mjs` / `estimate-live-fields.mjs` (seats file + DATABASE_URL, hosted), `e2e/ui-project-stability.mjs` (rate-editor focus, delayed/failed reprice; docs/PROJECT_UI_STABILITY.md), `e2e/ui-pricing-controls.mjs`, `e2e/ui-estimating-workspace.mjs`, `e2e/estimating-library-imports.mjs`, `e2e/seed-estimate.py`/`seed-estimating.py` (seeding), `e2e/w2-estimate.mjs`, `e2e/w2-library.mjs`, `e2e/costbook-grid*.mjs` (paste into a grid).
  - Selectors that exist today: `data-testid="import-price-list"`, `"bulk-set-price"`, `"labor-unpriced"`, `"estimate-keep-all"`; aria-labels `"Price list file"`, `"Unit price for the selected lines"`, `"Search the Library"`, `"Library section"`; role tablist `Library`.

## 7. Reuse plan (existing pieces only)

Library drop box (new section content, no new look):
* Host: a new block at the top of `ItemsSection` empty state / `ImportsSection` (07 "Price lists & imports") or title-block next action; copy `ot-card ot-empty ot-drop lib-empty` (BidSheets) or `ciw-drop set-grid` (wizard) markup. Allow `multiple` on the hidden `<input type=file>` and loop `files`.
* Reading: reuse `api.libraryIntakeUpload` + `api.libraryIntake` poll + `libraryIntakeImport` (chunked, staged, never commits until click) and `guide/classify.js` for on-device sorting; reuse `readIntake()` logic from guide/DropZone.jsx (extract to lib/ rather than duplicating). Quote/photo/PDF reads may need the paid path or the free on-device OCR (`lib/osOcr.js`, `backend/os_models`); check which, gate with `PaidFeatureLocked`.
* Result "Found N items across T trades, K need a look" + Accept: copy `.ciw-stats`/`.ciw-stat[data-tone=needs]` or `.ciw-done-head` + `StatusMark status="needs" count`; counts: items = `preview.added+changed`, needs = rows with `unit_cost == null` (`dryRunPrice` in lib/importCounts.js; `itemCounts`), trades = `itemTrade` / `cost_code` -> `lib/libraryItems.js itemTrade(item, codes)`. Accept = `api.costbookCommit(previewId, {batch name})` (becomes a named, roll-back-able batch in Imports). Review list = dry-run table markup (`set-table`, `lib-needs`, `ciw-state`). "Needs a look" deep link already exists: `?tab=cost_items&view=needs&f=status:needs,sample` (Library.jsx `onShowNeedsPrice`).
* Cross-tab search: add the new section's label/keywords to the extras list in `lib/libraryNav.js` (near line 219-240) so `findInLibrary` finds it; add a case to `scripts/test_library_nav.mjs`.

Estimate inline pricing:
* Inline price: already `Cell` + `commitRate` + "Add price" placeholder. "Saves to Library by default" = additionally `api.costbookPut("items", id, {...item, unit_cost})` after/with `onRate`, with a checkbox in the row's confirm or the bulk bar (`.ot-check`/`.ciw-check-line`), toast Undo like `commitRate`; mind `costbookHistory` source labels (ItemInspector.jsx:19 SOURCE).
* Paste a column: attach `onPaste` to the unit-cost `Cell` (same `data-grid-row/col` addressing the grid already has via `nextCell`, lib/estimateGrid.js:373) or a textarea popover like `.costbook-grid-paste`; parse with `parseAmountText`; apply through `setBulk`-style loop with ONE confirmDialog + toast Undo.
* "82% priced": a `.eg-chip` (non-pressed) in `eg-chips` or inside `.eg-totals` `small`, computed from `view.rows` (priced = `extended != null` or `by_owner/by_others`); filter link already exists (`show: "attention"`).
* Source + date on each price: `row.library_source` + new date from the library item (`book.items[].price_updated_at`) in the inspector `set-fields` dl (line ~622) and a quiet `.lib-sub`/`pw-note` line under the cell; stale flag = `.eg-chip is-change`/`StatusMark status="needs"` or `.lib-sample`-style tag with a threshold constant (cf. `RECENT_DAYS` in libraryItems.js:12), logic in `lib/` + test.
* Labor helper: sentence input -> `askEstimatingAssistant(prompt, ctx)` (uses hosted model, paid; 402 -> PaidFeatureLocked) or deterministic parse into `labor_override` via `onRate("labor", ...)` / `SetupLaborRateButton` (ReadinessPanel.jsx); `LibraryAssistant purpose=...` is the existing "describe it, review draft, nothing saved until you accept" UI (`.ew-library-ai`).
* Strings: all through `tx()`/`<Tx>`; update en.json via `node scripts/i18n_catalog.mjs --write`, and es/fr entries so `scripts/test_i18n.mjs` passes.
