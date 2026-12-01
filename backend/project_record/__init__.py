"""The project record: every indexed fact linked into one place before the agent sees anything.

    entities  sheet, room, opening, code, schedule, row, legend, note, spec, condition, quantity, hardware_set, scope_key
    links     defined_by, located_in, shown_on, specified_in, keyed_to, references, hardware, measured_as, for_code,
              supersedes, excludes — each with method, confidence and source
    conflicts and unresolved items, first-class, never silently resolved

The record is built by the Plan Indexer, a paid Kentucky AI feature (plan_indexer_client.py), and stored at
projects/<id>/index/record.json.gz; a person's corrections at projects/<id>/record_corrections.json. This package
holds the readers (storage, api, answers and the fact readers they use); nothing here composes a record.
"""
from .api import correct, coverage, get, review, search
from .storage import build, ensure, load, record_path, refresh

__all__ = ["build", "correct", "coverage", "ensure", "get", "load", "record_path", "refresh",
           "review", "search"]
