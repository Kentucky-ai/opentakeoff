# Setting-materials Sourcebook

The Sourcebook is the company's own dollar-free product catalog behind the "Spec a
product" picker on a condition's build-up row (served by `GET /api/sourcebook`, loaded by
`sourcebook.py`). A tenant's Sourcebook lives in its workspace at
`library/sourcebook/*.yaml` — one file per vendor — and starts empty. Nothing ships here
but the template.

Start a vendor file from **`_TEMPLATE.yaml.example`** (fully annotated). The rules the
validator (`backend/tests/test_sourcebook.py`) enforces:

- **Dollar-free** — no `price` / `cost` / `usd` / `$` anywhere.
- **`key`** is a unique stable `vendor/slug` — never reused across files.
- **`kind`** ∈ `mortar | grout | adhesive | sheet_good | fastener | lumber | primer |
  self_leveler | membrane | base | transition | prep | moisture_barrier | trim | seam_tape |
  sundry`. Prep-layer products (primer, self_leveler, base, transition) apply under/around
  most finishes — tag them with the full `flooring_types` list so the picker offers them on
  every condition. Items sold by the piece/LF (base, transitions) use `unit: lf`/`ea` and
  omit coverage.
- **`flooring_types`** are `FlooringType` enum values (`model.py`).
- **Coverage = sf per purchase unit**, inside `trowels[]` (min/max = the data-sheet range;
  the app applies the conservative min). A single-rate product = one row with
  `min == max`. Bag grout uses `grout_defaults` + `sourcebook.grout_coverage_sf_per_bag`.
- **Verified** products cite `tds_edition: "<date>"`. **Unverified** carried data uses
  `tds_edition: unverified` **and** a `note:` describing what needs checking.
- **`datasheet_url`** (optional) links the manufacturer data sheet. It feeds the job
  **submittal package**. Must be `http(s)`.

The loader is `@lru_cache`d — **restart the backend** after editing a file.
