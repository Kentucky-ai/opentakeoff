import datetime as dt
import json
from pathlib import Path
from reading.metrics import record, summarize

NOW=dt.datetime(2026,10,13,tzinfo=dt.timezone.utc)

def test_daily_report_uses_eligible_denominator_and_execution_time(tmp_path):
    journal=tmp_path/"events.jsonl"
    rows=[{"reading":{"engines":[{"engine":"vectorgrid","mode":"on","status":"read","ms":10,"wall_ms":80000,"offered":True,"timing_basis":"execution"}]}} for _ in range(49)]
    rows += [{"reading":{"engines":[{"engine":"vectorgrid","mode":"on","status":"failed","offered":True,"ms":100}]}}]
    rows += [{"reading":{"engines":[{"engine":"ocr","mode":"on","status":"declined","eligible":False}]}}]
    record(journal,rows,modes={"vectorgrid":"on","ocr":"on"},budgets={"grid":60,"ocr":30},now=NOW)
    report=summarize(journal,since=NOW-dt.timedelta(days=1),now=NOW)
    assert report["engines"]["vectorgrid"]["failure_rate"]==.02
    assert report["engines"]["vectorgrid"]["median_execution_ms"]==10
    assert report["engines"]["ocr"]["eligible_pages"]==0
    assert not report["alerts"]

def test_partial_reads_alert_and_off_is_a_workspace_rollback(tmp_path):
    journal=tmp_path/"events.jsonl"
    pages=[{"reading":{"engines":[{"engine":"ocr","status":"partial","ms":31000,"timing_basis":"execution","words":12,"text":"private drawing content"}]}}]
    record(journal,pages,modes={"ocr":"on"},budgets={"ocr":30},now=NOW)
    assert "private drawing content" not in journal.read_text()
    report=summarize(journal,since=NOW-dt.timedelta(hours=1),now=NOW)
    assert {row["reason"] for row in report["alerts"]}=={"failure_rate_over_2_percent","median_over_budget"}
    record(journal,[],modes={"ocr":"off"},budgets={"ocr":30},now=NOW)
    assert not summarize(journal,since=NOW-dt.timedelta(hours=1),now=NOW)["alerts"]

def test_stale_future_and_invalid_records_are_explicit(tmp_path):
    journal=tmp_path/"events.jsonl"
    record(journal,[],modes={},budgets={},now=NOW-dt.timedelta(days=2))
    record(journal,[],modes={},budgets={},now=NOW+dt.timedelta(days=2))
    with journal.open("a") as out: out.write("broken\n")
    result=summarize(journal,since=NOW-dt.timedelta(days=1),now=NOW)
    assert result["index_batches"]==0
    assert result["alerts"]==[{"reason":"invalid_metric_records","count":1}]


def test_stored_conversion_is_not_counted_as_new_work_and_failed_files_alert(tmp_path):
    journal=tmp_path/"events.jsonl"
    old=[{"reading":{"engines":[{"engine":"dwg","status":"read","timing_basis":"stored_upload_conversion","ms":100}]}}]
    record(journal,old,modes={"dwg":"on"},budgets={"cad":120},now=NOW)
    attempt=[{"reading":{"engines":[{"engine":"dwg","status":"failed","timing_basis":"execution","ms":20}]}}]
    record(journal,attempt,modes={"dwg":"on"},budgets={"cad":120},now=NOW,unit="uploads")
    record(journal,[],modes={"dwg":"on"},budgets={"cad":120},now=NOW,index_failed=True)
    result=summarize(journal,since=NOW-dt.timedelta(days=1),now=NOW)
    assert result["engines"]["dwg"]["eligible_units"]==1
    assert result["engines"]["dwg"]["eligible_pages"] is None
    assert result["engines"]["dwg"]["failure_rate"]==1
    assert {row["reason"] for row in result["alerts"]}=={"nothing_processed","failure_rate_over_2_percent","index_files_failed"}


def test_daily_task_persists_report_and_stops_on_shutdown(tmp_path):
    import asyncio
    from reading.metrics import monitor_daily
    journal=tmp_path/"events.jsonl"
    async def exercise():
        stop=asyncio.Event();task=asyncio.create_task(monitor_daily(journal,stop))
        for _ in range(100):
            if (tmp_path/"daily.json").exists():break
            await asyncio.sleep(.01)
        stop.set();await asyncio.wait_for(task,1)
        assert json.loads((tmp_path/"daily.json").read_text())["index_batches"]==0
    asyncio.run(exercise())
