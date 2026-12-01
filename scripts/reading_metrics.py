#!/usr/bin/env python3
"""Daily numeric reading report; exit 2 when an operator alert is actionable."""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.reading.metrics import summarize

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal",type=Path,default=Path("/data/workspace/.reading/events.jsonl"))
    parser.add_argument("--since-hours",type=float,default=24)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    if not 0 < args.since_hours <= 24*366:
        parser.error("since-hours must be positive and at most one year")
    now=dt.datetime.now(dt.timezone.utc)
    report=summarize(args.journal,since=now-dt.timedelta(hours=args.since_hours),now=now)
    text=json.dumps(report,indent=2,allow_nan=False)+"\n"
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(text)
    else:
        print(text,end="")
    return 2 if report["alerts"] else 0

if __name__=="__main__":
    raise SystemExit(main())
