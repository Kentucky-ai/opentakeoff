"""Additive project defaults. Legacy reads never rewrite project/model bytes."""
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from suites.registry import DEFINITIONS


class WorkPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$")
    label: str = Field(min_length=1, max_length=120)
    trade: str = Field(min_length=1, max_length=80)
    suite_id: str | None = None
    suite_version: str | None = None
    phase: str = Field(default="installation", max_length=80)
    inclusion: list[str] = Field(default_factory=list, max_length=100)
    exclusion: list[str] = Field(default_factory=list, max_length=100)
    scope_ownership: Literal["contractor", "by_others", "owner_furnished", "unresolved"] = "contractor"

    @field_validator("label", "trade", "phase")
    @classmethod
    def text(cls, value, info):
        value = value.strip()
        if not value:
            raise ValueError("package text cannot be empty")
        return value.lower() if info.field_name == "trade" else value

    @field_validator("inclusion", "exclusion")
    @classmethod
    def policies(cls, values):
        if any(not value.strip() or len(value) > 500 for value in values):
            raise ValueError("scope policy entries must be nonempty and at most 500 characters")
        return [value.strip() for value in values]

    @model_validator(mode="after")
    def suite_contract(self):
        if self.suite_id is None:
            if self.suite_version is not None:
                raise ValueError("suite version requires a suite")
            return self
        definition = DEFINITIONS.get(self.suite_id)
        if definition is None or self.trade not in definition.trades:
            raise ValueError("suite must support the package's trade")
        if self.suite_version not in (None, definition.version):
            raise ValueError("unsupported suite version")
        self.suite_version = definition.version
        return self


class ProjectScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_packages: list[WorkPackage] = Field(min_length=1, max_length=50)
    active_work_package_id: str
    base_version: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def unique_active(self):
        ids = [package.id for package in self.work_packages]
        if len(set(ids)) != len(ids) or self.active_work_package_id not in ids:
            raise ValueError("package IDs must be unique and the active package must exist")
        return self


def projection(record):
    packages = record.get("work_packages")
    if packages is None:
        # The historical product is flooring by default, even while the company
        # switch is off. Its historical defaults must not become a migration.
        packages = [WorkPackage(id="legacy-flooring", label="Flooring", trade="flooring",
                                suite_id="flooring").model_dump(mode="json")]
        active = "legacy-flooring"
    else:
        packages = [WorkPackage.model_validate(package).model_dump(mode="json") for package in packages]
        active = record.get("active_work_package_id", "")
    return {"version": record.get("work_package_version", 0), "work_packages": packages,
            "active_work_package_id": active, "legacy_defaults": "work_packages" not in record}


# The company's "Trades you bid" (company setup, settings.trades_in_scope) as a project's work packages: one Scope,
# its trades the packages (owner 2026-10-21: "it needs to be one and based off the company preferences for what they
# bid and they need an option to add or remove"). Every trade comes from the one catalog (trade_catalog.py, owner
# 2026-10-31: "we shouldn't show them anything they didn't select"): Plumbing and Electrical get their own packages when
# picked (no longer folded into General for display), and nothing is Flooring unless Flooring was picked.


def _package_label(name: str) -> str:
    """A typed trade as its package label: sentence case like the chips ("Fire alarm"), trade acronyms kept ("HVAC", not
    "Hvac" — trade check 2026-10-30, the canvas Suite / trade list)."""
    from trade_labels import display_name
    words = [display_name(word) if display_name(word).isupper() else word for word in name.split()]
    return (words[0][:1].upper() + words[0][1:] + "".join(" " + word for word in words[1:])) if words else name


GENERAL_PACKAGE = {"id": "general", "label": "General", "trade": "general"}


def package_for_trade_name(name: str) -> dict:
    """One picked or typed trade as the work package it becomes: the catalog's package (its id, label, trade, suite),
    else a package of its own for a typed trade ("other")."""
    import trade_catalog
    name = str(name).strip().lower()
    known = trade_catalog.find(name)
    if known is trade_catalog.GENERAL:
        return WorkPackage(**GENERAL_PACKAGE).model_dump(mode="json")
    if known is not None:
        return WorkPackage(id=known.package, label=known.label, trade=known.trade,
                           suite_id=known.suite).model_dump(mode="json")
    return WorkPackage(id=trade_catalog.slug(name), label=_package_label(name), trade=name).model_dump(mode="json")


def packages_for_company_trades(trades) -> list[dict]:
    """General, then one package per company trade. A Flooring-only company gets [] and keeps the legacy Flooring default
    (its projects stay exactly as they were). A company that never picked its trades gets General alone: nothing is
    Flooring by default (owner 2026-10-31)."""
    names = [str(t).strip().lower() for t in (trades or []) if str(t).strip()]
    if names == ["flooring"]:
        return []
    packages = [WorkPackage(**GENERAL_PACKAGE).model_dump(mode="json")]
    for name in dict.fromkeys(names):
        package = package_for_trade_name(name)
        if package["id"] in {p["id"] for p in packages} or package["trade"] in {p["trade"] for p in packages}:
            continue
        packages.append(package)
    return packages


def company_active_package_id(packages) -> str:
    """The package a new project opens on: the company's primary trade (settings.primary_trade) when it is in the bid,
    else the first trade the company picked, General only when it picked none (tester 2026-12-15: a new project's trade
    was General for a company that bids one trade). Same rule as the frontend's defaultActivePackageId."""
    import settings
    rows = [p for p in packages or [] if isinstance(p, dict) and p.get("id")]
    if not rows:
        return "general"
    import trade_catalog
    trades = settings.saved_value("trades_in_scope")
    primary = trade_catalog.company_primary(settings.saved_value("primary_trade"), trades if isinstance(trades, list) else [])
    if primary:
        want = package_for_trade_name(primary)
        hit = next((p for p in rows if p["id"] == want["id"] or (want["trade"] != "general" and p.get("trade") == want["trade"])), None)
        if hit is not None:
            return hit["id"]
    return next((p["id"] for p in rows if p["id"] != "general" and p.get("trade") != "general"), rows[0]["id"])


def company_trades() -> list[str] | None:
    """The trades the company saved in company setup / Settings, or None when it never picked any ("not set yet")."""
    import settings
    saved = settings.saved_value("trades_in_scope")
    if not isinstance(saved, list):
        return None
    names = [str(t).strip().lower() for t in saved if str(t).strip()]
    return names or None


def trade_choices() -> dict:
    """What the Scope tab and New Project offer: the company's default packages, every trade a person can add (as the
    package it becomes; the whole catalog, all trades equal), and the catalog itself."""
    import trade_catalog
    saved = company_trades()
    company = packages_for_company_trades(saved or [])
    if not company:   # Flooring-only: the legacy Flooring default
        company = [WorkPackage(id="flooring", label="Flooring", trade="flooring", suite_id="flooring").model_dump(mode="json")]
    every = packages_for_company_trades([t.id for t in trade_catalog.TRADES])
    recent: dict = {}
    if saved is None:
        # never picked, but its jobs say what it bids: offer those trades checked (live 2026-11-05: "Your company has
        # not picked its trades" after many Flooring jobs, and a new user did not know tile lives under Flooring)
        recent = recent_trades()
        if recent.get("trades"):
            company = [WorkPackage(**GENERAL_PACKAGE).model_dump(mode="json"),
                       *[package_for_trade_name(t) for t in recent["trades"]]]
    return {"company_packages": company, "company_active_package_id": company_active_package_id(company),
            "choices": every, "company_trades_set": saved is not None,
            **({"suggested_trades": recent["trades"], "suggested_from_projects": recent["projects"]} if recent.get("trades") else {}),
            "catalog": trade_catalog.as_dicts()}


RECENT_PROJECTS = 12        # the jobs a never-set company's trades are read from
RECENT_TRADE_MIN = 2        # a trade on at least this many of them...
RECENT_TRADE_SHARE = 0.5    # ...and on at least this share is offered checked


def recent_trades() -> dict:
    """{trades: [...], projects: n}: the trades (not General) the company's most recent jobs carried as work packages,
    those on at least RECENT_TRADE_MIN of them and RECENT_TRADE_SHARE. The tour's fictional sample is not a job."""
    from collections import Counter
    import store
    try:
        records = [r for r in store.list_projects() if isinstance(r, dict) and not r.get("is_demo")][:RECENT_PROJECTS]
    except Exception:   # noqa: BLE001 - no suggestion
        return {}
    seen: Counter = Counter()
    for r in records:
        trades = {str(p.get("trade") or "").strip().lower() for p in r.get("work_packages") or [] if isinstance(p, dict)}
        seen.update(t for t in trades if t and t != "general")
    picks = [t for t, n in seen.most_common() if n >= RECENT_TRADE_MIN and n >= RECENT_TRADE_SHARE * len(records)]
    return {"trades": picks, "projects": len(records)} if picks else {}


def suites_folded() -> frozenset:
    from suites import FOLDED_INTO_GENERAL
    return FOLDED_INTO_GENERAL


def assign_condition_packages(record, conditions) -> int:
    """Book every canvas condition to one of the project's work packages, by trade, so none floats in all of them
    (owner 2026-10-21: the suite picker filters the condition list). A flooring condition goes to the project's flooring
    package, a trade condition to that trade's package, anything else to General; a condition already on a package of
    this project is left alone. Projects from before work packages are untouched. Returns how many changed."""
    if "work_packages" not in record:
        return 0
    context = projection(record)
    packages = context["work_packages"]
    if not packages:
        return 0
    ids = {p["id"] for p in packages}
    general = next((p for p in packages if p["id"] == "general" or p.get("trade") == "general"), None)
    active = next((p for p in packages if p["id"] == context["active_work_package_id"]), None)
    fallback = general or active or packages[0]
    changed = 0
    for condition in conditions:
        if not isinstance(condition, dict) or (condition.get("work_package_id") or "") in ids:
            continue
        if general is None and _needs_general(condition, packages):
            # project-wide work (or a trade no package serves) waits for the General package the next write adds
            # (gain_general_package), never the trade on screen: G-1 saved before the canvas's PUT work-packages landed
            # was re-booked to Doors (coordinator check 2026-12-16)
            if condition.get("work_package_id") != "general":
                condition["work_package_id"] = "general"
                changed += 1
            continue
        trade = str(condition.get("trade") or "").strip().lower()
        if trade:
            match = next((p for p in packages if trade in (p.get("trade"), p.get("suite_id"))), None)
        else:   # a flooring condition: no generic trade, a flooring type
            match = next((p for p in packages if "flooring" in (p.get("trade"), p.get("suite_id"))), None)
        condition["work_package_id"] = (match or fallback)["id"]
        changed += 1
    return changed


def _needs_general(condition, packages) -> bool:
    """A condition whose package is not one of the project's and that only the General package can own: it names
    "general", its trade is General, or no package serves its trade (an untraded condition is flooring)."""
    import package_cost_policy
    if not isinstance(condition, dict) or (condition.get("work_package_id") or "") in {p["id"] for p in packages}:
        return False
    trade = str(condition.get("trade") or "").strip().lower() or "flooring"
    if condition.get("work_package_id") == "general" or package_cost_policy._trade_key(trade) == "general":
        return True
    return not any(package_cost_policy._serves(p, trade) for p in packages)


def gain_general_package(project_id, conditions) -> bool:
    """The project gains the General package when a condition being saved needs it (_needs_general), the way the
    canvas asks for it (lib/projectPackages.js packagesServingTrade, PUT work-packages) — on the server, so the outcome
    does not hang on which of the two saves arrives first. The active package is kept; the version moves, so a stale
    PUT of the same packages reads a conflict and re-reads. Projects from before work packages are untouched. Returns
    whether it was added. Callers hold the project's write lock (store.update_project takes it again)."""
    import store
    record = store.get_project(project_id) or {}
    if "work_packages" not in record:
        return False
    context = projection(record)
    packages = context["work_packages"]
    if not packages or any(p["id"] == "general" or p.get("trade") == "general" for p in packages):
        return False
    if not any(_needs_general(c, packages) for c in conditions or []):
        return False
    store.update_project(project_id, work_packages=[*packages, WorkPackage(**GENERAL_PACKAGE).model_dump(mode="json")],
                         active_work_package_id=context["active_work_package_id"],
                         work_package_version=context["version"] + 1)
    return True


def active_package(record):
    context = projection(record)
    return next((package for package in context["work_packages"]
                 if package["id"] == context["active_work_package_id"]), None)


def suite_packages(record, suite_id):
    """The project's ENABLED work packages that use `suite_id`, the active one first.

    owner 2026-10-18 (live, Multi-Trade: General + Flooring + Drywall ticked, General active): OpenTakeoff is multi-trade,
    so a suite's tools follow the packages the project enables, not the one package that happens to be active. The
    estimator had to switch "Suite / trade" to Flooring by hand before derive_base / derive_transitions would run."""
    context = projection(record)
    # A package for a suite's own trade counts for that suite even when its suite_id was never stamped (live 2026-11-07,
    # team workspace: "flooring" packages made while the company Flooring suite was off kept suite_id null, so after the
    # suite was switched on derive_base was still never offered and the base needed the suite opened on the project).
    trades = DEFINITIONS[suite_id].trades if suite_id in DEFINITIONS else ()
    rows = [package for package in context["work_packages"] if package.get("suite_id") == suite_id
            or (package.get("suite_id") is None and package.get("trade") in trades)]
    return sorted(rows, key=lambda package: package["id"] != context["active_work_package_id"])


FLOORING_LABEL = "Division 9 flooring"


def trade_label(project_id) -> str:
    """The project's trade in words, for documents that used to say "Division 9 flooring" on every job (live 2026-10-19,
    tester: General projects still read as flooring). A Flooring-only project (or one older than packages) keeps
    FLOORING_LABEL; otherwise the trades of its own packages, else the company's trades other than flooring."""
    import store
    record = (store.get_project(project_id) if project_id and store.is_safe_id(project_id) else None) or {}
    return trade_label_for(record)


def trade_label_for(record, company=None) -> str:
    """trade_label for a project record in hand: its packages' trades by their catalog labels ("Roofing, Electrical"),
    "Division 9 flooring" for flooring, else the company's trades, else "Construction"."""
    packages = projection(record or {})["work_packages"]
    trades = [p for p in packages if p.get("trade") and p["trade"] != "general"]
    if trades and all(p["trade"] == "flooring" for p in trades):
        return FLOORING_LABEL
    company = company_trades() if company is None else [str(t).strip().lower() for t in company if str(t).strip()]
    names = [str(p["trade"]) for p in trades] or [t for t in company or [] if t != "flooring"]
    return trades_in_words(names)


def trades_in_words(names) -> str:
    """Trade names in words by their catalog labels ("roofing", "doors_windows" -> "Roofing, Doors & windows"); flooring
    is "Division 9 flooring"; none is "Construction"."""
    import trade_catalog

    def label(name):
        if name == "flooring":
            return FLOORING_LABEL
        known = trade_catalog.find(name)
        return known.label if known else _package_label(name)
    out = ", ".join(dict.fromkeys(label(str(n)) for n in names if str(n or "").strip()))
    return (out[:1].upper() + out[1:]) if out else "Construction"


_FLOOR_WORDS = re.compile(r"\b(floor|flooring|resilient|carpet|lvt|lvp|vct|vinyl|tile|terrazzo|epoxy|rubber|base|"
                          r"transition|tread|nosing|wood|sealed concrete|polished concrete)\b", re.I)


# a level's name is not a floor finish ("1st Floor", "Ground floor", "Floor 2"): lib/conditionTrades.js LEVEL_WORDS
_LEVEL_WORDS = re.compile(r"\b(?:\d+(?:st|nd|rd|th)?|first|second|third|fourth|fifth|sixth|ground|main|upper|lower|top|"
                          r"basement|mezzanine|level\s+\d+)\s+floors?\b|\bfloors?\s+(?:\d+|[a-z])\b(?!\s*(?:x|/))", re.I)


def _norm_trade(text) -> str:
    value = getattr(text, "value", text)     # a FlooringType enum reads as its value
    return re.sub(r"[_\s]+", " ", str(value or "").lower()).strip()


def _trade_of_word(t: str) -> str:
    return "flooring" if t in ("floor", "floors") else "doors" if t == "door" else t


def _package_key(package) -> str:
    """lib/conditionTrades.js packageKey: "general", the package's trade, or ``pkg:<id>`` for a package with no trade."""
    trade = _norm_trade(package.get("trade"))
    if package.get("id") == "general" or trade == "general":
        return "general"
    return _trade_of_word(trade) if trade else f"pkg:{package.get('id')}"


def _trade_group(item, packages) -> str:
    """The trade a canvas condition or scope item is filed under in the Estimate and on the canvas's rail
    (lib/conditionTrades.js tradeKeyOf, kept in step with it): the trade it names, Flooring for a flooring type, the
    trade of the package it sits in, Flooring for floor words in its name, else General."""
    get = item.get if isinstance(item, dict) else (lambda k: getattr(item, k, None))
    t = _norm_trade(get("trade"))
    if t and t != "general":
        return _trade_of_word(t)
    ft = _norm_trade(get("flooring_type"))
    if ft and ft != "unknown":
        return "flooring"
    package = next((p for p in packages if get("work_package_id") and p.get("id") == get("work_package_id")), None)
    if package and _package_key(package) != "general":
        return _package_key(package)
    words = " ".join(str(get(k) or "") for k in ("finish_tag", "name", "label", "product", "description"))
    return "flooring" if _FLOOR_WORDS.search(_LEVEL_WORDS.sub(" ", words)) else "general"


def update(project_id, body):
    import store
    import main
    from project_lock import project_write_lock
    from modules.estimator_guide import pipeline
    with project_write_lock(project_id), main._ANN_LOCK:
        record = store.get_project(project_id)
        if record is None:
            raise HTTPException(404, "project not found")
        context = projection(record)
        if body.base_version != context["version"]:
            raise HTTPException(409, {"code": "work_package_conflict", "version": context["version"]})
        if (not context["legacy_defaults"]
                and [package.model_dump(mode="json") for package in body.work_packages] == context["work_packages"]
                and body.active_work_package_id == context["active_work_package_id"]):
            return context  # A no-op selection must not invalidate an in-flight source read.
        old = {package["id"]: package for package in context["work_packages"]}
        new = {package.id: package.model_dump(mode="json") for package in body.work_packages}
        # Package ownership is stable. A label edit is safe, a trade/suite change
        # or removal of a package carrying saved scope requires explicit migration.
        # Canvas conditions already own work, even before a shape is accepted or
        # sent to the estimate. Read through the shared file/Postgres projection.
        model = pipeline.load_model(project_id)
        linked = {getattr(scope, "work_package_id", "") for scope in model.scope_items} if model else set()
        conditions = [c for c in main._read_annotations(project_id).get("conditions", []) if isinstance(c, dict)]
        linked.update(condition.get("work_package_id") or "" for condition in conditions)
        # what the Estimate files under a trade holds it too (tester W8: Flooring was removed while it held an add-on
        # line and F-1, a Flooring-type condition in General, and its tab stayed with them): an add-on line added on
        # its tab, and a condition or item of its trade wherever it is filed (lib/conditionTrades.js tradeKeyOf)
        packages_now = list(old.values())
        filed = {getattr(addon, "work_package_id", "") or "" for addon in (model.addons if model else [])}
        groups = {_trade_group(item, packages_now) for item in [*(model.scope_items if model else []), *conditions]}
        linked.update(package["id"] for package in packages_now
                      if package["id"] in filed or ((key := _package_key(package)) != "general"
                                                    and (key in groups or f"trade:{key}" in filed)))
        for identity in linked - {""}:
            if identity not in new or any(old.get(identity, {}).get(key) != new[identity].get(key)
                                          for key in ("trade", "suite_id", "suite_version")):
                raise HTTPException(409, "A work package with saved canvas conditions or estimate scope cannot be removed or reassigned")
        # The trades in the bid decide the suites (one Scope, 2026-10-21): a trade added clears an earlier "close" of its
        # suite, a trade removed clears an earlier "open", so the chips are what the canvas and assistant offer.
        before = {p.get("suite_id") for p in old.values()} - {None}
        after = {p.get("suite_id") for p in new.values()} - {None}
        # General reaches every suite (2026-10-21), so a removed trade is closed outright, or its tools would stay.
        closed = [s for s in record.get("closed_suites", []) if s not in after - before]
        suite_flags = {"closed_suites": closed + sorted((before - after) - set(closed)),
                       "opened_suites": [s for s in record.get("opened_suites", []) if s not in before - after]}
        suite_flags = {k: v for k, v in suite_flags.items() if v != record.get(k, [])}
        saved = store.update_project(project_id, work_packages=list(new.values()),
            active_work_package_id=body.active_work_package_id, work_package_version=context["version"] + 1, **suite_flags)
        return projection(saved)


def capabilities(record, user=None):
    import suites
    from deps import is_read_only
    from project_access import can_access
    context = projection(record)
    active = active_package(record)
    writable = bool(user and not is_read_only(user)
                    and can_access(record["id"], user, "edit"))
    suite_views = []
    general = any(p.get("id") == "general" or p.get("trade") == "general" for p in suite_packages(record, None))
    for definition in DEFINITIONS.values():
        opened = definition.id in record.get("opened_suites", [])
        selected = bool(active and active.get("suite_id") == definition.id)
        # A suite runs for every enabled package that uses it, not only the active one, and for a project with General
        # takeoff when the company bids its trade (suites.is_available / general_reaches, owner 2026-10-31).
        enabled = (bool(suite_packages(record, definition.id)) or (suites.catch_all(record) and suites.is_on(definition.id))
                   or (general and suites.general_reaches(definition.id)))
        closed = definition.id in record.get("closed_suites", [])
        if definition.id in suites.FOLDED_INTO_GENERAL and not enabled and not opened:
            continue           # offered as a suite only to a project with its own package or a company that bids it
        if not definition.available:
            state = "unavailable"
        elif closed or (not suites.is_on(definition.id) and not opened):
            state = "off"
        elif not enabled and not opened:
            state = "not_selected"
        elif not writable:
            state = "read_only"
        else:
            state = "available"
        suite_views.append({"id": definition.id, "version": definition.version, "state": state,
            "selected": selected, "enabled": enabled, "opened": opened, "label": suites.KNOWN[definition.id]["label"], "company_enabled": suites.is_on(definition.id),
            "support_level": definition.support_level, "automation_status": definition.automation_status,
            "can_execute": state == "available", "can_inspect_saved_scope": True})
    return {**context, "core": {"source_browsing": True, "measurements": ["area", "linear", "count", "surface", "volume"],
        "company_assemblies": True, "can_edit": writable}, "suites": suite_views}
