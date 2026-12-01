# Takeoff labor reference

Each `*.yaml` here is the **labor reference** for one `flooring_type` (the enum in
`model.py`). `engines/takeoff.py` expands every scope item into `EstimateLine`s by
multiplying the scope item's `Measure` (area_sf / perimeter_lf / wall_sf) against the
recipe's labor components.

Only labor lines ship. A condition's **materials** come from the project's own
documents (finish schedule, legends, spec sections — `doc_conditions.py`) and the
company's own library (plays, materials library, Sourcebook). Nothing here names a
product, a vendor or a price.

## Component fields
- `item`     — the labor line's label (e.g. "Luxury Vinyl Tile Labor"); the bid sheet joins
               the company's labor rate on this label
- `role`     — always `labor` in the shipped files
- `unit`     — sf | lf | ea | sy | step
- `basis`    — area_sf | perimeter_lf | wall_sf | count | manual

## Special keys
- `same_as: <flooring_type>` — alias a recipe (ceramic/stone → porcelain)
- `flooring_type` / `label` — identity + display
- `variants: {name: {label, components: [...]}}` — install-specific labor (see `hardwood.yaml`)

## Authoring
- Copy `_TEMPLATE.yaml.example` to `<flooring_type>.yaml`. The stem must be a `FlooringType`
  enum value (`model.py`). `*.yaml.example` files are not loaded.
- The loader is `@lru_cache`d — **restart the backend** after editing (`--reload` does not re-glob).
