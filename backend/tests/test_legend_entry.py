"""A legend row carries the words its legend prints under the code, read on the real demo plan set (no drawn fixture):
the glass legend stacks GL-1..GL-5 in one text block. Lab check on the bank job's A-700 materials legend (client set, not
in the repo): CPT-421 -> "MANUAL TRANSACTION AREA CARPET", where the grid reader's row held only neighbouring columns."""
import demo_set
import sheet_image

ASSETS = demo_set.PATH.parent
pytestmark = demo_set.needed


def test_each_code_gets_its_own_words_up_to_the_next_code():
    assert sheet_image.legend_entry(ASSETS, "demo-plans.pdf#26", "GL-1") == "1/4” SINGLE PANE, CLEAR GLASS"
    assert sheet_image.legend_entry(ASSETS, "demo-plans.pdf#26", "gl-5") == "FIRE-RATED GLASS"


def test_a_code_no_legend_describes_reads_empty():
    assert sheet_image.legend_entry(ASSETS, "demo-plans.pdf#26", "GL-9") == ""
    assert sheet_image.legend_entry(ASSETS, "demo-plans.pdf#999", "GL-1") == ""
