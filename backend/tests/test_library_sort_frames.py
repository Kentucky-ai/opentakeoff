"""Library drop: FR-WD-SPLIT was filed under Flooring (live test 2026-12-15, fictional price book). A frame's code (FR-)
and its type words (split, knock down, welded, wood) said no trade to the rules, so the row took the file's main trade,
and a frame with no door word had its Doors score dropped as framing. Frames are doors' now, by the same rules every time."""
from test_library_drop import client  # noqa: F401  (fixture)
from test_library_drop_columns import _dropped
import library_sort as sort


def test_frame_codes_and_types_are_doors():
    for name in ('FR-WD-SPLIT', 'FR-HM-16', 'Wood split frame', 'Split jamb frame, wood', 'KD frame 3070 16 ga',
                 'Welded frame 3-0 x 7-0', 'Frame, hollow metal, 16 ga', 'Door frame, wood'):
        assert sort.trade_for(name, 'ea') == 'doors', name
    # framing is not a frame: studs and wall framing stay where they were
    assert sort.trade_for('Metal stud framing 3-5/8 20 ga', 'lf') == 'drywall'
    assert sort.trade_for('Wood frame wall 2x6', 'lf') != 'doors'
    assert sort.trade_for('Picture frame molding', 'lf') != 'doors'


BOOK = ('Item,Description,Unit,Price\n'
        'LVT-1,Fictional luxury vinyl plank,SF,3.85\n'
        'CPT-1,Fictional carpet tile 24x24,SF,2.95\n'
        'RB-4,Fictional rubber base 4in,LF,1.65\n'
        'FR-WD-SPLIT,FR-WD-SPLIT,EA,185.00\n').encode()


def test_a_frame_in_a_flooring_file_is_filed_under_doors(client):
    got = _dropped(client, 'fictional_finish_prices.csv', BOOK)
    trades = {r['code'] or r['name']: r['trade'] for r in got['rows']}
    assert trades['FR-WD-SPLIT'] == 'doors', trades
    assert trades['LVT-1'] == 'flooring'
