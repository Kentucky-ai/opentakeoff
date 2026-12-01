"""An answered exclusion/qualification decision prints on the proposal (trade round 2026-11-21, roof)."""
from types import SimpleNamespace as NS

import proposal_export as pe


def _q(choice, status="decided"):
    return NS(status=status, choice=choice, options=[
        NS(key="A", label="Exclude underlayment and starter (panels direct on purlins); carry them as $0 qualified exclusion"),
        NS(key="B", label="Include underlayment 9,618 SF as allowance"),
        NS(key="C", label="1:12 pitch, 10% waste")])


def test_an_answered_exclusion_prints_as_a_clarification_once():
    m = NS(questions=[_q("A"), _q("C"), _q("A", status="open")])
    out = pe._answered_clarifications(m, ["Permits, fees and bonds unless listed"])
    assert out == ["Clarification: Exclude underlayment and starter (panels direct on purlins); carry them as $0 qualified exclusion"]
    assert pe._answered_clarifications(m, out) == []
