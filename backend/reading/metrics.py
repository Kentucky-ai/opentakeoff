"""Content-free execution records and daily reading health summaries."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import statistics
from pathlib import Path


def record(journal: Path, pages: list[dict], *, modes: dict, budgets: dict, now=None, unit="pages", index_failed=False):
    rows = []
    for page in pages:
        for engine in page.get("reading", {}).get("engines", []):
            name = engine.get("engine")
            if name not in modes:
                continue
            if name == "dwg" and engine.get("timing_basis") == "stored_upload_conversion":
                continue  # a reindex did not execute this historical conversion again
            row = {key: engine[key] for key in ("engine", "version", "mode", "status", "ms", "wall_ms",
                                                "file_ms", "timing_basis", "eligible", "offered") if key in engine}
            # Eligibility comes from the actual offering decision. A successful
            # empty read still processed the eligible page.
            row["eligible"] = engine.get("eligible", engine.get("offered", engine.get("status") != "declined"))
            row["unit"] = unit
            rows.append(row)
    payload = {"at": (now or dt.datetime.now(dt.timezone.utc)).isoformat(),
               "pages": len(pages) if unit == "pages" else 0, "modes": modes, "budgets_s": budgets, "readers": rows,
               "index_failed": bool(index_failed)}
    journal.parent.mkdir(parents=True, exist_ok=True)
    from platform_compat import fcntl
    with journal.open("a", encoding="utf-8") as output:
        fcntl.flock(output, fcntl.LOCK_EX)
        output.write(json.dumps(payload, allow_nan=False, separators=(",", ":"))+"\n")
        output.flush()
        fcntl.flock(output, fcntl.LOCK_UN)


def summarize(journal: Path, *, since: dt.datetime, now=None) -> dict:
    now = now or dt.datetime.now(dt.timezone.utc)
    groups, modes, budgets, pages, batches, invalid, index_failures = {}, {}, {}, 0, 0, 0, 0
    if journal.is_file():
        with journal.open() as source:
            for line in source:
                try:
                    batch = json.loads(line)
                    when = dt.datetime.fromisoformat(batch["at"])
                    if when.tzinfo is None:
                        raise ValueError("timezone missing")
                    if when < since or when > now:
                        continue
                    if not isinstance(batch["pages"], int) or batch["pages"] < 0:
                        raise ValueError("invalid page count")
                    modes.update(batch["modes"])
                    budgets.update(batch["budgets_s"])
                    pages += batch["pages"]
                    batches += 1
                    index_failures += bool(batch.get("index_failed"))
                    for row in batch["readers"]:
                        groups.setdefault(row["engine"], []).append(row)
                except (ValueError, TypeError, KeyError):
                    invalid += 1
    readers, alerts = {}, []
    for name in sorted(set(groups) | set(modes)):
        rows = groups.get(name, [])
        eligible = [row for row in rows if row.get("eligible")]
        processed = [row for row in eligible if row.get("status") in {"read", "partial"}]
        failed = [row for row in eligible if row.get("status") in {"failed", "partial"}]
        values = [row.get("file_ms") if row.get("timing_basis") == "file_amortized" else row.get("ms") for row in eligible
                  if row.get("timing_basis") != "wall"]
        times = [value for value in values if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0]
        # Conversion timing describes the whole file, whereas visible filtering
        # is amortized across the file. Compare both with their actual file budget.
        budget = budgets.get({"vectorgrid":"grid", "ink":"grid", "ocr":"ocr",
                              "visible":"visible", "dwg":"cad"}.get(name, name))
        rate = len(failed)/len(eligible) if eligible else None
        median = statistics.median(times) if times else None
        unit="uploads" if name == "dwg" else "pages"
        result = {"mode": modes.get(name), "unit":unit,"eligible_units":len(eligible),"processed_units":len(processed),
                  "eligible_pages":len(eligible) if unit == "pages" else None,
                  "processed_pages":len(processed) if unit == "pages" else None,
                  "declined_pages":len(rows)-len(eligible) if unit == "pages" else None,
                  "declined_units":len(rows)-len(eligible),
                  "failure_rate":rate, "median_execution_ms":median, "budget_s":budget,
                  "processed_share":len(processed)/pages if pages and unit == "pages" else None,
                  "eligibility_known":bool(rows), "timed_pages":len(times)}
        readers[name] = result
        if modes.get(name) == "on" and eligible:
            if not processed:
                alerts.append({"engine":name, "reason":"nothing_processed"})
            if rate > .02:
                alerts.append({"engine":name, "reason":"failure_rate_over_2_percent"})
            if median is not None and budget and median > budget*1000:
                alerts.append({"engine":name, "reason":"median_over_budget"})
        elif modes.get(name) == "on" and pages and name in {"visible", "ink"} and not rows:
            alerts.append({"engine":name,"reason":"execution_reports_missing"})
    if invalid:
        alerts.append({"reason":"invalid_metric_records","count":invalid})
    if index_failures:
        alerts.append({"reason":"index_files_failed","count":index_failures})
    return {"since":since.isoformat(), "through":now.isoformat(), "indexed_pages":pages,
            "index_batches":batches, "index_file_failures":index_failures,"engines":readers, "alerts":alerts,
            "production_week_proven":False}


def report_daily(journal: Path, *, now=None):
    """Persist one daily numeric snapshot. Called outside the event loop."""
    now=now or dt.datetime.now(dt.timezone.utc)
    report=summarize(journal,since=now-dt.timedelta(days=1),now=now)
    target=journal.parent/"daily.json"
    target.parent.mkdir(parents=True,exist_ok=True)
    temporary=target.with_suffix(".tmp")
    temporary.write_text(json.dumps(report,allow_nan=False))
    import durable   # here, not at the top: scripts/reading_metrics.py imports this module without backend/ on sys.path
    durable.os_replace(temporary,target)
    return report


async def monitor_daily(journal: Path, stop):
    """One app-lifespan task per workspace; alert logs change only when actionable."""
    import asyncio
    import logging
    log=logging.getLogger("spline.reading.metrics")
    previous=None
    while not stop.is_set():
        try:
            report=await asyncio.to_thread(report_daily,journal)
            alerts=json.dumps(report["alerts"],sort_keys=True)
            if report["alerts"] and alerts!=previous:
                log.warning("reading operational alerts: %s",alerts)
            previous=alerts
        except (OSError,ValueError):
            log.warning("reading daily report could not be persisted")
        try:
            await asyncio.wait_for(stop.wait(),timeout=24*60*60)
        except asyncio.TimeoutError:
            pass
