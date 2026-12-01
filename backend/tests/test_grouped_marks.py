import json
from pathlib import Path
import subprocess

import pytest

import grouped_marks
from plan_index import search_pages

CASES=[('WC-1, 2',['WC1','WC2']),('WC-1/2',['WC1','WC2']),('WC-1 & 2',['WC1','WC2']),
       ('WC-1 THRU 3',['WC1','WC2','WC3']),('WC-01 THROUGH 03',['WC01','WC02','WC03']),
       ('WC-1, WC-2',['WC1','WC2']),('WC-3 THRU 1',['WC3THRU1']),
       ('WC-1 THRU 10000',['WC1THRU10000']),('P10',['P10']),('P1A',['P1A']),
       ('R1/C-11',['R1/C11']),('S3.1',['S3.1'])]


@pytest.mark.parametrize('text,expected',CASES)
def test_shared_group_identity(text,expected):
    assert grouped_marks.expand(text)==expected


def test_canvas_parser_matches_plan_search_parser():
    root=Path(__file__).resolve().parents[2]
    result=subprocess.run(['node','--input-type=module','-e',
        "import {expandGroupedMarks} from './frontend/src/lib/groupedMarks.mjs';let s='';for await(const c of process.stdin)s+=c;process.stdout.write(JSON.stringify(JSON.parse(s).map(expandGroupedMarks)));"],
        cwd=root,input=json.dumps([text for text,_ in CASES]),capture_output=True,text=True,check=True,timeout=10)
    assert json.loads(result.stdout)==[expected for _,expected in CASES]


@pytest.mark.parametrize('label',['WC-1, 2','WC-1/2','WC-1 & 2','WC-1 THRU 3'])
def test_plan_search_finds_later_group_members_with_source_geometry(label):
    pages=[dict(page=1,has_text=True,items=[[label,.1,.2,.3,.4]],lines=[[label,[(0,0,len(label))],-1]])]
    result=list(search_pages(pages,'WC-2',60))
    assert result[0][1]==[([.1,.2,.3,.4],label,0,len(label))]
    assert result[0][2]==1
    assert list(search_pages(pages,'WC-20',60))==[]
